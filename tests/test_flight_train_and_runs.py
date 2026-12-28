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


def test_flight_model_dir_prefers_workspace_over_builtin_and_env_override(
    workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """适飞推理目录解析优先级：FG_FLIGHT_MODEL_DIR > 工作区自训练模型 > 内置只读资源模型。"""
    from fieldguardian.app.flight_ml import ENV_FLIGHT_MODEL_DIR, resolve_flight_model_dir

    monkeypatch.delenv(ENV_FLIGHT_MODEL_DIR, raising=False)
    assert resolve_flight_model_dir(workspace, REPO_ROOT) == (REPO_ROOT / "models" / "flight")

    ws_model_dir = workspace / "models" / "flight"
    ws_model_dir.mkdir(parents=True, exist_ok=True)
    (ws_model_dir / "flight_suitability.joblib").write_bytes(b"stub-model")
    assert resolve_flight_model_dir(workspace, REPO_ROOT) == ws_model_dir.resolve()

    custom_dir = tmp_path / "custom_flight_model"
    custom_dir.mkdir()
    monkeypatch.setenv(ENV_FLIGHT_MODEL_DIR, str(custom_dir))
    assert resolve_flight_model_dir(workspace, REPO_ROOT) == custom_dir.resolve()


@pytest.mark.parametrize(
    "bad_args",
    [
        ["train", "flight", "--samples", "10", "--offline"],
        ["train", "flight", "--samples", "999999", "--offline"],
        ["train", "flight", "--samples", "300", "--seed", "-1", "--offline"],
    ],
)
def test_fg_train_flight_rejects_out_of_range_params(workspace: Path, bad_args: list[str]):
    """超范围训练参数应直接返回 USER_ERROR(1) 和中文提示，且不产生脏运行记录。"""
    from fieldguardian.common.errors import ExitCode

    runner = CliRunner()
    res = runner.invoke(cli, bad_args)
    assert res.exit_code == ExitCode.USER_ERROR, res.output
    assert "超出有效范围" in res.output
    assert runs.list_runs(stage="train") == []


def test_prepare_seed_data_sanitizes_private_records_without_touching_source(tmp_path: Path):
    """seed_data 脱敏脚本只读复制业务库，清理会话/对话/审计/非演示任务，且仅拷贝被引用的演示图。"""
    import contextlib
    import importlib.util
    import sqlite3

    from fieldguardian.app.web import create_app

    src_data = tmp_path / "live_data"
    src_db = src_data / "farmguard.sqlite3"
    src_uploads = src_data / "uploads"
    app = create_app(
        {
            "TESTING": True,
            "DATABASE": str(src_db),
            "UPLOAD_DIR": str(src_uploads),
            "RUNTIME_DIR": str(tmp_path / "runtime"),
            "MODEL_AUTOLOAD": False,
            "ANALYSIS_BACKGROUND": False,
        }
    )
    del app

    (src_uploads / "demo_keep.jpg").write_bytes(b"demo-img")
    (src_uploads / "private_drop.jpg").write_bytes(b"priv-img")
    (src_uploads / "orphan_drop.jpg").write_bytes(b"orphan-img")

    with contextlib.closing(sqlite3.connect(src_db)) as db:
        db.execute(
            "INSERT INTO tasks(id,name,source,import_type,is_demo,created_at) VALUES(1,'演示任务','manual','local',1,'2026-01-01T00:00:00+08:00')"
        )
        db.execute(
            "INSERT INTO tasks(id,name,source,import_type,is_demo,created_at) VALUES(2,'个人测试任务','manual','local',0,'2026-01-01T00:00:00+08:00')"
        )
        db.execute(
            "INSERT INTO photos(id,task_id,filename,storage_key,upload_status,created_at) VALUES(1,1,'a.jpg','demo_keep.jpg','success','2026-01-01T00:00:00+08:00')"
        )
        db.execute(
            "INSERT INTO photos(id,task_id,filename,storage_key,upload_status,created_at) VALUES(2,2,'b.jpg','private_drop.jpg','success','2026-01-01T00:00:00+08:00')"
        )
        db.execute(
            "INSERT INTO auth_sessions(token_hash,username,expires_at) VALUES('tok','404','2099-01-01')"
        )
        db.execute(
            "INSERT INTO agent_sessions(id,username,title,created_at,updated_at) VALUES('s1','404','dev chat','2026-01-01','2026-01-01')"
        )
        db.execute(
            "INSERT INTO agent_messages(session_id,role,content,created_at) VALUES('s1','user','secret','2026-01-01')"
        )
        db.execute(
            "INSERT INTO audit_logs(actor,actor_role,action,resource_type,created_at) VALUES('404','admin','test','api','2026-01-01')"
        )
        db.commit()

    spec = importlib.util.spec_from_file_location(
        "prepare_seed_data", REPO_ROOT / "scripts" / "prepare_seed_data.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    out_dir = tmp_path / "seed_data"
    manifest = mod.prepare_seed_data(src_db, src_uploads, out_dir)
    assert manifest["upload_files_copied"] == 1
    assert (out_dir / "uploads" / "demo_keep.jpg").is_file()
    assert not (out_dir / "uploads" / "private_drop.jpg").exists()
    assert not (out_dir / "uploads" / "orphan_drop.jpg").exists()
    assert manifest["table_counts"]["tasks"] == 1
    assert manifest["table_counts"]["photos"] == 1
    assert manifest["table_counts"]["auth_sessions"] == 0
    assert manifest["table_counts"]["agent_messages"] == 0
    assert manifest["table_counts"]["audit_logs"] == 0

    with contextlib.closing(sqlite3.connect(src_db)) as db:
        assert db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] == 2
        assert db.execute("SELECT COUNT(*) FROM auth_sessions").fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM agent_messages").fetchone()[0] == 1
