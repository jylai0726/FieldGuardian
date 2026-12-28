"""Dataset sidecar: image labels stay original; assigned context is never model input."""

import csv
import hashlib
import io
import json
import random
import sqlite3
import zipfile
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageOps

from fieldguardian.app.catalog import CROPS

VERSION = "henan-context-v1"
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp"}
# 可编辑的采集演示分布，不是病害发生概率或地区气象观测。
WINDOWS = {
    "wheat": {
        "健康": [3, 4, 5, 10, 11],
        "白粉病": [3, 4, 5],
        "秆锈病": [5, 6],
        "黑穗病": [4, 5],
        "黄斑叶枯病": [3, 4, 5],
        "壳针孢叶枯病": [3, 4, 5],
        "条锈病": [3, 4, 5],
        "叶枯病": [3, 4, 5],
        "叶锈病": [4, 5, 6],
    },
    "corn": {
        "健康": [6, 7, 8, 9],
        "北方叶枯病": [7, 8, 9],
        "普通锈病": [7, 8, 9],
        "尾孢叶斑病": [7, 8, 9],
    },
    "soybean": {
        "健康": [6, 7, 8, 9],
        "耙点病": [7, 8, 9],
        "猝死综合征": [7, 8, 9],
        "黄化花叶病": [6, 7, 8],
        "蛙眼病": [7, 8, 9],
        "细菌性斑点病": [7, 8, 9],
        "锈病": [8, 9, 10],
    },
}
REGIONS = ["周口", "驻马店", "商丘", "南阳", "新乡", "许昌", "郑州", "信阳", "安阳"]
WEIGHTS = {
    "wheat": [18, 17, 14, 14, 12, 10, 6, 3, 6],
    "corn": [19, 13, 18, 8, 16, 8, 6, 3, 9],
    "soybean": [22, 20, 14, 10, 5, 8, 4, 14, 3],
}
MEANS = {1: 2, 2: 5, 3: 11, 4: 17, 5: 23, 6: 27, 7: 29, 8: 28, 9: 23, 10: 17, 11: 10, 12: 4}


def context_for(key, crop, label):
    rng = random.Random(int(hashlib.sha256((VERSION + key).encode()).hexdigest()[:16], 16))
    month = rng.choice(WINDOWS[crop][label])
    year = rng.choice([2023, 2024, 2025])
    day = rng.randint(1, 28)
    hour = rng.choices([7, 8, 9, 10, 11, 14, 15, 16, 17], [5, 16, 21, 14, 5, 5, 15, 14, 5])[0]
    weather = rng.choices(["晴", "多云", "阴", "小雨", "雨后"], [25, 35, 22, 6, 12])[0]
    adjustment = {"晴": 2, "多云": 0, "阴": -2, "小雨": -3, "雨后": -1}[weather]
    temp = round(max(-5, min(39, rng.gauss(MEANS[month] + adjustment, 3))), 1)
    region = rng.choices(REGIONS, WEIGHTS[crop])[0]
    captured = (
        datetime(year, month, day, hour, rng.randrange(60)).isoformat(timespec="minutes") + "+08:00"
    )
    stage = (
        (
            "返青拔节"
            if month <= 3
            else "孕穗抽穗"
            if month == 4
            else "灌浆成熟"
            if month <= 6
            else "播种出苗"
        )
        if crop == "wheat"
        else ("出苗拔节" if month <= 7 else "抽雄灌浆" if crop == "corn" else "花荚鼓粒")
    )
    return captured, region, temp, weather, stage


