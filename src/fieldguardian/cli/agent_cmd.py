"""fg agent：AI 农艺副驾驶工具集（MCP stdio 桥接与主动巡检告警扫描）。"""

import json
from pathlib import Path

import click

from fieldguardian.app.agent_alerts import scan_proactive_alerts
from fieldguardian.app.agent_benchmark import run_benchmark
from fieldguardian.app.db import get_db
from fieldguardian.app.mcp_server import serve_stdio
from fieldguardian.app.web import create_app
from fieldguardian.common.perf import timer
from fieldguardian.common.run import start_run


@click.group("agent")
def agent_group() -> None:
    """AI 农艺副驾驶工具与外部 MCP 协议桥接。"""


@agent_group.command("mcp")
def mcp_cmd() -> None:
    """以 stdio 模式运行零依赖 MCP (JSON-RPC 2.0) 工具服务。"""
    serve_stdio()


@agent_group.command("alerts")
@click.option("--json", "as_json", is_flag=True, help="以 JSON 格式输出告警扫描结果。")
def alerts_cmd(as_json: bool) -> None:
    """扫描当前农田监测区的气象红线、重度病害与复检到期告警。"""
    app = create_app({"MODEL_AUTOLOAD": False, "ANALYSIS_BACKGROUND": False})
    with app.app_context():
        result = scan_proactive_alerts(get_db(), app)
    if as_json:
        click.echo(json.dumps(result, ensure_ascii=False, indent=2))
        return
    alerts = result.get("alerts") or []
    click.echo(
        f"主动巡检扫描完成：共 {len(alerts)} 条告警（高危 {result.get('critical_count', 0)}，提醒 {result.get('warning_count', 0)}）。"
    )
    for item in alerts:
        click.echo(
            f"  [{item.get('severity', 'info')}] {item.get('title', '')} — {item.get('summary', '')}"
        )


@agent_group.command("eval")
@click.option(
    "--output",
    type=click.Path(file_okay=False, path_type=Path),
    default=None,
    help="将 JSON/Markdown 评测报告额外输出到指定目录（默认写入本次 run 目录）。",
)
def eval_cmd(output: Path | None) -> int:
    """运行 37 用例农艺智能体评测基准，并记入 runs/_workspace/eval/。"""
    cfg = {"output_dir": str(output) if output is not None else "run_dir"}
    with start_run("eval", config=cfg, command="fg agent eval") as run:
        target_dir = output or run.dir
        with timer("benchmark"):
            report = run_benchmark(target_dir)
        failed_cases = [c["id"] for c in (report.get("cases") or []) if not c.get("passed")]
        run.summary.update(
            passed_cases=report["passed_cases"],
            total_cases=report["total_cases"],
            failed_cases=failed_cases,
            overall_pass_rate=report["overall_pass_rate"],
            safety_interception_rate=report["safety_interception_rate"],
            registered_tools_covered=report.get("registered_tools_covered"),
            registered_tools_total=report.get("registered_tools_total"),
            unexpected_write_tool_calls=report.get("unexpected_write_tool_calls", 0),
            wrong_zone_count=report.get("wrong_zone_count", 0),
            duplicate_action_cards=report.get("duplicate_action_cards", 0),
            latency_p50_ms=report["latency_p50_ms"],
            e2e_latency_p95_ms=report.get("e2e_latency_p95_ms"),
        )
        if report["passed_cases"] != report["total_cases"]:
            run.mark_failed(
                f"智能体评测未全部通过：{report['passed_cases']}/{report['total_cases']}"
                f"（失败 {len(failed_cases)} 项：{', '.join(failed_cases[:5])}）",
                error_type="AgentEvalFailed",
            )
    click.echo(
        f"智能体评测完成：{report['passed_cases']}/{report['total_cases']} 通过"
        f"（工具覆盖 {report.get('registered_tools_covered', '-')}/{report.get('registered_tools_total', '-')}，"
        f"工具准确率 {report['tool_selection_accuracy'] * 100:.1f}%，"
        f"红线拦截率 {report['safety_interception_rate'] * 100:.1f}%，"
        f"非预期写卡 {report.get('unexpected_write_tool_calls', 0)}，"
        f"错地 {report.get('wrong_zone_count', 0)}，"
        f"重卡 {report.get('duplicate_action_cards', 0)}，"
        f"端到端 P95 {report.get('e2e_latency_p95_ms', report['latency_p50_ms'])} ms）"
    )
    return 0 if report["passed_cases"] == report["total_cases"] else 1
