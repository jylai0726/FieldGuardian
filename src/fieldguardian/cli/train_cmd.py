"""fg train：可追溯的模型训练入口（接入 start_run / config.yaml / perf.jsonl）。"""

from __future__ import annotations

import json
from pathlib import Path

import click

from fieldguardian.app.flight_train import train_and_save, validate_train_params
from fieldguardian.cli.table import format_table
from fieldguardian.common.paths import get_workspace
from fieldguardian.common.run import start_run


@click.group("train")
def train_group() -> None:
    """训练与导出本地可复现模型（自动记入 runs/_workspace/train/）。"""


@train_group.command("flight")
@click.option(
    "--output",
    "output_dir",
    type=click.Path(path_type=Path),
    default=None,
    help="模型输出目录（默认写入当前工作区 <workspace>/models/flight）。",
)
@click.option("--samples", default=8000, show_default=True, type=int, help="训练总样本数。")
@click.option("--seed", default=20261208, show_default=True, type=int, help="随机种子。")
@click.option(
    "--offline",
    is_flag=True,
    help="禁用联网拉取 Open-Meteo 历史气象（仅使用本地缓存或离线分层采样）。",
)
@click.option("--json", "as_json", is_flag=True, help="以 JSON 输出训练报告。")
def train_flight_cmd(
    output_dir: Path | None, samples: int, seed: int, offline: bool, as_json: bool
) -> int:
    """训练并导出无人机适飞决策集成模型（HGB + MLP v3.0）。"""
    validate_train_params(n_samples=samples, seed=seed)
    ws = get_workspace()
    target = (
        output_dir.expanduser().resolve() if output_dir is not None else (ws / "models" / "flight")
    )
    cfg = {
        "task": "flight_suitability",
        "output_dir": str(target),
        "n_samples": samples,
        "seed": seed,
        "allow_network": not offline,
    }
    with start_run("train", config=cfg, command="fg train flight") as run:
        model_path, report = train_and_save(
            target,
            use_real_weather=True,
            allow_network=not offline,
            n_samples=samples,
            seed=seed,
        )
        run_ref = run.ref

    if as_json:
        click.echo(
            json.dumps(
                {"run_ref": run_ref, "model_path": str(model_path), "report": report},
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        rows = [
            ["运行引用", run_ref],
            ["模型文件", str(model_path)],
            ["scikit-learn", str(report.get("sklearn_version") or "-")],
            ["实测气象条数", str(report.get("real_weather_records") or 0)],
            ["测试准确率", f"{report['test_accuracy'] * 100:.2f}%"],
            ["测试 Macro-F1", f"{report['test_macro_f1']:.4f}"],
            [
                "5 折 CV F1",
                f"{report['cv_5fold_macro_f1_mean']:.4f} ± {report['cv_5fold_macro_f1_std']:.4f}",
            ],
            ["权重 SHA256", str(report.get("weights_sha256") or "")[:16]],
            [
                "推理启用方式",
                "工作区 <workspace>/models/flight 下模型重启后自动优先加载（也可用 FG_FLIGHT_MODEL_DIR 显式指定）",
            ],
        ]
        for line in format_table(["指标项", "值"], rows):
            click.echo(line)
    return 0
