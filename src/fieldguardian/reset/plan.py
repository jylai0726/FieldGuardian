"""清理计划（dry-run）：列出将要移入回收区的内容，不改动任何文件（ADR 0012）。

两道防线在这里交汇：
1. 白名单：候选项只来自区域表里登记为可清理的区域；
2. 受保护路径：每个候选项再用 paths.protected_reason 检查一遍，命中就整个拒绝。
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from fieldguardian.common.naming import check_name
from fieldguardian.common.paths import AREAS, Area, get_workspace, protected_reason
from fieldguardian.reset.errors import ProtectedPathError


@dataclass(frozen=True)
class PlanItem:
    """计划里的一项：清理时作为一个整体移入回收区的文件或目录。"""

    area: str
    rel: str
    files: int
    size: int


@dataclass(frozen=True)
class Plan:
    """一次清理的计划。"""

    scope: str
    items: tuple[PlanItem, ...]

    @property
    def files(self) -> int:
        """全部文件数。"""
        return sum(item.files for item in self.items)

    @property
    def size(self) -> int:
        """全部字节数。"""
        return sum(item.size for item in self.items)


def build_plan(*, dataset: str | None = None, all_areas: bool = False) -> Plan:
    """算出清理计划，不改动任何文件。

    Args:
        dataset: 只清理这个数据集，必须符合命名规则。
        all_areas: 清理全部可清理区域。和 dataset 必须二选一。

    Returns:
        清理计划；没有需要清理的内容时 items 为空。

    Raises:
        ValueError: dataset 和 all_areas 没有恰好指定一个。
        InvalidNameError: 数据集名不合法。
        ProtectedPathError: 候选项里出现了受保护的路径。
    """
    if (dataset is not None) == all_areas:
        raise ValueError("dataset 和 all_areas 必须恰好指定一个")
    root = get_workspace()
    candidates: list[tuple[Area, Path]] = []
    if dataset is not None:
        check_name(dataset, "数据集名")
        scope = f"dataset:{dataset}"
        for area in AREAS.values():
            if area.cleanable and area.by_dataset:
                candidates.append((area, root / area.name / dataset))
    else:
        scope = "all"
        for area in AREAS.values():
            if area.cleanable:
                candidates.extend((area, child) for child in _children(root / area.name))

    items: list[PlanItem] = []
    for area, path in candidates:
        if not path.exists(follow_symlinks=False):
            continue
        reason = protected_reason(path)
        if reason is not None:
            raise ProtectedPathError(
                f"清理范围里出现了受保护的路径 {_rel(path, root)}：{reason}",
                hint="检查 paths.AREAS 最近的改动，以及区域目录是不是指向工作区之外的软链接；"
                "这次没有改动任何文件",
            )
        files, size = _measure(path)
        items.append(PlanItem(area=area.name, rel=_rel(path, root), files=files, size=size))
    return Plan(scope=scope, items=tuple(sorted(items, key=lambda item: item.rel)))


def describe_scope(scope: str) -> str:
    """把计划里的范围写成人话："dataset:wheat" -> "数据集 wheat"，"all" -> "全部生成区"。"""
    if scope.startswith("dataset:"):
        return f"数据集 {scope.removeprefix('dataset:')}"
    return "全部生成区"


def _children(folder: Path) -> list[Path]:
    """区域目录里的直接子项，按名字排序；区域目录不存在时为空。"""
    if not folder.is_dir():
        return []
    return sorted(folder.iterdir())


def _rel(path: Path, root: Path) -> str:
    """相对工作区根目录的路径，用正斜杠分隔。"""
    return path.relative_to(root).as_posix()


def _measure(path: Path) -> tuple[int, int]:
    """统计 path 包含的文件数和字节数（软链接只算链接本身，不跟随）。"""
    if path.is_symlink() or not path.is_dir():
        return 1, path.lstat().st_size
    files = size = 0
    pending = [path]
    while pending:
        with os.scandir(pending.pop()) as entries:
            for entry in entries:
                if entry.is_dir(follow_symlinks=False):
                    pending.append(Path(entry.path))
                else:
                    files += 1
                    size += entry.stat(follow_symlinks=False).st_size
    return files, size
