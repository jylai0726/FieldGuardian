"""安全清理与回收区 fieldguardian.reset 单元测试（ADR 0012）。"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pytest

from fieldguardian.common import fileio, paths
from fieldguardian.reset import clean, empty, plan, restore, trash
from fieldguardian.reset.errors import ProtectedPathError, TrashError


def _seed_dataset_outputs(ws: Path, dataset: str = "wheat") -> None:
    run_file = ws / "runs" / dataset / "data" / "20261228-100000-a1b2" / "run.json"
    run_file.parent.mkdir(parents=True, exist_ok=True)
    run_file.write_text('{"ok": true}\n', encoding="utf-8")
    proc = ws / "data" / "processed" / dataset / "manifest.jsonl"
    proc.parent.mkdir(parents=True, exist_ok=True)
    proc.write_text('{"id": "a.jpg"}\n', encoding="utf-8")
    # 受保护数据绝不能被动到
    raw = ws / "data" / "raw" / dataset / "a.jpg"
    raw.parent.mkdir(parents=True, exist_ok=True)
    raw.write_bytes(b"raw")
    db = ws / "data" / "farmguard.sqlite3"
    db.write_bytes(b"sqlite")


def test_reset_plan_clean_restore_and_conflict_merge(workspace: Path):
    _seed_dataset_outputs(workspace, "wheat")
    p = plan.build_plan(dataset="wheat")
    assert [item.rel for item in p.items] == ["data/processed/wheat", "runs/wheat"]
    assert p.files == 2

    # dry-run 不动磁盘
    assert (workspace / "runs" / "wheat").is_dir()

    batch = clean.move_to_trash(p, command="fg reset --dataset wheat --yes")
    assert batch.status == trash.BatchStatus.DONE
    assert not (workspace / "runs" / "wheat").exists()
    assert not (workspace / "data" / "processed" / "wheat").exists()
    # 受保护文件完好
    assert (workspace / "data" / "raw" / "wheat" / "a.jpg").is_file()
    assert (workspace / "data" / "farmguard.sqlite3").is_file()

    # 模拟清理后原位置又生成了新文件 -> 恢复时不覆盖同名文件
    conflict_file = workspace / "data" / "processed" / "wheat" / "manifest.jsonl"
    conflict_file.parent.mkdir(parents=True, exist_ok=True)
    conflict_file.write_text('{"id": "new.jpg"}\n', encoding="utf-8")

    res = restore.restore(batch.id[:15], command="fg trash restore")
    assert "runs/wheat" in res.restored
    assert "data/processed/wheat/manifest.jsonl" in res.conflicts
    assert conflict_file.read_text(encoding="utf-8") == '{"id": "new.jpg"}\n'
    # 冲突条目仍保留在回收区
    remaining = trash.find_batch(batch.id)
    assert remaining.status == trash.BatchStatus.PARTIAL

    # 历史记录完整审计
    hist = fileio.read_jsonl(paths.history_file())
    assert [h["action"] for h in hist] == ["reset", "restore"]


def test_reset_rollback_on_move_failure(workspace: Path, monkeypatch: pytest.MonkeyPatch):
    _seed_dataset_outputs(workspace, "wheat")
    p = plan.build_plan(dataset="wheat")
    real_move = trash.move_entry
    calls = {"n": 0}

    def flaky_move(src: Path, dst: Path) -> None:
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError("文件被占用")
        real_move(src, dst)

    monkeypatch.setattr(trash, "move_entry", flaky_move)
    with pytest.raises(TrashError):
        clean.move_to_trash(p, command="fg reset --dataset wheat --yes")

    # 第一项已自动回滚到原位，回收区保持干净
    assert (workspace / "data" / "processed" / "wheat" / "manifest.jsonl").is_file()
    assert (workspace / "runs" / "wheat").is_dir()
    assert trash.list_trash() == []


def test_reset_empty_trash_older_than_and_protected_guard(workspace: Path):
    _seed_dataset_outputs(workspace, "wheat")
    p = plan.build_plan(all_areas=True)
    batch = clean.move_to_trash(p, command="fg reset --all --yes")

    now = datetime.now().astimezone()
    assert empty.plan_empty(30, now=now) == []
    due = empty.plan_empty(30, now=now + timedelta(days=31))
    assert [b.id for b in due] == [batch.id]

    freed = empty.empty_trash(due, command="fg trash empty --older-than 30 --yes")
    assert freed == batch.size
    assert trash.list_trash() == []

    # 如果清单被篡改为受保护路径，restore 必须直接拒绝
    bad_plan = plan.Plan(
        scope="all",
        items=(plan.PlanItem(area="configs", rel="configs", files=1, size=10),),
    )
    bad_batch = trash.create_batch(bad_plan, command="tampered")
    with pytest.raises(ProtectedPathError):
        restore.restore(bad_batch.id, command="fg trash restore")
