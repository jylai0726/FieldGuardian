"""Versioned offline model archive storage, weight binding, 5-tab query & version comparison (M1-M4, G2)."""

from __future__ import annotations

import contextlib
import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fieldguardian.common.paths import resolve_resource_root

logger = logging.getLogger(__name__)
TZ = timezone(timedelta(hours=8))

DEFAULT_CARD_META: dict[str, dict[str, Any]] = {
    "wheat_disease_v2": {
        "order": 1,
        "accent": "wheat-gold",
        "short_title": "小麦病害分类",
        "accent_label": "麦穗金",
    },
    "corn_disease_v2": {
        "order": 2,
        "accent": "corn-orange",
        "short_title": "玉米病害分类",
        "accent_label": "玉米橙",
    },
    "soybean_disease_v2": {
        "order": 3,
        "accent": "soybean-green",
        "short_title": "大豆病害分类",
        "accent_label": "植物绿",
    },
    "wheat_lesion_det_v1": {
        "order": 4,
        "accent": "detect-blue",
        "short_title": "小麦叶部病斑检测",
        "accent_label": "科技蓝",
    },
}


def _now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def _parse_json(raw: Any, fallback: Any) -> Any:
    if raw is None or raw == "":
        return fallback
    if not isinstance(raw, str):
        return raw
    with contextlib.suppress(TypeError, ValueError):
        return json.loads(raw)
    return fallback


def default_archive_path(release_dir: str | Path | None = None) -> Path:
    if release_dir:
        candidate = Path(release_dir) / "model-archives-v2.json"
        if candidate.is_file():
            return candidate
    return resolve_resource_root() / "models" / "release" / "model-archives-v2.json"


