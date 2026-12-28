"""Active Learning data-flywheel API: human-reviewed hard-example stats and YOLO-cls dataset export."""

from __future__ import annotations

import json
import re
import zipfile
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from flask import Blueprint, abort, current_app, jsonify, send_from_directory

from fieldguardian.app.audit import record_audit
from fieldguardian.app.db import get_db
from fieldguardian.app.onnx_engine import (
    load_onnx_manifest,
    onnx_runtime_available,
    preferred_inference_backend,
)

TZ = timezone(timedelta(hours=8))
_SAFE_ZIP = re.compile(r"^[A-Za-z0-9._-]+\.zip$")


def _exports_dir(app) -> Path:
    rt = (
        Path(app.config["RUNTIME_DIR"])
        if app.config.get("RUNTIME_DIR")
        else (Path(app.config.get("PROJECT_ROOT") or Path(app.root_path).parents[2]) / "runtime")
    )
    d = rt / "exports"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _latest_reviewed_rows(db):
    """Fetch each photo's latest human review joined with its latest AI prediction and storage path."""
    return db.execute(
        """SELECT p.id AS photo_id, p.storage_key, p.filename, p.review_status, p.review_reason,
                  t.crop AS registered_crop, t.is_demo,
                  r.id AS review_id, r.action, r.crop AS final_crop, r.label AS final_disease, r.note,
                  r.reviewer, r.created_at AS reviewed_at,
                  pr.crop AS predicted_crop, pr.payload AS pred_payload, pr.confidence AS pred_conf
           FROM photos p
           JOIN tasks t ON t.id = p.task_id
           JOIN reviews r ON r.id = (
               SELECT MAX(id) FROM reviews WHERE photo_id = p.id
           )
           LEFT JOIN predictions pr ON pr.id = (
               SELECT MAX(id) FROM predictions WHERE photo_id = p.id
           )
           WHERE p.deleted_at IS NULL AND p.upload_status = 'success' AND p.storage_key IS NOT NULL
           ORDER BY r.id DESC"""
    ).fetchall()


def _extract_primary_pred_label(payload_str: str | None) -> str:
    if not payload_str:
        return ""
    try:
        data = json.loads(payload_str)
        if data.get("primary_label"):
            return str(data["primary_label"])
        cands = data.get("disease_candidates") or []
        if cands and isinstance(cands[0], dict):
            return str(cands[0].get("label", ""))
    except Exception:
        pass
    return ""


def collect_active_learning_stats(db, exports_dir: Path) -> dict[str, Any]:
    rows = _latest_reviewed_rows(db)
    crop_counts: Counter[str] = Counter()
    label_counts: Counter[str] = Counter()
    disagreements = 0
    exportable = 0

    for row in rows:
        final_crop = (
            row["final_crop"] or row["registered_crop"] or row["predicted_crop"] or ""
        ).strip()
        final_disease = (row["final_disease"] or "").strip()
        if row["action"] in ("confirmed", "corrected") and final_crop and final_disease:
            exportable += 1
            crop_counts[final_crop] += 1
            label_counts[f"{final_crop}/{final_disease}"] += 1
            pred_label = _extract_primary_pred_label(row["pred_payload"])
            if (
                row["action"] == "corrected"
                or (pred_label and pred_label != final_disease)
                or (row["predicted_crop"] and row["predicted_crop"] != final_crop)
            ):
                disagreements += 1

    pending_review = db.execute(
        "SELECT COUNT(*) FROM photos WHERE deleted_at IS NULL AND upload_status='success' AND review_status='unreviewed'"
    ).fetchone()[0]

    recent_exports = []
    if exports_dir.is_dir():
        for fp in sorted(
            exports_dir.glob("active-learning-*.zip"), key=lambda p: p.stat().st_mtime, reverse=True
        )[:10]:
            recent_exports.append(
                {
                    "filename": fp.name,
                    "size_bytes": fp.stat().st_size,
                    "download_url": f"/api/ml/active-learning/exports/{fp.name}",
                }
            )

    return {
        "total_reviewed": len(rows),
        "exportable_samples": exportable,
        "human_corrections": disagreements,
        "pending_review_queue": int(pending_review),
        "by_crop": dict(crop_counts),
        "by_label": dict(label_counts),
        "recent_exports": recent_exports,
    }


