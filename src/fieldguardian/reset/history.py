"""操作历史：维护工作区的每一次操作，都往 .fg/history.jsonl 追加一行（ADR 0012）。"""

import getpass
from datetime import datetime
from typing import Any

from fieldguardian.common.fileio import append_jsonl
from fieldguardian.common.paths import history_file


def record(action: str, **fields: Any) -> None:
    """往操作历史追加一行：什么时间、谁、做了什么。"""
    append_jsonl(history_file(), {"time": timestamp(), "user": _user(), "action": action, **fields})


def timestamp() -> str:
    """带时区的当前时间，精确到秒，例如 2026-12-28T10:30:12+08:00。"""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _user() -> str:
    """当前操作系统的用户名；取不到时记为 "unknown"。"""
    try:
        return getpass.getuser()
    except (OSError, KeyError):
        return "unknown"
