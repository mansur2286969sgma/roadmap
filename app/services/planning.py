from functools import reduce
from math import gcd

from app.schemas import Weights


def optimize(items: list[dict], budget: int) -> dict:
    """Exact 0/1 dynamic programming, reduced by the GCD of integer costs."""
    if budget < 0:
        raise ValueError("Бюджет не может быть отрицательным")
    candidates = sorted(
        [d for d in items if d["status"] in {"new", "confirmed"}], key=lambda d: d["id"]
    )
    affordable = [d for d in candidates if d["estimated_cost"] <= budget]
    if any(d["estimated_cost"] <= 0 for d in candidates):
        raise ValueError("Стоимость должна быть положительной")
    selected_ids: set[int] = set()
    if affordable:
        unit = reduce(gcd, (d["estimated_cost"] for d in affordable))
        capacity = min(budget // unit, sum(d["estimated_cost"] // unit for d in affordable))
        if capacity * len(affordable) > 25_000_000:
            raise ValueError("Слишком большой расчёт: уменьшите бюджет или число дефектов")
        values = [0.0] * (capacity + 1)
        decisions: list[bytearray] = []
        for item in affordable:
            cost, value = item["estimated_cost"] // unit, item["priority"]
            take = bytearray(capacity + 1)
            for room in range(capacity, cost - 1, -1):
                candidate = values[room - cost] + value
                if candidate > values[room] + 1e-12:
                    values[room] = candidate
                    take[room] = 1
            decisions.append(take)
        room = capacity
        for i in range(len(affordable) - 1, -1, -1):
            if decisions[i][room]:
                selected_ids.add(affordable[i]["id"])
                room -= affordable[i]["estimated_cost"] // unit
    selected = sorted(
        [d for d in candidates if d["id"] in selected_ids], key=lambda d: (-d["priority"], d["id"])
    )
    rejected = []
    for d in items:
        if d["id"] in selected_ids:
            continue
        if d["status"] == "fixed":
            reason, code = "Дефект уже устранён", "fixed"
        elif d["status"] == "in_progress":
            reason, code = "Ремонт уже в работе", "in_progress"
        elif d["estimated_cost"] > budget:
            reason, code = "Стоимость превышает весь бюджет", "over_budget"
        else:
            reason, code = (
                "Другой набор даёт не меньший суммарный приоритет в этом бюджете",
                "not_optimal",
            )
        rejected.append({"defect": d, "reason": reason, "reason_code": code})
    spent = sum(d["estimated_cost"] for d in selected)
    return {
        "budget": budget,
        "spent": spent,
        "remaining": budget - spent,
        "total_priority": sum(d["priority"] for d in selected),
        "selected": selected,
        "rejected": rejected,
        "cost_unit": 1000,
    }


def perturbed(weights: dict[str, float], factor: str, multiplier: float) -> dict[str, float]:
    changed = {k: v * (multiplier if k == factor else 1) for k, v in weights.items()}
    total = sum(changed.values())
    result = {k: v / total for k, v in changed.items()}
    Weights(**result)
    return result


def sensitivity(items: list[dict], budget: int, weights: dict[str, float], factor: str) -> dict:
    baseline = optimize(items, budget)
    original_ids = {d["id"] for d in baseline["selected"]}
    scenarios = []
    for multiplier in (0.8, 1.2):
        new_weights = perturbed(weights, factor, multiplier)
        rescored = []
        for item in items:
            explanation = {
                key: {
                    **part,
                    "weight": new_weights[key],
                    "contribution": part["normalized"] * new_weights[key],
                }
                for key, part in item["explanation"].items()
            }
            rescored.append(
                {
                    **item,
                    "explanation": explanation,
                    "priority": sum(p["contribution"] for p in explanation.values()),
                }
            )
        plan = optimize(rescored, budget)
        ids = {d["id"] for d in plan["selected"]}
        scenarios.append(
            {
                "change_percent": round((multiplier - 1) * 100),
                "weights": new_weights,
                "selection_changed": ids != original_ids,
                "added_ids": sorted(ids - original_ids),
                "removed_ids": sorted(original_ids - ids),
                "plan": plan,
            }
        )
    return {"factor": factor, "baseline": baseline, "scenarios": scenarios}
