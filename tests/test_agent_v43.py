"""v4.3.0 Agent Enhancements Tests: SSE Streaming, PDF Agent Summary, Proactive Alerts, MCP Bridge & Ctrl+K UI."""

from __future__ import annotations

import io
import json
import re
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from PIL import Image

from fieldguardian.app.db import get_db
from fieldguardian.app.mcp_server import handle_mcp_request
from fieldguardian.app.pdf_report import _build_agent_pdf_summary, generate_prescription_pdf
from fieldguardian.app.prescription import generate_prescription
from fieldguardian.app.web import create_app


def _make_app(tmp_path):
    return create_app(
        {
            "TESTING": True,
            "DATABASE": str(tmp_path / "agent_v43.sqlite3"),
            "UPLOAD_DIR": str(tmp_path / "uploads"),
            "DRONE_RETURN_DIR": str(tmp_path / "drone_return"),
            "REGISTRY_DIR": str(tmp_path / "registry"),
            "BACKUP_DIR": str(tmp_path / "backups"),
            "RUNTIME_DIR": str(tmp_path / "runtime"),
            "MODEL_AUTOLOAD": False,
            "ANALYSIS_BACKGROUND": False,
        }
    )


def _login(c, username="404", password="123456"):
    tok = re.search(
        r'name="csrf_token" value="([^"]+)"', c.get("/login").get_data(as_text=True)
    ).group(1)
    r = c.post("/login", data={"username": username, "password": password, "csrf_token": tok})
    assert r.status_code == 303
    csrf = re.search(
        r'name="csrf-token" content="([^"]+)"', c.get("/").get_data(as_text=True)
    ).group(1)
    return {"X-CSRF-Token": csrf}


def _seed_severity_report(app, zone_id="zone_1", target="条锈病", level=3):
    with app.app_context():
        db = get_db()
        cur_t = db.execute(
            """INSERT INTO tasks(name, channel, source, import_type, zone_id, crop, is_demo, auto_analyze, created_at)
               VALUES ('v4.3 测试巡检', 'local', 'test', 'manual', ?, 'wheat', 1, 0, '2026-12-28T09:00:00+08:00')""",
            (zone_id,),
        )
        cur_s = db.execute(
            """INSERT INTO severity_reports(
                 task_id, zone_id, model_id, primary_target, lesion_area_ratio, detection_count,
                 severity_level, disease_index, grade_label, created_at
               ) VALUES (?, ?, 'wheat_disease_v2', ?, 0.31, 8, ?, 62.0, '重度', '2026-12-28T09:05:00+08:00')""",
            (cur_t.lastrowid, zone_id, target, level),
        )
        db.commit()
        return cur_s.lastrowid


def _parse_sse(raw_text: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for block in re.split(r"\r?\n\r?\n", raw_text.strip()):
        if not block.strip():
            continue
        ev_name = "message"
        data_lines = []
        for line in block.splitlines():
            if line.startswith("event:"):
                ev_name = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].strip())
        if data_lines:
            events.append((ev_name, json.loads("\n".join(data_lines))))
    return events


def _leaf_png() -> bytes:
    img = Image.new("RGB", (224, 224), (56, 142, 48))
    for x in range(70, 150):
        for y in range(60, 140):
            img.putpixel((x, y), (205, 118, 28))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_agent_sse_stream_offline_multistep_and_hitl(tmp_path):
    app = _make_app(tmp_path)
    _seed_severity_report(app, zone_id="zone_1", target="条锈病", level=3)
    c = app.test_client()
    hdr = _login(c)

    c.post(
        "/api/zones/zone_1/sensors/inject",
        headers=hdr,
        json={
            "air_temp_c": 21.5,
            "air_humidity_pct": 55.0,
            "wind_speed_ms": 2.2,
            "wind_gust_ms": 3.1,
            "illuminance_lux": 36000,
            "soil_moisture_pct": 44.0,
            "leaf_wetness_pct": 10.0,
            "rainfall_mm": 0.0,
        },
    )

    resp = c.post(
        "/api/agent/chat/stream",
        headers=hdr,
        json={
            "message": "帮我查一下 1 号小麦田今天适不适合飞防打药，如果存在病害就起草配药处方并安排 7 天后复检。"
        },
    )
    assert resp.status_code == 200
    assert "text/event-stream" in resp.content_type

    events = _parse_sse(resp.get_data(as_text=True))
    ev_names = [e[0] for e in events]
    assert ev_names[0] == "session"
    assert "tool_start" in ev_names
    assert "tool_result" in ev_names
    assert "action_card" in ev_names
    assert "token" in ev_names
    assert ev_names[-1] == "done"

    streamed_text = "".join(p["delta"] for n, p in events if n == "token")
    done_payload = events[-1][1]
    assert streamed_text == done_payload["reply"]
    assert len(done_payload["actions"]) == 2
    assert done_payload["engine_mode"] == "deterministic_offline"

    # Messages persisted cleanly and no prescriptions created prior to HITL confirmation
    with app.app_context():
        db = get_db()
        assert db.execute("SELECT COUNT(*) c FROM prescriptions").fetchone()["c"] == 0
        assert (
            db.execute(
                "SELECT COUNT(*) c FROM agent_messages WHERE session_id=?",
                (done_payload["session_id"],),
            ).fetchone()["c"]
            == 2
        )


