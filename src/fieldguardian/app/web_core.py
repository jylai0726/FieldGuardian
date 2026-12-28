"""Shared Flask request helpers, validation utilities, and photo prediction pipeline."""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from flask import abort, current_app, request
from werkzeug.exceptions import HTTPException

from fieldguardian.app.catalog import CROPS
from fieldguardian.app.db import get_db
from fieldguardian.app.models import validate_prediction

SHANGHAI = timezone(timedelta(hours=8))
PHONE_PAIRING_LIFETIME = timedelta(minutes=30)
MAX_FILE = 20 * 1024 * 1024
ALLOWED = {".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG", ".webp": "WEBP"}
UPLOAD_SELECT = """SELECT p.*, t.name task_name, t.field_id, t.zone_id,
 COALESCE(z.name, f.name) field_name, COALESCE(z.region, f.region) region,
 t.crop registered_crop, t.source, t.channel, t.import_type, t.is_demo,
 t.captured_at, t.created_at uploaded_at FROM photos p JOIN tasks t ON t.id=p.task_id
 LEFT JOIN sensor_zones z ON z.id=t.zone_id LEFT JOIN fields f ON f.id=t.field_id"""


def now():
    return datetime.now(SHANGHAI).isoformat(timespec="seconds")


class _MappedHTTPException(HTTPException):
    """Fallback HTTPException for valid HTTP codes not mapped in Werkzeug (e.g. 507)."""

    def __init__(self, code: int, description: str):
        self.code = code
        super().__init__(description=description)


def fail(message, status=400):
    try:
        abort(status, description=message)
    except LookupError:
        raise _MappedHTTPException(status, message) from None


def body():
    value = request.get_json(silent=True)
    if not isinstance(value, dict):
        fail("请提交 JSON 对象")
    return value


def text_value(data, key, required=False, limit=500):
    value = data.get(key)
    if value is None:
        value = ""
    if not isinstance(value, str) or len(value) > limit:
        fail(f"{key} 必须为不超过 {limit} 字的文本")
    value = value.strip()
    if required and not value:
        fail(f"请填写 {key}")
    return value or None


def bool_value(data, key, default=False):
    value = data.get(key, default)
    if not isinstance(value, bool):
        fail(f"{key} 必须为布尔值")
    return value


def date_value(data, key, date_only=False):
    value = text_value(data, key, limit=40)
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
        if not date_only and parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=SHANGHAI)
        if parsed.date() > datetime.now(SHANGHAI).date() or (
            not date_only and parsed > datetime.now(SHANGHAI)
        ):
            fail("拍摄或播种时间不能晚于当前时间")
        return parsed.date().isoformat() if date_only else parsed.isoformat(timespec="seconds")
    except ValueError:
        fail(f"{key} 日期格式错误")


def crop_value(data):
    crop = text_value(data, "crop", limit=100)
    if crop and not get_db().execute("SELECT id FROM crops WHERE id=?", (crop,)).fetchone():
        fail("作物不存在")
    return crop


def event(kind, detail, photo_id=None, task_id=None):
    get_db().execute(
        "INSERT INTO events(photo_id,task_id,kind,detail,created_at) VALUES(?,?,?,?,?)",
        (photo_id, task_id, kind, detail, now()),
    )


def task_or_404(task_id):
    row = get_db().execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
    if not row:
        fail("任务不存在", 404)
    return row


def photo_or_404(photo_id):
    row = (
        get_db()
        .execute(UPLOAD_SELECT + " WHERE p.id=? AND p.deleted_at IS NULL", (photo_id,))
        .fetchone()
    )
    if not row:
        fail("照片不存在", 404)
    return row


def scope_conditions(alias):
    scope = request.args.get("scope", "real")
    if scope not in ("real", "demo", "all"):
        fail("无效的数据视图")
    return ([], []) if scope == "all" else ([f"{alias}.is_demo=?"], [int(scope == "demo")])


def analysis_for(photo_id):
    photo = photo_or_404(photo_id)
    if photo["upload_status"] != "success":
        fail("照片尚未保存，请重选文件后重试上传")
    db = get_db()
    task = db.execute("SELECT * FROM tasks WHERE id=?", (photo["task_id"],)).fetchone()
    if task and task["zone_id"]:
        from fieldguardian.app.router import route_batch

        task_photos = db.execute(
            "SELECT * FROM photos WHERE task_id=? AND upload_status='success' AND deleted_at IS NULL ORDER BY id",
            (task["id"],),
        ).fetchall()
        decision = route_batch(
            db,
            task,
            task_photos,
            adapter=current_app.config.get("MODEL_ADAPTER"),
            upload_dir=current_app.config["UPLOAD_DIR"],
        )
        db.commit()
        if decision["approval_status"] == "pending":
            db.execute(
                "UPDATE photos SET analysis_status='pending_route_approval',error=NULL WHERE id=?",
                (photo_id,),
            )
            db.commit()
            return
    queue = current_app.extensions.get("analysis_queue")
    if queue and (
        not photo["registered_crop"] or photo["registered_crop"] in CROPS or photo["zone_id"]
    ):
        queue.enqueue(photo_id)
        return
    return run_prediction(photo_id)


