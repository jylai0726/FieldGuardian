import io
import json
import re
import zipfile
from pathlib import Path

import pytest
from PIL import Image
from werkzeug.test import Client
from werkzeug.wrappers import Response

from fieldguardian.app.dataset import build_manifest, connect_catalog
from fieldguardian.app.db import get_db
from fieldguardian.app.phone_gateway import PhoneGateway, public_origin
from fieldguardian.app.qr import qr_svg
from fieldguardian.app.web import create_app


def picture(color="green"):
    out = io.BytesIO()
    Image.new("RGB", (64, 48), color).save(out, "PNG")
    return out.getvalue()


@pytest.fixture
def app(tmp_path):
    source = tmp_path / "original"
    (source / "小麦").mkdir(parents=True)
    with zipfile.ZipFile(source / "小麦" / "小麦 白粉病.zip", "w") as package:
        package.writestr("leaf.png", picture())
        package.writestr("readme.txt", "not an image")
    (source / "小麦" / "小麦 白粉病").mkdir()
    (source / "小麦" / "小麦 白粉病" / "leaf.png").write_bytes(picture())
    build_manifest(source, tmp_path / "metadata")
    return create_app(
        {
            "TESTING": True,
            "PHONE_MODE": True,
            "DATABASE": str(tmp_path / "app.sqlite3"),
            "UPLOAD_DIR": str(tmp_path / "uploads"),
            "DATASET_SOURCE": str(source),
            "DATASET_CATALOG": str(tmp_path / "metadata" / "catalog.sqlite3"),
            "PHONE_PUBLIC_STATE": str(tmp_path / "public.json"),
        }
    )


@pytest.fixture
def client(app):
    client = app.test_client()
    login = client.get("/login")
    token = re.search(r'name="csrf_token" value="([^"]+)"', login.text)[1]
    assert (
        client.post(
            "/login", data={"username": "404", "password": "123456", "csrf_token": token}
        ).status_code
        == 303
    )
    with client.session_transaction() as session:
        client.environ_base["HTTP_X_CSRF_TOKEN"] = session["csrf_token"]
    return client


def test_dataset_zip_precedence_provenance_and_filters(app, client):
    data = client.get("/api/dataset").json
    assert data["total"] == 1
    assert data["classes"] == [{"crop": "wheat", "label": "白粉病", "count": 1}]
    assert data["provenance"]["training_inputs"] == ["image", "original_label"]
    assert data["provenance"]["image_and_exif_modified"] is False
    assert client.get("/api/dataset?crop=corn").json["total"] == 0
    assert client.get("/api/dataset?month=garbage").status_code == 400
    sample = client.get("/api/dataset/samples").json["items"][0]
    response = client.get(f"/api/dataset/samples/{sample['id']}/thumbnail")
    assert response.status_code == 200
    assert Image.open(io.BytesIO(response.data)).size == (64, 48)
    exported = client.get("/api/dataset/export").data.decode("utf-8-sig")
    assert "original_captured_at" in exported and "assigned_context" in exported
    db = connect_catalog(app.config["DATASET_CATALOG"])
    before = dict(db.execute("SELECT * FROM samples").fetchone())
    db.close()
    build_manifest(app.config["DATASET_SOURCE"], Path(app.config["DATASET_CATALOG"]).parent)
    db = connect_catalog(app.config["DATASET_CATALOG"])
    assert dict(db.execute("SELECT * FROM samples").fetchone()) == before
    assert before["original_captured_at"] is None
    db.close()


def weather(field_id, **changes):
    return {
        "field_id": field_id,
        "at": "2027-04-20T09:00",
        "temperature": 22,
        "weather": "多云",
        "wind": 2,
        "rain": 0,
        "gust": 3,
        "visibility": 10000,
        "is_day": 1,
        "manual_confirmed": True,
        **changes,
    }


def test_capture_rules_boundaries_idempotency_and_cancel(client):
    field = client.post("/api/fields", json={"name": "采集田块", "crop": "wheat"}).json["id"]
    assert client.post("/api/capture/evaluate", json=weather(field)).json["eligible"]
    for change in [
        {"temperature": 40},
        {"rain": 1},
        {"weather": "小雨"},
        {"weather": "雷雨"},
        {"wind": 8, "gust": 10},
        {"at": "2027-04-20T22:00"},
        {"at": "2027-08-20T09:00"},
    ]:
        assert not client.post("/api/capture/evaluate", json=weather(field, **change)).json[
            "eligible"
        ]
        assert (
            client.post("/api/capture/dispatches", json=weather(field, **change)).status_code == 422
        )
    assert (
        client.post("/api/capture/evaluate", json=weather(field, temperature=True)).status_code
        == 400
    )
    rules = client.get("/api/capture/rules").json
    rules["months"]["wheat"] = [4]
    assert client.put("/api/capture/rules", json=rules).status_code == 200
    job = client.post("/api/capture/dispatches", json=weather(field))
    assert job.status_code == 201 and job.json["status"] == "pending"
    duplicate = client.post(
        "/api/capture/dispatches", json=weather(field, at="2027-04-20T09:30")
    ).json
    assert duplicate["duplicate"] and duplicate["id"] == job.json["id"]
    assert client.delete(f"/api/capture/dispatches/{job.json['id']}").status_code == 200
    assert client.get("/api/capture/dispatches").json[0]["status"] == "cancelled"
    assert client.get("/api/tasks").json == []  # No false claim that an aircraft actually flew.