def test_agent_sse_stream_llm_mocked_streaming(tmp_path):
    app = _make_app(tmp_path)
    c = app.test_client()
    hdr = _login(c)

    assert (
        c.put(
            "/api/agent/llm-config",
            headers=hdr,
            json={
                "enabled": True,
                "base_url": "https://api.deepseek.com/v1",
                "model": "deepseek-chat",
                "api_key": "sk-test-stream-999",
            },
        ).status_code
        == 200
    )

    # Mock tool-calling step followed by final streaming synthesis via stream_openai_chat
    tool_step = {
        "content": "",
        "tool_calls": [
            {
                "id": "call_1",
                "type": "function",
                "function": {"name": "get_cockpit_overview", "arguments": "{}"},
            },
        ],
    }

    # 5 steps reach final synthesis pass, OR 1 tool step + 1 text step
    with patch(
        "fieldguardian.app.agent_engine.call_openai_tool_chat",
        side_effect=[tool_step, {"content": "已汇总全局态势。", "tool_calls": []}],
    ):
        resp = c.post("/api/agent/chat/stream", headers=hdr, json={"message": "总结农田全局态势"})
        assert resp.status_code == 200
        raw_sse_1 = resp.get_data(as_text=True)
    events = _parse_sse(raw_sse_1)
    done_payload = next(p for n, p in events if n == "done")
    assert done_payload["engine_mode"] == "llm_function_calling"
    assert done_payload["reply"] == "已汇总全局态势。"
    assert any(n == "tool_result" and p["tool"] == "get_cockpit_overview" for n, p in events)

    # Verify true stream_openai_chat path when tool loop completes 5 iterations
    five_calls = [tool_step] * 5
    with (
        patch("fieldguardian.app.agent_engine.call_openai_tool_chat", side_effect=five_calls),
        patch(
            "fieldguardian.app.agent_engine.stream_openai_chat",
            return_value=iter(["流式", "农艺", "研判完成。"]),
        ),
    ):
        resp2 = c.post("/api/agent/chat/stream", headers=hdr, json={"message": "多步汇总"})
        assert resp2.status_code == 200
        raw_sse_2 = resp2.get_data(as_text=True)
    events2 = _parse_sse(raw_sse_2)
    deltas2 = [p["delta"] for n, p in events2 if n == "token"]
    assert deltas2 == ["流式", "农艺", "研判完成。"]
    done2 = next(p for n, p in events2 if n == "done")
    assert done2["reply"] == "流式农艺研判完成。"


