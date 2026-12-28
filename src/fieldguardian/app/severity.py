"""Lesion segmentation/detection severity grading (0-4) and batch Disease Index (DI) aggregation."""

import json
from datetime import datetime, timedelta, timezone

import numpy as np
from PIL import Image, ImageOps
from scipy import ndimage

TZ = timezone(timedelta(hours=8))

GRADE_LABELS = ("健康", "轻度", "中度", "重度", "极重度")


def now_iso():
    return datetime.now(TZ).isoformat(timespec="seconds")


def level_from_metrics(area_ratio, count, is_healthy=False):
    if is_healthy or (area_ratio <= 0.001 and count == 0):
        return 0, GRADE_LABELS[0]
    if area_ratio > 0.40 or count > 12:
        return 4, GRADE_LABELS[4]
    if area_ratio > 0.20 or count > 6:
        return 3, GRADE_LABELS[3]
    if area_ratio > 0.05 or count > 2:
        return 2, GRADE_LABELS[2]
    return 1, GRADE_LABELS[1]


def level_from_di(di):
    if di <= 0.0:
        return 0, GRADE_LABELS[0]
    if di <= 15.0:
        return 1, GRADE_LABELS[1]
    if di <= 35.0:
        return 2, GRADE_LABELS[2]
    if di <= 60.0:
        return 3, GRADE_LABELS[3]
    return 4, GRADE_LABELS[4]


