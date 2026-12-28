"""Authenticated model report and latest-per-photo analysis projections."""

import csv
import io
import json
from datetime import date

from flask import Blueprint, Response, abort, current_app, jsonify, request

from fieldguardian.app.catalog import CROPS
from fieldguardian.app.db import get_db

bp = Blueprint("ml", __name__)


def setup(app):
    app.register_blueprint(bp)


@bp.get("/api/models/report")
def model_report():
    adapter = current_app.config.get("MODEL_ADAPTER")
    report = getattr(adapter, "report", None)
    if report is None:
        return jsonify(connected=adapter is not None, available=False, models={})
    audit = report.get("dataset_audit") or {}
    default_limitations = [
        "公开/离线整理数据集指标不直接等同于复杂田间无人机航拍现场精度。",
        "未知作物或模糊杂图将触发 OOD 拒识并转人工复核，正式用药须由植保人员确认。",
    ]
    return jsonify(
        connected=True,
        available=True,
        release=report.get("release", "fieldguardian-v2"),
        created_at=report.get("created_at", ""),
        device=report.get("device", "cpu"),
        image_size=report.get("image_size", 224),
        review_threshold=report.get("review_threshold", 0.72),
        calibration=report.get("calibration"),
        pipeline={k: v for k, v in (report.get("pipeline") or {}).items() if k != "records"},
        models=report.get("models") or {},
        evaluation_scope=report.get("evaluation_scope", "独立留出测试集评估（同源内容分组防泄漏）"),
        limitations=report.get("limitations") or default_limitations,
        dataset_audit={
            k: audit.get(k)
            for k in (
                "total_original",
                "readable",
                "groups",
                "conflicting_groups",
                "duplicate_members",
                "counts",
                "fingerprint_method",
            )
        },
    )


def business_rows():
    from fieldguardian.app.web import scope_conditions

    terms, params = scope_conditions("t")
    terms += ["p.deleted_at IS NULL", "p.upload_status='success'"]
    for arg, col in [
        ("crop", "COALESCE(pr.crop,t.crop)"),
        ("field_id", "t.field_id"),
        ("label", None),
    ]:
        value = request.args.get(arg)
        if not value or arg == "label":
            continue
        if arg == "crop" and value not in CROPS:
            abort(400, description="作物筛选无效")
        if arg == "field_id" and (not value.isdigit() or int(value) < 1):
            abort(400, description="田块筛选无效")
        terms.append(col + "=?")
        params.append(value)
    for arg, op in [("from", ">="), ("to", "<=")]:
        value = request.args.get(arg)
        if value:
            try:
                date.fromisoformat(value)
            except ValueError:
                abort(400, description="日期筛选无效")
            terms.append(f"substr(p.created_at,1,10){op}?")
            params.append(value)
    rows = get_db().execute(
        """SELECT p.id,p.filename,p.analysis_status,p.review_status,p.created_at,
       p.review_reason,t.is_demo,t.channel,t.crop registered_crop,t.field_id,f.name field_name,f.region,
       f.latitude,f.longitude,pr.crop,pr.payload,pr.model_version,
       r.action review_action,r.label review_label,r.prediction_id review_prediction_id,pr.id prediction_id,
       (SELECT n.status FROM notifications n WHERE n.review_id=r.id ORDER BY n.id DESC LIMIT 1) notification_status
       FROM photos p JOIN tasks t ON t.id=p.task_id LEFT JOIN fields f ON f.id=t.field_id
       LEFT JOIN predictions pr ON pr.id=(SELECT MAX(x.id) FROM predictions x WHERE x.photo_id=p.id)
       LEFT JOIN reviews r ON r.id=(SELECT MAX(x.id) FROM reviews x WHERE x.photo_id=p.id)
       WHERE """
        + " AND ".join(terms)
        + " ORDER BY p.created_at,p.id",
        params,
    )
    output = []
    for row in rows:
        item = dict(row)
        payload = json.loads(item.pop("payload") or "{}")
        candidates = payload.get("disease_candidates", [])
        top = max(candidates, key=lambda c: c.get("confidence", 0), default={})
        item.update(
            crop=item["crop"] or item["registered_crop"],
            label=top.get("label"),
            disease_confidence=top.get("confidence"),
            crop_confidence=payload.get("confidence"),
            inference_ms=payload.get("inference_ms"),
            needs_review=bool(
                item["review_reason"] and item["review_reason"] != "模型结果等待人工确认"
            ),
            review_current=(item["review_prediction_id"] == item["prediction_id"]),
        )
        if request.args.get("label") and item["label"] != request.args["label"]:
            continue
        output.append(item)
    return output


@bp.get("/api/ml/insights")
def insights():
    rows = business_rows()
    return jsonify(
        items=rows,
        total=len(rows),
        predicted=sum(r["prediction_id"] is not None for r in rows),
        reviewed=sum(
            r["review_current"] and r["review_action"] in ("confirmed", "corrected") for r in rows
        ),
        notifications=sum(bool(r["notification_status"]) for r in rows),
        note="每张照片仅统计最新模型输出；分数不是严重度；演示记录按业务视图隔离；日期按上传日期统计。",
    )


@bp.get("/api/ml/insights/export")
def export():
    rows = business_rows()
    stream = io.StringIO(newline="")
    columns = [
        "id",
        "filename",
        "crop",
        "label",
        "disease_confidence",
        "crop_confidence",
        "inference_ms",
        "field_name",
        "created_at",
        "model_version",
        "is_demo",
        "review_action",
        "notification_status",
    ]
    writer = csv.writer(stream)
    writer.writerow(columns)
    for row in rows:
        writer.writerow(
            [
                "'" + str(row.get(k))
                if str(row.get(k, "")).startswith(("=", "+", "-", "@"))
                else row.get(k)
                for k in columns
            ]
        )
    return Response(
        "\ufeff" + stream.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=fieldguardian-model-analysis.csv"},
    )
