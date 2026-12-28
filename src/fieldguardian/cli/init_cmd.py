"""fg init：创建或补齐工作区。"""

from pathlib import Path

import click

from fieldguardian.common.paths import ENV_HOME, init_workspace, is_active_workspace
from fieldguardian.common.run import start_run


@click.command("init")
@click.argument("directory", required=False, type=click.Path(file_okay=False, path_type=Path))
def init_cmd(directory: Path | None) -> None:
    """在 DIRECTORY 创建或补齐工作区。

    不写 DIRECTORY 时，依次使用环境变量 FG_HOME、当前目录。已存在的内容不会被修改。
    """
    root, created = init_workspace(directory)
    if created:
        click.echo(f"工作区：{root}")
        for item in created:
            click.echo(f"  新建 {item}")
    else:
        click.echo(f"工作区已完整，无需改动：{root}")
    if not is_active_workspace(root):
        click.echo(f"提示：平台不会自动找到这个工作区，请设置环境变量 {ENV_HOME}={root}", err=True)
        return
    with start_run("init", command="fg init") as run:
        run.summary["created"] = created