def build_manifest(source, output):
    source, output = Path(source).resolve(), Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    target = output / "catalog.sqlite3"
    temporary = output / "catalog.build.sqlite3"
    if temporary.exists():
        temporary.unlink()
    db = sqlite3.connect(temporary)
    db.execute("""CREATE TABLE samples(id TEXT PRIMARY KEY,crop TEXT,label TEXT,container TEXT,member TEXT,
      bytes INTEGER,crc INTEGER,captured_at TEXT,region TEXT,temperature REAL,weather TEXT,growth_stage TEXT,
      context_source TEXT,context_version TEXT,original_captured_at TEXT,original_region TEXT,original_temperature REAL)""")
    for crop, spec in CROPS.items():
        folder = source / spec["name"]
        for label in spec["labels"]:
            archive = folder / f"{spec['name']} {label}.zip"
            directory = folder / f"{spec['name']} {label}"
            if archive.exists():
                with zipfile.ZipFile(archive) as package:
                    entries = [
                        (i.filename, i.file_size, i.CRC)
                        for i in package.infolist()
                        if not i.is_dir()
                        and Path(i.filename).suffix.lower() in IMAGE_EXT
                        and "__MACOSX" not in i.filename.split("/")
                    ]
                container = archive.relative_to(source).as_posix()
            elif directory.exists():
                entries = [
                    (p.relative_to(source).as_posix(), p.stat().st_size, None)
                    for p in sorted(directory.rglob("*"))
                    if p.is_file() and p.suffix.lower() in IMAGE_EXT
                ]
                container = ""
            else:
                continue
            for member, size, crc in entries:
                key = f"{container}!{member}"
                identifier = hashlib.sha256(key.encode()).hexdigest()[:24]
                values = context_for(key, crop, label)
                db.execute(
                    "INSERT INTO samples VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        identifier,
                        crop,
                        label,
                        container,
                        member,
                        size,
                        crc,
                        *values,
                        "assigned_context",
                        VERSION,
                        None,
                        None,
                        None,
                    ),
                )
    db.execute("CREATE INDEX sample_filters ON samples(crop,label,region,captured_at)")
    db.execute("CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT)")
    db.execute(
        "INSERT INTO metadata VALUES(?,?)",
        (
            "provenance",
            json.dumps(
                {
                    "description": "图像与类别来自原始数据；拍摄时间、地区、温度、天气及生育期为按可编辑规则补充的推定上下文，未核实。不能据此推导真实病害流行率或模型精度。",
                    "version": VERSION,
                    "training_inputs": ["image", "original_label"],
                    "image_and_exif_modified": False,
                    "zip_preferred_over_extracted_copy": True,
                },
                ensure_ascii=False,
            ),
        ),
    )
    db.commit()
    with (output / "samples.csv").open("w", encoding="utf-8-sig", newline="") as out:
        cursor = db.execute("SELECT * FROM samples ORDER BY crop,label,member")
        writer = csv.writer(out)
        writer.writerow([item[0] for item in cursor.description])
        writer.writerows(cursor)
    count = db.execute("SELECT COUNT(*) FROM samples").fetchone()[0]
    db.close()
    temporary.replace(target)
    from fieldguardian.common.fileio import atomic_write_text

    atomic_write_text(
        output / "README.md",
        "# 数据集上下文清单\n\n图片和原标签不变。CSV 的 context_source=assigned_context 表示人工规则补充的推定上下文；original_* 未知时为空。训练仅使用原图及原标签，不读取补充时间、地区或天气。压缩包优先，排除同类已解压副本。地区/时间分布不代表真实病害发生率。\n",
    )
    return count


def connect_catalog(path):
    if not Path(path).exists():
        return None
    db = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    return db


def thumbnail(source, row):
    base = Path(source).resolve()
    rel = row["container"] or row["member"]
    path = (base / rel).resolve()
    if not path.is_relative_to(base):
        raise ValueError("Invalid dataset path")
    if row["container"]:
        with zipfile.ZipFile(path) as package:
            info = package.getinfo(row["member"])
            if info.file_size > 30 * 1024 * 1024:
                raise ValueError("Image exceeds preview limit")
            raw = package.read(info)
    else:
        raw = path.read_bytes()
    with Image.open(io.BytesIO(raw)) as image:
        image = ImageOps.exif_transpose(image)
        image.thumbnail((480, 360))
        out = io.BytesIO()
        image.convert("RGB").save(out, "JPEG", quality=78)
    return out.getvalue()
