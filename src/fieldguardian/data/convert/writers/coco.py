"""COCO 写出器：图片放进 images/，全量标注写成 annotations.json。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fieldguardian.common.fileio import link_or_copy, write_json
from fieldguardian.data.convert.registry import WRITERS
from fieldguardian.data.core.errors import AnnotationError
from fieldguardian.data.core.model import Sample


@WRITERS.register("coco", description="COCO：单个 JSON 汇总全量标注，bbox 为 [x, y, w, h]")
def write_coco(
    samples: list[Sample],
    out: Path,
    *,
    classes: tuple[str, ...],
    images: Path,
    task: str = "detect",
) -> list[str]:
    """把样本写成标准 COCO JSON 格式，返回写出时丢弃了哪些信息的说明。"""
    cat_ids = {name: i + 1 for i, name in enumerate(classes)}
    categories = [{"id": cid, "name": name} for name, cid in cat_ids.items()]
    coco_images: list[dict[str, Any]] = []
    annotations: list[dict[str, Any]] = []
    dropped_difficult = 0
    ann_id = 1
    img_id = 1

    for sample in samples:
        link_or_copy(images / sample.id, out / "images" / sample.id)
        if sample.status == "unlabeled":
            continue
        coco_images.append(
            {
                "id": img_id,
                "file_name": sample.id,
                "width": sample.width,
                "height": sample.height,
            }
        )
        for obj in sample.objects:
            if obj.cls not in cat_ids:
                raise AnnotationError(
                    f"样本 {sample.id} 的类别“{obj.cls}”不在类别表里",
                    hint="在数据集配置的 classes 里加上它，或者修正标注",
                )
            dropped_difficult += int(obj.difficult)
            ann: dict[str, Any] = {
                "id": ann_id,
                "image_id": img_id,
                "category_id": cat_ids[obj.cls],
                "bbox": [obj.box.x1, obj.box.y1, obj.box.width, obj.box.height],
                "area": round(obj.box.width * obj.box.height, 2),
                "iscrowd": 1 if obj.crowd else 0,
            }
            if obj.polygons:
                ann["segmentation"] = [list(p) for p in obj.polygons]
            if obj.keypoints:
                flat: list[float | int] = []
                num_kpts = 0
                for x, y, v in obj.keypoints:
                    flat.extend([x, y, v])
                    if v > 0:
                        num_kpts += 1
                ann["keypoints"] = flat
                ann["num_keypoints"] = num_kpts
            annotations.append(ann)
            ann_id += 1
        img_id += 1

    write_json(
        out / "annotations.json",
        {"images": coco_images, "annotations": annotations, "categories": categories},
    )
    notes: list[str] = []
    if dropped_difficult:
        notes.append(f"COCO 不保存 VOC 的 difficult 标记，已丢弃 {dropped_difficult} 处")
    return notes
