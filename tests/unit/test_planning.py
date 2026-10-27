import random

import pytest

from app.schemas import Weights
from app.services.planning import optimize, perturbed, sensitivity


def item(i, cost, score, status="new"):
    return {"id": i, "estimated_cost": cost, "priority": score, "status": status}


def test_greedy_counterexample():
    result = optimize([item(1, 6, 0.9), item(2, 5, 0.8), item(3, 5, 0.8)], 10)
    assert {d["id"] for d in result["selected"]} == {2, 3}
    assert result["spent"] == 10
    assert result["total_priority"] == pytest.approx(1.6)


@pytest.mark.parametrize("budget", [0, 1, 4])
def test_nothing_fits(budget):
    assert optimize([item(1, 5, 0.8)], budget)["selected"] == []


def test_empty_and_status_exclusions():
    assert optimize([], 100)["spent"] == 0
    plan = optimize([item(1, 1, 1, "fixed"), item(2, 1, 1, "in_progress")], 100)
    assert [d["reason_code"] for d in plan["rejected"]] == ["fixed", "in_progress"]


def test_exact_against_brute_force():
    rng = random.Random(42)
    for _ in range(25):
        items = [item(i, rng.randint(1, 20), rng.random()) for i in range(8)]
        budget = rng.randint(0, 60)
        best = max(
            sum(d["priority"] for i, d in enumerate(items) if mask & (1 << i))
            for mask in range(1 << len(items))
            if sum(d["estimated_cost"] for i, d in enumerate(items) if mask & (1 << i)) <= budget
        )
        plan = optimize(items, budget)
        assert plan["total_priority"] == pytest.approx(best)
        assert plan["spent"] <= budget
        assert len({d["id"] for d in plan["selected"]}) == len(plan["selected"])


def test_perturb_normalizes_and_keeps_zero():
    changed = perturbed(Weights().model_dump(), "severity", 1.2)
    assert sum(changed.values()) == pytest.approx(1)
    assert changed["severity"] > 0.4
    assert (
        perturbed({"severity": 1, "age": 0, "confirmations": 0, "road_class": 0}, "age", 1.2)["age"]
        == 0
    )


def test_sensitivity_can_change_selection():
    weights = Weights().model_dump()
    a = item(1, 100, 0.4)
    b = item(2, 100, 0.4075)
    for candidate, normalized in ((a, [1, 0, 0, 0]), (b, [0.5, 0, 1, 0.05])):
        candidate["explanation"] = {
            k: {"normalized": n, "weight": weights[k], "contribution": n * weights[k]}
            for k, n in zip(weights, normalized, strict=True)
        }
    result = sensitivity([a, b], 100, weights, "severity")
    assert result["baseline"]["selected"][0]["id"] == 2
    assert result["scenarios"][0]["selection_changed"] is False
    assert result["scenarios"][1]["added_ids"] == [1]
    assert result["scenarios"][1]["removed_ids"] == [2]


def test_item_is_not_selected_twice_and_ties_are_deterministic():
    result = optimize([item(1, 5, 0.8)], 10)
    assert result["spent"] == 5
    assert len(result["selected"]) == 1
    assert optimize([item(2, 5, 0.8), item(1, 5, 0.8)], 5)["selected"][0]["id"] == 1
