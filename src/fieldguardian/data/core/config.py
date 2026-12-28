"""数据集配置 configs/datasets/<名称>.yaml（ADR 0013）。"""

from __future__ import annotations

import difflib
from dataclasses import dataclass, field
from typing import Any

from fieldguardian.common.errors import ConfigError
from fieldguardian.common.fileio import read_yaml
from fieldguardian.common.paths import dataset_config_path, get_workspace
from fieldguardian.data.core.tasks import TASKS

TOP_KEYS = ("name", "task", "source", "classes", "display_names")
SOURCE_KEYS = ("format", "dir", "missing_label")
MISSING_LABEL = ("unlabeled", "no_objects")


@dataclass(frozen=True)
class SourceConfig:
    """原始数据从哪来。"""

    format: str
    dir: str
    missing_label: str = "unlabeled"


@dataclass(frozen=True)
class DatasetConfig:
    """一个数据集的配置。"""

    name: str
    source: SourceConfig
    classes: tuple[str, ...]
    display_names: dict[str, str] = field(default_factory=dict)
    task: str = "detect"


def load_dataset_config(name: str) -> DatasetConfig:
    """读取并校验数据集 name 的配置。"""
    path = dataset_config_path(name)
    where = path.relative_to(get_workspace()).as_posix()
    if not path.is_file():
        raise ConfigError(
            f"找不到数据集 {name} 的配置：{where}",
            hint=f"先执行 fg data new {name} --format <格式> 生成初稿，确认后再用",
        )
    return parse_dataset_config(read_yaml(path), name=name, where=where)


def parse_dataset_config(data: dict[str, Any], *, name: str, where: str) -> DatasetConfig:
    """校验配置内容并转成 DatasetConfig。"""
    _check_keys(data, TOP_KEYS, where, "")
    for key in ("name", "source", "classes"):
        if key not in data:
            raise _error(where, key, "缺少这一项", f"加上 {key}")
    if data["name"] != name:
        raise _error(
            where, "name", f"写的是“{data['name']}”，与文件名“{name}”不一致", f"改成 {name}"
        )

    task = data.get("task", "detect")
    if task not in TASKS:
        raise _error(where, "task", f"“{task}”不是可选的值", _suggest(task, TASKS))

    source = data["source"]
    if not isinstance(source, dict):
        raise _error(where, "source", "应当是一组字段", "写成 format、dir 两个子字段")
    _check_keys(source, SOURCE_KEYS, where, "source.")
    for key in ("format", "dir"):
        if not isinstance(source.get(key), str) or not source[key].strip():
            raise _error(where, f"source.{key}", "缺少这一项，或者不是文字", f"加上 source.{key}")
    missing = source.get("missing_label", "unlabeled")
    if missing not in MISSING_LABEL:
        raise _error(
            where,
            "source.missing_label",
            f"“{missing}”不是可选的值",
            _suggest(missing, MISSING_LABEL),
        )

    classes = data["classes"]
    if not isinstance(classes, list) or not classes:
        raise _error(
            where, "classes", "应当是非空的列表", "写成 [wheat_rust, powdery_mildew] 这样的列表"
        )
    if not all(isinstance(c, str) and c.strip() for c in classes):
        raise _error(where, "classes", "每个类别名都必须是非空的文字", "数字类别名要加引号")
    duplicated = sorted({c for c in classes if classes.count(c) > 1})
    if duplicated:
        raise _error(where, "classes", f"类别名重复：{'、'.join(duplicated)}", "每个类别只写一次")

    display = data.get("display_names") or {}
    if not isinstance(display, dict):
        raise _error(
            where, "display_names", "应当是“类别名: 显示名”的映射", "写成 {wheat_rust: 小麦条锈病}"
        )
    unknown = sorted(set(display) - set(classes))
    if unknown:
        raise _error(
            where,
            "display_names",
            f"类别表里没有：{'、'.join(map(str, unknown))}",
            "先在 classes 里加上，或者删掉这几项",
        )

    return DatasetConfig(
        name=name,
        source=SourceConfig(source["format"].strip(), source["dir"].strip(), missing),
        classes=tuple(classes),
        display_names={str(k): str(v) for k, v in display.items()},
        task=task,
    )


def _check_keys(data: dict[str, Any], allowed: tuple[str, ...], where: str, prefix: str) -> None:
    """检查有没有不认识的字段；写错了就提示最相近的正确写法。"""
    for key in data:
        if key not in allowed:
            raise _error(where, f"{prefix}{key}", "不认识这个字段", _suggest(str(key), allowed))


def _suggest(value: str, choices: tuple[str, ...]) -> str:
    """给出相近的正确写法，并列出全部可选项。"""
    close = difflib.get_close_matches(str(value), choices, n=1, cutoff=0.6)
    guess = f"是不是想写 {close[0]}？" if close else ""
    return f"{guess}可选的有：{'、'.join(choices)}"


def _error(where: str, field_name: str, message: str, hint: str) -> ConfigError:
    """统一的错误格式：“文件 › 字段：发生了什么”，外加改法。"""
    return ConfigError(f"{where} › {field_name}：{message}", hint=hint)