def _load_bundle_file(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("schema_version") == 1:
            return data
    except (OSError, ValueError) as exc:
        logger.warning("Failed to read model archive bundle %s: %s", path, exc)
    return None


def validate_archive_bundle(payload: Any) -> tuple[bool, str | None]:
    """Validate structure and integrity of an archive bundle before atomic import."""
    if not isinstance(payload, dict):
        return False, "档案内容必须为 JSON 对象"
    if payload.get("schema_version") != 1:
        return False, "不支持的档案 schema_version（当前仅支持 1）"
    mvs = payload.get("model_versions")
    if not isinstance(mvs, list) or not mvs:
        return False, "model_versions 必须为非空列表"
    for item in mvs:
        if not isinstance(item, dict):
            return False, "model_versions 条目必须为对象"
        for req in ("id", "model_id", "version", "display_name", "task_type"):
            if not str(item.get(req) or "").strip():
                return False, f"模型档案条目缺少必填字段：{req}"
        if item["task_type"] not in ("classify", "detect", "segment"):
            return False, f"不支持的任务类型：{item['task_type']}"
        # Guard against leaked absolute paths in archive payload
        raw_text = json.dumps(item, ensure_ascii=False)
        if ":\\" in raw_text or "C:/Users/" in raw_text or "D:/" in raw_text:
            return False, "档案内容包含本机绝对路径，已被安全门禁拦截"
    dvs = payload.get("dataset_versions")
    if dvs is not None and not isinstance(dvs, list):
        return False, "dataset_versions 必须为列表"
    return True, None


def import_model_archive_bundle(
    db, payload: dict[str, Any], *, mark_current: bool = True
) -> dict[str, Any]:
    """Idempotently import a versioned archive bundle inside a SAVEPOINT; rolls back completely on error."""
    ok, err = validate_archive_bundle(payload)
    if not ok:
        raise ValueError(err or "无效的模型档案格式")

    stamp = _now_iso()
    imported_datasets = 0
    imported_models = 0
    sp_name = "sp_model_archive_import"
    db.execute(f"SAVEPOINT {sp_name}")
    try:
        for dv in payload.get("dataset_versions") or []:
            dv_id = str(dv["id"]).strip()
            db.execute(
                """INSERT INTO dataset_versions
                   (id, name, data_type, annotation_method, total_original_count, dedup_group_count,
                    delivered_sample_count, capture_start, capture_end, capture_time_precision,
                    capture_time_status, location_text, location_granularity, location_status,
                    license_summary, evidence_note, verification_status, extra_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET
                     name=excluded.name, data_type=excluded.data_type,
                     annotation_method=excluded.annotation_method,
                     total_original_count=excluded.total_original_count,
                     dedup_group_count=excluded.dedup_group_count,
                     delivered_sample_count=excluded.delivered_sample_count,
                     capture_start=excluded.capture_start, capture_end=excluded.capture_end,
                     capture_time_precision=excluded.capture_time_precision,
                     capture_time_status=excluded.capture_time_status,
                     location_text=excluded.location_text,
                     location_granularity=excluded.location_granularity,
                     location_status=excluded.location_status,
                     license_summary=excluded.license_summary,
                     evidence_note=excluded.evidence_note,
                     verification_status=excluded.verification_status,
                     extra_json=excluded.extra_json""",
                (
                    dv_id,
                    str(dv.get("name") or dv_id),
                    str(dv.get("data_type") or ""),
                    str(dv.get("annotation_method") or ""),
                    dv.get("total_original_count"),
                    dv.get("dedup_group_count"),
                    dv.get("delivered_sample_count"),
                    dv.get("capture_start"),
                    dv.get("capture_end"),
                    str(dv.get("capture_time_precision") or "none"),
                    str(dv.get("capture_time_status") or "暂无记录"),
                    dv.get("location_text"),
                    str(dv.get("location_granularity") or "none"),
                    str(dv.get("location_status") or "暂无记录"),
                    str(dv.get("license_summary") or ""),
                    str(dv.get("evidence_note") or ""),
                    str(dv.get("verification_status") or "待核实"),
                    json.dumps(dv.get("extra") or {}, ensure_ascii=False),
                ),
            )
            imported_datasets += 1
            for src in dv.get("sources") or []:
                db.execute(
                    """INSERT INTO dataset_sources
                       (id, dataset_version_id, source_name, source_type, license,
                        known_coverage_count, unknown_coverage_count, capture_time_range,
                        capture_time_status, location_text, location_status,
                        evidence_url, evidence_note, verification_status)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(id) DO UPDATE SET
                         dataset_version_id=excluded.dataset_version_id,
                         source_name=excluded.source_name, source_type=excluded.source_type,
                         license=excluded.license,
                         known_coverage_count=excluded.known_coverage_count,
                         unknown_coverage_count=excluded.unknown_coverage_count,
                         capture_time_range=excluded.capture_time_range,
                         capture_time_status=excluded.capture_time_status,
                         location_text=excluded.location_text,
                         location_status=excluded.location_status,
                         evidence_url=excluded.evidence_url,
                         evidence_note=excluded.evidence_note,
                         verification_status=excluded.verification_status""",
                    (
                        str(src["id"]),
                        dv_id,
                        str(src.get("source_name") or ""),
                        str(src.get("source_type") or ""),
                        str(src.get("license") or ""),
                        src.get("known_coverage_count"),
                        src.get("unknown_coverage_count"),
                        src.get("capture_time_range"),
                        str(src.get("capture_time_status") or "暂无记录"),
                        src.get("location_text"),
                        str(src.get("location_status") or "暂无记录"),
                        src.get("evidence_url"),
                        str(src.get("evidence_note") or ""),
                        str(src.get("verification_status") or "待核实"),
                    ),
                )

        pipeline_overview = payload.get("pipeline_overview") or {}

        for mv in payload["model_versions"]:
            mv_id = str(mv["id"]).strip()
            mid = str(mv["model_id"]).strip()
            ver = str(mv["version"]).strip()
            is_cur = int(mv.get("is_current", 1)) if mark_current else 0
            if is_cur:
                # Preserve prior versions as non-current rather than deleting them
                db.execute(
                    "UPDATE model_versions SET is_current=0 WHERE model_id=? AND id!=?",
                    (mid, mv_id),
                )
            extra = dict(mv.get("extra") or {})
            if pipeline_overview:
                extra["pipeline_overview"] = pipeline_overview
            db.execute(
                """INSERT INTO model_versions
                   (id, model_id, version, display_name, task_type, architecture, runtime,
                    crop_scope, image_size, weights_format, weights_sha256, source_weights_sha256,
                    release_batch, released_at, trained_at, is_current, is_weakly_supervised,
                    pipeline_note, archive_status, extra_json, imported_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET
                     display_name=excluded.display_name, task_type=excluded.task_type,
                     architecture=excluded.architecture, runtime=excluded.runtime,
                     crop_scope=excluded.crop_scope, image_size=excluded.image_size,
                     weights_format=excluded.weights_format,
                     weights_sha256=excluded.weights_sha256,
                     source_weights_sha256=excluded.source_weights_sha256,
                     release_batch=excluded.release_batch, released_at=excluded.released_at,
                     trained_at=excluded.trained_at, is_current=excluded.is_current,
                     is_weakly_supervised=excluded.is_weakly_supervised,
                     pipeline_note=excluded.pipeline_note,
                     archive_status=excluded.archive_status,
                     extra_json=excluded.extra_json""",
                (
                    mv_id,
                    mid,
                    ver,
                    str(mv["display_name"]),
                    str(mv["task_type"]),
                    str(mv.get("architecture") or ""),
                    str(mv.get("runtime") or ""),
                    json.dumps(mv.get("crop_scope") or [], ensure_ascii=False),
                    mv.get("image_size"),
                    str(mv.get("weights_format") or ""),
                    str(mv.get("weights_sha256") or ""),
                    str(mv.get("source_weights_sha256") or ""),
                    str(mv.get("release_batch") or payload.get("release_batch") or ""),
                    mv.get("released_at"),
                    mv.get("trained_at"),
                    is_cur,
                    int(bool(mv.get("is_weakly_supervised"))),
                    str(mv.get("pipeline_note") or ""),
                    str(mv.get("archive_status") or "verified"),
                    json.dumps(extra, ensure_ascii=False),
                    stamp,
                ),
            )
            imported_models += 1

            for sp in mv.get("splits") or []:
                db.execute(
                    """INSERT INTO model_dataset_splits
                       (id, model_version_id, dataset_version_id, split_name, class_key,
                        class_label, image_count, bbox_count, is_total_row)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(id) DO UPDATE SET
                         dataset_version_id=excluded.dataset_version_id,
                         split_name=excluded.split_name, class_key=excluded.class_key,
                         class_label=excluded.class_label, image_count=excluded.image_count,
                         bbox_count=excluded.bbox_count, is_total_row=excluded.is_total_row""",
                    (
                        str(sp["id"]),
                        mv_id,
                        sp.get("dataset_version_id"),
                        str(sp["split_name"]),
                        str(sp.get("class_key") or ""),
                        str(sp.get("class_label") or ""),
                        sp.get("image_count"),
                        sp.get("bbox_count"),
                        int(bool(sp.get("is_total_row"))),
                    ),
                )

            for ev in mv.get("evaluations") or []:
                db.execute(
                    """INSERT INTO model_evaluations
                       (id, model_version_id, eval_scope, split_name, annotation_nature,
                        is_independent_human_test, sample_count, top1, macro_f1,
                        precision_score, recall_score, map50, map50_95,
                        mean_inference_ms, operating_threshold, calibration_json,
                        per_class_json, confusion_json, limitations_json, source_ref)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(id) DO UPDATE SET
                         eval_scope=excluded.eval_scope, split_name=excluded.split_name,
                         annotation_nature=excluded.annotation_nature,
                         is_independent_human_test=excluded.is_independent_human_test,
                         sample_count=excluded.sample_count, top1=excluded.top1,
                         macro_f1=excluded.macro_f1, precision_score=excluded.precision_score,
                         recall_score=excluded.recall_score, map50=excluded.map50,
                         map50_95=excluded.map50_95, mean_inference_ms=excluded.mean_inference_ms,
                         operating_threshold=excluded.operating_threshold,
                         calibration_json=excluded.calibration_json,
                         per_class_json=excluded.per_class_json,
                         confusion_json=excluded.confusion_json,
                         limitations_json=excluded.limitations_json,
                         source_ref=excluded.source_ref""",
                    (
                        str(ev["id"]),
                        mv_id,
                        str(ev.get("eval_scope") or ""),
                        str(ev.get("split_name") or ""),
                        str(ev.get("annotation_nature") or ""),
                        int(bool(ev.get("is_independent_human_test"))),
                        ev.get("sample_count"),
                        ev.get("top1"),
                        ev.get("macro_f1"),
                        ev.get("precision_score"),
                        ev.get("recall_score"),
                        ev.get("map50"),
                        ev.get("map50_95"),
                        ev.get("mean_inference_ms"),
                        ev.get("operating_threshold"),
                        json.dumps(ev.get("calibration") or {}, ensure_ascii=False),
                        json.dumps(ev.get("per_class") or [], ensure_ascii=False),
                        json.dumps(ev.get("confusion") or {}, ensure_ascii=False),
                        json.dumps(ev.get("limitations") or [], ensure_ascii=False),
                        str(ev.get("source_ref") or ""),
                    ),
                )

            for h in mv.get("history") or []:
                db.execute(
                    """INSERT INTO model_training_history
                       (id, model_version_id, stage, epoch, elapsed_seconds, train_loss,
                        val_loss, val_top1, val_top5, precision_score, recall_score,
                        map50, map50_95, lr, log_source, extra_json)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(id) DO UPDATE SET
                         elapsed_seconds=excluded.elapsed_seconds,
                         train_loss=excluded.train_loss, val_loss=excluded.val_loss,
                         val_top1=excluded.val_top1, val_top5=excluded.val_top5,
                         precision_score=excluded.precision_score,
                         recall_score=excluded.recall_score, map50=excluded.map50,
                         map50_95=excluded.map50_95, lr=excluded.lr,
                         log_source=excluded.log_source, extra_json=excluded.extra_json""",
                    (
                        str(
                            h.get("id") or f"{mv_id}:{h.get('stage') or 'train'}:{int(h['epoch'])}"
                        ),
                        mv_id,
                        str(h.get("stage") or "train"),
                        int(h["epoch"]),
                        h.get("elapsed_seconds"),
                        h.get("train_loss"),
                        h.get("val_loss"),
                        h.get("val_top1"),
                        h.get("val_top5"),
                        h.get("precision"),
                        h.get("recall"),
                        h.get("map50"),
                        h.get("map50_95"),
                        h.get("lr"),
                        str(h.get("log_source") or ""),
                        json.dumps(h.get("extra") or {}, ensure_ascii=False),
                    ),
                )

            for ex in mv.get("examples") or []:
                db.execute(
                    """INSERT INTO model_inference_examples
                       (id, model_version_id, crop, truth_label, image_url, thumb_url,
                        source_label, license, author_or_org, predicted_label, confidence,
                        candidates_json, detections_json, supports_gradcam, supports_bbox, note)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(id) DO UPDATE SET
                         crop=excluded.crop, truth_label=excluded.truth_label,
                         image_url=excluded.image_url, thumb_url=excluded.thumb_url,
                         source_label=excluded.source_label, license=excluded.license,
                         author_or_org=excluded.author_or_org,
                         predicted_label=excluded.predicted_label,
                         confidence=excluded.confidence, candidates_json=excluded.candidates_json,
                         detections_json=excluded.detections_json,
                         supports_gradcam=excluded.supports_gradcam,
                         supports_bbox=excluded.supports_bbox, note=excluded.note""",
                    (
                        str(ex["id"]),
                        mv_id,
                        str(ex.get("crop") or ""),
                        str(ex.get("truth_label") or ""),
                        str(ex["image_url"]),
                        str(ex.get("thumb_url") or ex["image_url"]),
                        str(ex.get("source_label") or ""),
                        str(ex.get("license") or ""),
                        str(ex.get("author_or_org") or ""),
                        str(ex.get("predicted_label") or ""),
                        ex.get("confidence"),
                        json.dumps(ex.get("candidates") or [], ensure_ascii=False),
                        json.dumps(ex.get("detections") or [], ensure_ascii=False),
                        int(bool(ex.get("supports_gradcam"))),
                        int(bool(ex.get("supports_bbox"))),
                        str(ex.get("note") or ""),
                    ),
                )

        db.execute(f"RELEASE SAVEPOINT {sp_name}")
    except Exception:
        db.execute(f"ROLLBACK TO SAVEPOINT {sp_name}")
        db.execute(f"RELEASE SAVEPOINT {sp_name}")
        raise

    return {
        "imported_datasets": imported_datasets,
        "imported_models": imported_models,
        "archive_version": payload.get("archive_version"),
    }


def sync_model_archives(db, release_dir: str | Path | None = None) -> dict[str, Any]:
    """Synchronize bundled offline model archives into SQLite idempotently on startup."""
    path = default_archive_path(release_dir)
    bundle = _load_bundle_file(path)
    if not bundle:
        return {"loaded": False, "path": str(path)}
    res = import_model_archive_bundle(db, bundle, mark_current=True)
    db.commit()
    return {"loaded": True, **res}


def _match_model_version(db, reg_row: dict[str, Any], requested_version: str | None = None):
    """Link registered_models entry to model_versions by explicit version or weights SHA-256."""
    mid = reg_row["model_id"]
    if requested_version:
        mv = db.execute(
            "SELECT * FROM model_versions WHERE model_id=? AND (version=? OR id=?) LIMIT 1",
            (mid, requested_version, requested_version),
        ).fetchone()
        if mv:
            return dict(mv), "matched_requested_version"

    sha = (reg_row.get("weights_sha256") or "").strip()
    if sha:
        mv = db.execute(
            """SELECT * FROM model_versions
               WHERE model_id=? AND (weights_sha256=? OR source_weights_sha256=?)
               ORDER BY is_current DESC, imported_at DESC LIMIT 1""",
            (mid, sha, sha),
        ).fetchone()
        if mv:
            link = (
                "matched_onnx_weights"
                if mv["weights_sha256"] == sha
                else "matched_source_pt_conversion"
            )
            return dict(mv), link

    mv = db.execute(
        "SELECT * FROM model_versions WHERE model_id=? ORDER BY is_current DESC, imported_at DESC LIMIT 1",
        (mid,),
    ).fetchone()
    if mv:
        if (
            sha
            and mv["weights_sha256"]
            and mv["weights_sha256"] != sha
            and mv["source_weights_sha256"] != sha
        ):
            return dict(mv), "version_mismatch_pending_link"
        return dict(mv), "matched_by_model_id"
    return None, "unlinked"


def _archive_link_label(code: str) -> str:
    return {
        "matched_onnx_weights": "权重摘要已精确关联 (ONNX)",
        "matched_source_pt_conversion": "已通过发布清单转换摘要关联 (PT ↔ ONNX)",
        "matched_requested_version": "指定历史版本档案",
        "matched_by_model_id": "按模型标识关联",
        "version_mismatch_pending_link": "版本资料待关联（当前权重摘要与档案不一致）",
        "unlinked": "版本资料待关联",
    }.get(code, "版本资料待关联")


def _summarize_model_archive(db, reg_row: dict[str, Any]) -> dict[str, Any]:
    mv, link_code = _match_model_version(db, reg_row)
    if not mv:
        return {
            "linked": False,
            "link_code": link_code,
            "link_label": _archive_link_label(link_code),
            "version_id": None,
            "archive_version": None,
            "is_weakly_supervised": bool(
                (reg_row.get("metrics_json") or {}).get("weakly_supervised")
            ),
            "train_images": None,
            "val_images": None,
            "test_images": None,
            "test_top1": None,
            "test_macro_f1": None,
            "epochs_logged": (reg_row.get("metrics_json") or {}).get("epochs"),
            "independent_eval_status": "暂无独立评测"
            if reg_row.get("task_type") == "detect"
            else "待关联",
            "dataset_name": None,
            "data_type": None,
            "annotation_method": None,
            "dataset_total_count": None,
            "dataset_delivered_count": None,
            "data_captured_at": None,
            "data_captured_status": "暂无记录",
            "data_location": None,
            "data_location_status": "暂无记录",
        }

    totals = {
        r["split_name"]: r["image_count"]
        for r in db.execute(
            "SELECT split_name, image_count FROM model_dataset_splits WHERE model_version_id=? AND is_total_row=1",
            (mv["id"],),
        ).fetchall()
    }
    test_ev = db.execute(
        "SELECT * FROM model_evaluations WHERE model_version_id=? AND split_name='test' LIMIT 1",
        (mv["id"],),
    ).fetchone()
    pseudo_ev = db.execute(
        "SELECT * FROM model_evaluations WHERE model_version_id=? AND split_name='pseudo_val' LIMIT 1",
        (mv["id"],),
    ).fetchone()
    ep_count = db.execute(
        "SELECT COUNT(*) FROM model_training_history WHERE model_version_id=?",
        (mv["id"],),
    ).fetchone()[0]
    extra = _parse_json(mv["extra_json"], {})
    dataset = None
    dataset_id = extra.get("dataset_version_id")
    if dataset_id:
        dataset = db.execute(
            "SELECT name, data_type, annotation_method, total_original_count, delivered_sample_count, capture_start, capture_end, capture_time_status, location_text, location_status FROM dataset_versions WHERE id=?",
            (dataset_id,),
        ).fetchone()
    data_captured_at = None
    if dataset and dataset["capture_start"]:
        data_captured_at = (
            f"{dataset['capture_start']} 至 {dataset['capture_end']}"
            if dataset["capture_end"]
            else str(dataset["capture_start"])
        )
    return {
        "linked": link_code not in ("unlinked", "version_mismatch_pending_link"),
        "link_code": link_code,
        "link_label": _archive_link_label(link_code),
        "version_id": mv["id"],
        "archive_version": mv["version"],
        "release_batch": mv["release_batch"],
        "architecture": mv["architecture"],
        "is_weakly_supervised": bool(mv["is_weakly_supervised"]),
        "train_images": totals.get("train"),
        "val_images": totals.get("val"),
        "test_images": totals.get("test"),
        "demo_images": totals.get("demo"),
        "test_top1": test_ev["top1"] if test_ev else None,
        "test_macro_f1": test_ev["macro_f1"] if test_ev else None,
        "pseudo_val_map50": pseudo_ev["map50"] if pseudo_ev else None,
        "epochs_logged": ep_count or extra.get("epochs_logged"),
        "independent_eval_status": (
            extra.get("independent_eval_status", "暂无独立评测")
            if mv["task_type"] == "detect" and not test_ev
            else ("已独立留出测试" if test_ev else "暂无独立评测")
        ),
        "dataset_name": dataset["name"] if dataset else None,
        "data_type": dataset["data_type"] if dataset else None,
        "annotation_method": dataset["annotation_method"] if dataset else None,
        "dataset_total_count": dataset["total_original_count"] if dataset else None,
        "dataset_delivered_count": dataset["delivered_sample_count"] if dataset else None,
        "data_captured_at": data_captured_at,
        "data_captured_status": dataset["capture_time_status"] if dataset else "暂无记录",
        "data_location": dataset["location_text"] if dataset else None,
        "data_location_status": dataset["location_status"] if dataset else "暂无记录",
    }


def enrich_registered_models(db, decoded_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Attach M1 card ordering, visual accent tokens, and linked archive summary without breaking existing keys."""
    enriched: list[dict[str, Any]] = []
    for row in decoded_rows:
        item = dict(row)
        mid = item["model_id"]
        meta = DEFAULT_CARD_META.get(mid)
        item["card_order"] = meta["order"] if meta else 100
        item["accent_theme"] = meta["accent"] if meta else "plugin-neutral"
        item["short_title"] = meta["short_title"] if meta else item["name"]
        item["archive_summary"] = _summarize_model_archive(db, item)
        enriched.append(item)
    enriched.sort(key=lambda r: (r["card_order"], r["model_id"]))
    return enriched


def get_pipeline_overview(db) -> dict[str, Any]:
    row = db.execute(
        "SELECT extra_json FROM model_versions WHERE is_current=1 AND extra_json LIKE '%pipeline_overview%' LIMIT 1"
    ).fetchone()
    if not row:
        return {}
    return _parse_json(row["extra_json"], {}).get("pipeline_overview") or {}


def list_model_versions(db, model_id: str | None = None) -> list[dict[str, Any]]:
    if model_id:
        rows = db.execute(
            "SELECT * FROM model_versions WHERE model_id=? ORDER BY is_current DESC, released_at DESC, version DESC",
            (model_id,),
        ).fetchall()
    else:
        rows = db.execute(
            "SELECT * FROM model_versions ORDER BY model_id, is_current DESC, released_at DESC, version DESC"
        ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["crop_scope"] = _parse_json(d["crop_scope"], [])
        d["extra"] = _parse_json(d.pop("extra_json"), {})
        out.append(d)
    return out


def get_model_archive_detail(
    db, model_id: str, *, version: str | None = None
) -> dict[str, Any] | None:
    """Return full 5-tab model archive payload for M2 detail drawer."""
    from fieldguardian.app.v2 import _decode

    reg_row = db.execute("SELECT * FROM registered_models WHERE model_id=?", (model_id,)).fetchone()
    if not reg_row:
        return None
    reg = _decode(reg_row)
    mv, link_code = _match_model_version(db, reg, requested_version=version)
    versions = list_model_versions(db, model_id)
    pipeline_overview = get_pipeline_overview(db)

    if not mv:
        return {
            "model_id": model_id,
            "registered": reg,
            "linked": False,
            "link_code": link_code,
            "link_label": _archive_link_label(link_code),
            "available_versions": versions,
            "pipeline_overview": pipeline_overview,
            "overview": {
                "display_name": reg["name"],
                "version": reg["version"],
                "architecture": (reg.get("metrics_json") or {}).get("architecture", "自定义插件"),
                "runtime": reg["runtime"],
                "crops": reg["applicable_crops"],
                "task_type": reg["task_type"],
                "target_type": reg["target_type"],
                "image_size": reg["image_size"],
                "weights_sha256": reg["weights_sha256"],
                "released_at": reg.get("created_at"),
                "trained_at": None,
                "data_captured_at": None,
                "data_captured_status": "暂无记录",
                "pipeline_note": "版本资料待关联：该模型尚未导入结构化训练与评估档案，现有注册信息与启停/卸载管理功能保持可用。",
                "is_weakly_supervised": bool(
                    (reg.get("metrics_json") or {}).get("weakly_supervised")
                ),
            },
            "training_data": None,
            "training_history": [],
            "evaluations": [],
            "inference_examples": [],
        }

    extra = _parse_json(mv["extra_json"], {})
    dv_id = extra.get("dataset_version_id")
    dv_row = (
        db.execute("SELECT * FROM dataset_versions WHERE id=?", (dv_id,)).fetchone()
        if dv_id
        else None
    )
    dv = None
    if dv_row:
        dv = dict(dv_row)
        dv["extra"] = _parse_json(dv.pop("extra_json"), {})
        dv["sources"] = [
            dict(s)
            for s in db.execute(
                "SELECT * FROM dataset_sources WHERE dataset_version_id=? ORDER BY id",
                (dv_id,),
            ).fetchall()
        ]

    split_rows = [
        dict(r)
        for r in db.execute(
            "SELECT * FROM model_dataset_splits WHERE model_version_id=? ORDER BY split_name, is_total_row, class_key",
            (mv["id"],),
        ).fetchall()
    ]
    split_totals = {r["split_name"]: r for r in split_rows if r["is_total_row"]}
    per_class_rows = [r for r in split_rows if not r["is_total_row"]]

    # Aggregate class breakdown across train/val/test/demo (never double-counting total rows!)
    class_map: dict[str, dict[str, Any]] = {}
    for r in per_class_rows:
        lbl = r["class_label"]
        entry = class_map.setdefault(
            lbl,
            {
                "class_key": r["class_key"],
                "class_label": lbl,
                "train": 0,
                "val": 0,
                "test": 0,
                "demo": 0,
                "total": 0,
            },
        )
        cnt = r["image_count"] or 0
        if r["split_name"] in ("train", "val", "test", "demo"):
            entry[r["split_name"]] = cnt
        entry["total"] = entry["train"] + entry["val"] + entry["test"] + entry["demo"]
    class_breakdown = sorted(class_map.values(), key=lambda x: x["class_key"])

    history = []
    for h in db.execute(
        "SELECT * FROM model_training_history WHERE model_version_id=? ORDER BY stage, epoch",
        (mv["id"],),
    ).fetchall():
        hd = dict(h)
        hd["extra"] = _parse_json(hd.pop("extra_json"), {})
        history.append(hd)

    evaluations = []
    for ev in db.execute(
        "SELECT * FROM model_evaluations WHERE model_version_id=? ORDER BY is_independent_human_test DESC, split_name",
        (mv["id"],),
    ).fetchall():
        ed = dict(ev)
        ed["calibration"] = _parse_json(ed.pop("calibration_json"), {})
        ed["per_class"] = _parse_json(ed.pop("per_class_json"), [])
        ed["confusion"] = _parse_json(ed.pop("confusion_json"), {})
        ed["limitations"] = _parse_json(ed.pop("limitations_json"), [])
        evaluations.append(ed)

    examples = []
    for ex in db.execute(
        "SELECT * FROM model_inference_examples WHERE model_version_id=? ORDER BY id",
        (mv["id"],),
    ).fetchall():
        exd = dict(ex)
        exd["candidates"] = _parse_json(exd.pop("candidates_json"), [])
        exd["detections"] = _parse_json(exd.pop("detections_json"), [])
        examples.append(exd)

    return {
        "model_id": model_id,
        "version_id": mv["id"],
        "registered": reg,
        "linked": link_code not in ("unlinked", "version_mismatch_pending_link"),
        "link_code": link_code,
        "link_label": _archive_link_label(link_code),
        "available_versions": versions,
        "pipeline_overview": pipeline_overview,
        "overview": {
            "display_name": mv["display_name"],
            "version": mv["version"],
            "release_batch": mv["release_batch"],
            "architecture": mv["architecture"],
            "runtime": mv["runtime"],
            "crops": _parse_json(mv["crop_scope"], []),
            "task_type": mv["task_type"],
            "target_type": reg["target_type"],
            "image_size": mv["image_size"],
            "weights_format": mv["weights_format"],
            "weights_sha256": mv["weights_sha256"],
            "source_weights_sha256": mv["source_weights_sha256"],
            "onnx_conversion": extra.get("onnx_conversion"),
            "released_at": mv["released_at"],
            "trained_at": mv["trained_at"],
            "data_captured_at": (
                f"{dv['capture_start']} 至 {dv['capture_end']}"
                if dv and dv.get("capture_start")
                else None
            ),
            "data_captured_status": dv["capture_time_status"] if dv else "暂无记录",
            "data_location": dv["location_text"] if dv else None,
            "data_location_status": dv["location_status"] if dv else "暂无记录",
            "pipeline_note": mv["pipeline_note"],
            "is_weakly_supervised": bool(mv["is_weakly_supervised"]),
            "independent_eval_status": extra.get("independent_eval_status"),
            "two_stage": extra.get("two_stage"),
            "training_seconds": extra.get("training_seconds"),
            "class_count": extra.get("class_count") or len(reg.get("labels_json") or {}),
            "labels": extra.get("labels") or reg.get("labels_json") or {},
        },
        "training_data": {
            "dataset": dv,
            "split_totals": split_totals,
            "class_breakdown": class_breakdown,
        },
        "training_history": history,
        "evaluations": evaluations,
        "inference_examples": examples,
    }


def compare_model_versions(db, version_a_id: str, version_b_id: str) -> dict[str, Any]:
    """Compare two model_versions (G2), explicitly guarding against non-comparable scopes."""
    a_row = db.execute("SELECT * FROM model_versions WHERE id=?", (version_a_id,)).fetchone()
    b_row = db.execute("SELECT * FROM model_versions WHERE id=?", (version_b_id,)).fetchone()
    if not a_row or not b_row:
        raise ValueError("所选对比版本不存在")

    def _pack(row):
        d = dict(row)
        extra = _parse_json(d.pop("extra_json"), {})
        d["crop_scope"] = _parse_json(d["crop_scope"], [])
        splits = {
            r["split_name"]: r["image_count"]
            for r in db.execute(
                "SELECT split_name, image_count FROM model_dataset_splits WHERE model_version_id=? AND is_total_row=1",
                (d["id"],),
            ).fetchall()
        }
        evals = [
            dict(r)
            for r in db.execute(
                "SELECT id, eval_scope, split_name, annotation_nature, is_independent_human_test, sample_count, top1, macro_f1, precision_score, recall_score, map50, map50_95, mean_inference_ms FROM model_evaluations WHERE model_version_id=? ORDER BY is_independent_human_test DESC, split_name",
                (d["id"],),
            ).fetchall()
        ]
        primary_eval = evals[0] if evals else None
        return {
            "id": d["id"],
            "model_id": d["model_id"],
            "version": d["version"],
            "display_name": d["display_name"],
            "task_type": d["task_type"],
            "crop_scope": d["crop_scope"],
            "image_size": d["image_size"],
            "dataset_version_id": extra.get("dataset_version_id"),
            "is_weakly_supervised": bool(d["is_weakly_supervised"]),
            "released_at": d["released_at"],
            "splits": splits,
            "primary_eval": primary_eval,
            "evaluations": evals,
        }

    pa, pb = _pack(a_row), _pack(b_row)
    reasons: list[str] = []
    if pa["task_type"] != pb["task_type"]:
        reasons.append(f"任务类型不同（{pa['task_type']} vs {pb['task_type']}）")
    if pa["crop_scope"] != pb["crop_scope"]:
        reasons.append(
            f"适用作物不同（{','.join(pa['crop_scope'])} vs {','.join(pb['crop_scope'])}）"
        )
    if pa["dataset_version_id"] != pb["dataset_version_id"]:
        reasons.append(
            f"数据集版本不同（{pa['dataset_version_id'] or '未知'} vs {pb['dataset_version_id'] or '未知'}）"
        )
    if pa["image_size"] != pb["image_size"]:
        reasons.append(f"输入尺寸不同（{pa['image_size']}px vs {pb['image_size']}px）")
    ea, eb = pa["primary_eval"], pb["primary_eval"]
    if not ea or not eb:
        reasons.append("至少一方缺少有效评估记录")
    else:
        if ea["split_name"] != eb["split_name"]:
            reasons.append(f"评测划分不同（{ea['split_name']} vs {eb['split_name']}）")
        if ea["is_independent_human_test"] != eb["is_independent_human_test"]:
            reasons.append("标注与测试性质不同（独立测试集与伪标签验证不可直接比较）")
        if ea["sample_count"] != eb["sample_count"]:
            reasons.append(f"测试样本量不同（{ea['sample_count']} vs {eb['sample_count']}）")

    directly_comparable = len(reasons) == 0
    return {
        "directly_comparable": directly_comparable,
        "comparability_label": "同范围可直接对比"
        if directly_comparable
        else "评测范围不同 · 不可直接比较",
        "non_comparable_reasons": reasons,
        "left": pa,
        "right": pb,
    }
