import secrets
from datetime import UTC, datetime

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Defect, Photo, Report, StatusHistory
from app.repositories.defects import nearby, point, recenter
from app.schemas import DefectType, ReportInput
from app.services.costs import merge_area
from app.services.export import STATUS_LABELS

TRANSITIONS: dict[str, set[str]] = {
    "new": {"confirmed"},
    "confirmed": {"in_progress"},
    "in_progress": {"fixed"},
    "fixed": set(),
}
ROAD_RANK: dict[str, int] = {"local": 0, "main": 1, "arterial": 2}


def validate_transition(old: str, new: str) -> None:
    if new not in TRANSITIONS.get(old, set()):
        names = (STATUS_LABELS.get(old, old), STATUS_LABELS.get(new, new))
        raise ValueError("Нельзя сменить статус «{}» на «{}»".format(*names))


def create_report(
    session: Session, data: ReportInput, created_at: datetime | None = None
) -> Report:
    now = created_at or datetime.now(UTC)
    # A manhole is replaced as a whole, its price does not depend on area.
    has_area = data.area_m2 is not None and data.defect_type != DefectType.manhole
    area = (data.area_m2, data.area_source.value) if has_area else (None, None)
    defect = nearby(session, data.lon, data.lat, data.defect_type.value, settings.dedup_radius_m)
    if defect is None:
        defect = Defect(
            centroid=point(data.lon, data.lat),
            defect_type=data.defect_type.value,
            max_severity=data.severity,
            road_class=data.road_class.value,
            confirmations_count=1,
            status="new",
            first_reported_at=now,
            updated_at=now,
            area_m2=area[0],
            area_source=area[1],
        )
        session.add(defect)
        session.flush()
    else:
        defect.confirmations_count += 1
        defect.max_severity = max(defect.max_severity, data.severity)
        defect.road_class = max((defect.road_class, data.road_class.value), key=ROAD_RANK.get)
        defect.area_m2, defect.area_source = merge_area((defect.area_m2, defect.area_source), area)
        defect.first_reported_at = min(defect.first_reported_at, now)
    report = Report(
        location=point(data.lon, data.lat),
        defect_type=data.defect_type.value,
        severity=data.severity,
        road_class=data.road_class.value,
        description=data.description,
        created_at=now,
        defect_id=defect.id,
        tracking_token=secrets.token_urlsafe(16),
        area_m2=area[0],
        area_source=area[1],
    )
    session.add(report)
    session.flush()
    recenter(session, defect, max(defect.updated_at, now))
    session.flush()
    return report


def change_status(
    session: Session, defect_id: int, new: str, changed_at: datetime | None = None
) -> Defect:
    defect = session.scalar(select(Defect).where(Defect.id == defect_id).with_for_update())
    if defect is None:
        raise LookupError("Дефект не найден")
    validate_transition(defect.status, new)
    now = changed_at or datetime.now(UTC)
    session.add(
        StatusHistory(defect_id=defect.id, old_status=defect.status, new_status=new, changed_at=now)
    )
    defect.status = new
    defect.updated_at = now
    session.flush()
    return defect


def delete_defect(session: Session, defect_id: int) -> list[str]:
    """Remove a defect with everything attached (spam, tests). Returns keys of its photo files."""
    defect = session.scalar(select(Defect).where(Defect.id == defect_id).with_for_update())
    if defect is None:
        raise LookupError("Дефект не найден")
    keys = list(session.scalars(select(Photo.file_key).where(Photo.defect_id == defect_id)))
    for model in (Photo, Report, StatusHistory):
        session.execute(delete(model).where(model.defect_id == defect_id))
    session.delete(defect)
    session.flush()
    return keys
