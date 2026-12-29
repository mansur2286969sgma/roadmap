import pytest

from app.schemas import Rates
from app.services.condition import condition_score, grade, road_condition
from app.services.costs import COST_STEP, area_from_box, estimate, merge_area
from app.services.detector import estimate_severity, parse_response

RATES = Rates(callout=20_000, per_m2={"pothole": 25_000, "bump": 20_000, "marking": 6_000})


def defect(severity=5, kind="pothole", status="new", lat=54.87, lon=69.15):
    return {
        "max_severity": severity,
        "defect_type": kind,
        "status": status,
        "lat": lat,
        "lon": lon,
        "estimated_cost": 100_000,
        "cost_low": 50_000,
        "cost_high": 200_000,
    }


def test_cost_formula_and_rounding():
    result = estimate("pothole", 3, 90_000, RATES, 2.0, "manual")
    assert result == {"estimated_cost": 70_000, "cost_low": 60_000, "cost_high": 85_000}
    assert all(value % COST_STEP == 0 for value in result.values())


def test_cost_grows_with_area_and_severity_and_photo_range_is_wider():
    small = estimate("pothole", 3, 90_000, RATES, 1, "photo")
    large = estimate("pothole", 3, 90_000, RATES, 4, "photo")
    deep = estimate("pothole", 5, 150_000, RATES, 4, "photo")
    manual = estimate("pothole", 3, 90_000, RATES, 4, "manual")
    assert small["estimated_cost"] < large["estimated_cost"] < deep["estimated_cost"]
    assert large["cost_low"] < manual["cost_low"] < manual["cost_high"] < large["cost_high"]


def test_without_area_and_for_manholes_the_table_is_used():
    assert estimate("pothole", 3, 90_000, RATES)["estimated_cost"] == 90_000
    assert estimate("manhole", 2, 100_000, RATES, 9, "manual")["estimated_cost"] == 100_000


def test_merge_area_prefers_people_then_the_larger_size():
    assert merge_area((None, None), (2, "photo")) == (2, "photo")
    assert merge_area((2, "photo"), (None, None)) == (2, "photo")
    assert merge_area((5, "photo"), (1, "manual")) == (1, "manual")
    assert merge_area((1, "manual"), (5, "photo")) == (1, "manual")
    assert merge_area((1, "manual"), (3, "manual")) == (3, "manual")


def test_photo_size_does_not_depend_on_megapixels():
    assert area_from_box(200, 100, 640) == area_from_box(400, 200, 1280)
    assert estimate_severity(80, 60, (640, 480)) == estimate_severity(200, 150, (1600, 1200)) == 3
    prediction = {"class": "pothole", "width": 200, "height": 100}
    assert parse_response({"predictions": [prediction]}, (640, 480))["defects"][0]["area_m2"] == 0.2
    assert parse_response({"predictions": [prediction]})["defects"][0]["area_m2"] is None


def test_condition_score_and_grades():
    assert condition_score([]) == condition_score([defect(status="fixed")]) == 100
    assert condition_score([defect()]) == pytest.approx(77.88, abs=0.01)
    assert condition_score([defect(kind="marking")]) > condition_score([defect()])
    assert condition_score([defect()] * 5) < 30
    assert [grade(s) for s in (100, 85, 84.9, 55, 40, 0)] == ["A", "A", "B", "C", "D", "E"]


def test_zones_are_grouped_and_sorted_worst_first():
    items = [defect(), defect(), defect(severity=1, lat=54.90), defect(status="fixed", lat=54.95)]
    result = road_condition(items, 54.87)
    assert [z["open_count"] for z in result["zones"]] == [2, 1, 0]
    worst = result["zones"][0]
    assert (worst["rank"], worst["repair_cost"], worst["cost_high"]) == (1, 200_000, 400_000)
    west, south, east, north = worst["bbox"]
    assert west <= 69.15 < east and south <= 54.87 < north
    assert result["zones"][-1]["grade"] == "A"
    assert road_condition([], 54.87)["average_score"] is None
