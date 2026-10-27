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
