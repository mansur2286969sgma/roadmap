import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.config import settings
from app.database import get_session
from app.main import app
from app.services.assessor import AssessorError
from app.services.repair_check import RepairCheck


@pytest.fixture
def client(db, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "photo_dir", str(tmp_path))
    app.dependency_overrides[get_session] = lambda: db
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


def image_file(color=(90, 90, 90)):
    buffer = io.BytesIO()
    Image.new("RGB", (640, 480), color).save(buffer, "JPEG")
    return {"file": ("road.jpg", buffer.getvalue(), "image/jpeg")}


def report(client, **extra):
    body = {"lat": 54.87, "lon": 69.15, "defect_type": "pothole", "severity": 4}
    return client.post("/reports", json={**body, "road_class": "main", **extra}).json()


def test_photo_report_flow_and_tracking(client):
    created = report(client, description="Яма у остановки")
    token = created["tracking_token"]
    assert len(token) >= 20

    wrong = client.post(
        f"/reports/{created['id']}/photo", files=image_file(), data={"token": "wrong"}
    )
    assert wrong.status_code == 404
    photo = client.post(
        f"/reports/{created['id']}/photo", files=image_file(), data={"token": token}
    )
    assert photo.status_code == 201
    body = photo.json()
    assert body["kind"] == "report" and body["width"] == 640
    again = client.post(
        f"/reports/{created['id']}/photo", files=image_file(), data={"token": token}
    )
    assert again.status_code == 409

    full = client.get(body["url"])
    assert full.status_code == 200 and full.headers["content-type"] == "image/jpeg"
    assert client.get(body["thumb_url"]).status_code == 200

    detail = client.get(f"/defects/{created['defect_id']}").json()
    assert [p["id"] for p in detail["photos"]] == [body["id"]]
    assert detail["reports"][0]["description"] == "Яма у остановки"
    listed = next(d for d in client.get("/defects").json() if d["id"] == created["defect_id"])
    assert listed["cover_photo"] == body["thumb_url"]

    tracked = client.get(f"/track/{token}").json()
    assert tracked["has_photo"] is True
    assert tracked["defect"]["id"] == created["defect_id"]
    assert tracked["report"]["description"] == "Яма у остановки"
    assert client.get("/track/unknown-token").status_code == 404


def test_admin_can_hide_photos_and_add_after_photo(client, monkeypatch):
    created = report(client)
    photo = client.post(
        f"/reports/{created['id']}/photo",
        files=image_file(),
        data={"token": created["tracking_token"]},
    ).json()
    monkeypatch.setattr(settings, "admin_token", "admin")
    admin = {"X-Admin-Token": "admin"}

    assert client.patch(f"/photos/{photo['id']}", json={"hidden": True}).status_code == 401
    hidden = client.patch(f"/photos/{photo['id']}", json={"hidden": True}, headers=admin)
    assert hidden.json()["hidden"] is True
    assert client.get(photo["url"]).status_code == 404
    assert client.get(f"/defects/{created['defect_id']}").json()["photos"] == []
    admin_view = client.get(f"/defects/{created['defect_id']}", headers=admin).json()
    assert admin_view["photos"][0]["hidden"] is True

    path = f"/defects/{created['defect_id']}/photos"
    assert client.post(path, files=image_file()).status_code == 401
    after = client.post(
        path, files=image_file((40, 140, 90)), data={"caption": "Залатано"}, headers=admin
    )
    assert after.status_code == 201
    assert after.json()["kind"] == "after"
    assert (
        client.post("/defects/999999/photos", files=image_file(), headers=admin).status_code == 404
    )

    photos = client.get(f"/defects/{created['defect_id']}").json()["photos"]
    assert [(p["kind"], p["caption"]) for p in photos] == [("after", "Залатано")]


def test_invalid_photo_is_rejected_without_side_effects(client, tmp_path):
    created = report(client)
    bad = client.post(
        f"/reports/{created['id']}/photo",
        files={"file": ("x.jpg", b"not an image", "image/jpeg")},
        data={"token": created["tracking_token"]},
    )
    assert bad.status_code == 422
    assert list(tmp_path.iterdir()) == []


