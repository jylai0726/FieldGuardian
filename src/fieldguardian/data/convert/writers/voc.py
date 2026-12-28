"""Pascal VOC 写出器：图片放进 JPEGImages/，每张图一个 XML 放进 Annotations/。"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from fieldguardian.common.fileio import atomic_write_text, link_or_copy
from fieldguardian.data.convert.registry import WRITERS
from fieldguardian.data.core.model import Sample


@WRITERS.register("voc", description="Pascal VOC：每张图一个 XML，像素坐标从 1 起算")
def write_voc(
    samples: list[Sample],
    out: Path,
    *,
    classes: tuple[str, ...],
    images: Path,
    task: str = "detect",
) -> list[str]:
    """把样本写成 VOC 格式，返回写出时丢弃了哪些信息的说明。"""
    dropped = lost = 0
    for sample in samples:
        link_or_copy(images / sample.id, out / "JPEGImages" / sample.id)
        if sample.status == "unlabeled":
            continue
        root = ET.Element("annotation")
        ET.SubElement(root, "filename").text = Path(sample.id).name
        size = ET.SubElement(root, "size")
        ET.SubElement(size, "width").text = str(sample.width)
        ET.SubElement(size, "height").text = str(sample.height)
        ET.SubElement(size, "depth").text = "3"
        for obj in sample.objects:
            dropped += obj.crowd
            lost += bool(obj.polygons or obj.keypoints)
            node = ET.Element("object")
            ET.SubElement(node, "name").text = obj.cls
            ET.SubElement(node, "difficult").text = "1" if obj.difficult else "0"
            box = ET.SubElement(node, "bndbox")
            values = (obj.box.x1 + 1, obj.box.y1 + 1, obj.box.x2, obj.box.y2)
            for key, value in zip(("xmin", "ymin", "xmax", "ymax"), values, strict=True):
                ET.SubElement(box, key).text = _number(value)
            root.append(node)
        ET.indent(root)
        xml = Path(sample.id).with_suffix(".xml")
        atomic_write_text(out / "Annotations" / xml, ET.tostring(root, encoding="unicode") + "\n")
    notes = [f"VOC 不保存 crowd（COCO 的 iscrowd）标记，已丢弃 {dropped} 处"] if dropped else []
    if lost:
        notes.append(f"VOC 只写得下框，{lost} 个目标的轮廓或关键点没有写出")
    return notes


def _number(value: float) -> str:
    """坐标写成最短的形式：813.0 写成 813，812.25 原样。"""
    return f"{value:.2f}".rstrip("0").rstrip(".")
