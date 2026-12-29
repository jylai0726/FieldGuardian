"""根命令 fg。

命令行只负责三件事：解析参数、调用功能、输出结果（ADR 0003）。业务逻辑写在各自的模块里。

错误与退出码在这里统一处理（ADR 0004）：
- FgError：只显示“错误：……”和“提示：……”，退出码 1；
- 命令用法错误：由 click 显示用法说明，退出码 2；
- Ctrl+C：退出码 130；
- 其他异常是程序缺陷，原样抛出，保留完整堆栈。
"""

import contextlib
import importlib
import sys

import click

from fieldguardian import __version__
from fieldguardian.common.errors import ExitCode, FgError
from fieldguardian.common.logs import setup_logging

# 子命令登记表：命令名 -> "模块:对象"（按需导入，启动快且故障隔离）
LAZY_COMMANDS: dict[str, str] = {
    "init": "fieldguardian.cli.init_cmd:init_cmd",
    "runs": "fieldguardian.cli.runs_cmd:runs",
    "reset": "fieldguardian.cli.reset_cmd:reset_cmd",
    "trash": "fieldguardian.cli.trash_cmd:trash_group",
    "data": "fieldguardian.cli.data_cmd:data_group",
    "serve": "fieldguardian.cli.serve_cmd:serve_cmd",
    "desktop": "fieldguardian.cli.desktop_cmd:desktop_cmd",
    "agent": "fieldguardian.cli.agent_cmd:agent_group",
    "train": "fieldguardian.cli.train_cmd:train_group",
    "check": "fieldguardian.cli.check_cmd:check_cmd",
}


def _ensure_utf8_stdio() -> None:
    """在非 UTF-8 控制台或 CI 管道（如 Windows cp1252）下安全切到 UTF-8，避免中文输出报 UnicodeEncodeError。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if not callable(reconfigure):
            continue
        encoding = (getattr(stream, "encoding", "") or "").lower().replace("_", "-")
        if encoding != "utf-8":
            with contextlib.suppress(Exception):
                reconfigure(encoding="utf-8", errors="replace")


class FgGroup(click.Group):
    """fg 的命令组：按需导入子命令，统一处理错误和退出码。"""

    def list_commands(self, ctx: click.Context) -> list[str]:
        """列出全部子命令：直接注册的，加上登记表里的。"""
        return sorted({*super().list_commands(ctx), *LAZY_COMMANDS})

    def get_command(self, ctx: click.Context, name: str) -> click.Command | None:
        """按名字取子命令；登记表里的子命令在这里才真正导入。"""
        command = super().get_command(ctx, name)
        if command is not None or name not in LAZY_COMMANDS:
            return command
        module_name, attr = LAZY_COMMANDS[name].split(":")
        try:
            return getattr(importlib.import_module(module_name), attr)
        except Exception as exc:
            return _broken_command(name, exc)

    def main(self, *args, **kwargs):
        """运行命令，并把各类错误转换成统一的输出和退出码。"""
        kwargs.pop("standalone_mode", None)
        _ensure_utf8_stdio()
        try:
            result = super().main(*args, standalone_mode=False, **kwargs)
        except FgError as exc:
            show_error(exc)
            sys.exit(exc.exit_code)
        except click.ClickException as exc:
            exc.show()
            sys.exit(exc.exit_code)
        except click.Abort:
            click.echo("已中断", err=True)
            sys.exit(ExitCode.INTERRUPTED)
        sys.exit(result if isinstance(result, int) else ExitCode.OK)


def _broken_command(name: str, exc: Exception) -> click.Command:
    """子命令导入失败时的替身：列表里照常显示，执行时报告原因。"""

    @click.command(name=name, help=f"（不可用：{exc}）")
    def broken() -> None:
        raise FgError(
            f"子命令 {name} 加载失败：{exc}", hint="这是程序缺陷，请把这条信息反馈给开发者"
        )

    return broken


def show_error(exc: FgError) -> None:
    """把用户能处理的错误写到标准错误：一行说明，一行提示。"""
    click.echo(click.style("错误：", fg="red", bold=True) + exc.message, err=True)
    if exc.hint:
        click.echo(click.style("提示：", fg="cyan") + exc.hint, err=True)


@click.group(cls=FgGroup, context_settings={"help_option_names": ["-h", "--help"]})
@click.version_option(
    __version__, "-V", "--version", prog_name="fg", message="%(prog)s %(version)s"
)
@click.option("-v", "--verbose", count=True, help="显示更多过程信息（可叠加，如 -vv）。")
@click.option("-q", "--quiet", is_flag=True, help="只显示警告和错误。")
def cli(verbose: int, quiet: bool) -> None:
    """FieldGuardian（农田卫士）统一命令行工具。"""
    setup_logging(-1 if quiet else verbose)
