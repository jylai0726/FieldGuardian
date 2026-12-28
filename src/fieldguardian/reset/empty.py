"""清空回收区：永久删除较早的批次。整个清理模块里，只有这里真正删除用户的内容（ADR 0012）。"""

import logging
import shutil
import stat
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

from fieldguardian.common.paths import trash_dir
from fieldguardian.reset import history, trash
from fieldguardian.reset.errors import TrashError

logger = logging.getLogger(__name__)

DELETING = ".deleting"


def plan_empty(older_than_days: float, *, now: datetime | None = None) -> list[trash.TrashBatch]:
    """列出清空回收区时将被永久删除的批次，不改动任何文件。"""
    if older_than_days < 0:
        raise ValueError("天数不能为负")
    cutoff = (now or datetime.now().astimezone()) - timedelta(days=older_than_days)
    return [b for b in trash.list_trash() if datetime.fromisoformat(b.created_at) <= cutoff]


def empty_trash(batches: list[trash.TrashBatch], *, command: str) -> int:
    """永久删除这些批次，返回释放的字节数。删除之后不能恢复。"""
    freed = 0
    for batch in batches:
        doomed = batch.dir.with_name(batch.dir.name + DELETING)
        batch.dir.replace(doomed)
        _delete_tree(doomed)
        freed += batch.size
        logger.info("已永久删除：%s", batch.id)
    for leftover in sorted(trash_dir().glob(f"*{DELETING}")):
        _delete_tree(leftover)
        logger.info("已删除上次没删完的残留：%s", leftover.name)
    history.record(
        "empty",
        command=command,
        trash_ids=[b.id for b in batches],
        size=freed,
        result="ok",
    )
    return freed


def _delete_tree(folder: Path) -> None:
    """删除整个目录；只读的文件和目录先改成可写再删。"""
    try:
        shutil.rmtree(folder, onexc=_make_writable_and_retry)
    except OSError as exc:
        raise TrashError(
            f"删除 {folder.name} 时出错：{exc}",
            hint="可能有程序正在使用其中的文件，关闭后再执行一次清空，没删完的部分会一并删除",
        ) from exc


def _make_writable_and_retry(
    function: Callable[[str], object], path: str, exc: BaseException
) -> None:
    """shutil.rmtree 删除失败时调用：去掉只读属性后再试一次。"""
    if not isinstance(exc, PermissionError):
        raise exc
    target = Path(path)
    for item in (target.parent, target):
        if not item.is_symlink():
            item.chmod(item.stat().st_mode | stat.S_IWUSR)
    function(path)
