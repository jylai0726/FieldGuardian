"""数据核心与多格式转换 fieldguardian.data 单元测试（ADR 0013、ADR 0014）。"""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from fieldguardian.common.errors import ConfigError
from fieldguardian.common.fileio import write_json
from fieldguardian.data.convert.registry import READERS, WRITERS
from fieldguardian.data.convert.service import convert_dataset, new_dataset_config
from fieldguardian.data.core.config import load_dataset_config, parse_dataset_config
from fieldguardian.data.core.image import align_to_display, read_image_info
from fieldguardian.data.core.manifest import read_manifest, write_manifest
from fieldguardian.data.core.model import Box, Obj, Sample
from fieldguardian.data.core.tasks import guess_task


def _make_img(path: Path, size: tuple[int, int] = (200, 100), orientation: int = 1) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", size, (48, 128, 60))
    if orientation != 1:
        exif = img.getexif()
        exif[0x0112] = orientation
        img.save(path, format="JPEG", exif=exif)
    else:
        img.save(path, format="JPEG")


def test_model_manifest_exif_and_config_validation(tmp_path: Path):
    s = Sample(
        id="field1/a.jpg",
        width=200,
        height=100,
        status="labeled",
        objects=(Obj("wheat_rust", Box(10.004, 20.0, 90.0, 80.0)),),
    )
    mf = tmp_path / "manifest.jsonl"
    assert write_manifest(mf, [s]) == 1
    assert read_manifest(mf) == [s]
    assert guess_task([s]) == "detect"

    # EXIF 方向 6（顺时针 90°）：原始 200x100，显示 100x200
    rotated = tmp_path / "rot.jpg"
    _make_img(rotated, size=(200, 100), orientation=6)
    info = read_image_info(rotated)
    assert (info.width, info.height) == (100, 200)
    aligned = align_to_display(s.objects, (200, 100), info, "rot.xml")
    assert aligned[0].box == Box(20.0, 10.0, 80.0, 90.0)

    with pytest.raises(ConfigError) as exc_info:
        parse_dataset_config(
            {
                "name": "wheat",
                "source": {"format": "voc", "dir": "wheat"},
                "classes": ["a"],
                "taks": "detect",
            },
            name="wheat",
            where="configs/datasets/wheat.yaml",
        )
    assert "task" in (exc_info.value.hint or "")


def test_readers_writers_and_four_format_round_trip(workspace: Path):
    assert {"voc", "yolo", "labelme", "coco"} <= set(READERS.names())
    assert {"voc", "yolo", "coco"} <= set(WRITERS.names())

    # 1. 构造一份 LabelMe 原始数据（含矩形 + 多边形 + 未标注图）
    raw_dir = workspace / "data" / "raw" / "wheat_demo"
    _make_img(raw_dir / "images" / "a.jpg", (200, 100))
    _make_img(raw_dir / "images" / "b.jpg", (200, 100))
    write_json(
        raw_dir / "labels" / "a.json",
        {
            "imageWidth": 200,
            "imageHeight": 100,
            "shapes": [
                {
                    "label": "wheat_rust",
                    "shape_type": "rectangle",
                    "points": [[10, 20], [110, 70]],
                },
                {
                    "label": "powdery_mildew",
                    "shape_type": "rectangle",
                    "points": [[120, 10], [180, 90]],
                },
            ],
        },
    )

    # 2. 自动生成配置初稿并校验
    created = new_dataset_config("wheat_demo", "labelme")
    assert created.created is True
    assert set(created.classes) == {"wheat_rust", "powdery_mildew"}
    cfg = load_dataset_config("wheat_demo")

    # 3. LabelMe -> YOLO -> VOC -> COCO 链式往返转换并验证坐标零漂移
    res_yolo = convert_dataset(cfg, "yolo")
    assert res_yolo.samples == 2
    assert res_yolo.statuses == {"labeled": 1, "no_objects": 0, "unlabeled": 1}
    assert (res_yolo.output / "classes.txt").is_file()
    assert (res_yolo.output / "labels" / "a.txt").is_file()
    assert not (res_yolo.output / "labels" / "b.txt").exists()

    # 读回 YOLO，写出 COCO，再读回 COCO，写出 VOC，再读回 VOC
    yolo_back = READERS.get("yolo")(res_yolo.output)
    assert len(yolo_back.samples) == 2

    coco_out = workspace / "data" / "processed" / "wheat_demo" / "convert" / "coco"
    WRITERS.get("coco")(
        yolo_back.samples, coco_out, classes=cfg.classes, images=yolo_back.images, task="detect"
    )
    assert (coco_out / "annotations.json").is_file()
    coco_back = READERS.get("coco")(coco_out)
    assert coco_back.samples == yolo_back.samples

    voc_out = workspace / "data" / "processed" / "wheat_demo" / "convert" / "voc"
    WRITERS.get("voc")(
        coco_back.samples, voc_out, classes=cfg.classes, images=coco_back.images, task="detect"
    )
    voc_back = READERS.get("voc")(voc_out)
    assert voc_back.samples == yolo_back.samples
