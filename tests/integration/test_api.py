import pytest
from fastapi.testclient import TestClient

from app.database import get_session
from app.main import app


@pytest.fixture
def client(db):
    app.dependency_overrides[get_session] = lambda: db
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


def payload():
    return {
        "lat": 54.87,
        "lon": 69.15,
        "defect_type": "pothole",
        "severity": 4,
        "road_class": "main",
    }


def test_api_flow(client):
    first = client.post("/reports", json=payload())
    assert first.status_code == 201
    second = client.post("/reports", json=payload()).json()
    defect_id = first.json()["defect_id"]
    assert second["defect_id"] == defect_id
    detail = client.get(f"/defects/{defect_id}").json()
    assert detail["confirmations_count"] == 2
    assert detail["priority"] == pytest.approx(
        sum(p["contribution"] for p in detail["explanation"].values())
    )
    assert client.get("/defects?status=new&defect_type=pothole&bbox=69,54,70,55").json()
    assert client.get("/defects?bbox=70,55,71,56").json() == []
    assert client.patch(f"/defects/{defect_id}/status", json={"status": "fixed"}).status_code == 422
    for status in ("confirmed", "in_progress", "fixed"):
        assert (
            client.patch(f"/defects/{defect_id}/status", json={"status": status}).status_code == 200
        )
    assert len(client.get(f"/defects/{defect_id}").json()["status_history"]) == 3
    assert client.get("/stats").json()["reports_count"] == 2
    assert client.get("/defects/99999999").status_code == 404


def test_weights_plan_and_sensitivity(client):
    client.post("/reports", json=payload())
    current = client.get("/settings/weights").json()
    assert client.put("/settings/weights", json=current).status_code == 200
    assert client.put("/settings/weights", json={**current, "age": 1}).status_code == 422
    assert client.post("/plan", json={"budget": 0}).json()["selected"] == []
    plan = client.post("/plan", json={"budget": 150000}).json()
    assert len(plan["selected"]) == 1
    result = client.post("/plan/sensitivity", json={"budget": 150000, "factor": "severity"})
    assert result.status_code == 200
    for scenario in result.json()["scenarios"]:
        assert scenario["selection_changed"] is False
        assert sum(scenario["weights"].values()) == pytest.approx(1)
    assert client.post("/plan", json={"budget": -1}).status_code == 422


@pytest.mark.parametrize(
    "query",
    ["bbox=no", "bbox=nan,0,1,1", "bbox=70,55,69,54", "status=missing", "defect_type=missing"],
)
def test_invalid_filters(client, query):
    assert client.get("/defects?" + query).status_code == 422


@pytest.mark.parametrize(
    "changes",
    [
        {"lat": 91},
        {"severity": 0},
        {"severity": True},
        {"email": "x@example.com"},
        {"description": "a" * 501},
    ],
)
def test_invalid_reports(client, changes):
    assert client.post("/reports", json={**payload(), **changes}).status_code == 422


def test_personal_weights_do_not_modify_global_settings(client):
    severe = client.post(
        "/reports", json={**payload(), "severity": 5, "road_class": "local"}
    ).json()
    arterial = client.post(
        "/reports", json={**payload(), "lat": 54.88, "severity": 1, "road_class": "arterial"}
    ).json()
    original = client.get("/settings/weights").json()
    severity_weights = {"severity": 1, "confirmations": 0, "road_class": 0, "age": 0}
    road_weights = {"severity": 0, "confirmations": 0, "road_class": 1, "age": 0}
    first = client.post("/plan", json={"budget": 150000, "weights": severity_weights}).json()
    second = client.post("/plan", json={"budget": 150000, "weights": road_weights}).json()
    assert [d["id"] for d in first["selected"]] == [severe["defect_id"]]
    assert [d["id"] for d in second["selected"]] == [arterial["defect_id"]]
    result = client.post("/plan/sensitivity", json={"budget": 150000, "weights": road_weights})
    assert result.status_code == 200
    assert result.json()["baseline"]["selected"][0]["id"] == arterial["defect_id"]
    assert client.get("/settings/weights").json() == original


def test_comparison_and_required_repair_endpoints(client):
    first = client.post("/reports", json=payload()).json()
    client.post("/reports", json={**payload(), "lat": 54.89, "severity": 2})
    comparison = client.post("/plan/compare", json={"budget": 0, "comparison_budget": 500000})
    assert comparison.status_code == 200
    assert comparison.json()["baseline"]["selected"] == []
    assert len(comparison.json()["added_ids"]) == 2
    required = client.post(
        "/plan/required", json={"budget": 500000, "required_defect_id": first["defect_id"]}
    )
    assert required.status_code == 200
    assert required.json()["priority_delta"] == 0
    assert (
        client.post(
            "/plan/required", json={"budget": 0, "required_defect_id": first["defect_id"]}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/plan/required", json={"budget": 500000, "required_defect_id": 99999999}
        ).status_code
        == 404
    )
    assert (
        client.post("/plan/compare", json={"budget": 0, "comparison_budget": -1}).status_code == 422
    )
