"""回收区：一次清理移进来的全部内容（一批），以及描述这一批的清单（ADR 0012）。

一次清理在回收区里占一个以编号命名的目录：

    .fg/trash/<编号>/
    ├── manifest.json        清单：每一项原来在哪、移到了哪一步
    └── files/               移进来的内容，保持原来的相对路径，例如 files/runs/wheat/
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

from fieldguardian.common.errors import FgError, FileFormatError
from fieldguardian.common.fileio import read_json, write_json
from fieldguardian.common.naming import is_run_id, new_run_id
from fieldguardian.common.paths import trash_dir
from fieldguardian.reset.history import timestamp
from fieldguardian.reset.plan import Plan

logger = logging.getLogger(__name__)

MANIFEST = "manifest.json"
FILES = "files"


class TrashNotFoundError(FgError):
    """按编号找不到回收区里的批次，或者编号前缀匹配到了多批。"""


class BatchStatus(StrEnum):
    """一批的状态，记在清单的 status 里。"""

    MOVING = "moving"
    DONE = "done"
    PARTIAL = "partial"


class ItemState(StrEnum):
    """清单里每一项的状态，记在 state 里。"""

    PENDING = "pending"
    MOVED = "moved"
    RESTORED = "restored"
    CONFLICT = "conflict"


@dataclass
class TrashBatch:
    """回收区里的一批：一次清理移进来的全部内容。"""

    id: str
    dir: Path
    info: dict[str, Any]

    @property
    def status(self) -> str:
        """清单状态："moving"、"done" 或 "partial"。"""
        return self.info["status"]

    @property
    def items(self) -> list[dict[str, Any]]:
        """清单里的各项：area、rel、files、size、state。"""
        return self.info["items"]

    @property
    def created_at(self) -> str:
        """清理的时间。"""
        return self.info["created_at"]

    @property
    def scope(self) -> str:
        """清理范围，"dataset:<名称>" 或 "all"。"""
        return self.info["scope"]

    @property
    def files(self) -> int:
        """这一批的文件数。"""
        return sum(item["files"] for item in self.items)

    @property
    def size(self) -> int:
        """这一批的字节数。"""
        return sum(item["size"] for item in self.items)

    def stored(self, rel: str) -> Path:
        """某一项在回收区里的位置：<这一批>/files/<原来的相对路径>。"""
        return self.dir / FILES / rel

    def mark(self, rel: str, state: ItemState) -> None:
        """把清单里 rel 这一项的状态改为 state。"""
        for item in self.items:
            if item["rel"] == rel:
                item["state"] = state
                return
        raise KeyError(rel)

    def set_status(self, status: BatchStatus) -> None:
        """把这一批的状态改为 status。"""
        self.info["status"] = status

    def save(self) -> None:
        """把清单写回磁盘（原子写入）。"""
        write_json(self.dir / MANIFEST, self.info)

    def discard(self) -> None:
        """内容都已放回原处之后，自下而上删掉这一批剩下的空目录和清单。"""
        for folder, _dirs, _files in (self.dir / FILES).walk(top_down=False):
            folder.rmdir()
        (self.dir / MANIFEST).unlink()
        self.dir.rmdir()


def create_batch(plan: Plan, *, command: str) -> TrashBatch:
    """为一次清理在回收区里建一批，并先把清单写到磁盘。"""
    batch_id = new_run_id()
    batch = TrashBatch(
        id=batch_id,
        dir=trash_dir() / batch_id,
        info={
            "id": batch_id,
            "command": command,
            "scope": plan.scope,
            "created_at": timestamp(),
            "status": BatchStatus.MOVING,
            "items": [
                {
                    "area": i.area,
                    "rel": i.rel,
                    "files": i.files,
                    "size": i.size,
                    "state": ItemState.PENDING,
                }
                for i in plan.items
            ],
        },
    )
    batch.dir.mkdir(parents=True)
    batch.save()
    return batch


def list_trash() -> list[TrashBatch]:
    """列出回收区里的每一批，新的在前。"""
    folder = trash_dir()
    if not folder.is_dir():
        return []
    batches: list[TrashBatch] = []
    for entry in sorted(folder.iterdir(), reverse=True):
        if not entry.is_dir() or not is_run_id(entry.name):
            continue
        try:
            info = read_json(entry / MANIFEST)
        except (OSError, FileFormatError):
            logger.warning("回收区里的 %s 没有可读的清单，已跳过", entry.name)
            continue
        batches.append(TrashBatch(id=entry.name, dir=entry, info=info))
    return batches


def find_batch(key: str) -> TrashBatch:
    """按编号或编号的前几位找到回收区里的一批。"""
    batches = list_trash()
    for batch in batches:
        if batch.id == key:
            return batch
    matches = [b for b in batches if key and b.id.startswith(key)]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        raise TrashNotFoundError(
            f"回收区里没有编号为 {key} 的批次", hint="用 fg trash list 查看回收区里有哪些批次"
        )
    raise TrashNotFoundError(
        f"编号前缀 {key} 匹配到 {len(matches)} 批：{'、'.join(b.id for b in matches)}",
        hint="多写几位编号",
    )


def move_entry(source: Path, target: Path) -> None:
    """把一个文件或目录搬到另一个位置（Path.replace，绝不覆盖已有目标）。"""
    if target.exists(follow_symlinks=False):
        raise FileExistsError(f"{target} 已经存在，不覆盖")
    source.replace(target)
