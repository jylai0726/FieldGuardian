"""日志配置（ADR 0009）。

业务代码只做两件事，不做任何配置：

    logger = logging.getLogger(__name__)
    logger.info("读取了 %d 个文件", n)

配置只在命令行入口调用一次 setup_logging()：

- 过程信息写标准错误，按级别上色，按 -v / -q 过滤；
- 命令结果用 click.echo 写标准输出，便于重定向与管道处理；
- 运行时通过 add_file_handler() 同时把调试级日志和完整堆栈写进 runs/.../run.log。
"""

import logging
import os
import sys
from pathlib import Path

LOGGER_NAME = "fieldguardian"  # 平台所有模块的日志器都在它下面：fieldguardian.common.paths ……
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"
LOCATION_WIDTH = 26

LEVEL_NAMES = {
    logging.DEBUG: "调试",
    logging.INFO: "信息",
    logging.WARNING: "警告",
    logging.ERROR: "错误",
    logging.CRITICAL: "严重",
}

_COLORS = {
    logging.DEBUG: "\033[90m",
    logging.INFO: "\033[32m",
    logging.WARNING: "\033[1;33m",
    logging.ERROR: "\033[1;31m",
    logging.CRITICAL: "\033[1;97;41m",
}
_DIM, _CYAN, _RESET = "\033[2m", "\033[36m", "\033[0m"


def use_color(stream) -> bool:
    """这个输出流要不要上色（遵循 NO_COLOR / FORCE_COLOR 约定）。"""
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FORCE_COLOR"):
        return True
    return hasattr(stream, "isatty") and stream.isatty()


def _enable_windows_ansi() -> None:
    """让老式 Windows 控制台也能显示颜色。"""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-12)
        mode = ctypes.c_uint32()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            kernel32.SetConsoleMode(handle, mode.value | 0x0004)
    except (AttributeError, OSError):
        pass


class _Formatter(logging.Formatter):
    """日志格式：日期时间 | 级别 | 文件名:行号 | 正文。"""

    def __init__(self, *, color: bool = False, func: bool = False, traceback: bool = True) -> None:
        super().__init__(datefmt=DATE_FORMAT)
        self.color, self.func, self.traceback = color, func, traceback

    def _paint(self, code: str, text: str) -> str:
        return f"{code}{text}{_RESET}" if self.color else text

    def format(self, record: logging.LogRecord) -> str:
        when = self.formatTime(record, self.datefmt)
        level = LEVEL_NAMES.get(record.levelno, record.levelname)
        where = f"{record.filename}:{record.lineno}".ljust(LOCATION_WIDTH)
        if self.func:
            where = f"{record.filename}:{record.lineno} {record.funcName}"
        width = len(when) + 3 + 2 * len(level) + 3 + len(where) + 3
        body = record.getMessage()
        if self.traceback and record.exc_info:
            body += "\n" + self.formatException(record.exc_info)
        body = body.replace("\n", "\n" + " " * width)
        bar = self._paint(_DIM, " | ")
        return (
            self._paint(_DIM, when)
            + bar
            + self._paint(_COLORS.get(record.levelno, ""), level)
            + bar
            + self._paint(_CYAN, where)
            + bar
            + body
        )


class _ThirdPartyFilter(logging.Filter):
    """第三方库的日志只放行警告及以上；平台自己的日志全部放行。"""

    def filter(self, record: logging.LogRecord) -> bool:
        ours = record.name == LOGGER_NAME or record.name.startswith(LOGGER_NAME + ".")
        return ours or record.levelno >= logging.WARNING


def setup_logging(verbosity: int = 0) -> None:
    """配置日志。只在命令行入口调用；重复调用不会让日志打印两遍。

    Args:
        verbosity: -1 只显示警告和错误（-q）；0 显示一般信息（默认）；1 及以上再显示调试信息和堆栈（-v）。
    """
    if verbosity < 0:
        level = logging.WARNING
    elif verbosity == 0:
        level = logging.INFO
    else:
        level = logging.DEBUG

    root = logging.getLogger()
    for handler in list(root.handlers):
        if getattr(handler, "_fg_terminal", False):
            root.removeHandler(handler)

    if sys.stderr is not None:
        color = use_color(sys.stderr)
        if color:
            _enable_windows_ansi()
        terminal = logging.StreamHandler(sys.stderr)
        terminal._fg_terminal = True
        terminal.setLevel(level)
        terminal.setFormatter(_Formatter(color=color, traceback=verbosity > 0))
        terminal.addFilter(_ThirdPartyFilter())
        root.addHandler(terminal)

    root.setLevel(logging.WARNING)
    logging.getLogger(LOGGER_NAME).setLevel(logging.DEBUG)
    logging.captureWarnings(True)


def add_file_handler(path: Path) -> logging.Handler:
    """把全部日志（调试级别，附函数名与堆栈）额外写进 path，返回处理器以便之后移除。"""
    pkg = logging.getLogger(LOGGER_NAME)
    if pkg.level == logging.NOTSET:
        pkg.setLevel(logging.DEBUG)
    handler = logging.FileHandler(path, encoding="utf-8")
    handler.setLevel(logging.DEBUG)
    handler.setFormatter(_Formatter(func=True))
    handler.addFilter(_ThirdPartyFilter())
    logging.getLogger().addHandler(handler)
    return handler


def remove_handler(handler: logging.Handler) -> None:
    """移除并关闭 add_file_handler 返回的处理器。"""
    logging.getLogger().removeHandler(handler)
    handler.close()
