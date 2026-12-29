from datetime import UTC, date, datetime

import pytest

from app.services.analytics import priority_level, summarize, weekly_series
from app.services.export import defects_csv


def item(i, priority, status="new", kind="pothole", road="main", cost=50_000):
    return {
        "id": i,
        "priority": priority,
        "status": status,
        "defect_type": kind,
        "road_class": road,
        "estimated_cost": cost,
        "cost_low": cost,
        "cost_high": cost,
        "area_m2": None,
        "max_severity": 3,
        "confirmations_count": 2,
        "lat": 54.87,
        "lon": 69.15,
        "first_reported_at": datetime(2026, 12, 1, tzinfo=UTC),
    }


@pytest.mark.parametrize(
    ("value", "level"), [(0, "low"), (0.399, "low"), (0.4, "medium"), (0.65, "high"), (1, "high")]
)
def test_priority_levels_match_legend(value, level):
    assert priority_level(value) == level


def test_weekly_series_buckets_by_monday_and_keeps_empty_weeks():
    today = date(2026, 12, 17)  # Thursday
    series = weekly_series([date(2026, 12, 14), date(2026, 12, 16), date(2026, 12, 1)], 3, today)
    assert series == [
        {"week_start": "2026-11-30", "reports": 1},
        {"week_start": "2026-12-07", "reports": 0},
        {"week_start": "2026-12-14", "reports": 2},
    ]


def test_summary_counts_only_open_defects_in_backlog():
    items = [
        item(1, 0.8, cost=100_000),
        item(2, 0.5, "confirmed", "bump", "local", 20_000),
        item(3, 0.9, "fixed"),
        item(4, 0.2, "in_progress"),
    ]
    result = summarize(items, [], today=date(2026, 12, 17))
    assert result["open_count"] == 2
    assert result["backlog_cost"] == 120_000
    assert result["fixed_share"] == 0.25
    assert result["avg_open_priority"] == pytest.approx(0.65)
    assert result["by_level"] == {"low": 0, "medium": 1, "high": 1}
    assert result["by_status"] == {"new": 1, "confirmed": 1, "in_progress": 1, "fixed": 1}
    assert result["by_type"]["pothole"] == {"total": 3, "open": 1, "backlog_cost": 100_000}
    assert sum(b["count"] for b in result["priority_histogram"]) == 2
    assert result["priority_histogram"][8]["count"] == 1
    assert len(result["weekly_reports"]) == 12


def test_summary_of_empty_city_has_no_division_errors():
    result = summarize([], [], today=date(2026, 12, 17))
    assert result["fixed_share"] == 0
    assert result["avg_open_priority"] == 0


def test_csv_is_excel_friendly():
    text = defects_csv([item(7, 0.12345)])
    assert text.startswith("\ufeffID;Тип;Статус")
    row = text.splitlines()[1]
    assert row.split(";")[:4] == ["7", "Яма", "Новый", "0,1235"]
    assert row.endswith(";2026-12-01")
