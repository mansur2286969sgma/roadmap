"""Photo storage: re-encoding without metadata, thumbnails and lookups.

Every upload is decoded and re-encoded by Pillow. That rotates the picture by its
EXIF orientation and drops all metadata (GPS, camera, author), so a published
photo never reveals where or with what device it was taken.
"""

import io
import secrets
from datetime import UTC, datetime
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Defect, Photo, Report, StatusHistory

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
# A small file may unpack into gigabytes, and the server has one.
MAX_PIXELS = 60_000_000
MAX_SIDE = 1600
THUMB_SIDE = 360
ALLOWED_FORMATS = {"JPEG", "MPO", "PNG", "WEBP"}


def photo_dir() -> Path:
    path = Path(settings.photo_dir)
    path.mkdir(parents=True, exist_ok=True)
    return path


def process_image(data: bytes) -> tuple[bytes, bytes, int, int]:
    """Return (full JPEG, thumbnail JPEG, width, height) without any metadata."""
    if not data:
        raise ValueError("Файл фото пустой")
    if len(data) > MAX_UPLOAD_BYTES:
        raise ValueError("Фото больше 10 МБ. Уменьшите размер и попробуйте снова")
    try:
        with Image.open(io.BytesIO(data)) as source:
            if source.format not in ALLOWED_FORMATS:
                raise ValueError("Поддерживаются фото JPG, PNG и WebP")
            check_pixels(source)
            # JPEG can be decoded at a fraction of its size, which saves most of the memory.
            source.draft("RGB", (MAX_SIDE, MAX_SIDE))
            image = ImageOps.exif_transpose(source).convert("RGB")
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as error:
        raise ValueError("Не удалось прочитать изображение") from error
    image.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)
    thumb = image.copy()
    thumb.thumbnail((THUMB_SIDE, THUMB_SIDE), Image.Resampling.LANCZOS)
    return _jpeg(image, 82), _jpeg(thumb, 78), image.width, image.height


def check_pixels(image: Image.Image) -> None:
    if image.width * image.height > MAX_PIXELS:
        raise ValueError("Слишком большое изображение: больше 60 мегапикселей")


def delete_files(keys: list[str]) -> None:
    for key in keys:
        for thumb in (False, True):
            photo_file(key, thumb).unlink(missing_ok=True)


def _jpeg(image: Image.Image, quality: int) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=quality, optimize=True, progressive=True)
    return buffer.getvalue()


def store_photo(
    session: Session,
    defect_id: int,
    data: bytes,
    kind: str,
    report_id: int | None = None,
    caption: str | None = None,
) -> Photo:
    full, thumb, width, height = process_image(data)
    key = secrets.token_hex(16)
    folder = photo_dir()
    (folder / f"{key}.jpg").write_bytes(full)
    (folder / f"{key}_thumb.jpg").write_bytes(thumb)
    photo = Photo(
        defect_id=defect_id,
        report_id=report_id,
        kind=kind,
        file_key=key,
        width=width,
        height=height,
        caption=caption,
        hidden=False,
        created_at=datetime.now(UTC),
    )
    session.add(photo)
    session.flush()
    return photo


def photo_file(key: str, thumb: bool) -> Path:
    if not (len(key) == 32 and all(c in "0123456789abcdef" for c in key)):
        raise LookupError("Фото не найдено")
    return photo_dir() / f"{key}{'_thumb' if thumb else ''}.jpg"


def serialize(photo: Photo) -> dict:
    return {
        "id": photo.id,
        "kind": photo.kind,
        "url": f"/photos/{photo.file_key}.jpg",
        "thumb_url": f"/photos/{photo.file_key}/thumb.jpg",
        "width": photo.width,
        "height": photo.height,
        "caption": photo.caption,
        "hidden": photo.hidden,
        "verdict": photo.verdict,
        "verdict_note": photo.verdict_note,
        "created_at": photo.created_at,
    }


def defect_photos(session: Session, defect_id: int, include_hidden: bool = False) -> list[dict]:
    query = select(Photo).where(Photo.defect_id == defect_id).order_by(Photo.created_at, Photo.id)
    if not include_hidden:
        query = query.where(Photo.hidden.is_(False))
    return [serialize(p) for p in session.scalars(query)]


def photo_before(session: Session, defect_id: int) -> Photo | None:
    """The latest visible photo from residents: what the repair is compared with."""
    return session.scalar(
        select(Photo)
        .where(Photo.defect_id == defect_id, Photo.kind == "report", Photo.hidden.is_(False))
        .order_by(Photo.created_at.desc(), Photo.id.desc())
        .limit(1)
    )


def latest_repair(session: Session) -> dict | None:
    """The last repair confirmed twice: the vision model saw it, a person set the status."""
    fixed_at = (
        select(func.max(StatusHistory.changed_at))
        .where(StatusHistory.defect_id == Defect.id, StatusHistory.new_status == "fixed")
        .scalar_subquery()
    )
    rows = session.execute(
        select(Photo, Defect, fixed_at)
        .join(Defect, Defect.id == Photo.defect_id)
        .where(
            Photo.kind == "after",
            Photo.hidden.is_(False),
            Photo.verdict == "fixed",
            Defect.status == "fixed",
        )
        .order_by(Photo.created_at.desc(), Photo.id.desc())
        .limit(10)
    )
    for after, defect, changed_at in rows:
        before = photo_before(session, defect.id)
        if before and changed_at:
            return {
                "defect_id": defect.id,
                "defect_type": defect.defect_type,
                "before_url": f"/photos/{before.file_key}.jpg",
                "after_url": f"/photos/{after.file_key}.jpg",
                "days": max((changed_at - defect.first_reported_at).days, 0),
            }
    return None


def cover_thumbs(session: Session) -> dict[int, str]:
    """Latest visible photo per defect; a report photo wins over an 'after' photo."""
    covers: dict[int, str] = {}
    query = (
        select(Photo.defect_id, Photo.file_key)
        .where(Photo.hidden.is_(False))
        .order_by(Photo.defect_id, (Photo.kind == "report").desc(), Photo.created_at.desc())
    )
    for defect_id, key in session.execute(query):
        covers.setdefault(defect_id, f"/photos/{key}/thumb.jpg")
    return covers


def defect_reports(session: Session, defect_id: int, limit: int = 20) -> list[dict]:
    reports = session.scalars(
        select(Report)
        .where(Report.defect_id == defect_id)
        .order_by(Report.created_at.desc(), Report.id.desc())
        .limit(limit)
    )
    return [
        {
            "id": r.id,
            "severity": r.severity,
            "description": r.description,
            "created_at": r.created_at,
        }
        for r in reports
    ]


def report_by_token(session: Session, token: str) -> Report:
    report = session.scalar(select(Report).where(Report.tracking_token == token))
    if report is None:
        raise LookupError("Сообщение не найдено. Проверьте ссылку")
    return report


def ensure_defect(session: Session, defect_id: int) -> None:
    if session.get(Defect, defect_id) is None:
        raise LookupError("Дефект не найден")