def run_prediction(photo_id):
    db = get_db()
    photo = photo_or_404(photo_id)
    if photo["upload_status"] != "success":
        fail("照片尚未保存，请重选文件后重试上传")
    adapter = current_app.config.get("MODEL_ADAPTER")
    task = db.execute("SELECT * FROM tasks WHERE id=?", (photo["task_id"],)).fetchone()
    decision = db.execute(
        """SELECT selected_model_id FROM route_decisions
        WHERE task_id=? AND (photo_id=? OR photo_id IS NULL)
          AND approval_status IN ('approved','overridden','auto_approved')
        ORDER BY photo_id IS NULL, id DESC LIMIT 1""",
        (photo["task_id"], photo_id),
    ).fetchone()
    model_id = decision["selected_model_id"] if decision else None

    if not model_id and (
        not adapter or (photo["registered_crop"] and photo["registered_crop"] not in CROPS)
    ):
        db.execute(
            "UPDATE photos SET analysis_status='waiting_model',error=NULL WHERE id=?", (photo_id,)
        )
        event("waiting_model", "等待已发布模型；未生成预测", photo_id, photo["task_id"])
        db.commit()
        return
    db.execute("UPDATE photos SET analysis_status='analyzing',error=NULL WHERE id=?", (photo_id,))
    db.commit()
    try:
        image_path = Path(current_app.config["UPLOAD_DIR"]) / photo["storage_key"]
        if model_id:
            from fieldguardian.app.registry import predict_with_registered_model

            result = predict_with_registered_model(
                db,
                model_id,
                image_path,
                crop_hint=photo["registered_crop"],
                fallback_adapter=adapter,
            )
            threshold = float(getattr(adapter, "review_threshold", 0.65))
        else:
            result = adapter.predict(image_path, photo["registered_crop"])
            threshold = adapter.review_threshold
            from fieldguardian.app.severity import analyze_lesions_from_image

            top_c = max(
                result.get("disease_candidates", []),
                key=lambda c: c["confidence"],
                default={"label": "健康", "confidence": 0.5},
            )
            result.update(
                analyze_lesions_from_image(image_path, top_c["label"], top_c["confidence"])
            )
            result.setdefault("primary_label", top_c["label"])

        is_custom_plugin = bool(
            model_id
            and not db.execute(
                "SELECT is_builtin FROM registered_models WHERE model_id=? AND is_builtin=1",
                (model_id,),
            ).fetchone()
        )
        reason = (
            ""
            if is_custom_plugin
            else validate_prediction(result, threshold, photo["registered_crop"])
        )
        details = result.get("review_reasons", [])
        if isinstance(details, list):
            reason = "；".join(filter(None, [reason, *[v for v in details if isinstance(v, str)]]))
        db.execute(
            """INSERT INTO predictions
            (photo_id,crop,confidence,model_version,payload,status,created_at,model_id,task_type,severity_level,lesion_area_ratio)
            VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (
                photo_id,
                result["crop"],
                result["confidence"],
                result["model_version"],
                json.dumps(result, ensure_ascii=False, allow_nan=False),
                "needs_review" if reason else "completed",
                now(),
                result.get("model_id") or model_id,
                result.get("task_type", "classify"),
                result.get("severity_level"),
                result.get("lesion_area_ratio"),
            ),
        )
        if task and result.get("severity_level") is not None:
            from fieldguardian.app.severity import upsert_photo_severity

            upsert_photo_severity(
                db,
                task,
                photo_id,
                result.get("model_id") or model_id,
                result.get("primary_label")
                or (result.get("disease_candidates") or [{}])[0].get("label", "未知"),
                result,
            )
        db.execute(
            "UPDATE photos SET analysis_status='completed',analyzed_at=?,review_status='unreviewed',review_reason=?,error=NULL WHERE id=?",
            (now(), reason or "模型结果等待人工确认", photo_id),
        )
        event(
            "analyzed",
            f"模型 {result['model_version']} · 严重度 {result.get('grade_label', '-')}；{reason or '等待人工确认'}",
            photo_id,
            photo["task_id"],
        )
        db.commit()
    except Exception as exc:
        db.rollback()
        current_app.logger.warning("Photo %s analysis failed: %s", photo_id, exc)
        db.execute(
            "UPDATE photos SET analysis_status='failed',error=? WHERE id=?",
            ("模型调用或输出校验失败，请检查本机服务日志后重试", photo_id),
        )
        event(
            "analysis_failed", "模型调用或输出校验失败，未保存无效预测", photo_id, photo["task_id"]
        )
        db.commit()
