"""fg data：管理数据集（配置初稿与 VOC/YOLO/COCO/LabelMe 统一格式转换，ADR 0013）。"""

import click

from fieldguardian.common.paths import get_workspace
from fieldguardian.common.run import start_run
from fieldguardian.data.convert.service import convert_dataset, new_dataset_config
from fieldguardian.data.core.config import load_dataset_config

STATUS_TEXT = {"labeled": "已标注", "no_objects": "无目标", "unlabeled": "未标注"}


def _rel(path) -> str:
    """相对工作区的路径。"""
    return path.relative_to(get_workspace()).as_posix()


@click.group("data")
def data_group() -> None:
    """管理数据集：生成配置、读取、转换格式。"""


@data_group.command("new")
@click.argument("name", metavar="数据集")
@click.option(
    "--format",
    "fmt",
    required=True,
    metavar="格式",
    help="原始数据的格式，例如 voc、coco、yolo、labelme。",
)
@click.option(
    "--source",
    default=None,
    metavar="目录",
    help="原始数据目录，相对 data/raw/；不写时与数据集同名。",
)
def new_cmd(name: str, fmt: str, source: str | None) -> None:
    """为数据集生成一份配置初稿；已有的文件不覆盖。"""
    result = new_dataset_config(name, fmt, source=source)
    if not result.created:
        click.echo(f"配置已存在，没有改动：{_rel(result.path)}")
        return
    click.echo(f"已生成配置初稿：{_rel(result.path)}")
    if result.classes:
        click.echo(
            f"  从原始数据统计出 {len(result.classes)} 个类别：{'、'.join(result.classes)}（顺序就是编号，请确认）"
        )
    else:
        click.echo(
            f"  还没有统计出类别：把数据放进 data/raw/{source or name}/（里面怎么摆都可以），"
            "删掉这份初稿，再执行一次"
        )


@data_group.command("convert")
@click.argument("name", metavar="数据集")
@click.option(
    "--to", "target", required=True, metavar="格式", help="目标格式，例如 yolo、coco、voc。"
)
def convert_cmd(name: str, target: str) -> None:
    """把数据集读成统一表示，写出样本清单和目标格式。"""
    cfg = load_dataset_config(name)
    with start_run("data", dataset=name, command=f"fg data convert {name} --to {target}") as run:
        result = convert_dataset(cfg, target)
        run.summary.update(
            action="convert",
            target=target,
            samples=result.samples,
            statuses=result.statuses,
            classes=result.classes,
        )
    statuses = "，".join(f"{STATUS_TEXT[k]} {v}" for k, v in result.statuses.items())
    objects = sum(result.classes.values())
    classes = "，".join(f"{k} {v}" for k, v in result.classes.items()) or "无"
    click.echo(f"已转换数据集 {name}：{result.source_format} → {result.target_format}")
    click.echo(f"  样本 {result.samples} 张：{statuses}")
    click.echo(f"  目标 {objects} 个：{classes}")
    click.echo(f"  样本清单：{_rel(result.manifest)}")
    click.echo(f"  输出目录：{_rel(result.output)}/")
    for note in result.notes:
        click.echo(f"注意：{note}")
