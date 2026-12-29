"""Build versioned, offline, sanitized model archive bundle (models/release/model-archives-v2.json).

Reads local release/ONNX manifests, audit counts, split statistics, detection plugin logs, and
authorized open-licensed atlas images to produce a self-contained lightweight archive that:
- Strips all local absolute paths and raw per-image training manifests;
- Keeps exact M3 numbers without mixing 128px historical runs, 60-image demo indexes, or router totals;
- Separates weakly-supervised pseudo-label detector validation from independent human-box evaluation;
- Runs real local ONNX inference on authorized CC/PD images to populate verified inference examples.
"""

from __future__ import annotations

import collections
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from fieldguardian.app.onnx_engine import (  # noqa: E402
    onnx_runtime_available,
    predict_classify_onnx,
    predict_detect_onnx,
)
from fieldguardian.common.fileio import write_json  # noqa: E402

CROP_LABELS_ZH = {"wheat": "小麦", "corn": "玉米", "soybean": "大豆"}

CLASSIFIER_META = {
    "wheat": {
        "model_id": "wheat_disease_v2",
        "display_name": "小麦病害分类模型 (YOLOv8n-cls)",
        "accent": "wheat-gold",
        "card_order": 1,
        "pipeline_note": "由作物路由器 (router-yolov8n-cls-v2-img224) 自动识别为小麦后进入本分类器，输出 9 类（8 类病害 + 健康）温度校准概率。",
    },
    "corn": {
        "model_id": "corn_disease_v2",
        "display_name": "玉米病害分类模型 (YOLOv8n-cls)",
        "accent": "corn-orange",
        "card_order": 2,
        "pipeline_note": "由作物路由器 (router-yolov8n-cls-v2-img224) 自动识别为玉米后进入本分类器，输出 4 类（3 类病害 + 健康）温度校准概率。",
    },
    "soybean": {
        "model_id": "soybean_disease_v2",
        "display_name": "大豆病害分类模型 (YOLOv8n-cls)",
        "accent": "soybean-green",
        "card_order": 3,
        "pipeline_note": "由作物路由器 (router-yolov8n-cls-v2-img224) 自动识别为大豆后进入本分类器，输出 7 类（6 类病害 + 健康）温度校准概率。",
    },
}


def _read_det_results_csv(csv_path: Path) -> list[dict]:
    if not csv_path.is_file():
        return []
    rows: list[dict] = []
    with csv_path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            cleaned = {k.strip(): v.strip() for k, v in row.items() if k}
            epoch = int(float(cleaned.get("epoch", 0)))
            if epoch <= 0:
                continue
            rows.append(
                {
                    "stage": "pseudo_label_train",
                    "epoch": epoch,
                    "elapsed_seconds": round(float(cleaned.get("time", 0.0)), 2),
                    "train_loss": round(
                        float(cleaned.get("train/box_loss", 0.0))
                        + float(cleaned.get("train/cls_loss", 0.0))
                        + float(cleaned.get("train/dfl_loss", 0.0)),
                        5,
                    ),
                    "val_loss": round(
                        float(cleaned.get("val/box_loss", 0.0))
                        + float(cleaned.get("val/cls_loss", 0.0))
                        + float(cleaned.get("val/dfl_loss", 0.0)),
                        5,
                    ),
                    "precision": round(float(cleaned.get("metrics/precision(B)", 0.0)), 5),
                    "recall": round(float(cleaned.get("metrics/recall(B)", 0.0)), 5),
                    "map50": round(float(cleaned.get("metrics/mAP50(B)", 0.0)), 5),
                    "map50_95": round(float(cleaned.get("metrics/mAP50-95(B)", 0.0)), 5),
                    "lr": float(cleaned.get("lr/pg0", 0.0)),
                    "log_source": "training/runs/wheat_lesion_det_v1/results.csv",
                    "extra": {
                        "train_box_loss": float(cleaned.get("train/box_loss", 0.0)),
                        "train_cls_loss": float(cleaned.get("train/cls_loss", 0.0)),
                        "train_dfl_loss": float(cleaned.get("train/dfl_loss", 0.0)),
                        "val_box_loss": float(cleaned.get("val/box_loss", 0.0)),
                        "val_cls_loss": float(cleaned.get("val/cls_loss", 0.0)),
                        "val_dfl_loss": float(cleaned.get("val/dfl_loss", 0.0)),
                    },
                }
            )
    return rows