def analyze_lesions_from_image(image_source, primary_label, confidence=0.8):
    """Pure numpy+scipy leaf-lesion color/texture segmentation fallback when using classification weights.
    Accepts file path, PIL.Image, or OpenCV BGR ndarray (zero disk I/O for live streams).
    Returns normalized bounding boxes, lesion area ratio relative to leaf foreground, and cluster count.
    """
    if not primary_label or primary_label == "健康":
        return {
            "lesion_area_ratio": 0.0,
            "detection_count": 0,
            "detections": [],
            "severity_level": 0,
            "grade_label": GRADE_LABELS[0],
            "severity_method": "color_texture_seg",
        }

    if isinstance(image_source, Image.Image):
        img = image_source.convert("RGB").copy()
    elif isinstance(image_source, np.ndarray):
        arr = image_source
        if arr.ndim == 3 and arr.shape[2] >= 3:
            # OpenCV BGR -> RGB
            img = Image.fromarray(arr[:, :, 2::-1].copy(), mode="RGB")
        else:
            img = Image.fromarray(arr).convert("RGB")
    else:
        with Image.open(image_source) as raw:
            img = ImageOps.exif_transpose(raw).convert("RGB")
            img.load()

    img.thumbnail((256, 256))
    rgb = np.asarray(img, dtype=np.float32) / 255.0
    hsv = np.asarray(img.convert("HSV"), dtype=np.float32)

    h_img, w_img = rgb.shape[:2]
    r, g, b = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]
    h_ch = hsv[:, :, 0] * (360.0 / 255.0)
    s_ch = hsv[:, :, 1] / 255.0
    v_ch = hsv[:, :, 2] / 255.0

    # Estimate plant leaf foreground (green + chlorotic yellow-green + brownish plant tissue, excluding bright white sky / deep black shadow)
    exg = 2.0 * g - r - b
    leaf_mask = (exg > 0.04) | ((h_ch >= 18) & (h_ch <= 165) & (s_ch > 0.14) & (v_ch > 0.12))
    leaf_mask = ndimage.binary_closing(leaf_mask, iterations=2)
    leaf_pixels = int(np.sum(leaf_mask))
    total_pixels = h_img * w_img
    if leaf_pixels < total_pixels * 0.08:
        leaf_mask = np.ones((h_img, w_img), dtype=bool)
        leaf_pixels = total_pixels

    # Lesion heuristics by symptom family:
    # - powdery mildew ('白粉'): bright low-saturation patches inside leaf
    # - rust / blight / spot: orange-brown / yellow-chlorotic / dark necrotic patches on leaf
    if "白粉" in primary_label:
        lesion_mask = leaf_mask & (s_ch < 0.22) & (v_ch > 0.58)
    else:
        rust_or_yellow = (h_ch >= 10) & (h_ch <= 56) & (s_ch >= 0.24) & (v_ch >= 0.16)
        necrotic = (r > g * 0.92) & (v_ch < 0.48) & (s_ch >= 0.14)
        lesion_mask = leaf_mask & (rust_or_yellow | necrotic)

    lesion_mask = ndimage.binary_opening(lesion_mask, iterations=1)
    lesion_mask = ndimage.binary_closing(lesion_mask, iterations=1)

    labeled, num_features = ndimage.label(lesion_mask)
    min_blob = max(12, int(leaf_pixels * 0.0025))
    detections = []
    valid_lesion_pixels = 0

    if num_features > 0:
        slices = ndimage.find_objects(labeled)
        blobs = []
        for idx, slc in enumerate(slices, start=1):
            if slc is None:
                continue
            ys, xs = slc
            area = int(np.sum(labeled[slc] == idx))
            if area < min_blob:
                continue
            valid_lesion_pixels += area
            blobs.append(
                (area, xs.start / w_img, ys.start / h_img, xs.stop / w_img, ys.stop / h_img)
            )
        blobs.sort(key=lambda item: item[0], reverse=True)
        for area, x1, y1, x2, y2 in blobs[:12]:
            detections.append(
                {
                    "label": primary_label,
                    "confidence": round(float(confidence), 3),
                    "bbox": [round(x1, 4), round(y1, 4), round(x2, 4), round(y2, 4)],
                    "area_ratio": round(area / max(leaf_pixels, 1), 4),
                }
            )

    area_ratio = round(min(1.0, valid_lesion_pixels / max(leaf_pixels, 1)), 4)
    count = len(detections)
    # If classified as diseased with solid confidence but visual cue is subtle, assign at least level 1 mild
    if count == 0 and area_ratio < 0.005:
        area_ratio = 0.015
        count = 1
        detections = [
            {
                "label": primary_label,
                "confidence": round(float(confidence), 3),
                "bbox": [0.22, 0.22, 0.78, 0.78],
                "area_ratio": 0.015,
                "note": "整图分类弱病斑提示区域",
            }
        ]

    level, grade_label = level_from_metrics(area_ratio, count, is_healthy=False)
    return {
        "lesion_area_ratio": area_ratio,
        "detection_count": count,
        "detections": detections,
        "severity_level": level,
        "grade_label": grade_label,
        "severity_method": "color_texture_seg",
    }


