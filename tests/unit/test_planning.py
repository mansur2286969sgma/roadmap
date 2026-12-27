import random

import pytest

from app.schemas import Weights
from app.services.planning import compare_budgets, optimize, perturbed, require_repair, sensitivity


def item(i, cost, score, status="new"):
    return {"id": i, "estimated_cost": cost, "priority": score, "status": status}


def test_greedy_counterexample():
    result = optimize([item(1, 6, 0.9), item(2, 5, 0.8), item(3, 5, 0.8)], 10)
    assert {d["id"] for d in result["selected"]} == {2, 3}
    assert result["spent"] == 10
    assert result["total_benefit"] == pytest.approx(1.6)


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
        assert plan["total_benefit"] == pytest.approx(best)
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


def test_budget_comparison_reports_replacements_not_only_additions():
    items = [item(1, 6, 0.9), item(2, 5, 0.8), item(3, 5, 0.8)]
    result = compare_budgets(items, 6, 10)
    assert result["added_ids"] == [2, 3]
    assert result["removed_ids"] == [1]
    assert result["benefit_delta"] == pytest.approx(0.7)
    assert result["spent_delta"] == 4
    assert result["repairs_delta"] == 1
    reverse = compare_budgets(items, 10, 0)
    assert reverse["alternative"]["selected"] == []
    assert reverse["benefit_delta"] == pytest.approx(-1.6)


def test_required_repair_explains_lost_priority_and_budget():
    items = [item(1, 6, 0.9), item(2, 5, 0.8), item(3, 5, 0.8)]
    result = require_repair(items, 10, 1)
    assert result["added_ids"] == [1]
    assert result["removed_ids"] == [2, 3]
    assert result["alternative"]["spent"] == 6
    assert result["alternative"]["remaining"] == 4
    assert result["alternative"]["budget"] == 10
    assert result["benefit_delta"] == pytest.approx(-0.7)
    assert all(r["reason_code"] == "required_repair" for r in result["alternative"]["rejected"])
    unchanged = require_repair(items, 10, 2)
    assert unchanged["added_ids"] == unchanged["removed_ids"] == []


@pytest.mark.parametrize("status", ["fixed", "in_progress"])
def test_required_repair_rejects_ineligible_status(status):
    with pytest.raises(ValueError):
        require_repair([item(1, 1, 0.5, status)], 10, 1)


def test_required_repair_missing_and_too_expensive():
    with pytest.raises(LookupError):
        require_repair([], 10, 1)
    with pytest.raises(ValueError):
        require_repair([item(1, 11, 0.5)], 10, 1)


def test_required_repair_matches_constrained_brute_force():
    rng = random.Random(11)
    for _ in range(20):
        items = [item(i, rng.randint(1, 20), rng.random()) for i in range(7)]
        budget = rng.randint(items[0]["estimated_cost"], 60)
        expected = max(
            sum(d["priority"] for i, d in enumerate(items) if mask & (1 << i))
            for mask in range(1 << len(items))
            if mask & 1
            and sum(d["estimated_cost"] for i, d in enumerate(items) if mask & (1 << i)) <= budget
        )
        result = require_repair(items, budget, 0)["alternative"]
        assert any(d["id"] == 0 for d in result["selected"])
        assert result["total_benefit"] == pytest.approx(expected)
        assert result["spent"] + result["remaining"] == budget
        assert len(result["selected"]) + len(result["rejected"]) == len(items)


def test_one_dangerous_repair_beats_many_tiny_ones_for_the_same_money():
    dangerous = {**item(1, 150_000, 0.7), "max_severity": 5}
    tiny = [{**item(i, 30_000, 0.35), "max_severity": 1} for i in range(2, 7)]
    plan = optimize([dangerous, *tiny], 150_000)
    assert [d["id"] for d in plan["selected"]] == [1]
    assert plan["total_benefit"] == pytest.approx(0.7)
