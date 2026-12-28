"""图片信息：尺寸与 EXIF 方向（ADR 0013）。"""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

from PIL import Image

from fieldguardian.data.core.errors import AnnotationError, ImageReadError
from fieldguardian.data.core.model import Box, Obj

ORIENTATION_TAG = 0x0112
IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png", ".bmp", ".webp")
SWAPPED = frozenset({5, 6, 7, 8})


@dataclass(frozen=True)
class ImageInfo:
    """一张图片的尺寸与方向。"""

    width: int
    height: int
    raw_width: int
    raw_height: int
    orientation: int


def read_image_info(path: Path) -> ImageInfo:
    """读出图片的尺寸与 EXIF 方向。只读文件头，不解码像素。"""
    try:
        with Image.open(path) as image:
            raw_width, raw_height = image.size
            orientation = int(image.getexif().get(ORIENTATION_TAG, 1) or 1)
    except OSError as exc:
        raise ImageReadError(
            f"图片 {path} 打不开：{exc}", hint="文件可能已经损坏，或者根本不是图片"
        ) from None
    if not 1 <= orientation <= 8:
        orientation = 1
    if orientation in SWAPPED:
        return ImageInfo(raw_height, raw_width, raw_width, raw_height, orientation)
    return ImageInfo(raw_width, raw_height, raw_width, raw_height, orientation)


def orient_point(
    x: float, y: float, orientation: int, raw_width: int, raw_height: int
) -> tuple[float, float]:
    """把文件像素方向上的一个点，变换到显示方向上。"""
    w, h = raw_width, raw_height
    return {
        1: (x, y),
        2: (w - x, y),
        3: (w - x, h - y),
        4: (x, h - y),
        5: (y, x),
        6: (h - y, x),
        7: (h - y, w - x),
        8: (y, w - x),
    }[orientation]


def orient_box(box: Box, orientation: int, raw_width: int, raw_height: int) -> Box:
    """把文件像素方向上的框，变换到显示方向上。"""
    ax, ay = orient_point(box.x1, box.y1, orientation, raw_width, raw_height)
    bx, by = orient_point(box.x2, box.y2, orientation, raw_width, raw_height)
    return Box(min(ax, bx), min(ay, by), max(ax, bx), max(ay, by))


def orient_polygon(
    polygon: tuple[float, ...], orientation: int, raw_width: int, raw_height: int
) -> tuple[float, ...]:
    """把文件像素方向上的轮廓，逐点变换到显示方向上。"""
    points = zip(polygon[::2], polygon[1::2], strict=True)
    return tuple(
        v for x, y in points for v in orient_point(x, y, orientation, raw_width, raw_height)
    )


def align_to_display(
    objects: tuple[Obj, ...], declared: tuple[int, int] | None, info: ImageInfo, where: str
) -> tuple[Obj, ...]:
    """按标注里声明的图片尺寸，把框统一到显示方向。"""
    if declared is None or declared == (info.width, info.height):
        return objects
    if declared == (info.raw_width, info.raw_height):
        how = (info.orientation, info.raw_width, info.raw_height)
        return tuple(
            replace(
                o,
                box=orient_box(o.box, *how),
                polygons=tuple(orient_polygon(p, *how) for p in o.polygons),
                keypoints=tuple((*orient_point(x, y, *how), v) for x, y, v in o.keypoints),
            )
            for o in objects
        )
    raise AnnotationError(
        f"{where}：标注里的图片尺寸 {declared[0]}×{declared[1]} 与图片实际尺寸 {info.width}×{info.height} 对不上",
        hint="检查标注是否对应这张图片，或者图片是否被替换、缩放过",
    )
