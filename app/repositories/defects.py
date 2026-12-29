from datetime import datetime

from geoalchemy2 import Geography, Geometry
from sqlalchemy import cast, func, select
from sqlalchemy.orm import Session

from app.models import AppSetting, Defect, RepairCost, Report, StatusHistory
from app.schemas import Rates


def point(lon: float, lat: float):
    return func.ST_GeogFromText(f"SRID=4326;POINT({lon} {lat})")


def nearby(session: Session, lon: float, lat: float, kind: str, radius: float) -> Defect | None:
    location = point(lon, lat)
    # Per-type transaction lock also protects the empty-neighborhood insertion race.
    session.execute(
        select(
            func.pg_advisory_xact_lock(
                8241,
                {
                    "pothole": 1,
                    "bump": 2,
                    "manhole": 3,
                    "marking": 4,
                }[kind],
            )
        )
    )
    return session.scalar(
        select(Defect)
        .where(
            Defect.defect_type == kind,
            Defect.status != "fixed",
            func.ST_DWithin(Defect.centroid, location, radius),
        )
        .order_by(func.ST_Distance(Defect.centroid, location), Defect.id)
        .limit(1)
        .with_for_update()
    )


def rows(
    session: Session,
    status: str | None = None,
    kind: str | None = None,
    bbox: tuple[float, float, float, float] | None = None,
) -> list:
    query = select(
        Defect,
        func.ST_Y(cast(Defect.centroid, Geometry)).label("lat"),
        func.ST_X(cast(Defect.centroid, Geometry)).label("lon"),
        RepairCost.estimated_cost,
    ).join(
        RepairCost,
        (RepairCost.defect_type == Defect.defect_type)
        & (RepairCost.severity == Defect.max_severity),
    )
    if status:
        query = query.where(Defect.status == status)
    if kind:
        query = query.where(Defect.defect_type == kind)
    if bbox:
        query = query.where(
            func.ST_Intersects(cast(Defect.centroid, Geometry), func.ST_MakeEnvelope(*bbox, 4326))
        )
    return list(session.execute(query.order_by(Defect.id)).all())


def weights(session: Session) -> dict[str, float]:
    return dict(session.get(AppSetting, "weights").value)


def rates(session: Session) -> Rates:
    return Rates(**session.get(AppSetting, "repair_rates").value)


def table_cost(session: Session, kind: str, severity: int) -> int:
    return session.get(RepairCost, (kind, severity)).estimated_cost


def history(session: Session, defect_id: int) -> list[dict]:
    return [
        {"old_status": h.old_status, "new_status": h.new_status, "changed_at": h.changed_at}
        for h in session.scalars(
            select(StatusHistory)
            .where(StatusHistory.defect_id == defect_id)
            .order_by(StatusHistory.id)
        )
    ]


def recenter(session: Session, defect: Defect, now: datetime) -> None:
    center = (
        select(func.ST_Centroid(func.ST_Collect(cast(Report.location, Geometry))))
        .where(Report.defect_id == defect.id)
        .scalar_subquery()
    )
    defect.centroid = cast(center, Geography("POINT", srid=4326))
    defect.updated_at = now
