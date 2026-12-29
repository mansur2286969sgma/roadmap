"""Removing the synthetic demo data while keeping every real report."""

from datetime import UTC, datetime
from functools import reduce

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models import AppSetting, Defect, Photo, Report, StatusHistory
from app.repositories.defects import recenter
from app.services.costs import merge_area
from app.services.photos import photo_dir
from app.services.reports import ROAD_RANK

SYNTHETIC_PREFIX = "[SYNTHETIC]"
CLEARED_KEY = "demo_cleared"


def is_synthetic():
    return Report.description.like(f"{SYNTHETIC_PREFIX}%")


def demo_cleared(session: Session) -> bool:
    setting = session.get(AppSetting, CLEARED_KEY)
    return bool(setting and setting.value.get("cleared"))


def mark_demo_cleared(session: Session, cleared: bool) -> None:
    setting = session.get(AppSetting, CLEARED_KEY)
    if setting is None:
        session.add(AppSetting(key=CLEARED_KEY, value={"cleared": cleared}))
    else:
        setting.value = {"cleared": cleared}


def clear_synthetic(session: Session, now: datetime | None = None) -> dict[str, int]:
    """Delete synthetic reports; drop defects left without reports, recompute the rest."""
    now = now or datetime.now(UTC)
    touched = set(session.scalars(select(Report.defect_id).where(is_synthetic()).distinct()))
    synthetic_ids = select(Report.id).where(is_synthetic()).scalar_subquery()
    session.execute(delete(Photo).where(Photo.report_id.in_(synthetic_ids)))
    removed_reports = session.execute(delete(Report).where(is_synthetic())).rowcount

    removed_defects = kept_defects = 0
    files = []
    for defect_id in sorted(touched):
        remaining = list(session.scalars(select(Report).where(Report.defect_id == defect_id)))
        defect = session.get(Defect, defect_id)
        if not remaining:
            files += list(
                session.scalars(select(Photo.file_key).where(Photo.defect_id == defect_id))
            )
            session.execute(delete(Photo).where(Photo.defect_id == defect_id))
            session.execute(delete(StatusHistory).where(StatusHistory.defect_id == defect_id))
            session.delete(defect)
            removed_defects += 1
            continue
        defect.confirmations_count = len(remaining)
        defect.max_severity = max(r.severity for r in remaining)
        defect.road_class = max((r.road_class for r in remaining), key=ROAD_RANK.get)
        defect.first_reported_at = min(r.created_at for r in remaining)
        defect.area_m2, defect.area_source = reduce(
            merge_area, ((r.area_m2, r.area_source) for r in remaining)
        )
        recenter(session, defect, now)
        kept_defects += 1
    mark_demo_cleared(session, True)
    session.flush()
    folder = photo_dir()
    for key in files:
        for name in (f"{key}.jpg", f"{key}_thumb.jpg"):
            (folder / name).unlink(missing_ok=True)
    return {
        "reports_removed": removed_reports,
        "defects_removed": removed_defects,
        "defects_kept": kept_defects,
        "reports_left": session.scalar(select(func.count()).select_from(Report)),
    }
