"""注册表：名字 → 实现（ADR 0014）。

可扩展的地方（比如数据的各种格式）不写 if/elif 分派，而是让每个实现用装饰器把自己登记进一张表，
流程代码只按名字查表。加一种实现只新增一个文件，不改动已有的代码。
"""

from __future__ import annotations

import difflib
import importlib
import pkgutil
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, TypeVar

from fieldguardian.common.errors import NotRegisteredError
from fieldguardian.common.naming import check_name

F = TypeVar("F", bound=Callable[..., Any])


@dataclass(frozen=True)
class Entry:
    """注册表里的一项。"""

    name: str
    obj: Callable[..., Any]
    description: str
    origin: str


class Registry:
    """一张“名字 → 实现”的表。

    Args:
        kind: 这张表登记的是什么，用在错误信息里，例如 "读取器"。
    """

    def __init__(self, kind: str) -> None:
        self.kind = kind
        self._entries: dict[str, Entry] = {}

    def register(self, name: str, *, description: str) -> Callable[[F], F]:
        """装饰器：把被装饰的函数登记为 name。函数本身原样返回，照常可以直接调用。"""
        check_name(name, f"{self.kind}名")
        if not description.strip():
            raise ValueError(f"{self.kind}“{name}”缺少说明：register 必须写 description")

        def decorator(obj: F) -> F:
            origin = _origin(obj)
            old = self._entries.get(name)
            if old is not None and old.origin != origin:
                raise ValueError(
                    f"{self.kind}“{name}”被登记了两次：\n  第一处：{old.origin}\n  第二处：{origin}"
                )
            self._entries[name] = Entry(name, obj, description.strip(), origin)
            return obj

        return decorator

    def get(self, name: str) -> Callable[..., Any]:
        """按名字取出实现。"""
        return self.entry(name).obj

    def entry(self, name: str) -> Entry:
        """按名字取出完整的一项（实现、说明、定义位置）。"""
        if name in self._entries:
            return self._entries[name]
        names = self.names()
        close = difflib.get_close_matches(str(name), names, n=1, cutoff=0.6)
        choices = "、".join(names) if names else "（还没有任何登记）"
        guess = f"是不是想写 {close[0]}？" if close else ""
        raise NotRegisteredError(
            f"没有名为“{name}”的{self.kind}", hint=f"{guess}可选的有：{choices}"
        )

    def names(self) -> list[str]:
        """全部名字，按字母排序。"""
        return sorted(self._entries)

    def entries(self) -> list[Entry]:
        """全部登记项，按名字排序。"""
        return [self._entries[n] for n in self.names()]

    def __contains__(self, name: object) -> bool:
        return name in self._entries

    def __len__(self) -> int:
        return len(self._entries)


def _origin(obj: Callable[..., Any]) -> str:
    """函数的定义位置：模块、名字和行号。重名时据此判断是不是同一处代码。"""
    code = getattr(obj, "__code__", None)
    line = f"（第 {code.co_firstlineno} 行）" if code else ""
    return f"{obj.__module__}.{getattr(obj, '__qualname__', repr(obj))}{line}"


def import_all(package: str) -> list[str]:
    """导入一个包下面的全部模块，让它们用装饰器把自己登记进表，返回导入的模块名。"""
    pkg = importlib.import_module(package)
    names = sorted(f"{package}.{info.name}" for info in pkgutil.iter_modules(pkg.__path__))
    for name in names:
        importlib.import_module(name)
    return names
