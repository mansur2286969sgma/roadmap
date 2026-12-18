import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.config import settings
from app.database import get_session
from app.main import app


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
