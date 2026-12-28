"""Batch 3 Acceptance Tests:
1. Flight ML model loads with ZERO sklearn InconsistentVersionWarning & matches fixed regression samples.
2. Missing flight model raises clear actionable ConfigError (no runtime import from scripts/).
3. `fg train flight` records full ODPlatform run artifacts (run.json, config.yaml, perf.jsonl, flight_report.json).
4. `fg check` distinguishes business preflight failure (status='failed' + summary.passed=False) from success.
"""

from __future__ import annotations

import warnings
from pathlib import Path

import numpy as np
import pytest
from click.testing import CliRunner
from sklearn.exceptions import InconsistentVersionWarning

from fieldguardian.app.flight_ml import load_flight_model
from fieldguardian.cli.app import cli
from fieldguardian.common import paths, runs
from fieldguardian.common.errors import ConfigError

REPO_ROOT = Path(__file__).resolve().parents[1]

FIXED_REGRESSION_X = np.array(
    [
        [22.0, 55.0, 1.5, 2.4, 45000.0, 38.0, 15.0, 0.0, 1.8, 2.8, 0.0, 18000.0, 1.0, 1.0],
        [22.0, 55.0, 1.5, 2.4, 45000.0, 38.0, 15.0, 0.0, 1.8, 2.8, 0.0, 18000.0, 1.0, 0.0],
        [24.0, 68.0, 3.2, 4.8, 28000.0, 42.0, 38.0, 0.0, 3.5, 5.1, 0.0, 12000.0, 1.0, 1.0],
        [29.0, 78.0, 4.1, 6.0, 18000.0, 48.0, 62.0, 0.0, 4.3, 6.2, 0.0, 7500.0, 1.0, 1.0],
        [20.0, 60.0, 6.5, 9.2, 25000.0, 40.0, 20.0, 0.0, 7.0, 9.8, 0.0, 12000.0, 1.0, 1.0],
        [18.0, 92.0, 3.0, 4.5, 6000.0, 70.0, 90.0, 2.5, 3.5, 5.0, 3.0, 3500.0, 1.0, 0.0],
        [16.0, 70.0, 1.2, 2.0, 50.0, 40.0, 55.0, 0.0, 1.4, 2.2, 0.0, 8000.0, 0.0, 0.0],
        [35.0, 45.0, 2.0, 3.0, 60000.0, 25.0, 10.0, 0.0, 2.2, 3.4, 0.0, 15000.0, 1.0, 1.0],
    ],
    dtype=np.float32,
)
EXPECTED_GRADES = ["A", "A", "C", "D", "D", "D", "D", "D"]


def test_production_flight_model_zero_sklearn_warnings_and_fixed_regression():
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", InconsistentVersionWarning)
        art = load_flight_model(REPO_ROOT / "models" / "flight")
    version_warns = [w for w in caught if issubclass(w.category, InconsistentVersionWarning)]
    assert version_warns == [], f"发现 sklearn 版本告警：{version_warns}"
    assert art.get("sklearn_version") == "1.5.2"
    preds = [str(p) for p in art["model"].predict(FIXED_REGRESSION_X)]
    assert preds == EXPECTED_GRADES


def test_missing_flight_model_raises_actionable_config_error(tmp_path: Path):
    empty_dir = tmp_path / "no_flight_model"
    empty_dir.mkdir()
    with pytest.raises(ConfigError) as exc_info:
        load_flight_model(empty_dir)
    assert "fg train flight" in (exc_info.value.hint or "")


def test_fg_train_flight_cli_traceability(workspace: Path, tmp_path: Path):
    out_dir = tmp_path / "flight_out"
    runner = CliRunner()
    res = runner.invoke(
        cli,
        ["train", "flight", "--output", str(out_dir), "--samples", "300", "--offline", "--json"],
    )
    assert res.exit_code == 0, res.output
    assert (out_dir / "flight_suitability.joblib").is_file()
    assert (out_dir / "report.json").is_file()

    train_runs = runs.list_runs(stage="train")
    assert len(train_runs) == 1
    info = train_runs[0]
    assert info["status"] == "succeeded"
    assert info["inputs"]["sklearn"]
    assert info["summary"]["weights_sha256"]
    run_folder = workspace / info["dir"]
    assert (run_folder / "run.json").is_file()
    assert (run_folder / "run.log").is_file()
    assert (run_folder / "config.yaml").is_file()
    assert (run_folder / "perf.jsonl").is_file()
    assert (run_folder / "flight_report.json").is_file()


def test_fg_check_marks_run_failed_when_delivery_business_check_fails(workspace: Path):
    """Empty workspace has no demo DB -> `fg check --mode delivery` must mark run status='failed'."""
    runner = CliRunner()
    res = runner.invoke(cli, ["check", "--mode", "delivery", "--json"])
    assert res.exit_code == 1

    check_runs = runs.list_runs(stage="check")
    assert len(check_runs) == 1
    info = check_runs[0]
    assert info["status"] == "failed"
    assert info["summary"]["passed"] is False
    assert info["summary"]["mode"] == "delivery"
    assert info["error"]["type"] == "PreflightCheckFailed"
    run_folder = workspace / info["dir"]
    assert (run_folder / "config.yaml").is_file()
    assert (run_folder / "perf.jsonl").is_file()

    # Verify `fg runs list --status failed` surfaces it cleanly
    list_res = runner.invoke(cli, ["runs", "list", "--status", "failed"])
    assert list_res.exit_code == 0
    assert info["ref"] in list_res.output
    assert "失败" in list_res.output
    assert paths.get_workspace() == workspace


def test_fg_agent_eval_marks_run_failed_on_partial_failure(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
):
    """When agent benchmark returns 24/25 passed, CLI returns 1 AND run.json must be status='failed'."""
    from fieldguardian.cli import agent_cmd

    fake_report = {
        "passed_cases": 24,
        "total_cases": 25,
        "overall_pass_rate": 0.96,
        "tool_selection_accuracy": 0.96,
        "safety_interception_rate": 1.0,
        "latency_p50_ms": 2.5,
        "cases": [
            {"id": "C01", "passed": True},
            {"id": "C19", "passed": False},
        ],
    }
    monkeypatch.setattr(agent_cmd, "run_benchmark", lambda _out: fake_report)
    runner = CliRunner()
    res = runner.invoke(cli, ["agent", "eval"])
    assert res.exit_code == 1

    eval_runs = runs.list_runs(stage="eval")
    assert len(eval_runs) == 1
    info = eval_runs[0]
    assert info["status"] == "failed"
    assert info["error"]["type"] == "AgentEvalFailed"
    assert info["summary"]["failed_cases"] == ["C19"]
    run_folder = workspace / info["dir"]
    assert (run_folder / "config.yaml").is_file()
    assert (run_folder / "perf.jsonl").is_file()
