"""Aggregates for the analytics dashboard.

Everything here works on already ranked defect dicts, so the numbers always
match the map, the registry and the planner.
"""

from collections import Counter
from datetime import date, timedelta

from app.schemas import DefectType, RoadClass, Status

OPEN_STATUSES = {Status.new.value, Status.confirmed.value}
PRIORITY_LEVELS = (("low", 0.0, 0.40), ("medium", 0.40, 0.65), ("high", 0.65, 1.01))
HISTOGRAM_BINS = 10


def priority_level(priority: float) -> str:
    return next(name for name, low, high in PRIORITY_LEVELS if low <= priority < high)


def weekly_series(report_dates: list[date], weeks: int = 12, today: date | None = None) -> list:
    """Count reports per ISO week (Monday start) for the last ``weeks`` weeks."""
    end = today or date.today()
    current_monday = end - timedelta(days=end.weekday())
    starts = [current_monday - timedelta(weeks=i) for i in range(weeks - 1, -1, -1)]
    counts = Counter(d - timedelta(days=d.weekday()) for d in report_dates)
    return [{"week_start": start.isoformat(), "reports": counts.get(start, 0)} for start in starts]


def summarize(items: list[dict], report_dates: list[date], today: date | None = None) -> dict:
    open_items = [d for d in items if d["status"] in OPEN_STATUSES]
    bins = [0] * HISTOGRAM_BINS
    for d in open_items:
        bins[min(HISTOGRAM_BINS - 1, int(d["priority"] * HISTOGRAM_BINS))] += 1

    by_type = {
        t.value: {
            "total": sum(d["defect_type"] == t.value for d in items),
            "open": sum(d["defect_type"] == t.value for d in open_items),
            "backlog_cost": sum(d["estimated_cost"] for d in open_items if d["defect_type"] == t),
        }
        for t in DefectType
    }
    by_road = {
        r.value: {
            "open": sum(d["road_class"] == r.value for d in open_items),
            "avg_priority": _mean([d["priority"] for d in open_items if d["road_class"] == r]),
        }
        for r in RoadClass
    }
    fixed = sum(d["status"] == Status.fixed.value for d in items)
    return {
        "defects_count": len(items),
        "open_count": len(open_items),
        "fixed_count": fixed,
        "fixed_share": fixed / len(items) if items else 0.0,
        "backlog_cost": sum(d["estimated_cost"] for d in open_items),
        "avg_open_priority": _mean([d["priority"] for d in open_items]),
        "by_status": {s.value: sum(d["status"] == s.value for d in items) for s in Status},
        "by_level": {
            name: sum(priority_level(d["priority"]) == name for d in open_items)
            for name, *_ in PRIORITY_LEVELS
        },
        "by_type": by_type,
        "by_road_class": by_road,
        "priority_histogram": [
            {"from": i / HISTOGRAM_BINS, "to": (i + 1) / HISTOGRAM_BINS, "count": count}
            for i, count in enumerate(bins)
        ],
        "weekly_reports": weekly_series(report_dates, today=today),
    }


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0
