import secrets
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Defect, Report, StatusHistory
from app.repositories.defects import nearby, point, recenter
from app.schemas import ReportInput

TRANSITIONS: dict[str, set[str]] = {
    "new": {"confirmed"},
    "confirmed": {"in_progress"},
    "in_progress": {"fixed"},
    "fixed": set(),
}
ROAD_RANK: dict[str, int] = {"local": 0, "main": 1, "arterial": 2}


def validate_transition(old: str, new: str) -> None:
    if new not in TRANSITIONS.get(old, set()):
        raise ValueError(f"Недопустимый переход: {old} → {new}")


def create_report(
    session: Session, data: ReportInput, created_at: datetime | None = None
) -> Report:
    now = created_at or datetime.now(UTC)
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
        )
        session.add(defect)
        session.flush()
    else:
        defect.confirmations_count += 1
        defect.max_severity = max(defect.max_severity, data.severity)
        defect.road_class = max((defect.road_class, data.road_class.value), key=ROAD_RANK.get)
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
