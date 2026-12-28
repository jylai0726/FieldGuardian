"""fg check：工作区、运行依赖、视觉模型与桌面环境一键体检。"""

import json

import click

from fieldguardian.app.desktop_runtime import preflight_check
from fieldguardian.cli.table import format_table
from fieldguardian.common.paths import get_workspace
from fieldguardian.common.perf import timer
from fieldguardian.common.run import start_run


@click.command("check")
@click.option(
    "--mode",
    type=click.Choice(["source", "delivery"]),
    default="delivery",
    show_default=True,
    help="检查模式：source 仅验源码环境与内置模型（适合干净仓库与 CI）；delivery 额外校验演示库与数据集目录。",
)
@click.option("--json", "as_json", is_flag=True, help="以 JSON 输出完整自检报告。")
def check_cmd(mode: str, as_json: bool) -> int:
    """执行工作区与本地运行环境自检，并记入 runs/_workspace/check/。"""
    root = get_workspace()
    with start_run("check", config={"mode": mode}, command=f"fg check --mode {mode}") as run:
        with timer("preflight"):
            report = preflight_check(root, mode=mode)
        failed_items = [
            str(c.get("item") or "") for c in (report.get("checks") or []) if not c.get("ok")
        ]
        run.summary["mode"] = mode
        run.summary["passed"] = bool(report["passed"])
        run.summary["check_count"] = len(report.get("checks") or [])
        run.summary["failed_items"] = failed_items
        if not report["passed"]:
            run.mark_failed(
                f"{mode} 自检未通过（{len(failed_items)} 项缺失：{', '.join(failed_items[:5])}）",
                error_type="PreflightCheckFailed",
            )
    if as_json:
        click.echo(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        rows = [
            [
                str(c.get("item") or ""),
                "通过" if c.get("ok") else "缺失",
                str(c.get("detail") or c.get("backend") or c.get("error") or ""),
            ]
            for c in (report.get("checks") or [])
        ]
        for line in format_table(["检查项", "状态", "说明"], rows):
            click.echo(line)
        status = "全部通过" if report["passed"] else "存在异常"
        click.echo(f"体检结论（{mode}）：{status}（工作区：{root}）")
    return 0 if report["passed"] else 1
