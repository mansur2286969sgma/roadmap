import pytest
from fastapi.testclient import TestClient

from app.config import settings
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
        "/reports", json={**payload(), "lat": 54.88, "severity": 3, "road_class": "arterial"}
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
    assert required.json()["benefit_delta"] == 0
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


def test_analytics_and_csv_export(client):
    client.post("/reports", json=payload())
    analytics = client.get("/analytics").json()
    assert analytics["defects_count"] >= 1
    assert analytics["weekly_reports"][-1]["reports"] >= 1
    export = client.get("/defects/export.csv?defect_type=pothole")
    assert export.status_code == 200
    assert export.headers["content-type"].startswith("text/csv")
    assert "attachment" in export.headers["content-disposition"]
    assert export.text.splitlines()[0].startswith("\ufeffID;")


def test_detect_endpoints_validate_and_report_service_errors(client, monkeypatch):
    from app.api import routes
    from app.services.detector import DetectorError

    image = {"file": ("road.jpg", b"jpeg-bytes", "image/jpeg")}
    assert (
        client.post("/detect/preview", files={"file": ("a.txt", b"x", "text/plain")}).status_code
        == 422
    )

    def unavailable(*_):
        raise DetectorError("Сервис распознавания недоступен")

    monkeypatch.setattr(routes, "analyze_road_image", unavailable)
    failed = client.post("/detect/preview", files=image)
    assert failed.status_code == 502
    assert "недоступен" in failed.json()["detail"]

    found = {"defect_type": "pothole", "severity": 4, "confidence": 0.9, "bbox": {}}
    unknown = {**found, "defect_type": None}
    doubted = {**found, "doubted": True}
    monkeypatch.setattr(
        routes,
        "analyze_road_image",
        lambda *_: {"defects": [found, unknown, doubted], "annotated_image": None},
    )
    preview = client.post("/detect/preview", files=image).json()
    assert preview["detected_count"] == 3
    saved = client.post("/detect", files=image, data={"lat": "54.87", "lon": "69.15"})
    assert saved.status_code == 201
    assert len(saved.json()["reports"]) == 1  # unrecognised and doubtful finds are not registered
    assert client.post("/detect", files=image, data={"lat": "91", "lon": "69"}).status_code == 422


def test_admin_token_protects_mutations(client, monkeypatch):
    defect_id = client.post("/reports", json=payload()).json()["defect_id"]
    monkeypatch.setattr(settings, "admin_token", "secret-token")
    assert client.get("/stats").json()["admin_required"] is True
    path = f"/defects/{defect_id}/status"
    assert client.patch(path, json={"status": "confirmed"}).status_code == 401
    wrong = {"X-Admin-Token": "nope"}
    assert client.patch(path, json={"status": "confirmed"}, headers=wrong).status_code == 401
    weights = client.get("/settings/weights").json()
    assert client.put("/settings/weights", json=weights).status_code == 401
    ok = {"X-Admin-Token": "secret-token"}
    assert client.patch(path, json={"status": "confirmed"}, headers=ok).status_code == 200
    assert client.put("/settings/weights", json=weights, headers=ok).status_code == 200
    assert client.post("/plan", json={"budget": 1000}).status_code == 200


def test_rate_limit_returns_429(client, monkeypatch):
    from app.security import limiter

    limiter.reset()
    monkeypatch.setattr(settings, "report_limit_per_hour", 2)
    try:
        assert client.post("/reports", json=payload()).status_code == 201
        assert client.post("/reports", json=payload()).status_code == 201
        blocked = client.post("/reports", json=payload())
        assert blocked.status_code == 429
        assert int(blocked.headers["retry-after"]) > 0
    finally:
        limiter.reset()


def test_area_changes_cost_and_person_beats_photo(client):
    photo = {**payload(), "area_m2": 4, "area_source": "photo"}
    defect_id = client.post("/reports", json=photo).json()["defect_id"]
    detail = client.get(f"/defects/{defect_id}").json()
    assert (detail["area_m2"], detail["area_source"]) == (4, "photo")
    quote = client.get("/estimate?defect_type=pothole&severity=4&area_m2=4&area_source=photo")
    assert quote.json() == {k: detail[k] for k in ("estimated_cost", "cost_low", "cost_high")}
    client.post("/reports", json={**payload(), "area_m2": 1})
    detail = client.get(f"/defects/{defect_id}").json()
    assert (detail["area_m2"], detail["area_source"]) == (1, "manual")
    assert client.post("/reports", json={**payload(), "area_m2": 0}).status_code == 422
    assert client.get("/estimate?defect_type=pothole&severity=4&area_m2=nan").status_code == 422
    assert "Площадь" in client.get("/defects/export.csv").text


def test_rates_change_cost_and_need_admin(client, monkeypatch):
    rates = client.get("/settings/rates").json()
    url = "/estimate?defect_type=pothole&severity=3&area_m2=10"
    before = client.get(url).json()["estimated_cost"]
    rates["per_m2"]["pothole"] *= 2
    assert client.put("/settings/rates", json=rates).status_code == 200
    assert client.get(url).json()["estimated_cost"] > before
    assert client.put("/settings/rates", json={"callout": 1, "per_m2": {}}).status_code == 422
    monkeypatch.setattr("app.security.settings.admin_token", "secret")
    assert client.put("/settings/rates", json=rates).status_code == 401


def test_road_condition_endpoint(client):
    assert client.get("/road-condition").json()["zones"] == []
    client.post("/reports", json=payload())
    zone = client.get("/road-condition").json()["zones"][0]
    assert zone["open_count"] == 1 and zone["score"] < 100


def test_reports_far_from_the_city_are_rejected(client, monkeypatch):
    far = {**payload(), "lat": 51.16, "lon": 71.47}  # Astana
    rejected = client.post("/reports", json=far)
    assert rejected.status_code == 422
    assert "Петропавловск" in rejected.json()["detail"]

    monkeypatch.setattr(settings, "city_radius_km", 0)  # the limit is off
    assert client.post("/reports", json=far).status_code == 201


def test_page_headers_and_link_preview(client):
    page = client.get("/")
    policy = page.headers["content-security-policy"]
    assert "script-src 'self' 'sha256-" in policy
    assert "unsafe-inline" not in policy.split("script-src")[1].split(";")[0]
    assert page.headers["cache-control"] == "no-cache"
    assert "{{origin}}" not in page.text
    assert 'content="http://testserver/static/og.jpg"' in page.text

    script = client.get("/static/js/main.js")
    assert script.headers["cache-control"] == "no-cache"
    etag = {"If-None-Match": script.headers["etag"]}
    assert client.get("/static/js/main.js", headers=etag).status_code == 304
    assert client.get("/static/og.jpg").headers["content-type"] == "image/jpeg"


def test_detect_preview_passes_the_page_language(client, monkeypatch):
    seen = []

    def analyze(data, mime, language):
        seen.append(language)
        raise ValueError("stop")

    monkeypatch.setattr("app.api.routes.analyze_road_image", analyze)
    files = {"file": ("road.jpg", b"image", "image/jpeg")}
    for language in ("en", "ru"):
        client.post("/detect/preview", files=files, data={"language": language})
    assert seen == ["en", "ru"]
    wrong = client.post("/detect/preview", files=files, data={"language": "xx"})
    assert wrong.status_code == 422
