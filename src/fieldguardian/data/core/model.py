"""统一表示：样本、目标、框（ADR 0013）。

所有格式先读成这里的数据结构，后面的步骤只认它，不需要知道原始数据是什么格式。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

Status = Literal["labeled", "no_objects", "unlabeled"]
STATUSES: tuple[str, ...] = ("labeled", "no_objects", "unlabeled")
DECIMALS = 2


def _coord(value: float) -> float:
    """把坐标规范到 0.01 像素，避免写出 -0.0。"""
    return round(float(value), DECIMALS) + 0.0


@dataclass(frozen=True)
class Box:
    """矩形框：绝对像素，左上 (x1, y1)、右下 (x2, y2)，从 0 起算。"""

    x1: float
    y1: float
    x2: float
    y2: float

    def __post_init__(self) -> None:
        for name in ("x1", "y1", "x2", "y2"):
            object.__setattr__(self, name, _coord(getattr(self, name)))

    @property
    def width(self) -> float:
        """框的宽度。"""
        return round(self.x2 - self.x1, DECIMALS)

    @property
    def height(self) -> float:
        """框的高度。"""
        return round(self.y2 - self.y1, DECIMALS)

    def to_list(self) -> list[float]:
        """写进样本清单的形式：[x1, y1, x2, y2]。"""
        return [self.x1, self.y1, self.x2, self.y2]

    @classmethod
    def from_list(cls, values: list[float]) -> Box:
        """从 [x1, y1, x2, y2] 创建。"""
        x1, y1, x2, y2 = values
        return cls(x1, y1, x2, y2)


@dataclass(frozen=True)
class Obj:
    """图里的一个目标。"""

    cls: str
    box: Box
    difficult: bool = False
    crowd: bool = False
    polygons: tuple[tuple[float, ...], ...] = ()
    keypoints: tuple[tuple[float, float, int], ...] = ()

    def __post_init__(self) -> None:
        polygons = tuple(tuple(_coord(v) for v in p) for p in self.polygons)
        if any(len(p) < 6 or len(p) % 2 for p in polygons):
            raise ValueError(f"目标“{self.cls}”的轮廓不对：至少 3 个点，每个点两个数")
        object.__setattr__(self, "polygons", polygons)
        if any(v not in (0, 1, 2) for _, _, v in self.keypoints):
            raise ValueError(f"目标“{self.cls}”的关键点不对：可见性只能是 0、1、2")
        points = tuple(
            (_coord(x), _coord(y), int(v)) if v else (0.0, 0.0, 0) for x, y, v in self.keypoints
        )
        object.__setattr__(self, "keypoints", points)

    def to_dict(self) -> dict[str, Any]:
        """写进样本清单的形式。"""
        data: dict[str, Any] = {"cls": self.cls, "box": self.box.to_list()}
        if self.difficult:
            data["difficult"] = True
        if self.crowd:
            data["crowd"] = True
        if self.polygons:
            data["polygons"] = [list(p) for p in self.polygons]
        if self.keypoints:
            data["keypoints"] = [list(p) for p in self.keypoints]
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Obj:
        """从样本清单里的一项创建。"""
        return cls(
            cls=data["cls"],
            box=Box.from_list(data["box"]),
            difficult=bool(data.get("difficult", False)),
            crowd=bool(data.get("crowd", False)),
            polygons=tuple(tuple(p) for p in data.get("polygons", ())),
            keypoints=tuple(tuple(p) for p in data.get("keypoints", ())),
        )


@dataclass(frozen=True)
class Sample:
    """一个样本：一张图和它的标注。"""

    id: str
    width: int
    height: int
    status: Status
    objects: tuple[Obj, ...] = field(default=())

    def __post_init__(self) -> None:
        object.__setattr__(self, "objects", tuple(self.objects))
        check_sample_id(self.id)
        if self.status not in STATUSES:
            raise ValueError(f"样本 {self.id} 的状态“{self.status}”不在 {STATUSES} 之内")
        if self.status != "labeled" and self.objects:
            raise ValueError(f"样本 {self.id} 的状态是 {self.status}，不应该有目标")

    def to_dict(self) -> dict[str, Any]:
        """写进样本清单的一行。"""
        return {
            "id": self.id,
            "width": self.width,
            "height": self.height,
            "status": self.status,
            "objects": [o.to_dict() for o in self.objects],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Sample:
        """从样本清单的一行创建。"""
        return cls(
            id=data["id"],
            width=int(data["width"]),
            height=int(data["height"]),
            status=data["status"],
            objects=tuple(Obj.from_dict(o) for o in data.get("objects", [])),
        )


def check_sample_id(sample_id: str) -> str:
    """检查样本身份的写法：相对路径、正斜杠、不能有 .. 或空段。"""
    parts = sample_id.split("/") if isinstance(sample_id, str) else [""]
    if "\\" in sample_id or sample_id.startswith("/") or any(p in ("", ".", "..") for p in parts):
        raise ValueError(f"样本身份“{sample_id}”写法不对：应为正斜杠分隔的相对路径")
    return sample_id


@dataclass(frozen=True)
class SourceData:
    """读取器的结果：统一表示的样本，以及图片所在的目录。"""

    images: Path
    samples: list[Sample]
    files: dict[str, Path] | None = None
