from datetime import UTC, datetime, timedelta

import pytest

from app.schemas import Weights
from app.services.priority import explain

NOW = datetime(2026, 10, 28, tzinfo=UTC)


def test_contributions_sum_and_bounds():
    score, explanation = explain(
        5, 100000, "arterial", NOW - timedelta(days=10000), Weights().model_dump(), NOW
    )
    assert score == pytest.approx(1)
    assert sum(e["contribution"] for e in explanation.values()) == pytest.approx(score)
    assert all(0 <= e["normalized"] <= 1 for e in explanation.values())


def test_monotonic_and_future_clamp():
    w = Weights().model_dump()
    base = explain(1, 1, "local", NOW, w, NOW)[0]
    assert explain(5, 1, "local", NOW, w, NOW)[0] > base
    assert explain(1, 10, "local", NOW, w, NOW)[0] > base
    assert explain(1, 1, "arterial", NOW, w, NOW)[0] > base
    assert explain(1, 1, "local", NOW - timedelta(days=90), w, NOW)[0] > base
    assert explain(1, 1, "local", NOW + timedelta(days=1), w, NOW)[0] == base


def test_bad_weights():
    with pytest.raises(ValueError):
        Weights(severity=0.9)
