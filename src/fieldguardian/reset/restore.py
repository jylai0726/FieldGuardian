"""恢复：把回收区里的一批放回原处，与原位置的新内容合并，同名的不覆盖（ADR 0012）。"""

import logging
from dataclasses import dataclass
from pathlib import Path

from fieldguardian.common.paths import get_workspace, protected_reason
from fieldguardian.reset import history, trash
from fieldguardian.reset.errors import ProtectedPathError

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RestoreResult:
    """一次恢复的结果。"""

    batch_id: str
    restored: list[str]
    merged: list[str]
    conflicts: list[str]


def restore(key: str, *, command: str) -> RestoreResult:
    """把回收区里的一批放回原处，绝不覆盖原位置已有的同名文件。"""
    batch = trash.find_batch(key)
    root = get_workspace()
    for item in batch.items:
        reason = protected_reason(root / item["rel"])
        if reason is not None:
            raise ProtectedPathError(
                f"清单里的原位置 {item['rel']} 受保护：{reason}",
                hint=f"检查 .fg/trash/{batch.id}/{trash.MANIFEST} 是否被改坏；这次没有恢复任何内容",
            )

    restored: list[str] = []
    merged: list[str] = []
    conflicts: list[str] = []
    for item in batch.items:
        stored = batch.stored(item["rel"])
        if not stored.exists(follow_symlinks=False):
            continue
        before = len(conflicts)
        _merge_back(stored, root / item["rel"], root, conflicts)
        if len(conflicts) == before:
            batch.mark(item["rel"], trash.ItemState.RESTORED)
            restored.append(item["rel"])
            logger.info("已放回：%s", item["rel"])
        else:
            batch.mark(item["rel"], trash.ItemState.CONFLICT)
            merged.append(item["rel"])

    if conflicts:
        batch.set_status(trash.BatchStatus.PARTIAL)
        batch.save()
    else:
        batch.discard()
    history.record(
        "restore",
        command=command,
        trash_id=batch.id,
        restored=len(restored),
        conflicts=len(conflicts),
        result="partial" if conflicts else "ok",
    )
    return RestoreResult(batch_id=batch.id, restored=restored, merged=merged, conflicts=conflicts)


def _merge_back(stored: Path, target: Path, root: Path, conflicts: list[str]) -> None:
    """把回收区里的 stored 放回 target，绝不覆盖 target 已有的内容。"""
    if not target.exists(follow_symlinks=False):
        target.parent.mkdir(parents=True, exist_ok=True)
        trash.move_entry(stored, target)
        return
    if _real_dir(stored) and _real_dir(target):
        for child in sorted(stored.iterdir()):
            _merge_back(child, target / child.name, root, conflicts)
        if not any(stored.iterdir()):
            stored.rmdir()
        return
    conflicts.append(target.relative_to(root).as_posix())


def _real_dir(path: Path) -> bool:
    """是真正的目录，而不是指向目录的软链接。"""
    return path.is_dir() and not path.is_symlink()
