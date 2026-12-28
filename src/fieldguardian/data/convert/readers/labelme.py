"""LabelMe 读取器（只读）。"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from fieldguardian.data.convert.registry import READERS
from fieldguardian.data.convert.scan import check_format, pair, scan, source_data
from fieldguardian.data.core.errors import AnnotationError
from fieldguardian.data.core.image import align_to_display, read_image_info
from fieldguardian.data.core.model import Box, Obj, Sample, SourceData

logger = logging.getLogger(__name__)

OUTLINES = ("polygon", "rotation")


@READERS.register("labelme", description="LabelMe：每张图一个 JSON，读矩形和多边形")
def read_labelme(src: Path, *, missing_label: str = "unlabeled") -> SourceData:
    """读取一份 LabelMe 标注的数据，返回统一表示的样本和图片所在的目录。"""
    found = scan(src)
    labels, orphans = pair(found, [p for p in found.others if p.suffix.lower() == ".json"])
    check_format(found, "labelme", labels, orphans)
    samples, skipped = [], 0
    for sample_id, path in found.images.items():
        info = read_image_info(path)
        label = labels.get(sample_id)
        if label is None:
            samples.append(Sample(sample_id, info.width, info.height, missing_label))
            continue
        where = found.where(label)
        data = found.read_json(label)
        if not isinstance(data, dict) or "shapes" not in data:
            raise AnnotationError(
                f"{where}：不是 LabelMe 的标注", hint="LabelMe 的 JSON 里有 shapes"
            )
        kinds = [shape.get("shape_type", "polygon") for shape in data["shapes"]]
        objects = tuple(
            _obj(shape, kind, where)
            for shape, kind in zip(data["shapes"], kinds, strict=True)
            if kind == "rectangle" or kind in OUTLINES
        )
        skipped += len(kinds) - len(objects)
        width, height = data.get("imageWidth"), data.get("imageHeight")
        declared = (width, height) if width and height else None
        objects = align_to_display(objects, declared, info, where)
        status = "labeled" if objects else "no_objects"
        samples.append(Sample(sample_id, info.width, info.height, status, objects))
    if skipped:
        logger.warning("跳过了 %d 个既不是矩形也不是多边形的形状", skipped)
    if orphans:
        logger.warning(
            "有 %d 个标注找不到对应的图片，已跳过，例如：%s", len(orphans), found.where(orphans[0])
        )
    return source_data(found, samples)


def _obj(shape: dict[str, Any], kind: str, where: str) -> Obj:
    """把一个形状换成统一表示的目标。"""
    label = str(shape.get("label") or "").strip()
    if not label:
        raise AnnotationError(f"{where}：有一个形状没有写类别名", hint="检查 shapes 里的 label")
    try:
        points = [(float(x), float(y)) for x, y in shape["points"]]
        enough = len(points) == 2 if kind == "rectangle" else len(points) >= 3
        if not enough:
            raise ValueError
    except (KeyError, TypeError, ValueError):
        raise AnnotationError(
            f"{where}：“{label}”的 points 不对",
            hint="矩形是两个对角点，多边形至少 3 个点，写成 [[x1, y1], [x2, y2], …]",
        ) from None
    xs, ys = [x for x, _ in points], [y for _, y in points]
    outline = () if kind == "rectangle" else (tuple(v for p in points for v in p),)
    return Obj(label, Box(min(xs), min(ys), max(xs), max(ys)), polygons=outline)