def upsert_photo_severity(db, task, photo_id, model_id, primary_target, severity_info):
    zone_id = task["zone_id"] or "zone_1"
    existing = db.execute(
        "SELECT id FROM severity_reports WHERE task_id=? AND photo_id=?",
        (task["id"], photo_id),
    ).fetchone()
    level = int(severity_info["severity_level"])
    grade_label = severity_info.get("grade_label") or GRADE_LABELS[level]
    area_ratio = float(severity_info.get("lesion_area_ratio") or 0.0)
    count = int(severity_info.get("detection_count") or 0)
    overlay = json.dumps(
        {
            "detections": severity_info.get("detections", []),
            "severity_method": severity_info.get("severity_method", "color_texture_seg"),
        },
        ensure_ascii=False,
    )
    di_single = round((level / 4.0) * 100.0, 2)
    stamp = now_iso()

    if existing:
        db.execute(
            """UPDATE severity_reports SET zone_id=?, model_id=?, primary_target=?,
            lesion_area_ratio=?, detection_count=?, severity_level=?, disease_index=?,
            grade_label=?, overlay_json=?, created_at=? WHERE id=?""",
            (
                zone_id,
                model_id,
                primary_target,
                area_ratio,
                count,
                level,
                di_single,
                grade_label,
                overlay,
                stamp,
                existing["id"],
            ),
        )
        report_id = existing["id"]
    else:
        cur = db.execute(
            """INSERT INTO severity_reports
            (task_id, zone_id, photo_id, model_id, primary_target, lesion_area_ratio,
             detection_count, severity_level, disease_index, grade_label, overlay_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                task["id"],
                zone_id,
                photo_id,
                model_id,
                primary_target,
                area_ratio,
                count,
                level,
                di_single,
                grade_label,
                overlay,
                stamp,
            ),
        )
        report_id = cur.lastrowid

    recompute_batch_severity(db, task["id"], zone_id)
    return report_id


def recompute_batch_severity(db, task_id, zone_id=None):
    """Aggregate all photo-level severity reports in a task into the authoritative batch Disease Index (DI)."""
    rows = db.execute(
        """SELECT * FROM severity_reports
        WHERE task_id=? AND photo_id IS NOT NULL ORDER BY id""",
        (task_id,),
    ).fetchall()
    if not rows:
        return None

    zone_id = zone_id or rows[0]["zone_id"]
    n = len(rows)
    effective_levels = [
        int(r["manual_override_level"])
        if r["manual_override_level"] is not None
        else int(r["severity_level"])
        for r in rows
    ]
    di = round((sum(effective_levels) / (n * 4.0)) * 100.0, 2)
    batch_level, batch_label = level_from_di(di)

    # Determine dominant non-healthy disease target across the batch
    target_counts = {}
    for r, lv in zip(rows, effective_levels, strict=False):
        t = r["primary_target"]
        if t and t != "健康" and lv > 0:
            target_counts[t] = target_counts.get(t, 0) + lv
    primary_target = max(target_counts, key=target_counts.get) if target_counts else "健康"
    if primary_target == "健康":
        batch_level, batch_label, di = 0, GRADE_LABELS[0], 0.0

    avg_area = round(sum(float(r["lesion_area_ratio"] or 0.0) for r in rows) / n, 4)
    total_count = sum(int(r["detection_count"] or 0) for r in rows)
    model_id = next((r["model_id"] for r in rows if r["model_id"]), None)
    summary_overlay = json.dumps(
        {
            "sample_count": n,
            "distribution": {str(k): effective_levels.count(k) for k in range(5)},
            "max_photo_level": max(effective_levels),
            "formula": "DI = sum(n_k * k) / (N * 4) * 100",
        },
        ensure_ascii=False,
    )

    existing = db.execute(
        "SELECT id FROM severity_reports WHERE task_id=? AND photo_id IS NULL",
        (task_id,),
    ).fetchone()
    stamp = now_iso()
    if existing:
        db.execute(
            """UPDATE severity_reports SET zone_id=?, model_id=?, primary_target=?,
            lesion_area_ratio=?, detection_count=?, severity_level=?, disease_index=?,
            grade_label=?, overlay_json=?, created_at=? WHERE id=?""",
            (
                zone_id,
                model_id,
                primary_target,
                avg_area,
                total_count,
                batch_level,
                di,
                batch_label,
                summary_overlay,
                stamp,
                existing["id"],
            ),
        )
        batch_id = existing["id"]
    else:
        cur = db.execute(
            """INSERT INTO severity_reports
            (task_id, zone_id, photo_id, model_id, primary_target, lesion_area_ratio,
             detection_count, severity_level, disease_index, grade_label, overlay_json, created_at)
            VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                task_id,
                zone_id,
                model_id,
                primary_target,
                avg_area,
                total_count,
                batch_level,
                di,
                batch_label,
                summary_overlay,
                stamp,
            ),
        )
        batch_id = cur.lastrowid
    return db.execute("SELECT * FROM severity_reports WHERE id=?", (batch_id,)).fetchone()
