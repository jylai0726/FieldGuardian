"""基础层 fieldguardian.common 单元测试（ADR 0004–0014）。"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from fieldguardian.common import fileio, logs, naming, paths, perf, registry, run, runs
from fieldguardian.common.errors import (
    ConfigError,
    ExitCode,
    FgError,
    FileFormatError,
    InvalidNameError,
    NotRegisteredError,
    RunNotFoundError,
    WorkspaceError,
)


def test_errors_and_exit_codes():
    err = FgError("配置有误", hint="请修正")
    assert err.exit_code == ExitCode.USER_ERROR == 1
    assert err.message == "配置有误"
    assert err.hint == "请修正"
    assert ExitCode.OK == 0 and ExitCode.USAGE == 2 and ExitCode.INTERRUPTED == 130


def test_naming_rules_and_run_id():
    assert naming.check_name("wheat_lesion-01", "数据集名") == "wheat_lesion-01"
    for bad in ("", "Wheat", "-bad", "a/b", "../x", "con", "nul", "com1", "a" * 65):
        with pytest.raises(InvalidNameError):
            naming.check_name(bad)
    rid = naming.new_run_id(datetime(2026, 12, 28, 10, 30, 12))
    assert rid.startswith("20261228-103012-")
    assert naming.is_run_id(rid)
    assert not naming.is_run_id("not-a-run-id")


def test_fileio_json_jsonl_csv_yaml_and_dir(tmp_path: Path):
    jf = tmp_path / "a" / "info.json"
    fileio.write_json(jf, {"path": Path("a/b"), "tags": {"b", "a"}})
    assert fileio.read_json(jf) == {"path": "a/b", "tags": ["a", "b"]}

    bad_jf = tmp_path / "bad.json"
    bad_jf.write_text("{broken", encoding="utf-8")
    with pytest.raises(FileFormatError):
        fileio.read_json(bad_jf)

    jl = tmp_path / "rec.jsonl"
    fileio.append_jsonl(jl, {"n": 1})
    fileio.append_jsonl(jl, {"n": 2})
    assert fileio.read_jsonl(jl) == [{"n": 1}, {"n": 2}]
    assert fileio.write_jsonl(jl, [{"n": 3}]) == 1
    assert fileio.read_jsonl(jl) == [{"n": 3}]

    csv_p = tmp_path / "metrics.csv"
    fileio.append_csv_row(csv_p, {"epoch": 1, "mAP": 0.91})
    assert csv_p.read_bytes().startswith(b"\xef\xbb\xbf")
    assert fileio.read_csv(csv_p) == [{"epoch": "1", "mAP": "0.91"}]
    with pytest.raises(ValueError):
        fileio.append_csv_row(csv_p, {"wrong": 1})

    yp = tmp_path / "cfg.yaml"
    fileio.write_yaml(yp, {"lr": "1e-3", "flag": True, "yes_str": "yes"}, header="自动生成")
    loaded = fileio.read_yaml(yp)
    assert loaded == {"lr": "1e-3", "flag": True, "yes_str": "yes"}

    dup_yp = tmp_path / "dup.yaml"
    dup_yp.write_text("a: 1\na: 2\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        fileio.read_yaml(dup_yp)

    src_f = tmp_path / "src.txt"
    src_f.write_text("hello", encoding="utf-8")
    dst_f = tmp_path / "dst.txt"
    fileio.link_or_copy(src_f, dst_f)
    assert dst_f.read_text(encoding="utf-8") == "hello"

    old_d = tmp_path / "out"
    old_d.mkdir()
    (old_d / "old.txt").write_text("old", encoding="utf-8")
    new_d = tmp_path / ".out.tmp"
    new_d.mkdir()
    (new_d / "new.txt").write_text("new", encoding="utf-8")
    fileio.replace_dir(new_d, old_d)
    assert (old_d / "new.txt").is_file() and not (old_d / "old.txt").exists()


def test_paths_workspace_and_protected(workspace: Path, monkeypatch: pytest.MonkeyPatch):
    assert paths.get_workspace() == workspace
    assert paths.is_active_workspace(workspace)
    assert paths.is_protected(workspace)
    assert paths.is_protected(workspace / paths.MARKER)
    assert paths.is_protected(workspace / ".fg")
    assert paths.is_protected(workspace / "configs")
    assert paths.is_protected(workspace / "data" / "raw")
    assert paths.is_protected(workspace / "data" / "farmguard.sqlite3")
    assert paths.is_protected(workspace / "data" / "uploads")
    assert paths.is_protected(workspace / "models")
    assert not paths.is_protected(workspace / "runs" / "wheat")
    assert not paths.is_protected(workspace / "data" / "processed" / "wheat")

    with pytest.raises(ConfigError):
        paths.raw_source_dir("../escape")

    bad_home = workspace.parent / "missing_ws"
    bad_home.mkdir()
    monkeypatch.setenv(paths.ENV_HOME, str(bad_home))
    paths.clear_cache()
    with pytest.raises(WorkspaceError):
        paths.get_workspace()


def test_run_lifecycle_perf_and_queries(workspace: Path):
    logs.setup_logging(0)
    with run.start_run("data", dataset="wheat", config={"epochs": 10}, command="fg test") as r:
        assert run.current_run() is r
        r.add_input("dataset", "wheat@abc")
        with perf.timer("step_a") as t:
            assert t.name == "step_a"
        r.summary["count"] = 5

    assert run.current_run() is None
    items = runs.list_runs(dataset="wheat", stage="data", status="succeeded")
    assert len(items) == 1
    info = items[0]
    assert info["summary"]["count"] == 5
    assert "step_a" in info["summary"]["perf"]
    assert runs.find_run(info["run_id"])["ref"] == info["ref"]
    assert runs.find_run(info["run_id"][:15])["ref"] == info["ref"]
    with pytest.raises(RunNotFoundError):
        runs.find_run("99999999-000000-0000")

    stats = perf.benchmark(lambda: sum(range(10)), repeat=5, warmup=1)
    assert stats["repeat"] == 5 and stats["min_s"] <= stats["max_s"]
    assert perf.format_seconds(0.0005).endswith("µs")
    assert perf.format_seconds(0.05).endswith("ms")


def test_registry_register_get_and_fuzzy_hint():
    reg = registry.Registry("演示工具")

    @reg.register("alpha", description="工具 A")
    def fn_a(x: int) -> int:
        return x + 1

    assert reg.get("alpha")(2) == 3
    assert "alpha" in reg and len(reg) == 1 and reg.names() == ["alpha"]
    with pytest.raises(NotRegisteredError) as exc_info:
        reg.get("alpah")
    assert "alpha" in (exc_info.value.hint or "")
