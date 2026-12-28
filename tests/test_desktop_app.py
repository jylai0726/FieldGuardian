"""Unit & integration tests for Scheme A Desktop Runtime (pywebview + frame_source)."""

from __future__ import annotations

import socket
import time
import urllib.request
from pathlib import Path

from fieldguardian.app.desktop_runtime import (
    DesktopBridge,
    DesktopServerManager,
    find_free_port,
    is_port_available,
    preflight_check,
)


def test_preflight_check_passes():
    """Source-mode preflight MUST pass on any clean git checkout without personal demo DB/catalog."""
    root = Path(__file__).resolve().parents[1]
    report = preflight_check(root, mode="source")
    assert report["passed"] is True, report["checks"]
    assert report["mode"] == "source"
    items = {c["item"]: c["ok"] for c in report["checks"]}
    assert items["dependency webview"] is True
    assert items["dependency cv2"] is True
    assert items["frame_source package"] is True
    assert items["web templates and static assets"] is True
    assert "demo database and uploads" not in items
    assert "dataset catalog" not in items


def test_preflight_delivery_mode_requires_demo_db_and_catalog(tmp_path):
    """Delivery-mode preflight MUST fail when demo DB or catalog is missing, and pass once seeded."""
    import sqlite3

    repo = Path(__file__).resolve().parents[1]
    ws = tmp_path / "clean_ws"
    ws.mkdir()

    # Without demo DB & catalog, delivery mode fails cleanly while source mode passes
    src_report = preflight_check(ws, mode="source", assets_root=repo)
    assert src_report["passed"] is True, src_report["checks"]

    synth_assets = tmp_path / "synth_assets"
    for rel in ("templates", "static", "models/release", "models/onnx", "models/flight"):
        (synth_assets / rel).mkdir(parents=True, exist_ok=True)
    # Symlink/copy only manifests & tiny markers for fast isolated delivery check
    (synth_assets / "templates" / "login.html").write_text("<html></html>", encoding="utf-8")
    (synth_assets / "static" / "app.js").write_text("// ok\n", encoding="utf-8")
    (synth_assets / "models" / "release" / "manifest.json").write_text(
        '{"models": {}}', encoding="utf-8"
    )
    (synth_assets / "models" / "onnx" / "manifest.onnx.json").write_text(
        '{"models": {}}', encoding="utf-8"
    )
    (synth_assets / "models" / "flight" / "flight_suitability.joblib").write_bytes(b"stub")

    deliv_missing = preflight_check(ws, mode="delivery", assets_root=synth_assets)
    assert deliv_missing["passed"] is False
    miss_map = {c["item"]: c["ok"] for c in deliv_missing["checks"]}
    assert miss_map["demo database and uploads"] is False
    assert miss_map["dataset catalog"] is False

    # Seed synthetic demo DB, uploads, and dataset catalog -> delivery check passes
    (ws / "data" / "uploads").mkdir(parents=True, exist_ok=True)
    (ws / "data" / "farmguard.sqlite3").write_bytes(b"sqlite")
    cat_path = synth_assets / "datasets" / "metadata" / "catalog.sqlite3"
    cat_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(cat_path) as db:
        db.execute("CREATE TABLE samples(id INTEGER PRIMARY KEY)")
        db.execute("INSERT INTO samples(id) VALUES (1)")
        db.commit()

    deliv_ok = preflight_check(ws, mode="delivery", assets_root=synth_assets)
    assert deliv_ok["passed"] is True, deliv_ok["checks"]


def test_create_app_friendly_error_when_web_assets_missing(tmp_path):
    """Starting Web from an isolated bare wheel without templates/static gives actionable ConfigError."""
    import pytest

    from fieldguardian.app.web import create_app
    from fieldguardian.common.errors import ConfigError

    empty_assets = tmp_path / "bare_wheel_site_packages"
    empty_assets.mkdir()
    with pytest.raises(ConfigError) as exc_info:
        create_app(
            {
                "ASSETS_ROOT": str(empty_assets),
                "WORKSPACE_ROOT": str(tmp_path),
                "DATABASE": str(tmp_path / "test.sqlite3"),
                "UPLOAD_DIR": str(tmp_path / "uploads"),
                "MODEL_AUTOLOAD": False,
                "ANALYSIS_BACKGROUND": False,
            }
        )
    assert "templates" in exc_info.value.message
    assert "源码工作区" in (exc_info.value.hint or "")


def test_find_free_port_skips_occupied_port():
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    sock.listen(1)
    busy_port = sock.getsockname()[1]
    try:
        assert is_port_available("127.0.0.1", busy_port) is False
        picked = find_free_port("127.0.0.1", preferred_start=busy_port, span=10)
        assert picked != busy_port
        assert is_port_available("127.0.0.1", picked) is True
    finally:
        sock.close()


