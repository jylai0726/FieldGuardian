"""Queue durability, report isolation and actual released classifier smoke tests."""

import io
import json
import re
from pathlib import Path

import pytest
from PIL import Image

from fieldguardian.app.db import get_db
from fieldguardian.app.web import create_app
from fieldguardian.app.yolo_adapter import YoloCropAdapter, load_report


class FixtureAdapter:
    review_threshold = 0.7

    def predict(self, path, crop_hint):
        return dict(
            analysis_status="completed",
            crop="wheat",
            confidence=0.95,
            disease_candidates=[dict(label="白粉病", confidence=0.91)],
            model_version="unit-fixture-only",
            inference_ms=12,
        )


def build(tmp_path, **kwargs):
    return create_app(
        dict(
            TESTING=True,
            DATABASE=str(tmp_path / "business.sqlite3"),
            UPLOAD_DIR=str(tmp_path / "uploads"),
            MODEL_ADAPTER=FixtureAdapter(),
            ANALYSIS_BACKGROUND=True,
            ANALYSIS_WORKER_ENABLED=False,
            **kwargs,
        )
    )


def client_for(app):
    c = app.test_client()
    token = re.search(r'name="csrf_token" value="([^"]+)"', c.get("/login").text)[1]
    c.post("/login", data=dict(username="404", password="123456", csrf_token=token))
    with c.session_transaction() as s:
        c.environ_base["HTTP_X_CSRF_TOKEN"] = s["csrf_token"]
    return c


def uploaded(c, demo=False):
    tid = c.post("/api/tasks", json=dict(name="queue test", is_demo=demo)).json["id"]
    stream = io.BytesIO()
    Image.new("RGB", (128, 128), "green").save(stream, "PNG")
    stream.seek(0)
    pid = c.post(f"/api/tasks/{tid}/photos", data={"file": (stream, "leaf.png")}).json["id"]
    return pid


def test_queue_restart_dedup_and_latest_result_stats(tmp_path):
    app = build(tmp_path)
    c = client_for(app)
    pid = uploaded(c, True)
    assert c.get(f"/api/photos/{pid}").json["analysis_status"] == "queued"
    # Repeated requests neither duplicate the queue entry nor execute inline.
    for _ in range(3):
        c.post(f"/api/photos/{pid}/analyze")
    assert c.get(f"/api/photos/{pid}").json["predictions"] == []
    restarted = build(tmp_path)
    c = client_for(restarted)
    assert c.get(f"/api/photos/{pid}").json["analysis_status"] == "queued"
    assert restarted.extensions["analysis_queue"].tick()
    detail = c.get(f"/api/photos/{pid}").json
    assert detail["analysis_status"] == "completed" and len(detail["predictions"]) == 1
    assert not restarted.extensions["analysis_queue"].tick()
    assert c.get("/api/ml/insights").json["total"] == 0
    assert c.get("/api/ml/insights?scope=demo").json["predicted"] == 1
    c.post(f"/api/photos/{pid}/analyze")
    restarted.extensions["analysis_queue"].tick()
    assert len(c.get(f"/api/photos/{pid}").json["predictions"]) == 2
    stats = c.get("/api/ml/insights?scope=demo").json
    assert stats["predicted"] == 1 and stats["items"][0]["disease_confidence"] == 0.91


def test_worker_failure_retry_and_draft_crop(tmp_path):
    app = build(tmp_path)
    c = client_for(app)
    pid = uploaded(c)

    class Broken:
        review_threshold = 0.7

        def predict(self, *args):
            raise RuntimeError("deliberate unit fixture")

    app.config["MODEL_ADAPTER"] = Broken()
    app.extensions["analysis_queue"].tick()
    assert c.get(f"/api/photos/{pid}").json["analysis_status"] == "failed"
    assert c.get(f"/api/photos/{pid}").json["predictions"] == []
    app.config["MODEL_ADAPTER"] = FixtureAdapter()
    c.post(f"/api/photos/{pid}/analyze")
    app.extensions["analysis_queue"].tick()
    assert c.get(f"/api/photos/{pid}").json["analysis_status"] == "completed"


