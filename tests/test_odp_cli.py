"""统一命令行 fg CLI 端到端测试（ADR 0003、ADR 0004）。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from click.testing import CliRunner

from fieldguardian import __version__
from fieldguardian.cli.app import cli
from fieldguardian.cli.table import display_width, format_table, human_size
from fieldguardian.common import paths


def test_table_and_human_size_formatting():
    assert display_width("wheat") == 5
    assert display_width("小麦") == 4
    lines = format_table(["名称", "数量"], [["wheat", "10"], ["小麦", "2"]])
    assert len(lines) == 3
    assert human_size(512) == "512 B"
    assert human_size(1536) == "1.5 KB"


def test_cli_version_help_init_runs_reset_trash_and_errors(tmp_path: Path, monkeypatch):
    runner = CliRunner()

    r_ver = runner.invoke(cli, ["--version"])
    assert r_ver.exit_code == 0
    assert f"fg {__version__}" in r_ver.output

    r_help = runner.invoke(cli, ["--help"])
    assert r_help.exit_code == 0
    for cmd in ("init", "runs", "reset", "trash", "data", "serve", "desktop", "agent", "check"):
        assert cmd in r_help.output

    # 在隔离工作区执行 init -> runs list -> runs show -> reset dry-run -> reset --yes -> trash list -> restore
    ws = tmp_path / "cli_ws"
    monkeypatch.setenv(paths.ENV_HOME, str(ws))
    paths.clear_cache()

    r_init = runner.invoke(cli, ["init", str(ws)])
    assert r_init.exit_code == 0, r_init.output
    assert (ws / paths.MARKER).is_file()

    r_list = runner.invoke(cli, ["runs", "list", "--json"])
    assert r_list.exit_code == 0, r_list.output
    run_items = json.loads(r_list.output)
    assert len(run_items) == 1
    run_id = run_items[0]["run_id"]

    r_show = runner.invoke(cli, ["runs", "show", run_id[:15]])
    assert r_show.exit_code == 0
    assert run_id in r_show.output

    # dry-run 不删 runs
    r_dry = runner.invoke(cli, ["reset", "--all"])
    assert r_dry.exit_code == 0
    assert "dry-run" in r_dry.output
    assert (ws / "runs" / "_workspace").is_dir()

    # --yes 移入回收区
    r_yes = runner.invoke(cli, ["reset", "--all", "--yes"])
    assert r_yes.exit_code == 0
    assert "已移入回收区" in r_yes.output
    assert not (ws / "runs" / "_workspace").exists()

    # trash list + restore
    r_tlist = runner.invoke(cli, ["trash", "list"])
    assert r_tlist.exit_code == 0
    assert "已移入" in r_tlist.output

    batch_id = next((ws / ".fg" / "trash").iterdir()).name
    r_restore = runner.invoke(cli, ["trash", "restore", batch_id[:15]])
    assert r_restore.exit_code == 0
    assert (ws / "runs" / "_workspace").is_dir()

    # 错误码契约：FgError -> 1，Click 用法错误 -> 2
    r_not_found = runner.invoke(cli, ["runs", "show", "not-exist-id"])
    assert r_not_found.exit_code == 1
    assert "错误：" in r_not_found.output

    r_usage = runner.invoke(cli, ["reset"])
    assert r_usage.exit_code == 2

    paths.clear_cache()


def test_cli_check_survives_cp1252_stdout():
    """回归验证：GitHub Actions windows-latest 默认 cp1252 管道下 fg check 中文输出不报 UnicodeEncodeError。"""
    env = dict(os.environ)
    env["PYTHONUTF8"] = "0"
    env["PYTHONIOENCODING"] = "cp1252"
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "from fieldguardian.cli.app import cli; cli(['check', '--mode', 'source'])",
        ],
        env=env,
        capture_output=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr.decode("utf-8", errors="replace")
    stdout_text = proc.stdout.decode("utf-8", errors="replace")
    assert "体检结论（source）" in stdout_text
