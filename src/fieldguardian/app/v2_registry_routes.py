"""FieldGuardian v2 pluggable model registry and simulated-agent model routing routes."""

import hashlib
import json
from pathlib import Path
from uuid import uuid4

from flask import g, jsonify, request

from fieldguardian.app.audit import record_audit
from fieldguardian.app.db import get_db
from fieldguardian.app.model_archives import (
    compare_model_versions,
    enrich_registered_models,
    get_model_archive_detail,
    get_pipeline_overview,
    import_model_archive_bundle,
    list_model_versions,
)
from fieldguardian.app.registry import predict_with_registered_model, scan_plugin_directory
from fieldguardian.app.router import route_batch
from fieldguardian.app.sensors import now_iso
from fieldguardian.app.v2 import _body, _decode, _reject
from fieldguardian.common.fileio import atomic_write_bytes, write_json


def register_v2_registry_routes(bp, app):
    """Register pluggable vision model registry and route approval endpoints on *bp*."""

    @bp.get("/api/registry/models")
    def list_models():
        db = get_db()
        rows = db.execute(
            "SELECT * FROM registered_models ORDER BY is_builtin DESC, enabled DESC, model_id"
        ).fetchall()
        return jsonify(enrich_registered_models(db, [_decode(r) for r in rows]))

    @bp.get("/api/registry/pipeline")
    def registry_pipeline():
        return jsonify(get_pipeline_overview(get_db()))

    @bp.get("/api/registry/models/<mid>/archive")
    def model_archive_detail(mid):
        detail = get_model_archive_detail(
            get_db(), mid, version=request.args.get("version") or None
        )
        if detail is None:
            _reject("模型不存在", 404)
        return jsonify(detail)

    @bp.get("/api/registry/models/<mid>/versions")
    def model_versions_for_model(mid):
        return jsonify(list_model_versions(get_db(), mid))

    @bp.get("/api/registry/versions")
    def all_model_versions():
        return jsonify(list_model_versions(get_db()))

    @bp.get("/api/registry/compare")
    def compare_versions():
        v1 = (request.args.get("v1") or "").strip()
        v2 = (request.args.get("v2") or "").strip()
        if not v1 or not v2:
            _reject("请提供两个对比版本参数 v1 和 v2")
        try:
            return jsonify(compare_model_versions(get_db(), v1, v2))
        except ValueError as exc:
            _reject(str(exc), 404)

    @bp.post("/api/registry/archives/import")
    def import_model_archive():
        d = _body()
        db = get_db()
        try:
            res = import_model_archive_bundle(db, d, mark_current=bool(d.get("mark_current", True)))
            record_audit(
                "model.archive_import",
                "model_archive",
                str(res.get("archive_version") or "custom"),
                detail=res,
            )
            db.commit()
            return jsonify(res), 201
        except ValueError as exc:
            db.rollback()
            _reject(str(exc), 400)

    @bp.post("/api/registry/models")
    def register_model():
        """Register a new pluggable monitoring model (supports JSON metadata or multipart with .pt weight upload)."""
        db = get_db()
        if request.content_type and "multipart/form-data" in request.content_type:
            form = request.form
            mid = str(form.get("model_id") or "").strip()
            name = str(form.get("name") or "").strip()
            version = str(form.get("version") or "1.0.0").strip()
            task_type = str(form.get("task_type") or "detect").strip()
            target_type = str(form.get("target_type") or "pest").strip()
            crops = [
                c.strip() for c in str(form.get("applicable_crops") or "").split(",") if c.strip()
            ]
            months_raw = [
                m.strip() for m in str(form.get("applicable_months") or "").split(",") if m.strip()
            ]
            months = [int(m) for m in months_raw if m.isdigit() and 1 <= int(m) <= 12] or list(
                range(1, 13)
            )
            labels_raw = [
                lbl.strip() for lbl in str(form.get("labels") or "").split(",") if lbl.strip()
            ]
            climate = json.loads(form.get("climate_profile") or "{}")
            weight_file = request.files.get("weights")
        else:
            d = _body()
            mid = str(d.get("model_id") or "").strip()
            name = str(d.get("name") or "").strip()
            version = str(d.get("version") or "1.0.0").strip()
            task_type = str(d.get("task_type") or "detect").strip()
            target_type = str(d.get("target_type") or "pest").strip()
            crops = d.get("applicable_crops") or []
            months = d.get("applicable_months") or list(range(1, 13))
            labels_raw = d.get("labels") or []
            climate = d.get("climate_profile") or {}
            weight_file = None

        if not mid or not mid.replace("-", "_").replace("_", "").isalnum() or len(mid) > 64:
            _reject("model_id 仅允许字母、数字、下划线或连字符（最长64位）")
        if not name or len(name) > 120:
            _reject("请填写模型名称")
        if task_type not in ("classify", "detect", "segment"):
            _reject("任务类型需为 classify / detect / segment")
        if target_type not in ("disease", "pest", "weed"):
            _reject("监测对象类型需为 disease / pest / weed")
        if db.execute("SELECT 1 FROM registered_models WHERE model_id=?", (mid,)).fetchone():
            _reject(f"模型 ID {mid} 已存在，请更换标识", 409)

        reg_base = Path(app.config["REGISTRY_DIR"]).resolve()
        plugin_dir = (reg_base / mid).resolve()
        if plugin_dir.parent != reg_base:
            _reject("非法的模型插件路径标识", 400)
        plugin_dir.mkdir(parents=True, exist_ok=True)

        weights_path = ""
        sha = ""
        runtime = "color_heuristic_plugin"
        weights_filename = ""
        if weight_file and weight_file.filename:
            ext = Path(weight_file.filename).suffix.lower()
            if ext not in (".onnx", ".pt"):
                _reject("权重文件仅支持安全的 .onnx 格式或可信来源的 .pt (Ultralytics YOLO) 格式")
            trust_pt = str(request.form.get("trust_pt", "")).lower() in ("1", "true", "yes", "on")
            if ext == ".pt" and not (trust_pt or app.config.get("ALLOW_UNTRUSTED_PT_UPLOAD")):
                _reject(
                    "安全策略拦截：.pt 使用 Pickle 序列化，存在反序列化代码执行风险；请优先上传 .onnx 权重，或在确认来源可信后勾选信任项 (trust_pt=true)",
                    400,
                )
            blob = weight_file.stream.read(100 * 1024 * 1024 + 1)
            if not blob or len(blob) > 100 * 1024 * 1024:
                _reject("权重文件需大于 0 且小于 100MB")
            if ext == ".pt" and not blob.startswith(b"PK\x03\x04"):
                _reject("无效的 .pt 权重文件头（仅接受标准 PyTorch ZIP 归档权重）", 400)
            if ext == ".onnx" and (blob.lstrip().startswith((b"<", b"{", b"#!", b"import "))):
                _reject("无效的 .onnx 二进制模型文件", 400)
            weights_filename = f"weights{ext}"
            dest = plugin_dir / weights_filename
            atomic_write_bytes(dest, blob)
            weights_path = str(dest.resolve())
            sha = hashlib.sha256(blob).hexdigest()
            runtime = "onnx_runtime" if ext == ".onnx" else "ultralytics_yolo"

        labels_dict = (
            labels_raw
            if isinstance(labels_raw, dict)
            else {str(i): lbl for i, lbl in enumerate(labels_raw or ["异常目标", "健康"])}
        )
        sev_mode = (
            "mask_area"
            if task_type == "segment" and weights_path
            else "bbox_area_count"
            if task_type == "detect" and weights_path
            else "color_texture_seg"
        )
        plugin_manifest = {
            "model_id": mid,
            "name": name,
            "version": version,
            "task_type": task_type,
            "target_type": target_type,
            "runtime": runtime,
            "weights": weights_filename,
            "applicable_crops": crops,
            "applicable_months": months,
            "climate_profile": climate,
            "labels": labels_dict,
            "enabled": 1,
        }
        write_json(plugin_dir / "plugin.json", plugin_manifest)

        db.execute(
            """INSERT INTO registered_models
            (model_id, name, version, task_type, target_type, runtime, weights_path, weights_sha256,
             image_size, applicable_crops, applicable_months, climate_profile, labels_json,
             severity_mode, review_threshold, metrics_json, enabled, is_builtin, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 640, ?, ?, ?, ?, ?, 0.60, '{}', 1, 0, ?)""",
            (
                mid,
                name,
                version,
                task_type,
                target_type,
                runtime,
                weights_path,
                sha,
                json.dumps(crops, ensure_ascii=False),
                json.dumps(months),
                json.dumps(climate, ensure_ascii=False),
                json.dumps(labels_dict, ensure_ascii=False),
                sev_mode,
                now_iso(),
            ),
        )
        for c in crops:
            if not db.execute("SELECT 1 FROM crops WHERE id=?", (c,)).fetchone():
                db.execute(
                    "INSERT INTO crops(id, name, supported, created_at) VALUES (?, ?, 1, ?)",
                    (c, c, now_iso()),
                )
        record_audit(
            "model.register",
            "model",
            mid,
            detail={"runtime": runtime, "task_type": task_type, "target_type": target_type},
        )
        db.commit()
        return jsonify(
            _decode(
                db.execute("SELECT * FROM registered_models WHERE model_id=?", (mid,)).fetchone()
            )
        ), 201

    @bp.patch("/api/registry/models/<mid>")
    def update_model(mid):
        d = _body()
        db = get_db()
        row = db.execute("SELECT * FROM registered_models WHERE model_id=?", (mid,)).fetchone()
        if not row:
            _reject("模型不存在", 404)
        if "enabled" in d:
            if type(d["enabled"]) is not bool:
                _reject("enabled 必须为布尔值")
            db.execute(
                "UPDATE registered_models SET enabled=? WHERE model_id=?", (int(d["enabled"]), mid)
            )
        if "applicable_months" in d and isinstance(d["applicable_months"], list):
            db.execute(
                "UPDATE registered_models SET applicable_months=? WHERE model_id=?",
                (json.dumps(d["applicable_months"]), mid),
            )
        if "climate_profile" in d and isinstance(d["climate_profile"], dict):
            db.execute(
                "UPDATE registered_models SET climate_profile=? WHERE model_id=?",
                (json.dumps(d["climate_profile"], ensure_ascii=False), mid),
            )
        db.commit()
        return jsonify(
            _decode(
                db.execute("SELECT * FROM registered_models WHERE model_id=?", (mid,)).fetchone()
            )
        )

    @bp.delete("/api/registry/models/<mid>")
    def delete_model(mid):
        db = get_db()
        row = db.execute(
            "SELECT is_builtin FROM registered_models WHERE model_id=?", (mid,)
        ).fetchone()
        if not row:
            _reject("模型不存在", 404)
        if row["is_builtin"]:
            _reject("内置核心模型不可卸载，可直接停用", 409)
        db.execute("DELETE FROM registered_models WHERE model_id=?", (mid,))
        db.commit()
        return jsonify(ok=True)

    @bp.post("/api/registry/scan")
    def scan_registry():
        db = get_db()
        count = scan_plugin_directory(db, app.config["REGISTRY_DIR"])
        db.commit()
        return jsonify(scanned=count, message=f"已扫描插件目录，同步 {count} 个扩展模型插件")

    @bp.post("/api/registry/models/<mid>/test")
    def test_registered_model(mid):
        db = get_db()
        file = request.files.get("file")
        if not file or not file.filename:
            _reject("请上传一张测试图片")
        tmp_dir = Path(app.config["UPLOAD_DIR"]) / ".model_test"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        tmp_path = tmp_dir / f"{uuid4().hex}{Path(file.filename).suffix.lower() or '.jpg'}"
        try:
            tmp_path.write_bytes(file.stream.read(20 * 1024 * 1024))
            res = predict_with_registered_model(
                db, mid, tmp_path, fallback_adapter=app.config.get("MODEL_ADAPTER")
            )
            return jsonify(res)
        except ValueError as exc:
            _reject(str(exc), 400)
        finally:
            tmp_path.unlink(missing_ok=True)

    @bp.get("/api/routes")
    def list_routes():
        rows = (
            get_db()
            .execute(
                """SELECT r.*, t.name task_name, t.zone_id, z.name zone_name, p.filename,
              (SELECT COUNT(*) FROM photos p2 WHERE p2.task_id=r.task_id AND p2.upload_status='success' AND p2.deleted_at IS NULL) photo_count
            FROM route_decisions r
            JOIN tasks t ON t.id=r.task_id
            LEFT JOIN sensor_zones z ON z.id=t.zone_id
            LEFT JOIN photos p ON p.id=r.photo_id
            ORDER BY r.id DESC LIMIT 100"""
            )
            .fetchall()
        )
        return jsonify([_decode(r) for r in rows])

    @bp.post("/api/tasks/<int:tid>/route")
    def route_task(tid):
        d = request.get_json(silent=True) or {}
        db = get_db()
        task = db.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
        if not task:
            _reject("任务不存在", 404)
        photos = db.execute(
            "SELECT * FROM photos WHERE task_id=? AND upload_status='success' AND deleted_at IS NULL ORDER BY id",
            (tid,),
        ).fetchall()
        if not photos:
            _reject("该任务下尚无已保存的图片", 409)
        try:
            decision = route_batch(
                db,
                task,
                photos,
                adapter=app.config.get("MODEL_ADAPTER"),
                upload_dir=app.config["UPLOAD_DIR"],
                strategy=d.get("strategy", "local_agent"),
                force_recompute=bool(d.get("force", False)),
            )
            db.commit()
        except ValueError as exc:
            _reject(str(exc), 409)
        return jsonify(_decode(decision)), 201

    @bp.post("/api/routes/<int:rid>/approve")
    @bp.post("/api/routes/<int:rid>/reject")
    def decide_route(rid):
        d = _body()
        db = get_db()
        row = db.execute("SELECT * FROM route_decisions WHERE id=?", (rid,)).fetchone()
        if not row:
            _reject("路由记录不存在", 404)

        if request.path.endswith("/reject"):
            db.execute(
                "UPDATE route_decisions SET approval_status='rejected', reviewer=?, review_note=?, reviewed_at=? WHERE id=?",
                (g.user["username"], str(d.get("note") or "人工驳回")[:500], now_iso(), rid),
            )
            if row["photo_id"]:
                db.execute(
                    "UPDATE photos SET analysis_status='waiting_model', error='路由已驳回，请重新选模' WHERE id=?",
                    (row["photo_id"],),
                )
            else:
                db.execute(
                    "UPDATE photos SET analysis_status='waiting_model', error='批次路由已驳回，请重新选模' WHERE task_id=? AND deleted_at IS NULL",
                    (row["task_id"],),
                )
            db.commit()
            return jsonify(ok=True, rejected=True)

        chosen = d.get("model_id") or row["recommended_model_id"]
        if not db.execute(
            "SELECT 1 FROM registered_models WHERE model_id=? AND enabled=1", (chosen,)
        ).fetchone():
            _reject("所选模型不存在或已停用", 400)
        status = "approved" if chosen == row["recommended_model_id"] else "overridden"
        db.execute(
            "UPDATE route_decisions SET selected_model_id=?, approval_status=?, reviewer=?, review_note=?, reviewed_at=? WHERE id=?",
            (chosen, status, g.user["username"], str(d.get("note") or "")[:500], now_iso(), rid),
        )
        record_audit(
            f"route.{status}",
            "route_decision",
            rid,
            detail={"model_id": chosen, "task_id": row["task_id"]},
        )
        db.commit()

        from fieldguardian.app.web import run_prediction

        queue = app.extensions.get("analysis_queue")
        if row["photo_id"]:
            photo_ids = [row["photo_id"]]
        else:
            photo_ids = [
                r["id"]
                for r in db.execute(
                    "SELECT id FROM photos WHERE task_id=? AND upload_status='success' AND deleted_at IS NULL ORDER BY id",
                    (row["task_id"],),
                ).fetchall()
            ]
        for pid in photo_ids:
            if queue:
                queue.enqueue(pid)
            else:
                run_prediction(pid)
        return jsonify(ok=True, model_id=chosen, status=status, queued_photos=len(photo_ids))
