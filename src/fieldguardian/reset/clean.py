"""执行清理：按计划把每一项移入回收区，中途出错就按清单放回（ADR 0012）。"""

import logging
from pathlib import Path

from fieldguardian.common.paths import get_workspace, protected_reason
from fieldguardian.reset import history, trash
from fieldguardian.reset.errors import ProtectedPathError, TrashError
from fieldguardian.reset.plan import Plan

logger = logging.getLogger(__name__)


def move_to_trash(plan: Plan, *, command: str) -> trash.TrashBatch:
    """执行清理计划：先写清单，再把每一项移入回收区，最后写操作历史。"""
    if not plan.items:
        raise ValueError("计划为空，没有可以移入回收区的内容")
    root = get_workspace()
    for item in plan.items:
        reason = protected_reason(root / item.rel)
        if reason is not None:
            raise ProtectedPathError(
                f"{item.rel} 受保护：{reason}", hint="清理已停止，没有移动任何内容"
            )

    batch = trash.create_batch(plan, command=command)
    current = ""
    try:
        for item in batch.items:
            current = item["rel"]
            target = batch.stored(item["rel"])
            target.parent.mkdir(parents=True, exist_ok=True)
            logger.info("移入回收区：%s", item["rel"])
            trash.move_entry(root / item["rel"], target)
            batch.mark(item["rel"], trash.ItemState.MOVED)
            batch.save()
    except BaseException as exc:
        all_back = _roll_back(batch, root)
        history.record(
            "reset",
            command=command,
            scope=plan.scope,
            trash_id=batch.id,
            result="rolled_back" if all_back else "partial",
            error=f"{type(exc).__name__}: {exc}",
        )
        if not all_back:
            raise TrashError(
                f"移动 {current} 时出错（{exc}），回滚时也有内容没能放回",
                hint=f"已移走的内容留在回收区 {batch.id}（{trash.MANIFEST} 记着每一项原来的位置），"
                f"排除故障后执行 fg trash restore {batch.id} 放回",
            ) from exc
        if isinstance(exc, OSError):
            raise TrashError(
                f"移动 {current} 时出错：{exc}",
                hint="可能有程序正在使用其中的文件（比如本地服务还没关闭），关闭后重试；"
                "已经移走的内容都放回了原处",
            ) from exc
        raise

    batch.set_status(trash.BatchStatus.DONE)
    batch.save()
    history.record(
        "reset",
        command=command,
        scope=plan.scope,
        trash_id=batch.id,
        items=len(plan.items),
        files=plan.files,
        size=plan.size,
        result="ok",
    )
    return batch


def _roll_back(batch: trash.TrashBatch, root: Path) -> bool:
    """把已经移入回收区的项按相反的顺序放回原处。"""
    all_back = True
    for item in reversed(batch.items):
        stored = batch.stored(item["rel"])
        if not stored.exists(follow_symlinks=False):
            continue
        try:
            trash.move_entry(stored, root / item["rel"])
            batch.mark(item["rel"], trash.ItemState.PENDING)
            logger.info("已放回：%s", item["rel"])
        except OSError:
            all_back = False
            logger.warning("放回失败：%s", item["rel"], exc_info=True)
    if all_back:
        batch.discard()
    else:
        batch.save()
    return all_back