def test_phone_public_gateway_scopes_assets_upload_and_revoke(app, client):
    assert client.post("/api/phone-pairings", json={"connection_mode": "public"}).status_code == 409
    assert client.get("/api/tasks").json == []
    app.config["PHONE_PUBLIC_ORIGIN"] = "https://farm-test.trycloudflare.com"
    pairing = client.post(
        "/api/phone-pairings", json={"connection_mode": "public", "crop": "corn"}
    ).json
    assert pairing["url"] == "https://farm-test.trycloudflare.com" + pairing["path"]
    gateway = Client(PhoneGateway(app), Response)
    base = "https://farm-test.trycloudflare.com"
    for path in ["/", "/login", "/api/config", "/api/tasks", "/static/app.js", "/static/../app.js"]:
        assert gateway.get(path, base_url=base).status_code == 404
    page = gateway.get(pairing["path"], base_url=base)
    assert page.status_code == 200
    assert "<style>" not in page.text and "<script>" not in page.text
    assert 'capture="environment"' in page.text and "/static/phone.js" in page.text
    assert page.headers["Referrer-Policy"] == "no-referrer"
    assert page.headers["Cache-Control"] == "no-store"
    for path in ["/static/phone.js", "/static/phone.css"]:
        assert gateway.get(path, base_url=base).status_code == 200
    upload = pairing["path"].replace("/phone/", "/api/phone/") + "/photos"
    response = gateway.post(
        upload, base_url=base, data={"file": (io.BytesIO(picture()), "field.png")}
    )
    assert response.status_code == 201, response.text
    status = upload.replace("/photos", "/status")
    assert gateway.get(status, base_url=base).json["uploaded"] == 1
    assert (
        gateway.post(
            upload, base_url=base, data={"retry_id": "1", "file": (io.BytesIO(picture()), "a.png")}
        ).status_code
        == 400
    )
    assert client.delete(f"/api/phone-pairings/{pairing['id']}").status_code == 200
    assert gateway.get(status, base_url=base).status_code == 404
    assert (
        client.get("/api/config", environ_overrides={"REMOTE_ADDR": "8.8.8.8"}).status_code == 403
    )


def test_public_origin_validation_expiry_and_bad_files(app):
    for value in [
        "http://x.trycloudflare.com",
        "https://evil.example",
        "https://x.trycloudflare.com.evil.com",
        "https://x.trycloudflare.com:443",
        "https://u@x.trycloudflare.com",
        "https://x.trycloudflare.com/a",
    ]:
        app.config["PHONE_PUBLIC_ORIGIN"] = value
        assert public_origin(app) is None
    app.config.pop("PHONE_PUBLIC_ORIGIN")
    state = Path(app.config["PHONE_PUBLIC_STATE"])
    state.write_text(
        json.dumps(
            {"url": "https://x.trycloudflare.com", "expires_at": "2000-01-01T00:00:00+00:00"}
        ),
        encoding="utf-8-sig",
    )
    assert public_origin(app) is None
    state.write_text("not json")
    assert public_origin(app) is None


def test_qr_actual_roundtrip():
    cv2 = pytest.importorskip("cv2")
    np = pytest.importorskip("numpy")
    fitz = pytest.importorskip("fitz")
    for url in [
        "http://192.168.1.20:5001/phone/" + "a" * 32,
        "https://long-field-agriculture-mobile.trycloudflare.com/phone/" + "b" * 32,
    ]:
        svg = qr_svg(url)
        document = fitz.open(stream=svg.encode(), filetype="svg")
        pdf = fitz.open("pdf", document.convert_to_pdf())
        pix = pdf[0].get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
        data = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
        decoded, _, _ = cv2.QRCodeDetector().detectAndDecode(data)
        assert decoded == url


