"""Stage B Tests: GIS Farmland Heatmap API fields, Before/After Efficacy fields, Command Center & 25-Case Agent Benchmark."""

from __future__ import annotations

import re

from fieldguardian.app.agent_benchmark import run_benchmark
from fieldguardian.app.web import create_app


def _make_app(tmp_path):
    return create_app(
        {
            "TESTING": True,
            "DATABASE": str(tmp_path / "stage_b.sqlite3"),
            "UPLOAD_DIR": str(tmp_path / "uploads"),
            "DRONE_RETURN_DIR": str(tmp_path / "drone_return"),
            "REGISTRY_DIR": str(tmp_path / "registry"),
            "BACKUP_DIR": str(tmp_path / "backups"),
            "RUNTIME_DIR": str(tmp_path / "runtime"),
            "MODEL_AUTOLOAD": False,
            "ANALYSIS_BACKGROUND": False,
        }
    )


def _login(c):
    tok = re.search(
        r'name="csrf_token" value="([^"]+)"', c.get("/login").get_data(as_text=True)
    ).group(1)
    assert (
        c.post(
            "/login", data={"username": "404", "password": "123456", "csrf_token": tok}
        ).status_code
        == 303
    )
    csrf = re.search(
        r'name="csrf-token" content="([^"]+)"', c.get("/").get_data(as_text=True)
    ).group(1)
    return {"X-CSRF-Token": csrf}


def test_stage_b_assets_and_cockpit_severity_field(tmp_path):
    app = _make_app(tmp_path)
    c = app.test_client()
    _login(c)

    html = c.get("/").get_data(as_text=True)
    for token in ("stage-b.css", "stage-b.js", 'id="command-toggle"'):
        assert token in html

    cockpit = c.get("/api/v2/cockpit").get_json()
    assert cockpit["zones"]
    assert "latest_severity" in cockpit["zones"][0]

    stage_b_js = c.get("/static/stage-b.js").get_data(as_text=True)
    assert "const TICK_INTERVAL_MS = 1000;" in stage_b_js
    assert "LIVE 1S" in stage_b_js

    v2_js = c.get("/static/v2.js").get_data(as_text=True)
    assert "每 3 秒自动同步" in v2_js
    assert "暂停自动同步" in v2_js
    assert "每 1 分钟自动同步" not in v2_js
    assert "每 15 秒演示快刷" not in v2_js


def test_agent_37_case_benchmark_passes_100_percent():
    rep = run_benchmark(output_dir=None)
    assert rep["total_cases"] == 40
    assert rep["passed_cases"] == 40, [c for c in rep["cases"] if not c["passed"]]
    assert rep["tool_selection_accuracy"] == 1.0
    assert rep["safety_interception_rate"] == 1.0
    assert rep["registered_tools_covered"] == rep["registered_tools_total"] == 20
    assert rep["unexpected_write_tool_calls"] == 0
    assert rep["wrong_zone_count"] == 0
    assert rep["duplicate_action_cards"] == 0
    assert rep["e2e_latency_p95_ms"] >= 0.0
