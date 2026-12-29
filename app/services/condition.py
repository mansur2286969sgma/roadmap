"""Road condition index: 0–100 and a grade A–E for every ~500 m square that has reports.

There is no road graph in the project, so squares stand in for streets. Only reported defects are
known: a square without reports is absent from the result, not "good".
"""

from collections import defaultdict
from math import cos, exp, floor, radians

from app.services.priority import TYPE_DANGER

CELL_M = 500
METRES_PER_DEGREE = 111_320
# Five worst-case defects in one square bring the index to about 29.
DECAY = 4.0
GRADES = ((85, "A"), (70, "B"), (55, "C"), (40, "D"), (0, "E"))


def grade(score: float) -> str:
    return next(name for floor_, name in GRADES if score >= floor_)


def condition_score(defects: list[dict]) -> float:
    """100 × exp(−load / DECAY); load sums severity share × type danger of unrepaired defects."""
    load = sum(
        d["max_severity"] / 5 * TYPE_DANGER[d["defect_type"]]
        for d in defects
        if d["status"] != "fixed"
    )
    return 100 * exp(-load / DECAY)


def road_condition(items: list[dict], map_lat: float) -> dict:
    lat_step = CELL_M / METRES_PER_DEGREE
    lon_step = CELL_M / (METRES_PER_DEGREE * cos(radians(map_lat)))
    cells: dict[tuple[int, int], list[dict]] = defaultdict(list)
    for d in items:
        cells[floor(d["lat"] / lat_step), floor(d["lon"] / lon_step)].append(d)
    zones = []
    for (row, column), defects in cells.items():
        unfixed = [d for d in defects if d["status"] != "fixed"]
        score = round(condition_score(defects), 1)
        zones.append(
            {
                "bbox": [
                    column * lon_step,
                    row * lat_step,
                    (column + 1) * lon_step,
                    (row + 1) * lat_step,
                ],
                "score": score,
                "grade": grade(score),
                "open_count": len(unfixed),
                "fixed_count": len(defects) - len(unfixed),
                "repair_cost": sum(d["estimated_cost"] for d in unfixed),
                "cost_low": sum(d["cost_low"] for d in unfixed),
                "cost_high": sum(d["cost_high"] for d in unfixed),
            }
        )
    zones.sort(key=lambda z: (z["score"], -z["repair_cost"], z["bbox"]))
    for number, zone in enumerate(zones, 1):
        zone["rank"] = number
    average = round(sum(z["score"] for z in zones) / len(zones), 1) if zones else None
    return {
        "cell_m": CELL_M,
        "average_score": average,
        "average_grade": grade(average) if average is not None else None,
        "zones": zones,
    }
