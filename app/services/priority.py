from datetime import UTC, datetime
from math import exp, log1p

from sqlalchemy.orm import Session

from app.models import Defect
from app.repositories.defects import rates, rows, weights
from app.schemas import DefectOutput, Rates, Weights
from app.services.costs import estimate

ROAD_FACTOR: dict[str, float] = {"local": 0.25, "main": 0.6, "arterial": 1.0}
# How dangerous the kind of defect is by itself. Without it a worn marking 5/5 scored the same
# as a pothole 5/5 at half the price, so the planner bought every marking before the potholes.
# Expert assumptions, not accident statistics.
TYPE_DANGER: dict[str, float] = {"pothole": 1.0, "manhole": 1.0, "bump": 0.7, "marking": 0.4}


def explain(
    defect_type: str,
    severity: int,
    confirmations: int,
    road_class: str,
    first_reported_at: datetime,
    factors: dict[str, float],
    now: datetime,
) -> tuple[float, dict[str, dict[str, float]]]:
    Weights(**factors)
    days = max(0.0, (now - first_reported_at).total_seconds() / 86400)
    danger = TYPE_DANGER[defect_type]
    normalized = {
        "severity": severity / 5,
        "confirmations": min(1.0, log1p(confirmations) / log1p(100)),
        "road_class": ROAD_FACTOR[road_class],
        "age": 1 - exp(-days / 30),
    }
    # The multiplier goes into every factor, so contributions still add up to the priority.
    explanation = {
        key: {
            "normalized": value * danger,
            "weight": factors[key],
            "contribution": value * danger * factors[key],
        }
        for key, value in normalized.items()
    }
    return sum(item["contribution"] for item in explanation.values()), explanation


def serialize(
    defect: Defect,
    lat: float,
    lon: float,
    cost: int,
    repair_rates: Rates,
    factors: dict[str, float],
    now: datetime,
) -> dict:
    score, explanation = explain(
        defect.defect_type,
        defect.max_severity,
        defect.confirmations_count,
        defect.road_class,
        defect.first_reported_at,
        factors,
        now,
    )
    return DefectOutput(
        id=defect.id,
        lat=lat,
        lon=lon,
        defect_type=defect.defect_type,
        max_severity=defect.max_severity,
        road_class=defect.road_class,
        confirmations_count=defect.confirmations_count,
        status=defect.status,
        first_reported_at=defect.first_reported_at,
        updated_at=defect.updated_at,
        **estimate(
            defect.defect_type,
            defect.max_severity,
            cost,
            repair_rates,
            defect.area_m2,
            defect.area_source,
        ),
        area_m2=defect.area_m2,
        area_source=defect.area_source,
        priority=score,
        type_danger=TYPE_DANGER[defect.defect_type],
        explanation=explanation,
    ).model_dump()


def ranked(
    session: Session,
    status: str | None = None,
    kind: str | None = None,
    bbox: tuple[float, float, float, float] | None = None,
    now: datetime | None = None,
    factors: dict[str, float] | None = None,
) -> list[dict]:
    at = now or datetime.now(UTC)
    active_weights = factors or weights(session)
    repair_rates = rates(session)
    result = [
        serialize(d, lat, lon, cost, repair_rates, active_weights, at)
        for d, lat, lon, cost in rows(session, status, kind, bbox)
    ]
    return sorted(result, key=lambda d: (-d["priority"], d["id"]))