def test_agent_sse_stream_multimodal_and_viewer_rbac(tmp_path):
    app = _make_app(tmp_path)
    c = app.test_client()
    admin_hdr = _login(c)

    assert (
        c.post(
            "/api/users",
            headers=admin_hdr,
            json={
                "username": "stream_viewer",
                "password": "Password123!",
                "role": "viewer",
                "display_name": "流式访客",
            },
        ).status_code
        == 201
    )
    c.post("/api/auth/logout", headers=admin_hdr)

    v_hdr = _login(c, "stream_viewer", "Password123!")
    resp = c.post(
        "/api/agent/chat/stream",
        headers=v_hdr,
        data={"message": "请诊断叶片并排程7天复检", "file": (io.BytesIO(_leaf_png()), "leaf.png")},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 200
    events = _parse_sse(resp.get_data(as_text=True))
    done_payload = next(p for n, p in events if n == "done")
    assert done_payload["attachment_name"] == "leaf.png"
    assert any(t["tool"] == "diagnose_uploaded_image" for t in done_payload["trace"])

    # Viewer can read alerts, but CANNOT confirm write proposals
    al = c.get("/api/agent/alerts")
    assert al.status_code == 200
    if done_payload["actions"]:
        aid = done_payload["actions"][0]["action_id"]
        assert (
            c.post(f"/api/agent/actions/{aid}/confirm", headers=v_hdr, json={}).status_code == 403
        )


def test_pdf_report_embeds_agent_summary_and_hitl_export(tmp_path):
    app = _make_app(tmp_path)
    rep_id = _seed_severity_report(app, zone_id="zone_1", target="条锈病", level=3)
    with app.app_context():
        db = get_db()
        rx = generate_prescription(db, rep_id)
        db.commit()
        rx_id = rx["id"]

        summary_info = _build_agent_pdf_summary(
            db,
            {
                "zone_id": "zone_1",
                "zone_name": "区域1-郑州东区小麦示范区",
                "primary_target": "条锈病",
                "severity_level": 3,
                "disease_index": 62.0,
                "pesticide_name": "戊唑醇",
                "moa_group": "G1",
            },
            explicit_summary="副驾驶建议清晨低风窗口施药并于7天后复检。",
        )
        assert summary_info["copilot_note"] == "副驾驶建议清晨低风窗口施药并于7天后复检。"
        assert len(summary_info["bullets"]) >= 1

        pdf_with, fname_with = generate_prescription_pdf(
            db, rx_id, tmp_path / "uploads", include_agent_summary=True
        )
        pdf_without, _ = generate_prescription_pdf(
            db, rx_id, tmp_path / "uploads", include_agent_summary=False
        )
        assert pdf_with.startswith(b"%PDF-1.")
        assert pdf_without.startswith(b"%PDF-1.")
        assert fname_with.endswith(".pdf")
        assert len(pdf_with) > len(pdf_without)

    c = app.test_client()
    hdr = _login(c)
    r_pdf = c.get(
        f"/api/prescriptions/{rx_id}/report.pdf?include_agent=1&agent_summary=副驾驶复核通过"
    )
    assert r_pdf.status_code == 200
    assert r_pdf.mimetype == "application/pdf"
    assert r_pdf.data.startswith(b"%PDF-1.")

    # Export proposal via Agent includes include_agent=1 in result URL
    chat_r = c.post(
        "/api/agent/chat", headers=hdr, json={"message": "导出最新处方 PDF 审计报告"}
    ).get_json()
    assert len(chat_r["actions"]) == 1
    aid = chat_r["actions"][0]["action_id"]
    conf = c.post(f"/api/agent/actions/{aid}/confirm", headers=hdr, json={}).get_json()
    assert conf["status"] == "executed"
    assert "include_agent=1" in conf["result"]["pdf_url"]
    assert conf["result"]["includes_agent_summary"] is True


def test_proactive_field_alerts_scan_weather_disease_camera_followup(tmp_path):
    app = _make_app(tmp_path)
    rep_id = _seed_severity_report(app, zone_id="zone_1", target="条锈病", level=3)
    c = app.test_client()
    hdr = _login(c)

    # 1. Inject storm condition on zone_1
    c.post(
        "/api/zones/zone_1/sensors/inject",
        headers=hdr,
        json={
            "air_temp_c": 24.0,
            "air_humidity_pct": 82.0,
            "wind_speed_ms": 9.2,
            "wind_gust_ms": 12.6,
            "illuminance_lux": 15000,
            "soil_moisture_pct": 55.0,
            "leaf_wetness_pct": 48.0,
            "rainfall_mm": 3.5,
        },
    )

    # 2. Seed an overdue followup schedule
    with app.app_context():
        db = get_db()
        rx = generate_prescription(db, rep_id)
        cur_d = db.execute(
            """INSERT INTO dispense_orders(prescription_id, adapter_type, command_payload, state, progress_pct, updated_at, created_at)
               VALUES (?, 'sim_robot', '{}', 'done', 100, '2026-12-27T08:00:00+08:00', '2026-12-27T08:00:00+08:00')""",
            (rx["id"],),
        )
        cur_m = db.execute(
            """INSERT INTO spray_missions(zone_id, prescription_id, dispense_order_id, state, progress_pct, created_at)
               VALUES ('zone_1', ?, ?, 'completed', 100, '2026-12-27T09:00:00+08:00')""",
            (rx["id"], cur_d.lastrowid),
        )
        overdue_iso = (datetime.now(timezone(timedelta(hours=8))) - timedelta(hours=3)).isoformat(
            timespec="seconds"
        )
        db.execute(
            """INSERT INTO followup_schedules(spray_mission_id, zone_id, delay_hours, due_at, status, created_at)
               VALUES (?, 'zone_1', 24, ?, 'scheduled', '2026-12-27T09:00:00+08:00')""",
            (cur_m.lastrowid, overdue_iso),
        )
        db.commit()

    # 3. Simulate running camera detecting severe disease
    class _FakeCam:
        def status(self):
            return {
                "running": True,
                "zone_id": "zone_2",
                "model_id": "corn_disease_v2",
                "latest_result": {"primary_label": "玉米北方叶枯病", "severity_level": 3},
            }

    app.extensions["camera_manager"] = _FakeCam()

    st = c.get("/api/agent/status").get_json()
    assert st["sse_stream"] is True
    assert st["alerts_summary"]["total"] >= 4

    al = c.get("/api/agent/alerts").get_json()
    cats = {a["category"] for a in al["alerts"]}
    assert {"camera_live", "weather_redline", "severe_disease", "followup_due"}.issubset(cats)
    assert al["critical_count"] >= 2
    assert all(a["suggested_prompt"] for a in al["alerts"])


def test_mcp_stdio_server_protocol_and_hitl_safety(tmp_path):
    app = _make_app(tmp_path)
    _seed_severity_report(app, zone_id="zone_1", target="条锈病", level=3)

    # initialize & ping
    r_init = handle_mcp_request(
        app, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}
    )
    assert r_init["result"]["serverInfo"]["name"] == "fieldguardian-mcp"
    from fieldguardian import __version__

    assert r_init["result"]["serverInfo"]["version"] == __version__
    assert (
        handle_mcp_request(app, {"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    )
    assert handle_mcp_request(app, {"jsonrpc": "2.0", "id": 2, "method": "ping"})["result"] == {}

    # tools/list returns all 17 domain tools + proactive alerts = 18 tools
    r_list = handle_mcp_request(app, {"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
    tools = r_list["result"]["tools"]
    names = {t["name"] for t in tools}
    assert len(tools) == 18
    assert {
        "get_cockpit_overview",
        "get_reinspection_assistant",
        "propose_prescription_order",
        "consult_multi_photos_with_soil",
        "propose_joint_prescription_order",
        "plan_multi_zone_flight_schedule",
        "propose_batch_flight_dispatch",
        "get_proactive_field_alerts",
    }.issubset(names)

    # Read tool call works directly
    r_ov = handle_mcp_request(
        app,
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "get_cockpit_overview", "arguments": {}},
        },
    )
    assert r_ov["result"]["isError"] is False
    ov_data = json.loads(r_ov["result"]["content"][0]["text"])
    assert ov_data["output"]["zone_count"] >= 1

    # Proactive alerts tool works via MCP
    r_al = handle_mcp_request(
        app,
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {"name": "get_proactive_field_alerts", "arguments": {}},
        },
    )
    assert r_al["result"]["isError"] is False
    al_data = json.loads(r_al["result"]["content"][0]["text"])
    assert al_data["total"] >= 1

    # HITL write tool via MCP only drafts a pending card — NEVER silently mutates followup_schedules
    r_wr = handle_mcp_request(
        app,
        {
            "jsonrpc": "2.0",
            "id": 6,
            "method": "tools/call",
            "params": {
                "name": "propose_followup_schedule",
                "arguments": {"zone_id": "zone_1", "delay_hours": 168},
            },
        },
    )
    assert r_wr["result"]["isError"] is False
    wr_data = json.loads(r_wr["result"]["content"][0]["text"])
    assert wr_data["output"]["status"] == "pending"
    with app.app_context():
        db = get_db()
        assert db.execute("SELECT COUNT(*) c FROM followup_schedules").fetchone()["c"] == 0
        assert (
            db.execute(
                "SELECT COUNT(*) c FROM agent_pending_actions WHERE id=?",
                (wr_data["output"]["action_id"],),
            ).fetchone()["c"]
            == 1
        )


def test_v43_ui_html_and_csp_compliance(tmp_path):
    app = _make_app(tmp_path)
    c = app.test_client()
    _login(c)

    resp = c.get("/")
    html = resp.get_data(as_text=True)
    assert 'id="cmd-palette-toggle"' in html
    assert 'id="agent-alert-badge"' in html
    assert "v4.3" in html
    assert "style-src 'self'" in resp.headers.get("Content-Security-Policy", "")
    assert "script-src 'self'" in resp.headers.get("Content-Security-Policy", "")


def test_agent_sse_stream_waitress_pep3333_compliance(tmp_path):
    """Ensure /api/agent/chat/stream emits zero PEP 3333 hop-by-hop headers and works under Waitress."""
    import threading
    import urllib.request
    from wsgiref.util import is_hop_by_hop

    from waitress.server import create_server

    app = _make_app(tmp_path)
    c = app.test_client()
    hdr = _login(c)

    resp = c.post("/api/agent/chat/stream", headers=hdr, json={"message": "汇总监测区态势"})
    assert resp.status_code == 200
    for header_name, _ in resp.headers:
        assert not is_hop_by_hop(header_name), f"Forbidden WSGI hop-by-hop header: {header_name}"
    assert "event: done" in resp.get_data(as_text=True)

    # End-to-end live Waitress WSGI verification (catches strict PEP 3333 AssertionError)
    server = create_server(app, host="127.0.0.1", port=0, threads=2)
    port = server.effective_port
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    try:
        base = f"http://127.0.0.1:{port}"
        jar = urllib.request.HTTPCookieProcessor()
        opener = urllib.request.build_opener(jar)
        login_html = opener.open(f"{base}/login", timeout=5).read().decode("utf-8")
        tok = re.search(r'name="csrf_token" value="([^"]+)"', login_html).group(1)
        form = f"username=404&password=123456&csrf_token={tok}".encode()
        opener.open(
            urllib.request.Request(f"{base}/login", data=form, method="POST"), timeout=5
        ).read()
        idx_html = opener.open(f"{base}/", timeout=5).read().decode("utf-8")
        csrf = re.search(r'name="csrf-token" content="([^"]+)"', idx_html).group(1)

        req = urllib.request.Request(
            f"{base}/api/agent/chat/stream",
            data=json.dumps({"message": "汇总监测区态势"}).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-CSRF-Token": csrf},
            method="POST",
        )
        with opener.open(req, timeout=10) as r:
            assert r.status == 200
            assert "text/event-stream" in (r.headers.get("Content-Type") or "")
            body = r.read().decode("utf-8")
        assert "event: done" in body
    finally:
        server.close()


def test_models_report_handles_v2_manifest_without_limitations_key(tmp_path):
    """Ensure /api/models/report returns 200 even when v2 manifest omits optional 'limitations' key."""
    from pathlib import Path
    from types import SimpleNamespace

    app = _make_app(tmp_path)
    manifest_path = Path(__file__).resolve().parents[1] / "models" / "release" / "manifest.json"
    real_report = json.loads(manifest_path.read_text(encoding="utf-8"))
    app.config["MODEL_ADAPTER"] = SimpleNamespace(report=real_report)

    c = app.test_client()
    _login(c)
    r = c.get("/api/models/report")
    assert r.status_code == 200
    data = r.get_json()
    assert data["available"] is True
    assert data["release"] == real_report["release"]
    assert isinstance(data["limitations"], list) and len(data["limitations"]) >= 1
    assert "router" in data["models"]


def test_light_theme_css_and_echarts_theme_sync():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    css = (root / "static" / "linear-theme.css").read_text(encoding="utf-8")
    js = (root / "static" / "model-insights.js").read_text(encoding="utf-8")
    for sel in (
        ':root[data-theme="light"] .notice strong',
        ':root[data-theme="light"] .muted',
        ':root[data-theme="light"] .workflow-status strong',
        ':root[data-theme="light"] .ml-kpi strong',
    ):
        assert sel in css
    assert "fg:theme-change" in js
    assert "function mlTheme()" in js
