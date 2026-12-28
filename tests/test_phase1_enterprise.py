"""Phase 1 Enterprise Hardening Regression Tests (Unified Web + Desktop Monorepo)."""

from __future__ import annotations

import io
import re
from pathlib import Path

from fieldguardian.app.desktop_runtime import DesktopServerManager, is_port_available
from fieldguardian.app.lifecycle import shutdown_app
from fieldguardian.app.web import create_app, fail


def _make_app(tmp_path, extra=None):
    cfg = {
        "TESTING": True,
        "DATABASE": str(tmp_path / "p1.sqlite3"),
        "UPLOAD_DIR": str(tmp_path / "uploads"),
        "DRONE_RETURN_DIR": str(tmp_path / "drone_return"),
        "REGISTRY_DIR": str(tmp_path / "registry"),
        "MODEL_AUTOLOAD": False,
        "ANALYSIS_BACKGROUND": False,
    }
    if extra:
        cfg.update(extra)
    return create_app(cfg)


def _login(client):
    html = client.get("/login").get_data(as_text=True)
    tok = re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)
    r = client.post("/login", data={"username": "404", "password": "123456", "csrf_token": tok})
    assert r.status_code == 303
    page = client.get("/").get_data(as_text=True)
    csrf = re.search(r'name="csrf-token" content="([^"]+)"', page).group(1)
    return {"X-CSRF-Token": csrf}


def test_http_507_error_does_not_crash_werkzeug(tmp_path):
    app = _make_app(tmp_path)

    @app.get("/api/_test_507")
    def _trigger_507():
        fail("模拟磁盘空间不足", 507)

    c = app.test_client()
    _login(c)
    resp = c.get("/api/_test_507")
    assert resp.status_code == 507
    data = resp.get_json()
    assert data["code"] == 507
    assert "磁盘空间" in data["error"]
    assert "request_id" in data


def test_health_probes_and_request_id_headers(tmp_path):
    app = _make_app(tmp_path)
    c = app.test_client()

    # Health endpoints work without authentication and propagate X-Request-ID
    r_live = c.get("/api/health/live", headers={"X-Request-ID": "trace-abc-123"})
    assert r_live.status_code == 200
    assert r_live.headers["X-Request-ID"] == "trace-abc-123"
    assert float(r_live.headers["X-Response-Time-Ms"]) >= 0.0
    assert r_live.get_json()["status"] == "ok"

    r_ready = c.get("/api/health/ready")
    assert r_ready.status_code == 200
    body = r_ready.get_json()
    assert body["status"] == "ready"
    assert body["checks"]["database"]["ok"] is True
    assert body["checks"]["upload_dir"]["ok"] is True


def test_openapi_spec_and_docs_ui(tmp_path):
    app = _make_app(tmp_path)
    c = app.test_client()
    _login(c)

    r_spec = c.get("/api/openapi.json")
    assert r_spec.status_code == 200
    spec = r_spec.get_json()
    assert spec["openapi"] == "3.0.3"
    assert "/api/health/ready" in spec["paths"]
    assert "/api/camera/start" in spec["paths"]
    assert "/api/registry/models" in spec["paths"]

    r_docs = c.get("/api/docs")
    assert r_docs.status_code == 200
    assert "style-src 'self'" in r_docs.headers["Content-Security-Policy"]
    html = r_docs.get_data(as_text=True)
    assert "/static/api-docs.js" in html