def test_repair_check_compares_both_photos_and_keeps_the_status(client, monkeypatch):
    created = report(client)
    path = f"/defects/{created['defect_id']}/photos"
    monkeypatch.setattr(settings, "admin_token", "admin")
    admin = {"X-Admin-Token": "admin"}
    after = client.post(path, files=image_file((40, 140, 90)), headers=admin).json()
    check = f"/photos/{after['id']}/check"
    assert client.post(check).status_code == 401
    assert client.post(check, headers=admin).status_code == 409  # nothing to compare with

    before = client.post(
        f"/reports/{created['id']}/photo",
        files=image_file(),
        data={"token": created["tracking_token"]},
    ).json()
    assert client.post(f"/photos/{before['id']}/check", headers=admin).status_code == 404

    def busy(*_):
        raise AssessorError("сервис Google перегружен (503)")

    monkeypatch.setattr("app.api.routes.check_repair", busy)
    failed = client.post(check, headers=admin)
    assert failed.status_code == 502 and "503" in failed.json()["detail"]

    seen = []

    def fixed(before_bytes, after_bytes, defect_type):
        seen.append((before_bytes != after_bytes, defect_type))
        return RepairCheck(verdict="fixed", note="Ровная заплатка")

    monkeypatch.setattr("app.api.routes.check_repair", fixed)
    assert client.post(check, headers=admin).json()["verdict"] == "fixed"
    assert seen == [(True, "pothole")]
    detail = client.get(f"/defects/{created['defect_id']}").json()
    assert detail["status"] == "new"
    notes = {p["kind"]: p["verdict_note"] for p in detail["photos"]}
    assert notes == {"report": None, "after": "Ровная заплатка"}


def test_home_repair_needs_both_the_model_and_a_person(client, monkeypatch):
    created = report(client)
    defect = f"/defects/{created['defect_id']}"
    before = client.post(
        f"/reports/{created['id']}/photo",
        files=image_file(),
        data={"token": created["tracking_token"]},
    ).json()
    after = client.post(f"{defect}/photos", files=image_file((40, 140, 90))).json()

    def shown():
        repair = client.get("/stats").json()["latest_repair"]
        return repair and repair["defect_id"] == created["defect_id"]

    for status in ("confirmed", "in_progress", "fixed"):
        client.patch(f"{defect}/status", json={"status": status})
    assert not shown()  # a person says "fixed", the photos have not been compared

    monkeypatch.setattr("app.api.routes.check_repair", lambda *_: RepairCheck(verdict="partial"))
    client.post(f"/photos/{after['id']}/check")
    assert not shown()

    monkeypatch.setattr("app.api.routes.check_repair", lambda *_: RepairCheck(verdict="fixed"))
    client.post(f"/photos/{after['id']}/check")
    repair = client.get("/stats").json()["latest_repair"]
    assert (repair["before_url"], repair["after_url"]) == (before["url"], after["url"])
    assert repair["days"] == 0

    client.patch(f"/photos/{before['id']}", json={"hidden": True})
    assert not shown()


def test_day_budget_covers_recognition_and_repair_checks(client, monkeypatch):
    from app.security import limiter

    limiter.reset()
    monkeypatch.setattr(settings, "ai_limit_per_day", 1)
    monkeypatch.setattr(
        "app.api.routes.analyze_road_image", lambda *_: {"defects": [], "annotated_image": None}
    )
    assert client.post("/detect/preview", files=image_file()).status_code == 200
    assert client.post("/detect/preview", files=image_file()).status_code == 429
    assert client.post("/photos/1/check").status_code == 429
    limiter.reset()


def test_admin_deletes_a_defect_with_its_files(client, monkeypatch, tmp_path):
    created = report(client)
    client.post(
        f"/reports/{created['id']}/photo",
        files=image_file(),
        data={"token": created["tracking_token"]},
    )
    assert list(tmp_path.rglob("*.*"))
    monkeypatch.setattr(settings, "admin_token", "secret")
    url = f"/defects/{created['defect_id']}"

    assert client.delete(url).status_code == 401
    assert client.delete(url, headers={"X-Admin-Token": "secret"}).status_code == 204
    assert client.get(url).status_code == 404
    assert not [path for path in tmp_path.rglob("*") if path.is_file()]
    assert client.delete(url, headers={"X-Admin-Token": "secret"}).status_code == 404
