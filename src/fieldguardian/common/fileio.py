"""文件读写的统一出口（ADR 0008）。

不同的数据用不同的写法：

| 场景 | 函数 | 为什么 |
| --- | --- | --- |
| 整份文件（JSON 记录、配置） | atomic_write_text / write_json / write_yaml | 原子写入，不会留下半个文件 |
| 不断增长的记录（计时、历史） | append_jsonl / read_jsonl | 一行一条，崩溃最多丢最后一行 |
| 一次写出的整份记录（样本清单） | write_jsonl / read_jsonl | 一行一条，整份原子写入 |
| 表格（每轮指标） | append_csv_row / read_csv | 带 BOM，Excel 直接打开不乱码 |
| 人写的配置 | read_yaml | YAML 1.2 规则，重复键报错 |
| 导出时放图片 | link_or_copy | 优先硬链接，不占双份磁盘 |
| 整个输出目录换新 | replace_dir | 先写临时目录，再改名切换 |

业务代码不要直接 ``open(...).write(...)``，坑只在这里防一次。
"""

import csv
import json
import logging
import os
import re
import shutil
from collections.abc import Callable, Iterable, Mapping
from datetime import date, datetime
from pathlib import Path, PurePath
from typing import Any

import yaml

from fieldguardian.common.errors import ConfigError, FileFormatError

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------- 原子写入
def atomic_write_text(path: Path, text: str) -> None:
    """原子地写入一个文本文件：要么是新的完整文件，要么旧文件原封不动。

    做法：先写到同一目录下的临时文件，刷到磁盘，再用 os.replace 一次性替换目标文件。
    操作系统保证同一目录内的替换要么完成、要么没发生。

    Args:
        path: 目标文件，父目录不存在时自动创建。
        text: 文件内容，以 UTF-8、LF 换行写入。
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        with tmp.open("w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def atomic_write_bytes(path: Path, data: bytes) -> None:
    """原子地写入一个二进制文件（临时文件 + fsync + replace）。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        with tmp.open("wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def atomic_write_via(path: Path, writer: Callable[[Path], None]) -> None:
    """通过回调函数先写同目录临时文件再原子替换目标文件（适用于 joblib.dump 等流式写出）。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        writer(tmp)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


# ---------------------------------------------------------------- JSON
def _json_default(obj: Any) -> Any:
    """json 不认识的类型在这里转换：路径写成正斜杠字符串，时间写成 ISO 格式，集合排序后写成列表。"""
    if isinstance(obj, PurePath):
        return obj.as_posix()
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    if isinstance(obj, (set, frozenset)):
        return sorted(obj)
    raise TypeError(f"无法写成 JSON 的类型：{type(obj).__name__}")


def write_json(path: Path, data: Any) -> None:
    """把 data 写成格式化的 JSON 文件（原子写入，中文不转义，末尾带换行）。"""
    text = json.dumps(data, ensure_ascii=False, indent=2, default=_json_default)
    atomic_write_text(path, text + "\n")


def read_json(path: Path) -> Any:
    """读取 JSON 文件。

    Raises:
        FileFormatError: 文件不是合法的 JSON（比如写到一半被手工改坏了）。
    """
    path = Path(path)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise FileFormatError(
            f"{path} 第 {exc.lineno} 行：JSON 格式错误（{exc.msg}）",
            hint="这个文件由程序生成，可能被中断写入或被手工改坏了",
        ) from None


# ---------------------------------------------------------------- JSON Lines
def append_jsonl(path: Path, record: Mapping[str, Any]) -> None:
    """往 JSON Lines 文件末尾追加一条记录（一行一个 JSON 对象）。

    只追加、不改写：进程崩溃时最多丢失正在写的最后一行，前面的记录完好无损。
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(dict(record), ensure_ascii=False, default=_json_default)
    with path.open("a", encoding="utf-8", newline="\n") as f:
        f.write(line + "\n")


def write_jsonl(path: Path, records: Iterable[Mapping[str, Any]]) -> int:
    """把一组记录原子地写成整份 JSON Lines 文件（一行一条），返回写了多少条。"""
    lines = [json.dumps(dict(r), ensure_ascii=False, default=_json_default) for r in records]
    atomic_write_text(path, "".join(line + "\n" for line in lines))
    return len(lines)


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    """读取 JSON Lines 文件；文件不存在时返回空列表。

    最后一行如果不完整（写到一半崩溃留下的），跳过并记一条警告；
    中间某一行损坏，说明文件被改坏了，报错。

    Raises:
        FileFormatError: 中间某一行不是合法的 JSON。
    """
    path = Path(path)
    if not path.exists():
        return []
    lines = [line for line in path.read_text(encoding="utf-8").split("\n") if line.strip()]
    records: list[dict[str, Any]] = []
    for number, line in enumerate(lines, start=1):
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError:
            if number == len(lines):
                logger.warning("%s 最后一行不完整，已跳过", path)
                continue
            raise FileFormatError(
                f"{path} 第 {number} 行不是合法的 JSON", hint="这个文件可能被手工改坏了"
            ) from None
    return records


# ---------------------------------------------------------------- 链接或复制
def link_or_copy(src: Path, dst: Path) -> bool:
    """把文件 src 放到 dst：优先建硬链接（不占第二份磁盘空间），不行时再复制。

    Returns:
        建了硬链接时为 True，复制时为 False。
    """
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.unlink(missing_ok=True)
    try:
        dst.hardlink_to(src)
        return True
    except OSError:
        shutil.copy2(src, dst)
        return False


def replace_dir(new: Path, dst: Path) -> None:
    """用已经写好的目录 new 整体替换 dst，和原子写入同一个思路。

    Args:
        new: 写好新内容的临时目录，应与 dst 在同一个目录下（同一分区，改名瞬间完成）。
        dst: 要替换的目录，可以不存在。
    """
    new, dst = Path(new), Path(dst)
    old = dst.with_name(f".{dst.name}.old-{os.getpid()}")
    if dst.exists():
        dst.replace(old)
    new.replace(dst)
    if old.exists():
        shutil.rmtree(old)


# ---------------------------------------------------------------- CSV
def append_csv_row(path: Path, row: Mapping[str, Any]) -> None:
    """往 CSV 表格末尾追加一行（新文件带 UTF-8 BOM，Excel 直接打开不乱码）。

    Raises:
        ValueError: 这一行的键和已有表头不一致（程序缺陷）。
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists() or path.stat().st_size == 0:
        fields = list(row)
        with path.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fields)
            writer.writeheader()
            writer.writerow(row)
        return
    with path.open(encoding="utf-8-sig", newline="") as f:
        fields = next(csv.reader(f))
    if set(row) != set(fields):
        raise ValueError(f"{path} 的表头是 {fields}，这一行的键是 {list(row)}")
    with path.open("a", encoding="utf-8", newline="") as f:
        csv.DictWriter(f, fieldnames=fields).writerow(row)


def read_csv(path: Path) -> list[dict[str, str]]:
    """读取 CSV 表格，每行一个字典（值都是字符串）；文件不存在时返回空列表。"""
    path = Path(path)
    if not path.exists():
        return []
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


# ---------------------------------------------------------------- YAML
_BOOL_TAG = "tag:yaml.org,2002:bool"
_FLOAT_TAG = "tag:yaml.org,2002:float"
_BOOL_12 = re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$")
_FLOAT_12 = re.compile(
    r"""^(?:
      [-+]?(?:[0-9][0-9_]*\.[0-9_]*|\.[0-9][0-9_]*)(?:[eE][-+]?[0-9]+)?
    | [-+]?[0-9][0-9_]*[eE][-+]?[0-9]+
    | [-+]?\.(?:inf|Inf|INF)
    | \.(?:nan|NaN|NAN)
    )$""",
    re.X,
)


class _StrictLoader(yaml.SafeLoader):
    """SafeLoader 加上两条规则：重复的键直接报错；布尔值与小数按 YAML 1.2 识别。"""

    def construct_mapping(self, node, deep=False):
        seen: dict[Any, yaml.Mark] = {}
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=True)
            if key in seen:
                raise yaml.constructor.ConstructorError(
                    None,
                    None,
                    f"键“{key}”重复出现（第 {seen[key].line + 1} 行已经写过）",
                    key_node.start_mark,
                )
            seen[key] = key_node.start_mark
        return super().construct_mapping(node, deep=deep)


_StrictLoader.yaml_implicit_resolvers = {
    first: [(tag, regexp) for tag, regexp in resolvers if tag not in (_BOOL_TAG, _FLOAT_TAG)]
    for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}
_StrictLoader.add_implicit_resolver(_BOOL_TAG, _BOOL_12, list("tTfF"))
_StrictLoader.add_implicit_resolver(_FLOAT_TAG, _FLOAT_12, list("-+0123456789."))


def read_yaml(path: Path) -> dict[str, Any]:
    """严格读取人写的 YAML 配置。空文件返回空字典。

    Raises:
        ConfigError: 语法错误、重复的键、顶层不是“键: 值”映射。错误信息带文件名和行号。
    """
    path = Path(path)
    try:
        data = yaml.load(path.read_text(encoding="utf-8-sig"), Loader=_StrictLoader)
    except yaml.MarkedYAMLError as exc:
        mark = exc.problem_mark or exc.context_mark
        where = f"{path} 第 {mark.line + 1} 行第 {mark.column + 1} 列" if mark else str(path)
        reason = "；".join(part for part in (exc.context, exc.problem) if part)
        raise ConfigError(f"{where}：{reason}", hint="检查这一行附近的缩进、冒号和引号") from None
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ConfigError(f"{path}：顶层必须是“键: 值”映射，实际是 {type(data).__name__}")
    return data


class _CleanDumper(yaml.SafeDumper):
    """写 YAML 时不生成 &id001 这样的锚点，并且给“看起来像 1.2 小数”的字符串加引号。"""

    def ignore_aliases(self, data):
        return True


_CleanDumper.add_implicit_resolver(_FLOAT_TAG, _FLOAT_12, list("-+0123456789."))
_CleanDumper.add_multi_representer(PurePath, lambda d, p: d.represent_str(p.as_posix()))


def write_yaml(path: Path, data: Any, *, header: str | None = None) -> None:
    """把 data 写成 YAML 文件（原子写入，中文不转义，键保持原有顺序）。

    Args:
        path: 目标文件。
        data: 要写入的数据。
        header: 写在文件开头的说明，每行自动加“# ”。
    """
    text = yaml.dump(
        data, Dumper=_CleanDumper, allow_unicode=True, sort_keys=False, default_flow_style=False
    )
    if header:
        comment = "\n".join(f"# {line}".rstrip() for line in header.strip().splitlines())
        text = f"{comment}\n\n{text}"
    atomic_write_text(path, text)