def test_plugin_upload_security_and_limits(tmp_path):
    app = _make_app(tmp_path)
    # Flask global limit supports 100MB weights while save_photo enforces 20MB photo limit
    assert app.config["MAX_CONTENT_LENGTH"] >= 100 * 1024 * 1024

    c = app.test_client()
    headers = _login(c)

    # 1. Uploading .pt without trust_pt=true must be blocked by pickle security policy
    r_block = c.post(
        "/api/registry/models",
        headers=headers,
        data={
            "model_id": "untrusted_pt_test",
            "name": "未信任PT测试",
            "task_type": "detect",
            "target_type": "pest",
            "applicable_crops": "wheat",
            "labels": "蚜虫,健康",
            "weights": (io.BytesIO(b"PK\x03\x04fakezip"), "evil.pt"),
        },
        content_type="multipart/form-data",
    )
    assert r_block.status_code == 400
    assert "Pickle" in r_block.get_json()["error"]

    # 2. Uploading .pt with trust_pt=true but bad magic header is rejected
    r_bad_magic = c.post(
        "/api/registry/models",
        headers=headers,
        data={
            "model_id": "bad_magic_pt",
            "name": "伪造PT头",
            "task_type": "detect",
            "target_type": "pest",
            "applicable_crops": "wheat",
            "labels": "蚜虫,健康",
            "trust_pt": "true",
            "weights": (io.BytesIO(b"not-a-zip-file"), "bad.pt"),
        },
        content_type="multipart/form-data",
    )
    assert r_bad_magic.status_code == 400
    assert "文件头" in r_bad_magic.get_json()["error"]

    # 3. Uploading safe binary .onnx succeeds without pickle warning
    r_onnx = c.post(
        "/api/registry/models",
        headers=headers,
        data={
            "model_id": "safe_onnx_pest_v1",
            "name": "ONNX安全虫害模型",
            "task_type": "detect",
            "target_type": "pest",
            "applicable_crops": "wheat",
            "labels": "蚜虫,健康",
            "weights": (io.BytesIO(b"\x08\x07\x12\x07pytorch\x1a\x051.0.0"), "pest.onnx"),
        },
        content_type="multipart/form-data",
    )
    assert r_onnx.status_code == 201
    created = r_onnx.get_json()
    assert created["runtime"] == "onnx_runtime"
    assert created["weights_sha256"]


def test_mjpeg_concurrency_cap_and_slot_release(tmp_path):
    app = _make_app(tmp_path, {"MAX_MJPEG_CLIENTS": 1})
    c = app.test_client()
    headers = _login(c)

    cam = app.extensions["camera_manager"]
    cam.start(source="demo:samples", zone_id="zone_1", infer_enabled=False)
    try:
        assert cam.acquire_stream_slot() is True
        # Second concurrent stream must hit HTTP 429
        r_429 = c.get("/api/camera/stream", headers=headers)
        assert r_429.status_code == 429
        assert "上限" in r_429.get_json()["error"]
        cam.release_stream_slot()
        assert cam.status()["active_streams"] == 0
    finally:
        shutdown_app(app)


def test_zero_csp_inline_styles_in_core_js():
    root = Path(__file__).resolve().parents[1]
    for rel in ("static/v2.js", "static/app.js", "static/api-docs.js"):
        text = (root / rel).read_text(encoding="utf-8")
        assert 'style="' not in text, f"Found CSP-violating inline style in {rel}"
        assert ".style." not in text, f"Found .style. mutation in {rel}"


def test_waitress_server_stops_scheduler_and_releases_port(tmp_path):
    mgr = DesktopServerManager(
        host="127.0.0.1",
        port=0,
        enable_phone_gateway=False,
        app_config={
            "DATABASE": str(tmp_path / "waitress.sqlite3"),
            "UPLOAD_DIR": str(tmp_path / "uploads"),
            "DRONE_RETURN_DIR": str(tmp_path / "drone_return"),
            "REGISTRY_DIR": str(tmp_path / "registry"),
            "MODEL_AUTOLOAD": False,
            "ANALYSIS_BACKGROUND": False,
            "AUTO_SCHEDULER_WORKER": True,
        },
    )
    mgr.start()
    bound_port = mgr.port
    try:
        assert mgr.wait_until_ready(timeout=10.0) is True
        sched = mgr.app.extensions.get("flight_scheduler")
        assert sched is not None
        assert sched.stop_event.is_set() is False
    finally:
        mgr.shutdown()

    assert mgr.app.extensions["flight_scheduler"].stop_event.is_set() is True
    assert is_port_available("127.0.0.1", bound_port) is True
