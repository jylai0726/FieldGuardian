"""转换服务：读取 → 统一表示 → 写出（fg data convert），以及生成数据集配置初稿（fg data new）。"""

from __future__ import annotations

import json
import logging
import shutil
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from fieldguardian.common.errors import ConfigError
from fieldguardian.common.fileio import atomic_write_text, link_or_copy, replace_dir
from fieldguardian.common.paths import (
    dataset_config_path,
    get_workspace,
    processed_dir,
    raw_source_dir,
)
from fieldguardian.data.convert.registry import READERS, WRITERS
from fieldguardian.data.core.config import DatasetConfig
from fieldguardian.data.core.manifest import MANIFEST, write_manifest
from fieldguardian.data.core.model import STATUSES, SourceData
from fieldguardian.data.core.tasks import TASK_TEXT, guess_task

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ConvertResult:
    """一次转换的结果。"""

    source_format: str
    target_format: str
    statuses: dict[str, int]
    classes: dict[str, int]
    manifest: Path
    output: Path
    notes: list[str]

    @property
    def samples(self) -> int:
        """样本总数。"""
        return sum(self.statuses.values())


def read_source(cfg: DatasetConfig) -> SourceData:
    """按数据集配置读取原始数据，得到统一表示。"""
    reader = READERS.get(cfg.source.format)
    source = reader(source_dir(cfg), missing_label=cfg.source.missing_label)
    if source.files is None:
        return source
    return SourceData(_gather(source.files, processed_dir(cfg.name) / "source"), source.samples)


def source_dir(cfg: DatasetConfig) -> Path:
    """数据集的原始数据目录。"""
    src = raw_source_dir(cfg.source.dir)
    if not src.is_dir():
        where = src.relative_to(get_workspace()).as_posix()
        raise ConfigError(
            f"数据集 {cfg.name} 的原始数据目录不存在：{where}",
            hint=f"把原始数据放进 {where}（里面怎么摆都可以），或者修改数据集配置里的 source.dir",
        )
    return src


def _gather(files: dict[str, Path], out: Path) -> Path:
    """图片散在各处时，按样本身份整理进一个目录（优先硬链接）。"""
    tmp = out.with_name(".source.tmp")
    if tmp.exists():
        shutil.rmtree(tmp)
    for sample_id, path in files.items():
        link_or_copy(path, tmp / sample_id)
    replace_dir(tmp, out)
    return out


def convert_dataset(cfg: DatasetConfig, target: str) -> ConvertResult:
    """读取数据集，写出样本清单和目标格式。"""
    writer = WRITERS.get(target)
    source = read_source(cfg)
    root = processed_dir(cfg.name)
    manifest = root / MANIFEST
    write_manifest(manifest, source.samples)

    output = root / "convert" / target
    tmp = output.with_name(f".{target}.tmp")
    if tmp.exists():
        shutil.rmtree(tmp)
    notes = writer(source.samples, tmp, classes=cfg.classes, images=source.images, task=cfg.task)
    replace_dir(tmp, output)

    statuses = Counter(s.status for s in source.samples)
    classes = Counter(o.cls for s in source.samples for o in s.objects)
    ordered = [c for c in cfg.classes if c in classes] + sorted(set(classes) - set(cfg.classes))
    return ConvertResult(
        source_format=cfg.source.format,
        target_format=target,
        statuses={k: statuses[k] for k in STATUSES},
        classes={c: classes[c] for c in ordered},
        manifest=manifest,
        output=output,
        notes=notes,
    )


CONFIG_TEMPLATE = """\
# 数据集 {name} 的配置：由 fg data new 生成的初稿，确认无误后提交进 git。
# 这是人写的文件：程序只读，不会改写它。
name: {name}
{task_line}source:
  format: {fmt}  # 可选的格式：{formats}
  dir: {source}  # 原始数据目录，相对 data/raw/
  missing_label: unlabeled  # 没有标注文件的图片：unlabeled（未标注）或 no_objects（确认无目标）
# 类别表：顺序就是类别编号（第一个是 0）。{classes_note}
classes: {classes}
# 画框时显示的名字，可以只写一部分，例如：
# display_names: {{wheat_rust: 小麦条锈病, powdery_mildew: 小麦白粉病}}
"""


@dataclass(frozen=True)
class NewConfigResult:
    """生成配置初稿的结果。"""

    path: Path
    created: bool
    classes: list[str]


def new_dataset_config(name: str, fmt: str, *, source: str | None = None) -> NewConfigResult:
    """为数据集 name 生成一份配置初稿；已有的文件一律不覆盖。"""
    path = dataset_config_path(name)
    if path.exists():
        return NewConfigResult(path, created=False, classes=[])
    reader = READERS.get(fmt)
    source = source or name
    src = raw_source_dir(source)
    classes: list[str] = []
    task_line = ""
    if src.is_dir():
        samples = reader(src).samples
        task = guess_task(samples)
        if task != "detect":
            task_line = f"task: {task}  # {TASK_TEXT[task]}：从标注内容猜的，请确认\n"
            logger.info("标注看起来是%s（%s），已写进配置的 task，请确认", TASK_TEXT[task], task)
        counts = Counter(o.cls for s in samples for o in s.objects)
        classes = sorted(counts, key=lambda c: (-counts[c], c))
    note = (
        "下面是从原始数据里统计出来的，按目标数从多到少排列，请确认顺序。"
        if classes
        else f"原始数据还没有放进 data/raw/{source}/，请手动填写。"
    )
    atomic_write_text(
        path,
        CONFIG_TEMPLATE.format(
            name=name,
            fmt=fmt,
            formats="、".join(READERS.names()),
            source=source,
            task_line=task_line,
            classes_note=note,
            classes=json.dumps(classes, ensure_ascii=False),
        ),
    )
    return NewConfigResult(path, created=True, classes=classes)