def export_active_learning_bundle(
    db, upload_dir: Path, exports_dir: Path, *, only_corrections: bool = False
) -> dict[str, Any]:
    rows = _latest_reviewed_rows(db)
    stamp = datetime.now(TZ).strftime("%Y%m%d_%H%M%S")
    suffix = "corrections" if only_corrections else "all"
    filename = f"active-learning-{suffix}-{stamp}.zip"
    zip_path = exports_dir / filename

    exported_items: list[dict[str, Any]] = []
    skipped_missing = 0

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for row in rows:
            if row["action"] not in ("confirmed", "corrected"):
                continue
            final_crop = (
                row["final_crop"] or row["registered_crop"] or row["predicted_crop"] or ""
            ).strip()
            final_disease = (row["final_disease"] or "").strip()
            if not final_crop or not final_disease:
                continue
            pred_label = _extract_primary_pred_label(row["pred_payload"])
            is_correction = (
                row["action"] == "corrected"
                or (bool(pred_label) and pred_label != final_disease)
                or (bool(row["predicted_crop"]) and row["predicted_crop"] != final_crop)
            )
            if only_corrections and not is_correction:
                continue

            src_file = upload_dir / row["storage_key"]
            if not src_file.is_file():
                skipped_missing += 1
                continue

            safe_label = re.sub(r'[\\/:*?"<>|]+', "_", final_disease)
            ext = src_file.suffix.lower() or ".jpg"
            arcname = f"train/{final_crop}/{safe_label}/photo_{row['photo_id']}{ext}"
            zf.write(src_file, arcname=arcname)
            exported_items.append(
                {
                    "photo_id": row["photo_id"],
                    "arcname": arcname,
                    "final_crop": final_crop,
                    "final_disease": final_disease,
                    "predicted_crop": row["predicted_crop"],
                    "predicted_label": pred_label,
                    "is_correction": is_correction,
                    "reviewer": row["reviewer"],
                    "reviewed_at": row["reviewed_at"],
                    "note": row["note"],
                }
            )

        manifest = {
            "schema_version": 1,
            "generated_at": datetime.now(TZ).isoformat(timespec="seconds"),
            "format": "yolo_classify_incremental",
            "only_corrections": only_corrections,
            "sample_count": len(exported_items),
            "skipped_missing": skipped_missing,
            "samples": exported_items,
        }
        zf.writestr("dataset_manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))

    return {
        "ok": True,
        "filename": filename,
        "sample_count": len(exported_items),
        "skipped_missing": skipped_missing,
        "size_bytes": zip_path.stat().st_size,
        "download_url": f"/api/ml/active-learning/exports/{filename}",
    }


def setup_active_learning(app) -> None:
    bp = Blueprint("active_learning", __name__)

    @bp.get("/api/ml/runtime/status")
    def ml_runtime_status():
        adapter = current_app.config.get("MODEL_ADAPTER")
        root = Path(app.config.get("PROJECT_ROOT") or Path(app.root_path).parents[2])
        onnx_dir = Path(current_app.config.get("MODEL_ONNX_DIR", root / "models" / "onnx"))
        onnx_manifest = load_onnx_manifest(onnx_dir)
        adapter_info = (
            adapter.runtime_status()
            if adapter is not None and hasattr(adapter, "runtime_status")
            else None
        )
        return jsonify(
            onnx_runtime_installed=onnx_runtime_available(),
            configured_preference=preferred_inference_backend(),
            onnx_manifest_ready=onnx_manifest is not None,
            onnx_models=list((onnx_manifest or {}).get("models", {}).keys()),
            adapter=adapter_info,
            warmup=current_app.extensions.get("model_warmup_status", {"done": False}),
        )

    @bp.get("/api/ml/active-learning/stats")
    def active_learning_stats():
        stats = collect_active_learning_stats(get_db(), _exports_dir(app))
        return jsonify(stats)

    @bp.post("/api/ml/active-learning/export")
    def active_learning_export():
        from flask import request

        payload = request.get_json(silent=True) or {}
        only_corrections = bool(payload.get("only_corrections", False))
        db = get_db()
        res = export_active_learning_bundle(
            db,
            Path(current_app.config["UPLOAD_DIR"]),
            _exports_dir(app),
            only_corrections=only_corrections,
        )
        record_audit(
            "ml.active_learning_export",
            "dataset_export",
            res["filename"],
            detail={"sample_count": res["sample_count"], "only_corrections": only_corrections},
        )
        db.commit()
        return jsonify(res), 201

    @bp.get("/api/ml/active-learning/exports/<path:filename>")
    def download_active_learning_export(filename: str):
        if not _SAFE_ZIP.match(filename):
            abort(400, description="无效的导出文件名")
        exports = _exports_dir(app)
        if not (exports / filename).is_file():
            abort(404, description="导出文件不存在")
        return send_from_directory(exports, filename, as_attachment=True, download_name=filename)

    app.register_blueprint(bp)