def test_desktop_server_lifecycle_releases_camera_and_ports(tmp_path):
    phone_port = find_free_port("127.0.0.1", preferred_start=15800, span=50)
    mgr = DesktopServerManager(
        host="127.0.0.1",
        port=0,
        enable_phone_gateway=True,
        phone_port=phone_port,
        app_config={
            "DATABASE": str(tmp_path / "desktop.sqlite3"),
            "UPLOAD_DIR": str(tmp_path / "uploads"),
            "DRONE_RETURN_DIR": str(tmp_path / "drone_return"),
            "MODEL_REGISTRY_DIR": str(tmp_path / "registry"),
            "MODEL_AUTOLOAD": False,
            "ANALYSIS_BACKGROUND": False,
        },
    )
    url = mgr.start()
    try:
        assert mgr.port > 0
        assert mgr.wait_until_ready(timeout=10.0) is True
        assert mgr.phone_gateway_running is True

        # Verify login page serves cleanly with desktop.js wired
        with urllib.request.urlopen(f"{url}/login", timeout=3.0) as resp:
            html = resp.read().decode("utf-8")
            assert resp.status == 200
            assert "/static/desktop.js" in html

        # Start demo camera stream and verify DesktopBridge reports it
        cam = mgr.app.extensions["camera_manager"]
        cam.start(source="demo:samples", zone_id="zone_1", infer_enabled=False)
        time.sleep(0.25)
        bridge = DesktopBridge(mgr)
        info = bridge.get_desktop_info()
        assert info["mode"] == "desktop"
        assert info["port"] == mgr.port
        assert info["camera_running"] is True
        assert info["phone_gateway_running"] is True
        assert info["phone_gateway_port"] == phone_port
    finally:
        bound_port = mgr.port
        mgr.shutdown()

    # After shutdown, camera must be stopped and both TCP ports must be released cleanly
    assert mgr.app.extensions["camera_manager"].running is False
    assert is_port_available("127.0.0.1", bound_port) is True
    assert is_port_available("127.0.0.1", phone_port) is True


def test_workflow_new_and_legacy_compare_routes(tmp_path):
    import re

    from fieldguardian.app.web import create_app

    app = create_app(
        {
            "DATABASE": str(tmp_path / "wf.sqlite3"),
            "UPLOAD_DIR": str(tmp_path / "uploads"),
            "DRONE_RETURN_DIR": str(tmp_path / "drone_return"),
            "MODEL_REGISTRY_DIR": str(tmp_path / "registry"),
            "MODEL_AUTOLOAD": False,
            "ANALYSIS_BACKGROUND": False,
        }
    )
    c = app.test_client()
    login_html = c.get("/login").get_data(as_text=True)
    tok = re.search(r'name="csrf_token" value="([^"]+)"', login_html).group(1)
    assert (
        c.post(
            "/login", data={"username": "404", "password": "123456", "csrf_token": tok}
        ).status_code
        == 303
    )

    r_new = c.get("/workflow-scene")
    assert r_new.status_code == 200
    assert "frame-ancestors 'self'" in r_new.headers["Content-Security-Policy"]
    new_html = r_new.get_data(as_text=True)
    assert 'href="/workflow-scene/legacy"' in new_html
    assert "对比旧版" in new_html

    r_old = c.get("/workflow-scene/legacy")
    assert r_old.status_code == 200
    assert "frame-ancestors 'self'" in r_old.headers["Content-Security-Policy"]
    old_html = r_old.get_data(as_text=True)
    assert 'href="/workflow-scene"' in old_html
    assert "切换新版" in old_html
    assert "/static/legacy-scene.js" in old_html


def test_fg_desktop_check_respects_fg_home(workspace: Path):
    """源码模式下的 `fg desktop --check` 必须遵循 FG_HOME 定位工作区，而不是写死检查源码根目录。"""
    import json

    from click.testing import CliRunner

    from fieldguardian.cli.app import cli

    repo = Path(__file__).resolve().parents[1]
    runner = CliRunner()

    src_res = runner.invoke(cli, ["desktop", "--check", "--mode", "source"])
    assert src_res.exit_code == 0, src_res.output
    src_report = json.loads(src_res.output)
    assert src_report["passed"] is True
    assert src_report["mode"] == "source"
    assert Path(src_report["root"]).resolve() == workspace.resolve()
    assert Path(src_report["assets_root"]).resolve() == repo.resolve()

    deliv_res = runner.invoke(cli, ["desktop", "--check", "--mode", "delivery"])
    assert deliv_res.exit_code == 1
    deliv_report = json.loads(deliv_res.output)
    assert deliv_report["passed"] is False
    assert Path(deliv_report["root"]).resolve() == workspace.resolve()
    checks = {c["item"]: c["ok"] for c in deliv_report["checks"]}
    assert checks["demo database and uploads"] is False