def _build_classifier_examples(
    crop: str,
    onnx_spec: dict,
    atlas_images: list[dict],
    temperature: float,
) -> list[dict]:
    onnx_path = ROOT / "models" / "onnx" / onnx_spec["file"]
    if not onnx_path.is_file() or not onnx_runtime_available():
        return []
    idx_names = {int(k): v for k, v in (onnx_spec.get("idx_names") or {}).items()}
    names_map = onnx_spec.get("names") or {}
    imgsz = int(onnx_spec.get("image_size", 224))
    chosen: list[dict] = []
    seen_labels: set[str] = set()
    for img in atlas_images:
        if img.get("crop") != crop or img.get("license_status") != "verified_redistributable":
            continue
        if img.get("label") in seen_labels and len(chosen) >= 4:
            continue
        local_path = ROOT / img["image_url"].lstrip("/")
        if not local_path.is_file():
            continue
        raw_arr, cal_arr = predict_classify_onnx(
            onnx_path,
            local_path,
            imgsz,
            expected_sha256=onnx_spec.get("sha256"),
            temperature=temperature,
        )
        cal_list = cal_arr.tolist()
        raw_list = raw_arr.tolist()
        top_idxs = sorted(range(len(cal_list)), key=lambda i: cal_list[i], reverse=True)[:3]
        candidates = []
        for idx in top_idxs:
            ck = idx_names.get(idx, f"c{idx:02d}")
            candidates.append(
                {
                    "label": names_map.get(ck, ck),
                    "confidence": round(float(cal_list[idx]), 4),
                    "raw_confidence": round(float(raw_list[idx]), 4),
                }
            )
        top = candidates[0] if candidates else {"label": "未知", "confidence": 0.0}
        chosen.append(
            {
                "id": f"ex-{crop}-{img['image_id']}",
                "crop": crop,
                "truth_label": img["label"],
                "image_url": img["image_url"],
                "thumb_url": img["thumb_url"],
                "source_label": f"Wikimedia Commons（{img['license']}）· {img['source_title']}",
                "license": img["license"],
                "author_or_org": img["author_or_org"],
                "predicted_label": top["label"],
                "confidence": top["confidence"],
                "candidates": candidates,
                "detections": [],
                "supports_gradcam": False,
                "supports_bbox": False,
                "note": "本示例使用已核验开源授权图经本地 ONNX 分类器实际推理生成；分类模型输出整图类别分数，不含病斑定位框。",
            }
        )
        seen_labels.add(img["label"])
        if len(chosen) >= 5:
            break
    return chosen


def _build_detector_examples(det_meta: dict, atlas_images: list[dict]) -> list[dict]:
    wpath = ROOT / "models" / "registry" / det_meta["model_id"] / det_meta["weights"]
    if not wpath.is_file() or not onnx_runtime_available():
        return []
    imgsz = int(det_meta.get("image_size", 320))
    labels_map = det_meta.get("labels") or {"0": "叶部病斑"}
    sha = (det_meta.get("metrics") or {}).get("sha256")
    chosen: list[dict] = []
    for img in atlas_images:
        if img.get("crop") != "wheat" or img.get("label") == "健康":
            continue
        if img.get("license_status") != "verified_redistributable":
            continue
        local_path = ROOT / img["image_url"].lstrip("/")
        if not local_path.is_file():
            continue
        dets = predict_detect_onnx(wpath, local_path, imgsz=imgsz, expected_sha256=sha)
        formatted = [
            {
                "label": labels_map.get(str(d["cls_id"]), f"target_{d['cls_id']}"),
                "confidence": round(float(d["confidence"]), 4),
                "bbox": d["bbox"],
                "area_ratio": d["area_ratio"],
            }
            for d in dets[:10]
        ]
        top_conf = max((d["confidence"] for d in formatted), default=None)
        chosen.append(
            {
                "id": f"ex-det-{img['image_id']}",
                "crop": "wheat",
                "truth_label": img["label"],
                "image_url": img["image_url"],
                "thumb_url": img["thumb_url"],
                "source_label": f"Wikimedia Commons（{img['license']}）· {img['source_title']}",
                "license": img["license"],
                "author_or_org": img["author_or_org"],
                "predicted_label": "叶部病斑" if formatted else "未检出病斑框",
                "confidence": top_conf,
                "candidates": ([{"label": "叶部病斑", "confidence": top_conf}] if top_conf is not None else []),
                "detections": formatted,
                "supports_gradcam": False,
                "supports_bbox": True,
                "note": (
                    f"弱监督检测原型实际 ONNX 推理结果：检出 {len(formatted)} 个候选病斑框，仅供参考，不代表人工标注框评测精度。"
                    if formatted
                    else "弱监督检测原型在当前阈值下未检出候选病斑框（原图为开放授权参考样本）。"
                ),
            }
        )
        if len(chosen) >= 4:
            break
    return chosen