def test_auth_filter_validation_and_csv_export(tmp_path):
    app = build(tmp_path)
    assert app.test_client().get("/api/models/report").status_code == 401
    assert app.test_client().get("/api/ml/insights").status_code == 401
    c = client_for(app)
    pid = uploaded(c)
    app.extensions["analysis_queue"].tick()
    for suffix in ("scope=bad", "crop=not-a-crop", "field_id=abc", "from=not-a-date"):
        assert c.get("/api/ml/insights?" + suffix).status_code == 400
    assert c.get("/api/ml/insights?label=健康").json["predicted"] == 0
    assert c.get("/api/ml/insights?crop=wheat").json["predicted"] == 1
    csv = c.get("/api/ml/insights/export")
    assert csv.status_code == 200 and "unit-fixture-only" in csv.text
    assert c.get("/api/models/report").json["available"] is False
    with app.app_context():
        get_db().execute("UPDATE photos SET deleted_at=? WHERE id=?", ("2026-11-27", pid))
        get_db().commit()
    assert c.get("/api/ml/insights").json["total"] == 0


def test_invalid_release_never_loads_unsafe_path(tmp_path):
    assert load_report(tmp_path) is None
    (tmp_path / "manifest.json").write_text(
        json.dumps(dict(schema_version=1, models={})), encoding="utf-8"
    )
    with pytest.raises(ValueError):
        load_report(tmp_path)


def test_separate_phone_gateway_queues_for_desktop_worker(tmp_path):
    from werkzeug.test import Client
    from werkzeug.wrappers import Response

    from fieldguardian.app.phone_gateway import PhoneGateway

    desktop = build(tmp_path)
    c = client_for(desktop)
    pairing = c.post("/api/phone-pairings", json=dict(is_demo=True, crop="corn")).json
    from urllib.parse import urlsplit

    path = urlsplit(pairing["url"]).path
    token = path.rsplit("/", 1)[-1]
    gateway = build(tmp_path, PHONE_GATEWAY_ONLY=True)
    phone = Client(PhoneGateway(gateway), Response)
    stream = io.BytesIO()
    Image.new("RGB", (128, 128), "yellow").save(stream, "PNG")
    stream.seek(0)
    result = phone.post(f"/api/phone/{token}/photos", data={"file": (stream, "phone.png")})
    assert result.status_code == 201
    pid = result.json["id"]
    assert c.get(f"/api/photos/{pid}").json["analysis_status"] == "queued"
    assert gateway.extensions["analysis_queue"].thread is None
    assert desktop.extensions["analysis_queue"].tick()
    assert c.get(f"/api/photos/{pid}").json["analysis_status"] == "completed"


def test_actual_released_classifier_and_low_information_review():
    root = Path(__file__).resolve().parents[1]
    if not (root / "models/release/manifest.json").exists():
        pytest.skip("Train release before real inference acceptance")
    adapter = YoloCropAdapter(root / "models/release")
    manifest = json.loads((root / "training/manifest.json").read_text(encoding="utf-8"))
    for crop in ("wheat", "corn", "soybean"):
        row = next(r for r in manifest["samples"] if r["crop"] == crop and r["split"] == "demo")
        result = adapter.predict(root / "training" / row["prepared_path"], crop)
        assert result["model_family"] == "YOLOv8n-cls"
        assert len(result["disease_candidates"]) == 3
        assert all(0 <= c["confidence"] <= 1 for c in result["disease_candidates"])
        assert result["inference_ms"] > 0
    path = root / "artifacts/low-information.png"
    path.parent.mkdir(exist_ok=True)
    Image.new("RGB", (128, 128), "green").save(path)
    assert adapter.predict(path)["analysis_status"] == "needs_review"
