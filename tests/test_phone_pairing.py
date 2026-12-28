import io
import re
from pathlib import Path
from uuid import uuid4

import pytest
from PIL import Image

from fieldguardian.app.web import create_app


@pytest.fixture
def app():
    path = Path(__file__).resolve().parents[1] / "artifacts" / "test-runs" / uuid4().hex
    path.mkdir(parents=True)
    return create_app(
        {
            "TESTING": True,
            "PHONE_MODE": True,
            "DATABASE": str(path / "test.sqlite3"),
            "UPLOAD_DIR": str(path / "uploads"),
        }
    )


@pytest.fixture
def client(app):
    client = app.test_client()
    page = client.get("/login")
    token = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
    assert (
        client.post(
            "/login", data={"username": "404", "password": "123456", "csrf_token": token}
        ).status_code
        == 303
    )
    with client.session_transaction() as session:
        client.environ_base["HTTP_X_CSRF_TOKEN"] = session["csrf_token"]
    return client


def image_bytes(color="green"):
    out = io.BytesIO()
    Image.new("RGB", (48, 32), color).save(out, format="PNG")
    return out.getvalue()


def test_desktop_can_create_short_lived_phone_pairing_and_phone_page(app, client):
    response = client.post(
        "/api/phone-pairings",
        json={
            "name": "手机巡田批次",
            "crop": "wheat",
            "drone_id": "PHONE-01",
            "batch": "MOBILE-001",
            "is_demo": True,
            "host_ip": "192.168.1.20",
        },
    )
    assert response.status_code == 201, response.json
    data = response.json
    assert data["path"].startswith("/phone/")
    assert data["host_ip"] == "192.168.1.20"
    assert data["url"].startswith("http://192.168.1.20:")
    qr = client.get(data["qr_url"])
    assert qr.status_code == 200
    assert qr.mimetype == "image/svg+xml"
    assert "<svg" in qr.text and "M" in qr.text
    assert client.get(f"/api/phone-pairings/{data['id']}/qr?token=wrong").status_code == 403
    phone = app.test_client()
    page = phone.get(data["path"], base_url="http://192.168.1.20:5000")
    assert page.status_code == 200
    assert "手机航拍照片上传" in page.text
    status = client.get(f"/api/phone-pairings/{data['id']}")
    assert status.status_code == 200
    assert status.json["task_id"] == data["task_id"]
    assert status.json["uploaded"] == 0


def test_phone_upload_enters_drone_task_and_rejects_bad_token(app, client):
    pairing = client.post("/api/phone-pairings", json={"name": "手机任务", "crop": "corn"}).json
    phone = app.test_client()
    bad = phone.post(
        "/api/phone/not-a-real-token/photos",
        data={"file": (io.BytesIO(image_bytes()), "a.png")},
        base_url="http://192.168.1.20:5000",
    )
    assert bad.status_code == 404
    uploaded = phone.post(
        pairing["path"].replace("/phone/", "/api/phone/") + "/photos",
        data={"file": (io.BytesIO(image_bytes("blue")), "field.png")},
        base_url="http://192.168.1.20:5000",
    )
    assert uploaded.status_code == 201, uploaded.json
    task = client.get(f"/api/tasks/{pairing['task_id']}").json
    assert task["channel"] == "phone_sim"
    assert task["source"] == "drone"
    assert task["import_type"] == "drone_import"
    assert task["photos"][0]["upload_status"] == "success"
    assert any("手机模拟连接" in event["detail"] for event in task["events"])
    assert client.get(f"/api/phone-pairings/{pairing['id']}").json["uploaded"] == 1
    assert client.delete(f"/api/phone-pairings/{pairing['id']}").status_code == 200
    assert phone.get(pairing["path"], base_url="http://192.168.1.20:5000").status_code == 404


def test_phone_upload_is_only_available_until_pairing_expires(app, client):
    pairing = client.post("/api/phone-pairings", json={"name": "短会话"}).json
    with app.app_context():
        from fieldguardian.app.db import get_db

        get_db().execute(
            "UPDATE phone_pairings SET expires_at='2000-01-01T00:00:00+00:00' WHERE id=?",
            (pairing["id"],),
        )
        get_db().commit()
    phone = app.test_client()
    response = phone.get(pairing["path"], base_url="http://192.168.1.20:5000")
    assert response.status_code == 410
