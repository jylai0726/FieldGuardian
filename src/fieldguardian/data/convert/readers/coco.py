"""COCO 读取器。

读取标准 COCO JSON（包含 images / annotations / categories），支持 bbox [x, y, w, h]、
iscrowd、多边形 segmentation 与 keypoints。
"""

from __future__ import annotations

import logging
from collections import Counter
from pathlib import Path, PurePosixPath
from typing import Any

from fieldguardian.data.convert.registry import READERS
from fieldguardian.data.convert.scan import Scan, identity, scan, source_data
from fieldguardian.data.core.errors import AnnotationError
from fieldguardian.data.core.image import align_to_display, read_image_info
from fieldguardian.data.core.model import Box, Obj, Sample, SourceData

logger = logging.getLogger(__name__)


@READERS.register("coco", description="COCO：单个 JSON 汇总全量标注，bbox 为 [x, y, w, h]")
def read_coco(src: Path, *, missing_label: str = "unlabeled") -> SourceData:
    """读取一份 COCO JSON 格式的数据，返回统一表示的样本和图片所在的目录。"""
    found = scan(src)
    json_files = [p for p in found.others if p.suffix.lower() == ".json"]
    coco_files: list[tuple[Path, dict[str, Any]]] = []
    for jf in json_files:
        data = found.read_json(jf)
        if isinstance(data, dict) and {"images", "annotations", "categories"} <= set(data):
            coco_files.append((jf, data))
    if not coco_files:
        raise AnnotationError(
            f"{src} 下没有找到包含 images/annotations/categories 的 COCO JSON 文件",
            hint="检查 source.format 是否写错，或确认导出的 COCO JSON 是否在目录中",
        )

    by_basename = Counter(PurePosixPath(sid).name for sid in found.images)
    basename_to_id = {PurePosixPath(sid).name: sid for sid in found.images}
    matched_records: dict[str, tuple[str, tuple[int, int] | None, list[Obj]]] = {}

    for jf, data in coco_files:
        where = found.where(jf)
        categories = _parse_categories(data["categories"], where)
        image_map: dict[int, tuple[str, tuple[int, int] | None]] = {}
        for img in data["images"]:
            try:
                img_id = int(img["id"])
                file_name = str(img["file_name"]).replace("\\", "/")
            except (KeyError, TypeError, ValueError):
                raise AnnotationError(
                    f"{where}：images 中存在缺少 id 或 file_name 的条目",
                    hint="检查 COCO JSON 的 images 列表",
                ) from None
            sample_id = _resolve_sample_id(file_name, found, by_basename, basename_to_id)
            if sample_id is None:
                logger.warning("%s：图片 %s 在目录中找不到，已跳过", where, file_name)
                continue
            w, h = img.get("width"), img.get("height")
            declared = (int(w), int(h)) if w and h else None
            image_map[img_id] = (sample_id, declared)
            matched_records.setdefault(sample_id, (where, declared, []))

        for ann in data["annotations"]:
            try:
                img_id = int(ann["image_id"])
                cat_id = int(ann["category_id"])
            except (KeyError, TypeError, ValueError):
                raise AnnotationError(
                    f"{where}：annotations 中存在缺少 image_id 或 category_id 的条目",
                    hint="检查 COCO JSON 的 annotations 列表",
                ) from None
            if img_id not in image_map:
                continue
            if cat_id not in categories:
                raise AnnotationError(
                    f"{where}：category_id={cat_id} 不在 categories 表中",
                    hint="检查 categories 列表是否完整",
                )
            sample_id, _ = image_map[img_id]
            matched_records[sample_id][2].append(_parse_ann(ann, categories[cat_id], where))

    samples: list[Sample] = []
    for sample_id, path in found.images.items():
        info = read_image_info(path)
        rec = matched_records.get(sample_id)
        if rec is None:
            samples.append(Sample(sample_id, info.width, info.height, missing_label))
            continue
        where, declared, objs = rec
        aligned = align_to_display(tuple(objs), declared, info, where)
        status = "labeled" if aligned else "no_objects"
        samples.append(Sample(sample_id, info.width, info.height, status, aligned))
    return source_data(found, samples)


def _parse_categories(raw: Any, where: str) -> dict[int, str]:
    """解析 COCO categories 为 {id: name}。"""
    if not isinstance(raw, list) or not raw:
        raise AnnotationError(f"{where}：categories 应为非空列表", hint="补全类别定义")
    result: dict[int, str] = {}
    for item in raw:
        try:
            cid = int(item["id"])
            name = str(item["name"]).strip()
            if not name:
                raise ValueError
        except (KeyError, TypeError, ValueError):
            raise AnnotationError(
                f"{where}：categories 中存在缺少 id 或 name 的条目", hint="检查类别表"
            ) from None
        result[cid] = name
    return result


def _resolve_sample_id(
    file_name: str,
    found: Scan,
    by_basename: Counter[str],
    basename_to_id: dict[str, str],
) -> str | None:
    """把 COCO 的 file_name 匹配到扫描得到的 sample_id。"""
    cand = identity(Path(file_name))
    if cand in found.images:
        return cand
    base = PurePosixPath(file_name).name
    if by_basename[base] == 1:
        return basename_to_id[base]
    return None


def _parse_ann(ann: dict[str, Any], cls_name: str, where: str) -> Obj:
    """把单条 COCO annotation 转为 Obj。"""
    try:
        x, y, w, h = (float(v) for v in ann["bbox"])
    except (KeyError, TypeError, ValueError):
        raise AnnotationError(
            f"{where}：标注缺少有效的 bbox（应为 [x, y, w, h]）", hint="检查 annotations[*].bbox"
        ) from None
    polygons: list[tuple[float, ...]] = []
    seg = ann.get("segmentation")
    if isinstance(seg, list):
        for poly in seg:
            if isinstance(poly, list) and len(poly) >= 6 and len(poly) % 2 == 0:
                polygons.append(tuple(float(v) for v in poly))
    keypoints: list[tuple[float, float, int]] = []
    raw_kpts = ann.get("keypoints")
    if isinstance(raw_kpts, list) and len(raw_kpts) >= 3 and len(raw_kpts) % 3 == 0:
        for i in range(0, len(raw_kpts), 3):
            keypoints.append((float(raw_kpts[i]), float(raw_kpts[i + 1]), int(raw_kpts[i + 2])))
    return Obj(
        cls=cls_name,
        box=Box(x, y, x + w, y + h),
        crowd=bool(ann.get("iscrowd", 0)),
        polygons=tuple(polygons),
        keypoints=tuple(keypoints),
    )