def test_analytics_empty_and_latest_records(app, client):
    assert client.get("/api/insights").json == {
        "trend": [],
        "statuses": [],
        "reviews": [],
        "predictions": [],
    }
    task = client.post("/api/tasks", json={"name": "入库统计"}).json["id"]
    photo = client.post(
        f"/api/tasks/{task}/photos", data={"file": (io.BytesIO(picture()), "a.png")}
    ).json["id"]
    assert client.get("/api/insights").json["statuses"] == [{"count": 1, "status": "waiting_model"}]
    with app.app_context():
        db = get_db()
        for label in ["白粉病", "叶锈病"]:
            db.execute(
                "INSERT INTO predictions(photo_id,crop,confidence,model_version,payload,status,created_at) VALUES(?,?,?,?,?,?,?)",
                (
                    photo,
                    "wheat",
                    0.95,
                    "fixture",
                    json.dumps({"disease_candidates": [{"label": label, "confidence": 0.9}]}),
                    "completed",
                    "2026-01-01",
                ),
            )
        db.commit()
    result = client.get("/api/insights").json
    assert result["predictions"] == [{"crop": "wheat", "confidence": 0.95, "label": "叶锈病"}]


def test_dataset_distribution_sums_quantiles_and_empty_filter(app, client):
    import sqlite3

    with sqlite3.connect(app.config["DATASET_CATALOG"]) as db:
        db.execute("UPDATE samples SET temperature=-5,captured_at=?", ("2025-04-01T00:00+08:00",))
        columns = [r[1] for r in db.execute("PRAGMA table_info(samples)")]
        row = list(db.execute("SELECT * FROM samples").fetchone())
        for i, value in enumerate([0, 10, 20, 30], 1):
            item = row.copy()
            item[columns.index("id")] = f"fixture-{i}"
            item[columns.index("temperature")] = value
            item[columns.index("captured_at")] = f"2025-04-01T{i:02}:00+08:00"
            db.execute("INSERT INTO samples VALUES(" + ",".join("?" * len(item)) + ")", item)
    data = client.get("/api/dataset?month=4&crop=wheat").json
    assert data["total"] == 5
    assert sum(r["count"] for r in data["hours"]) == 5
    assert {r["hour"] for r in data["hours"]} == {0, 1, 2, 3, 4}
    assert sum(r["count"] for r in data["weather"]) == 5
    assert data["temperature_summary"] == [
        {"crop": "wheat", "count": 5, "min": -5, "q1": 0, "median": 10, "q3": 20, "max": 30}
    ]
    assert data["quality"]["available"] is False
    empty = client.get("/api/dataset?crop=soybean").json
    assert empty["total"] == 0 and empty["hours"] == [] and empty["temperature_summary"] == []


def test_image_audit_properties_provenance_and_stale_rows(app, client):
    import hashlib
    import sqlite3

    from fieldguardian.app.image_audit import build_image_audit

    original = next(Path(app.config["DATASET_SOURCE"]).rglob("*.zip"))
    before = hashlib.sha256(original.read_bytes()).hexdigest()
    report = build_image_audit(app.config["DATASET_SOURCE"], app.config["DATASET_CATALOG"])
    assert report["total"] == report["readable"] == 1 and report["unreadable"] == 0
    q = client.get("/api/dataset").json["quality"]
    assert q["available"] and q["audited"] == q["readable"] == q["small_short_edge"] == 1
    assert q["dimensions"] == [
        {"width": 64, "height": 48, "count": 1, "mean_bytes": float(len(picture()))}
    ]
    assert q["aspect_ratios"] == [{"name": "横向", "count": 1}]
    assert sum(r["count"] for r in q["file_sizes"]) == 1
    assert client.get("/api/dataset?crop=corn").json["quality"]["audited"] == 0
    assert hashlib.sha256(original.read_bytes()).hexdigest() == before
    with sqlite3.connect(app.config["DATASET_CATALOG"]) as db:
        db.execute("UPDATE samples SET bytes=bytes+1")
    q = client.get("/api/dataset").json["quality"]
    assert (
        q["audited"] == 0 and q["unscanned"] == 1
    )  # A stale sidecar never counts as current coverage.


def test_image_audit_handles_bad_files_and_exif_direction(tmp_path):
    import sqlite3

    from fieldguardian.app.image_audit import build_image_audit

    source = tmp_path / "original"
    (source / "小麦").mkdir(parents=True)
    image = Image.new("RGB", (80, 40), "green")
    exif = Image.Exif()
    exif[274] = 6
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", exif=exif)
    with zipfile.ZipFile(source / "小麦" / "小麦 白粉病.zip", "w") as archive:
        archive.writestr("rotated.jpg", buffer.getvalue())
        archive.writestr("broken.png", b"not an image")
    catalog = tmp_path / "metadata" / "catalog.sqlite3"
    build_manifest(source, catalog.parent)
    report = build_image_audit(source, catalog)
    assert report["total"] == 2 and report["readable"] == report["unreadable"] == 1
    with sqlite3.connect(catalog.with_name("image-audit.sqlite3")) as db:
        assert db.execute("SELECT width,height FROM images WHERE status='readable'").fetchone() == (
            40,
            80,
        )
    db.close()
    # A subsequent audit replaces the old index only after the new database is closed.
    assert build_image_audit(source, catalog)["total"] == 2