def build_archives() -> dict:
    rel_manifest = json.loads((ROOT / "models/release/manifest.json").read_text(encoding="utf-8"))
    onnx_manifest = json.loads((ROOT / "models/onnx/manifest.onnx.json").read_text(encoding="utf-8"))
    pipeline_raw = json.loads((ROOT / "models/release/pipeline.json").read_text(encoding="utf-8"))
    audit_report = json.loads((ROOT / "training/audit-report.json").read_text(encoding="utf-8"))
    train_manifest = json.loads((ROOT / "training/manifest.json").read_text(encoding="utf-8"))
    det_plugin = json.loads(
        (ROOT / "models/registry/wheat_lesion_det_v1/plugin.json").read_text(encoding="utf-8")
    )
    atlas_manifest_path = ROOT / "static/disease-atlas/manifest.json"
    atlas_images = (
        json.loads(atlas_manifest_path.read_text(encoding="utf-8")).get("images", [])
        if atlas_manifest_path.is_file()
        else []
    )

    # Exact per-class split counts from training/manifest.json (no raw per-image records kept!)
    split_counts = collections.Counter(
        (s["crop"], s["split"], s["class_key"], s["label"])
        for s in train_manifest.get("samples", [])
    )

    release_batch = rel_manifest["release"]
    released_at = rel_manifest.get("created_at")
    onnx_exported_at = onnx_manifest.get("exported_at")
    temperature = float(onnx_manifest.get("temperature") or rel_manifest.get("calibration", {}).get("temperature", 1.0))

    # Dataset versions (sanitized — zero local absolute paths!)
    dataset_versions = [
        {
            "id": "henan-cls-dedup-v2",
            "name": "农田卫士三作物病害分类去重划分数据集 (v2)",
            "data_type": "整图 RGB 作物叶片/植株病害照片（输入缩放 224×224）",
            "annotation_method": "压缩包目录级原始病害分类标签（保留原标签，未做病原级复检）",
            "total_original_count": int(audit_report.get("total_original", 14971)),
            "dedup_group_count": int(audit_report.get("groups", 12098)),
            "delivered_sample_count": 60,
            "capture_start": None,
            "capture_end": None,
            "capture_time_precision": "none",
            "capture_time_status": "暂无记录",
            "location_text": None,
            "location_granularity": "none",
            "location_status": "暂无记录",
            "license_summary": "原始归档图片授权与采集出处待核实（不随精简运行包分发原训练全集）",
            "evidence_note": (
                "原始文件 14,971 张为去重前总数；经 SHA256 + 精确像素哈希 + pHash64 分组防泄漏后，"
                "三分类器共选用 5,990 张（训练 4,122 / 验证 883 / 独立测试 885 / 演示 100）。"
                "精简包索引的 60 张样例与补充情境 henan-context-v1 均不作为训练总量或实采时间/地点依据；2026-12-29 核查精简归档 20 个压缩包的 60 张图片，按 SHA256 匹配到本批次清单 33 张，其中未找到有效原始拍摄日期或完整 GPS 坐标。其余样例不推断本批次的采集时间或地点。"
                "模型批次名中的 henan 也不证明实采地点。"
            ),
            "verification_status": "待核实",
            "extra": {
                "conflicting_groups_excluded": int(audit_report.get("conflicting_groups", 0)),
                "duplicate_members_total": int(audit_report.get("duplicate_members", 0)),
                "fingerprint_method": audit_report.get("fingerprint_method", ""),
                "inputs": audit_report.get("inputs", ["image", "original_label"]),
                "excluded_inputs": audit_report.get("excluded_inputs", ["date", "region", "temperature", "weather"]),
                "classifier_totals": {"train": 4122, "val": 883, "test": 885, "demo": 100, "grand_total": 5990},
            },
            "sources": [
                {
                    "id": "src-cls-orig-archive",
                    "source_name": "项目整理三作物原始归档压缩包（小麦 9 类 / 玉米 4 类 / 大豆 7 类）",
                    "source_type": "离线归档图像集",
                    "license": "原始分发授权待核实（训练全集不随运行包分发）",
                    "known_coverage_count": 5990,
                    "unknown_coverage_count": 0,
                    "capture_time_range": None,
                    "capture_time_status": "暂无记录",
                    "location_text": None,
                    "location_status": "暂无记录",
                    "evidence_url": None,
                    "evidence_note": "本地精简索引 60 张样例的 original_captured_at / original_region / original_temperature 均为空值；文件时间与下载时间不可作采集时间。",
                    "verification_status": "待核实",
                }
            ],
        },
        {
            "id": "wheat-lesion-det-pseudo-v1",
            "name": "小麦叶部病斑弱监督伪标签原型数据集 (v1)",
            "data_type": "小麦叶片 RGB 图像 + 自动生成候选框伪标签（320×320）",
            "annotation_method": "弱监督启发式病斑分割伪标签自举（无人工标注框）",
            "total_original_count": None,
            "dedup_group_count": None,
            "delivered_sample_count": None,
            "capture_start": None,
            "capture_end": None,
            "capture_time_precision": "none",
            "capture_time_status": "暂无记录",
            "location_text": None,
            "location_granularity": "none",
            "location_status": "暂无记录",
            "license_summary": "伪标签中间目录未随仓库分发；原图出处与采集时间地点待核实",
            "evidence_note": (
                "由 scripts/train_lesion_detector.py 通过弱监督伪标签自举训练 12 轮得到原型权重；"
                "当前工作区未保留伪标签中间切分目录，故训练/验证/独立测试图片数与框数标为待核实，"
                "缺失独立人工框测试集。"
            ),
            "verification_status": "待核实",
            "extra": {
                "weakly_supervised": True,
                "config_source": "training/runs/wheat_lesion_det_v1/args.yaml",
            },
            "sources": [
                {
                    "id": "src-det-pseudo-v1",
                    "source_name": "弱监督伪标签自举样本（基于小麦演示样本自动生成候选框）",
                    "source_type": "弱监督伪标签原型集",
                    "license": "原始授权待核实（仅作原型流程验证）",
                    "known_coverage_count": None,
                    "unknown_coverage_count": None,
                    "capture_time_range": None,
                    "capture_time_status": "暂无记录",
                    "location_text": None,
                    "location_status": "暂无记录",
                    "evidence_url": None,
                    "evidence_note": "伪标签仅用于端到端目标检测管线原型验证，不能替代人工框标注数据集。",
                    "verification_status": "待核实",
                }
            ],
        },
    ]

    model_versions: list[dict] = []

    # 1-3: Built-in 3 crop classifiers (wheat, corn, soybean)
    for crop, meta in CLASSIFIER_META.items():
        spec = rel_manifest["models"][crop]
        ospec = onnx_manifest["models"][crop]
        mv_id = f"{meta['model_id']}@{spec['version']}"

        # Splits: per-class rows (is_total_row=0) + split total rows (is_total_row=1) clearly marked
        splits: list[dict] = []
        for split_name in ("train", "val", "test", "demo"):
            total_in_split = 0
            for class_key, class_label in sorted(spec["names"].items()):
                cnt = int(split_counts.get((crop, split_name, class_key, class_label), 0))
                total_in_split += cnt
                splits.append(
                    {
                        "id": f"{mv_id}:{split_name}:{class_key}",
                        "dataset_version_id": "henan-cls-dedup-v2",
                        "split_name": split_name,
                        "class_key": class_key,
                        "class_label": class_label,
                        "image_count": cnt,
                        "bbox_count": None,
                        "is_total_row": 0,
                    }
                )
            splits.append(
                {
                    "id": f"{mv_id}:{split_name}:__total__",
                    "dataset_version_id": "henan-cls-dedup-v2",
                    "split_name": split_name,
                    "class_key": "__total__",
                    "class_label": "合计",
                    "image_count": total_in_split,
                    "bbox_count": None,
                    "is_total_row": 1,
                }
            )

        # Training history directly from actual logged epochs (no interpolation!)
        history_rows = []
        for h in spec.get("history", []):
            ep = round(float(h.get("epoch", 0)))
            if ep <= 0:
                continue
            history_rows.append(
                {
                    "id": f"{mv_id}:stage2:{ep}",
                    "stage": "stage2_finetune",
                    "epoch": ep,
                    "elapsed_seconds": round(float(h.get("time", 0.0)), 2),
                    "train_loss": round(float(h.get("train/loss", 0.0)), 5),
                    "val_loss": round(float(h.get("val/loss", 0.0)), 5),
                    "val_top1": round(float(h.get("metrics/accuracy_top1", 0.0)), 5),
                    "val_top5": round(float(h.get("metrics/accuracy_top5", 0.0)), 5),
                    "precision": None,
                    "recall": None,
                    "map50": None,
                    "map50_95": None,
                    "lr": float(h.get("lr/pg0", 0.0)),
                    "log_source": f"models/release/manifest.json ({crop}.history)",
                    "extra": {"lr_pg1": h.get("lr/pg1"), "lr_pg2": h.get("lr/pg2")},
                }
            )

        evaluations = []
        for split_key, eval_scope in (
            ("val", "单模型验证集评估（用于权重选择与温度校准）"),
            ("test", "单模型独立留出测试集评估（内容分组去重防泄漏）"),
        ):
            ev = spec.get(split_key) or {}
            evaluations.append(
                {
                    "id": f"{mv_id}:{split_key}",
                    "eval_scope": eval_scope,
                    "split_name": split_key,
                    "annotation_nature": "原始目录分类标签（非田间人工复检框）",
                    "is_independent_human_test": 1 if split_key == "test" else 0,
                    "sample_count": int(ev.get("samples", 0)),
                    "top1": round(float(ev.get("top1", 0.0)), 6),
                    "macro_f1": round(float(ev.get("macro_f1", 0.0)), 6),
                    "precision_score": None,
                    "recall_score": None,
                    "map50": None,
                    "map50_95": None,
                    "mean_inference_ms": round(float(ev.get("mean_inference_ms", 0.0)), 2),
                    "operating_threshold": float(spec.get("operating_threshold", 0.72)),
                    "calibration": ev.get("calibration") or {},
                    "per_class": ev.get("per_class") or [],
                    "confusion": {
                        "labels": ev.get("labels") or [],
                        "matrix": ev.get("confusion") or [],
                    },
                    "limitations": [
                        "本指标来自去重留出集，不直接等同于河南田间复杂光照与无人机实拍精度。",
                        "输出为整图分类概率，不包含病斑定位框、面积或病情严重度。",
                    ],
                    "source_ref": f"models/release/manifest.json ({crop}.{split_key})",
                }
            )

        model_versions.append(
            {
                "id": mv_id,
                "model_id": meta["model_id"],
                "version": spec["version"],
                "display_name": meta["display_name"],
                "task_type": "classify",
                "architecture": spec.get("architecture", "YOLOv8n-cls"),
                "runtime": "onnx_runtime / pytorch_ultralytics",
                "crop_scope": [crop],
                "image_size": int(spec.get("image_size", 224)),
                "weights_format": "onnx (exported from pt)",
                "weights_sha256": ospec["sha256"],
                "source_weights_sha256": spec["sha256"],
                "release_batch": release_batch,
                "released_at": released_at,
                "trained_at": onnx_exported_at,
                "is_current": 1,
                "is_weakly_supervised": 0,
                "pipeline_note": meta["pipeline_note"],
                "archive_status": "verified",
                "extra": {
                    "accent": meta["accent"],
                    "card_order": meta["card_order"],
                    "class_count": len(spec.get("names", {})),
                    "labels": spec.get("names", {}),
                    "epochs_logged": len(history_rows),
                    "two_stage": spec.get("two_stage", {}),
                    "training_seconds": round(float(spec.get("training_seconds", 0.0)), 2),
                    "onnx_conversion": {
                        "source_file": spec["weights"],
                        "source_sha256": spec["sha256"],
                        "onnx_file": ospec["file"],
                        "onnx_sha256": ospec["sha256"],
                        "max_prob_diff": ospec.get("max_prob_diff"),
                        "pt_mean_ms": ospec.get("pt_mean_ms"),
                        "ort_mean_ms": ospec.get("ort_mean_ms"),
                        "speedup": ospec.get("speedup"),
                        "exported_at": onnx_exported_at,
                    },
                    "dataset_version_id": "henan-cls-dedup-v2",
                },
                "splits": splits,
                "history": history_rows,
                "evaluations": evaluations,
                "examples": _build_classifier_examples(crop, ospec, atlas_images, temperature),
            }
        )

    # 4: Built-in / bundled weakly-supervised detector plugin (wheat_lesion_det_v1)
    det_mid = det_plugin["model_id"]
    det_ver = str(det_plugin.get("version", "1.0.0"))
    det_mv_id = f"{det_mid}@{det_ver}"
    det_history = _read_det_results_csv(ROOT / "training/runs/wheat_lesion_det_v1/results.csv")
    for h in det_history:
        h["id"] = f"{det_mv_id}:{h['stage']}:{h['epoch']}"
    last_ep = det_history[-1] if det_history else {}
    det_evals = []
    if last_ep:
        det_evals.append(
            {
                "id": f"{det_mv_id}:pseudo_val",
                "eval_scope": "弱监督伪标签验证集指标（Epoch 12，仅对应伪标签切分）",
                "split_name": "pseudo_val",
                "annotation_nature": "弱监督伪标签（非人工标注框，不可当成人工独立测试）",
                "is_independent_human_test": 0,
                "sample_count": None,
                "top1": None,
                "macro_f1": None,
                "precision_score": last_ep.get("precision"),
                "recall_score": last_ep.get("recall"),
                "map50": last_ep.get("map50"),
                "map50_95": last_ep.get("map50_95"),
                "mean_inference_ms": None,
                "operating_threshold": float(det_plugin.get("review_threshold", 0.45)),
                "calibration": {},
                "per_class": [
                    {
                        "label": "叶部病斑",
                        "precision": last_ep.get("precision"),
                        "recall": last_ep.get("recall"),
                        "map50": last_ep.get("map50"),
                        "map50_95": last_ep.get("map50_95"),
                        "support": None,
                    }
                ],
                "confusion": {},
                "limitations": [
                    "本模型为弱监督伪标签原型，缺少人工标注独立测试框集。",
                    "伪标签验证集指标仅反映对伪标签的拟合程度，不可作为真实田间检测精度承诺。",
                    "原伪标签数据切分目录未随仓库分发，训练/验证/独立测试样本数均标为待核实。",
                ],
                "source_ref": "training/runs/wheat_lesion_det_v1/results.csv (epoch 12)",
            }
        )

    model_versions.append(
        {
            "id": det_mv_id,
            "model_id": det_mid,
            "version": det_ver,
            "display_name": "小麦叶部病斑检测模型 (YOLOv8n-det · 弱监督原型)",
            "task_type": "detect",
            "architecture": "YOLOv8n-det",
            "runtime": det_plugin.get("runtime", "onnx_runtime"),
            "crop_scope": det_plugin.get("applicable_crops", ["wheat"]),
            "image_size": int(det_plugin.get("image_size", 320)),
            "weights_format": "onnx",
            "weights_sha256": (det_plugin.get("metrics") or {}).get("sha256", ""),
            "source_weights_sha256": "",
            "release_batch": "wheat-lesion-det-prototype-v1",
            "released_at": det_plugin.get("created_at"),
            "trained_at": det_plugin.get("created_at"),
            "is_current": 1,
            "is_weakly_supervised": 1,
            "pipeline_note": "可由插件注册中心按需启用或通过 Agent 路由选用，用于对小麦叶片输出候选病斑定位框与病斑占比估算（弱监督原型，暂无独立人工框评测）。",
            "archive_status": "prototype_partial",
            "extra": {
                "accent": "detect-blue",
                "card_order": 4,
                "class_count": len(det_plugin.get("labels", {})),
                "labels": det_plugin.get("labels", {"0": "叶部病斑"}),
                "epochs_logged": len(det_history),
                "training_seconds": last_ep.get("elapsed_seconds"),
                "independent_eval_status": "暂无独立评测",
                "dataset_version_id": "wheat-lesion-det-pseudo-v1",
            },
            "splits": [
                {
                    "id": f"{det_mv_id}:train:__total__",
                    "dataset_version_id": "wheat-lesion-det-pseudo-v1",
                    "split_name": "train",
                    "class_key": "__total__",
                    "class_label": "合计（待核实）",
                    "image_count": None,
                    "bbox_count": None,
                    "is_total_row": 1,
                },
                {
                    "id": f"{det_mv_id}:val:__total__",
                    "dataset_version_id": "wheat-lesion-det-pseudo-v1",
                    "split_name": "val",
                    "class_key": "__total__",
                    "class_label": "合计（待核实）",
                    "image_count": None,
                    "bbox_count": None,
                    "is_total_row": 1,
                },
                {
                    "id": f"{det_mv_id}:test:__total__",
                    "dataset_version_id": "wheat-lesion-det-pseudo-v1",
                    "split_name": "test",
                    "class_key": "__total__",
                    "class_label": "合计（待核实）",
                    "image_count": None,
                    "bbox_count": None,
                    "is_total_row": 1,
                },
            ],
            "history": det_history,
            "evaluations": det_evals,
            "examples": _build_detector_examples(det_plugin, atlas_images),
        }
    )

    router_spec = rel_manifest["models"]["router"]
    router_onnx = onnx_manifest["models"]["router"]
    pipeline_overview = {
        "release_batch": release_batch,
        "released_at": released_at,
        "router": {
            "version": router_spec["version"],
            "architecture": router_spec.get("architecture", "YOLOv8n-cls"),
            "image_size": int(router_spec.get("image_size", 224)),
            "classes": router_spec.get("names", {}),
            "train_samples": int(router_spec.get("train_samples", 2520)),
            "val_samples": int(router_spec.get("val", {}).get("samples", 540)),
            "test_samples": int(router_spec.get("test", {}).get("samples", 540)),
            "test_top1": round(float(router_spec.get("test", {}).get("top1", 0.0)), 6),
            "test_macro_f1": round(float(router_spec.get("test", {}).get("macro_f1", 0.0)), 6),
            "weights_sha256": router_onnx["sha256"],
            "source_weights_sha256": router_spec["sha256"],
            "note": "作物路由器样本来自同一去重划分的作物平衡抽样，不重复累加至三分类器 5,990 张样本总数。",
        },
        "cascade": {
            "samples": int(pipeline_raw.get("samples", 885)),
            "top1": round(float(pipeline_raw.get("top1", 0.0)), 6),
            "crop_accuracy": round(float(pipeline_raw.get("crop_accuracy", 0.0)), 6),
            "macro_f1": round(float(pipeline_raw.get("macro_f1", 0.0)), 6),
            "source_ref": "models/release/pipeline.json",
            "note": "级联 Top-1 为自动路由 + 病害分类完整链路独立测试成绩，仅列于链路说明，不填入任一单模型卡片。",
        },
        "calibration": rel_manifest.get("calibration") or {},
        "classifier_dataset_totals": {
            "train": 4122,
            "val": 883,
            "test": 885,
            "demo": 100,
            "total": 5990,
            "raw_before_dedup": int(audit_report.get("total_original", 14971)),
            "delivered_preview_index": 60,
        },
    }

    return {
        "schema_version": 1,
        "archive_version": "2026-12-29.v2",
        "release_batch": release_batch,
        "generated_at": released_at,
        "pipeline_overview": pipeline_overview,
        "dataset_versions": dataset_versions,
        "model_versions": model_versions,
    }


def main() -> int:
    bundle = build_archives()
    out_path = ROOT / "models" / "release" / "model-archives-v2.json"
    write_json(out_path, bundle)
    sys.stdout.write(
        f"Generated {out_path.relative_to(ROOT)} with {len(bundle['model_versions'])} model archives.\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
