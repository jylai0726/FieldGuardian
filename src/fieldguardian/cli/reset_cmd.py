"""fg reset：清理工作区里的生成物（ADR 0012）。"""

import click

from fieldguardian.cli.table import human_size
from fieldguardian.reset.clean import move_to_trash
from fieldguardian.reset.plan import Plan, build_plan, describe_scope


def _plan_lines(plan: Plan) -> list[str]:
    """计划的每一项一行：路径、文件数、大小，三列对齐。"""
    width = max(len(item.rel) for item in plan.items)
    return [
        f"  {item.rel:<{width}}  {item.files:>8,} 个文件  {human_size(item.size):>9}"
        for item in plan.items
    ]


def _total(plan: Plan) -> str:
    """合计一行。"""
    return f"共 {len(plan.items)} 项，{plan.files:,} 个文件，{human_size(plan.size)}。"


def _command(dataset: str | None, all_areas: bool) -> str:
    """这次执行对应的完整命令，写进清单和操作历史。"""
    scope = "--all" if all_areas else f"--dataset {dataset}"
    return f"fg reset {scope} --yes"


@click.command("reset")
@click.option("--dataset", metavar="名称", help="只清理这个数据集的生成物。")
@click.option(
    "--all", "all_areas", is_flag=True, help="清理全部生成区，工作区回到刚初始化时的样子。"
)
@click.option("--yes", is_flag=True, help="确认执行：把列出的内容移入回收区。")
def reset_cmd(dataset: str | None, all_areas: bool, yes: bool) -> None:
    """清理工作区里的生成物。默认 dry-run：只列出将要处理的内容；加 --yes 才执行。"""
    if (dataset is not None) == all_areas:
        raise click.UsageError("请指定 --dataset 名称 或 --all，二者选一")
    plan = build_plan(dataset=dataset, all_areas=all_areas)
    if not plan.items:
        click.echo(f"没有需要清理的内容（范围：{describe_scope(plan.scope)}）。")
        return
    if not yes:
        click.echo(f"dry-run（演练模式，没有改动任何文件），范围：{describe_scope(plan.scope)}")
        for line in _plan_lines(plan):
            click.echo(line)
        click.echo(_total(plan))
        click.echo("确认无误后加 --yes 执行：内容会移入回收区，可以用 fg trash restore 恢复。")
        return
    batch = move_to_trash(plan, command=_command(dataset, all_areas))
    click.echo(f"已移入回收区，编号 {batch.id}：")
    for line in _plan_lines(plan):
        click.echo(line)
    click.echo(_total(plan))
    click.echo(f"需要恢复时执行：fg trash restore {batch.id}")
