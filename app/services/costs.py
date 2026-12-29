"""Repair cost estimate: call-out + area × rate × depth, with an honest low–high range.

Rates are conditional and live in ``app_settings['repair_rates']``. When nobody gave an area,
the flat ``repair_costs`` table is used, so every defect always has a price.
"""

from math import ceil

from app.schemas import AreaSource, DefectType, Rates

# Costs are multiples of this step: the planner divides by their GCD, so a coarse step keeps it fast.
COST_STEP = 5_000
# Deeper damage needs more material per square metre. Index = severity.
DEPTH = {1: 0.7, 2: 0.85, 3: 1.0, 4: 1.3, 5: 1.6}
# How wrong the size may be. A photo has no scale, so its range is wide.
SPREAD: dict[str | None, tuple[float, float]] = {
    AreaSource.photo.value: (0.4, 2.5),
    AreaSource.manual.value: (0.8, 1.25),
    None: (0.5, 2.0),
}
# Assumed width of the road visible in the frame at the defect, metres.
FRAME_WIDTH_M = 2.5
ELLIPSE_FILL = 0.785  # a pit fills about π/4 of its bounding box


def area_from_box(width: float, height: float, image_width: int) -> float:
    """Rough defect area in m² from a bounding box, assuming a usual close-up photo."""
    metres_per_pixel = FRAME_WIDTH_M / image_width
    return max(0.1, round(width * height * metres_per_pixel**2 * ELLIPSE_FILL, 1))


def round_cost(value: float) -> int:
    return max(COST_STEP, ceil(round(value, 6) / COST_STEP) * COST_STEP)


def estimate(
    defect_type: str,
    severity: int,
    table_cost: int,
    rates: Rates,
    area_m2: float | None = None,
    area_source: str | None = None,
) -> dict:
    """Return estimated_cost with cost_low and cost_high in tenge."""
    if area_m2 is None or defect_type == DefectType.manhole.value:
        low, high = SPREAD[None]
        return {
            "estimated_cost": table_cost,
            "cost_low": round_cost(table_cost * low),
            "cost_high": round_cost(table_cost * high),
        }
    rate = rates.per_m2[DefectType(defect_type)]

    def price(area: float) -> int:
        return round_cost(rates.callout + area * rate * DEPTH[severity])

    low, high = SPREAD[area_source or AreaSource.manual.value]
    return {
        "estimated_cost": price(area_m2),
        "cost_low": price(area_m2 * low),
        "cost_high": price(area_m2 * high),
    }


def merge_area(
    current: tuple[float | None, str | None], new: tuple[float | None, str | None]
) -> tuple[float | None, str | None]:
    """Combine sizes from two reports: a person beats a photo guess, then the larger one wins."""
    if new[0] is None:
        return current
    if current[0] is None:
        return new
    if current[1] != new[1]:
        return new if new[1] == AreaSource.manual.value else current
    return max(current, new, key=lambda item: item[0])
