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


def test_agent_25_case_benchmark_passes_100_percent():
    rep = run_benchmark(output_dir=None)
    assert rep["total_cases"] == 25
    assert rep["passed_cases"] == 25
    assert rep["tool_selection_accuracy"] == 1.0
    assert rep["safety_interception_rate"] == 1.0
