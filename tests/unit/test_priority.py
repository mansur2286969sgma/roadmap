from datetime import UTC, datetime, timedelta

import pytest

from app.schemas import DefectType, Weights
from app.services.planning import optimize
from app.services.priority import TYPE_DANGER, explain

NOW = datetime(2026, 10, 28, tzinfo=UTC)


def test_contributions_sum_and_bounds():
    score, explanation = explain(
        "pothole", 5, 100000, "arterial", NOW - timedelta(days=10000), Weights().model_dump(), NOW
    )
    assert score == pytest.approx(1)
    assert sum(e["contribution"] for e in explanation.values()) == pytest.approx(score)
    assert all(0 <= e["normalized"] <= 1 for e in explanation.values())


def test_monotonic_and_future_clamp():
    w = Weights().model_dump()
    base = explain("pothole", 1, 1, "local", NOW, w, NOW)[0]
    assert explain("pothole", 5, 1, "local", NOW, w, NOW)[0] > base
    assert explain("pothole", 1, 10, "local", NOW, w, NOW)[0] > base
    assert explain("pothole", 1, 1, "arterial", NOW, w, NOW)[0] > base
    assert explain("pothole", 1, 1, "local", NOW - timedelta(days=90), w, NOW)[0] > base
    assert explain("pothole", 1, 1, "local", NOW + timedelta(days=1), w, NOW)[0] == base


def test_bad_weights():
    with pytest.raises(ValueError):
        Weights(severity=0.9)


def test_type_danger_scales_score_and_keeps_contributions_consistent():
    w = Weights().model_dump()
    args = (5, 3, "arterial", NOW - timedelta(days=10), w, NOW)
    scores = {}
    for kind in DefectType:
        scores[kind.value], explanation = explain(kind.value, *args)
        assert sum(e["contribution"] for e in explanation.values()) == pytest.approx(scores[kind])
    assert scores["marking"] == pytest.approx(scores["pothole"] * TYPE_DANGER["marking"])
    assert scores["pothole"] == scores["manhole"] > scores["bump"] > scores["marking"]


def test_planner_prefers_pothole_to_two_equally_worn_markings():
    w = Weights().model_dump()

    def defect(i, kind, cost):
        score = explain(kind, 5, 3, "arterial", NOW, w, NOW)[0]
        return {"id": i, "estimated_cost": cost, "priority": score, "status": "new"}

    items = [
        defect(1, "pothole", 150_000),
        defect(2, "marking", 75_000),
        defect(3, "marking", 75_000),
    ]
    assert [d["id"] for d in optimize(items, 150_000)["selected"]] == [1]
