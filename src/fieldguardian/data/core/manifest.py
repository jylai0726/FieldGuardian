"""样本清单 manifest.jsonl：统一表示落盘的形式（ADR 0013）。"""

from __future__ import annotations

from collections.abc import Iterable
from itertools import pairwise
from pathlib import Path

from fieldguardian.common.fileio import read_jsonl, write_jsonl
from fieldguardian.data.core.model import Sample

MANIFEST = "manifest.jsonl"


def write_manifest(path: Path, samples: Iterable[Sample]) -> int:
    """按样本身份排序后，原子地写出样本清单，返回样本数。"""
    ordered = sorted(samples, key=lambda s: s.id)
    for prev, cur in pairwise(ordered):
        if prev.id == cur.id:
            raise ValueError(f"样本身份重复：{cur.id}")
    return write_jsonl(path, (s.to_dict() for s in ordered))


def read_manifest(path: Path) -> list[Sample]:
    """读出样本清单，按文件里的顺序返回。"""
    return [Sample.from_dict(row) for row in read_jsonl(path)]
