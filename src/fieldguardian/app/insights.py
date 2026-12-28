import csv
import io
import json
import sqlite3
from datetime import datetime, timedelta

from flask import Blueprint, Response, abort, current_app, g, jsonify, request

from fieldguardian.app.catalog import CROPS
from fieldguardian.app.dataset import connect_catalog, thumbnail
from fieldguardian.app.db import get_db
from fieldguardian.app.image_audit import quality_summary
from fieldguardian.app.scheduling import (
    DEFAULT_RULES,
    SHANGHAI,
    assess_window,
    duration,
    plan_time,
    validate_rules,
)
from fieldguardian.app.weather import OpenMeteo, WeatherUnavailable

bp = Blueprint("insights", __name__)


def setup(app):
    app.extensions["weather_provider"] = app.config.get("WEATHER_ADAPTER") or OpenMeteo()
    app.register_blueprint(bp)
    with app.app_context():
        get_db().executescript("""
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS capture_dispatches(id INTEGER PRIMARY KEY, field_id INTEGER NOT NULL REFERENCES fields(id),
          slot TEXT NOT NULL, payload TEXT NOT NULL, rules TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
          created_by TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, UNIQUE(field_id,slot));
        """)


def dataset_db():
    db = connect_catalog(current_app.config["DATASET_CATALOG"])
    if db is None:
        abort(409, description="数据集索引尚未建立，请运行 scripts/build_dataset.py")
    return db


def selection():
    terms, params = [], []
    for key in ("crop", "label", "region"):
        if request.args.get(key):
            terms.append(f"{key}=?")
            params.append(request.args[key])
    month = request.args.get("month")
    if month:
        if not month.isdigit() or not 1 <= int(month) <= 12:
            abort(400, description="月份应为1至12")
        terms.append("substr(captured_at,6,2)=?")
        params.append(f"{int(month):02}")
    return (" WHERE " + " AND ".join(terms) if terms else ""), params


@bp.get("/api/dataset")
def dataset_summary():
    where, params = selection()
    db = dataset_db()
    try:

        def query(sql):
            return [dict(row) for row in db.execute(sql, params)]

        classes = query(
            "SELECT crop,label,COUNT(*) count FROM samples"
            + where
            + " GROUP BY crop,label ORDER BY crop,label"
        )
        months = query(
            "SELECT crop,CAST(substr(captured_at,6,2) AS INTEGER) month,COUNT(*) count FROM samples"
            + where
            + " GROUP BY crop,month ORDER BY month"
        )
        regions = query(
            "SELECT region,COUNT(*) count FROM samples"
            + where
            + " GROUP BY region ORDER BY count DESC"
        )
        temps = query(
            "SELECT crop,CAST(substr(captured_at,6,2) AS INTEGER) month,ROUND(temperature) temperature,COUNT(*) count FROM samples"
            + where
            + " GROUP BY crop,month,ROUND(temperature)"
        )
        hours = query(
            "SELECT CAST(substr(captured_at,6,2) AS INTEGER) month,CAST(substr(captured_at,12,2) AS INTEGER) hour,COUNT(*) count FROM samples"
            + where
            + " GROUP BY month,hour ORDER BY month,hour"
        )
        weather = query(
            "SELECT crop,weather,COUNT(*) count FROM samples"
            + where
            + " GROUP BY crop,weather ORDER BY crop,weather"
        )
        temp_summary = []
        for crop in CROPS:
            values = [
                r[0]
                for r in db.execute(
                    "SELECT temperature FROM samples"
                    + where
                    + (" AND " if where else " WHERE ")
                    + "crop=? AND temperature IS NOT NULL ORDER BY temperature",
                    [*params, crop],
                )
            ]
            if not values:
                continue

            def percentile(p, vals=values):
                position = (len(vals) - 1) * p
                lower = int(position)
                return round(
                    vals[lower]
                    + (vals[min(lower + 1, len(vals) - 1)] - vals[lower]) * (position - lower),
                    2,
                )

            temp_summary.append(
                {
                    "crop": crop,
                    "count": len(values),
                    "min": values[0],
                    "q1": percentile(0.25),
                    "median": percentile(0.5),
                    "q3": percentile(0.75),
                    "max": values[-1],
                }
            )
        total = sum(r["count"] for r in classes)
        quality = quality_summary(db, current_app.config["DATASET_CATALOG"], where, params, total)
        return jsonify(
            total=total,
            classes=classes,
            months=months,
            regions=regions,
            temperatures=temps,
            hours=hours,
            weather=weather,
            temperature_summary=temp_summary,
            quality=quality,
            crops=[{"id": k, "name": v["name"], "labels": v["labels"]} for k, v in CROPS.items()],
            all_regions=[
                r[0] for r in db.execute("SELECT DISTINCT region FROM samples ORDER BY region")
            ],
            provenance=json.loads(
                db.execute("SELECT value FROM metadata WHERE key='provenance'").fetchone()[0]
            ),
        )
    finally:
        db.close()


@bp.get("/api/dataset/samples")
def samples():
    where, params = selection()
    try:
        page = int(request.args.get("page", "1"))
    except ValueError:
        abort(400, description="页码格式错误")
    if not 1 <= page <= 100000:
        abort(400, description="页码超出范围")
    db = dataset_db()
    try:
        total = db.execute("SELECT COUNT(*) FROM samples" + where, params).fetchone()[0]
        rows = [
            dict(row)
            for row in db.execute(
                "SELECT id,crop,label,member,captured_at,region,temperature,weather,growth_stage FROM samples"
                + where
                + " ORDER BY id LIMIT 12 OFFSET ?",
                [*params, (page - 1) * 12],
            )
        ]
        return jsonify(items=rows, total=total, page=page, pages=max(1, (total + 11) // 12))
    finally:
        db.close()


@bp.get("/api/dataset/samples/<sample_id>/thumbnail")
def sample_image(sample_id):
    db = dataset_db()
    try:
        row = db.execute("SELECT * FROM samples WHERE id=?", (sample_id,)).fetchone()
    finally:
        db.close()
    if row is None:
        abort(404)
    try:
        raw = thumbnail(current_app.config["DATASET_SOURCE"], row)
    except (OSError, ValueError, KeyError):
        abort(422, description="无法读取该样本预览")
    return Response(raw, mimetype="image/jpeg", headers={"Cache-Control": "private,max-age=3600"})


@bp.get("/api/dataset/export")
def export_samples():
    where, params = selection()
    db = dataset_db()
    out = io.StringIO(newline="")
    try:
        rows = db.execute("SELECT * FROM samples" + where + " ORDER BY crop,label,id", params)
        writer = csv.writer(out)
        writer.writerow([c[0] for c in rows.description])
        for row in rows:
            writer.writerow(
                [
                    "'" + v if isinstance(v, str) and v.startswith(("=", "+", "-", "@")) else v
                    for v in row
                ]
            )
    finally:
        db.close()
    return Response(
        "\ufeff" + out.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=dataset-context.csv"},
    )


@bp.get("/api/insights")
def analysis_insights():
    from fieldguardian.app.web import scope_conditions

    terms, params = scope_conditions("t")
    terms += ["p.deleted_at IS NULL", "p.upload_status='success'"]
    base = " FROM photos p JOIN tasks t ON t.id=p.task_id WHERE " + " AND ".join(terms)
    db = get_db()
    trend = [
        dict(r)
        for r in db.execute(
            "SELECT substr(p.created_at,1,10) day,COUNT(*) count"
            + base
            + " GROUP BY day ORDER BY day",
            params,
        )
    ]
    statuses = [
        dict(r)
        for r in db.execute(
            "SELECT p.analysis_status status,COUNT(*) count" + base + " GROUP BY status", params
        )
    ]
    reviews = [
        dict(r)
        for r in db.execute(
            "SELECT r.crop,r.label,COUNT(*) count FROM reviews r JOIN photos p ON p.id=r.photo_id JOIN tasks t ON t.id=p.task_id WHERE "
            + " AND ".join(terms)
            + " AND r.id=(SELECT MAX(r2.id) FROM reviews r2 WHERE r2.photo_id=p.id) AND r.action IN ('confirmed','corrected') GROUP BY r.crop,r.label",
            params,
        )
    ]
    predictions = []
    for row in db.execute(
        "SELECT pr.crop,pr.confidence,pr.payload FROM predictions pr JOIN photos p ON p.id=pr.photo_id JOIN tasks t ON t.id=p.task_id WHERE "
        + " AND ".join(terms)
        + " AND pr.id=(SELECT MAX(pr2.id) FROM predictions pr2 WHERE pr2.photo_id=p.id)",
        params,
    ):
        result = json.loads(row["payload"])
        candidates = result.get("disease_candidates", [])
        top = max(candidates, key=lambda c: c.get("confidence", 0), default={})
        predictions.append(
            {
                "crop": row["crop"],
                "label": top.get("label", "未知"),
                "confidence": row["confidence"],
            }
        )
    return jsonify(trend=trend, statuses=statuses, reviews=reviews, predictions=predictions)


def rules():
    row = get_db().execute("SELECT value FROM settings WHERE key='capture_rules'").fetchone()
    return {**DEFAULT_RULES, **json.loads(row[0])} if row else DEFAULT_RULES


@bp.route("/api/capture/rules", methods=["GET", "PUT"])
def capture_rules():
    if request.method == "GET":
        return jsonify(rules())
    try:
        value = validate_rules(request.get_json(silent=True))
    except ValueError as exc:
        abort(400, description=str(exc))
    db = get_db()
    db.execute(
        "INSERT INTO settings VALUES('capture_rules',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (json.dumps(value),),
    )
    db.commit()
    return jsonify(value)


def capture_context(data):
    if not isinstance(data, dict) or type(data.get("field_id")) is not int:
        abort(400, description="请选择田块")
    field = get_db().execute("SELECT * FROM fields WHERE id=?", (data["field_id"],)).fetchone()
    if field is None:
        abort(404, description="田块不存在")
    last = (
        get_db()
        .execute(
            "SELECT MAX(t.captured_at) FROM tasks t WHERE t.field_id=? AND t.is_demo=0 AND EXISTS (SELECT 1 FROM photos p WHERE p.task_id=t.id AND p.upload_status='success' AND p.deleted_at IS NULL)",
            (field["id"],),
        )
        .fetchone()[0]
    )
    return field, last


def fetch_weather(field, force=False):
    if field["latitude"] is None or field["longitude"] is None:
        raise WeatherUnavailable("请先在田块档案填写实际经纬度（WGS84）")
    return current_app.extensions["weather_provider"].forecast(
        field["latitude"], field["longitude"], force=force
    )


def assessment(data, force=False):
    field, last = capture_context(data)
    forecast, problem = None, None
    try:
        plan_time(data)
        duration(data)
        if data.get("weather_source", "manual_input") == "open_meteo":
            try:
                forecast = fetch_weather(field, force)
            except WeatherUnavailable as exc:
                problem = str(exc)
        result = assess_window(field, data, rules(), forecast, last)
    except ValueError as exc:
        abort(400, description=str(exc))
    if problem:
        result["weather_error"] = problem
        result["reasons"].insert(0, problem)
    return result


@bp.post("/api/capture/evaluate")
def capture_evaluate():
    return jsonify(assessment(request.get_json(silent=True)))


@bp.post("/api/capture/windows")
def capture_windows():
    data = request.get_json(silent=True)
    field, last = capture_context(data)
    try:
        minutes = duration(data)
        raw_horizon = data.get("horizon_hours", 48)
        if type(raw_horizon) is not int or not 1 <= raw_horizon <= 48:
            raise ValueError("推荐范围需要在1—48小时内")
    except ValueError as exc:
        abort(400, description=str(exc))
    try:
        forecast = fetch_weather(field)
    except WeatherUnavailable as exc:
        return jsonify(status="unknown", error=str(exc), slots=[], recommendations=[])
    now = datetime.now(SHANGHAI)
    start = now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    configured = rules()
    slots = []
    for i in range(raw_horizon):
        at = start + timedelta(hours=i)
        result = assess_window(
            field,
            {"at": at.isoformat(), "duration_minutes": minutes, "weather_source": "open_meteo"},
            configured,
            forecast,
            last,
            now,
        )
        slots.append(
            {k: result[k] for k in ("at", "ends_at", "eligible", "status", "conditions", "reasons")}
        )
    return jsonify(
        status="ok",
        weather={k: v for k, v in forecast.items() if k != "hours"},
        slots=slots,
        recommendations=[r for r in slots if r["eligible"]][:6],
        field_id=field["id"],
        field_name=field["name"],
        duration_minutes=minutes,
    )


@bp.route("/api/capture/dispatches", methods=["GET", "POST"])
def dispatches():
    db = get_db()
    if request.method == "GET":
        return jsonify(
            [
                dict(r, payload=json.loads(r["payload"]), rules=json.loads(r["rules"]))
                for r in db.execute(
                    "SELECT d.*,f.name field_name FROM capture_dispatches d JOIN fields f ON f.id=d.field_id ORDER BY d.id DESC LIMIT 100"
                )
            ]
        )
    # Re-fetch for dispatch. An earlier preview is never authority to create a job.
    result = assessment(request.get_json(silent=True), force=True)
    if not result["eligible"]:
        return jsonify(error="当前条件不满足派发要求", assessment=result), 422
    slot = result["at"][:13]
    old = db.execute(
        "SELECT id,status FROM capture_dispatches WHERE field_id=? AND slot=?",
        (result["field_id"], slot),
    ).fetchone()
    if old:
        return jsonify(id=old["id"], duplicate=True, status=old["status"], assessment=result)
    try:
        cursor = db.execute(
            "INSERT INTO capture_dispatches(field_id,slot,payload,rules,created_by) VALUES(?,?,?,?,?)",
            (
                result["field_id"],
                slot,
                json.dumps(result, ensure_ascii=False),
                json.dumps(rules()),
                g.user["username"],
            ),
        )
        db.commit()
    except sqlite3.IntegrityError:
        db.rollback()
        old = db.execute(
            "SELECT id,status FROM capture_dispatches WHERE field_id=? AND slot=?",
            (result["field_id"], slot),
        ).fetchone()
        return jsonify(id=old["id"], duplicate=True, status=old["status"], assessment=result)
    return jsonify(
        id=cursor.lastrowid,
        status="pending",
        assessment=result,
        message="拍摄单已派发至待执行队列，等待设备适配器或工作人员处理",
    ), 201


@bp.post("/api/capture/dispatches/<int:dispatch_id>/recheck")
def recheck_dispatch(dispatch_id):
    row = get_db().execute("SELECT * FROM capture_dispatches WHERE id=?", (dispatch_id,)).fetchone()
    if row is None:
        abort(404, description="拍摄单不存在")
    if row["status"] != "pending":
        abort(409, description="当前拍摄单已取消")
    prior = json.loads(row["payload"])
    if prior.get("weather_source") != "open_meteo":
        return jsonify(error="原拍摄单使用人工天气，请填写当前条件后重新评估"), 409
    result = assessment(
        {
            "field_id": row["field_id"],
            "at": prior["at"],
            "duration_minutes": prior.get("duration_minutes", 30),
            "weather_source": "open_meteo",
        },
        force=True,
    )
    # The recheck does not imply flight and does not overwrite the original audit snapshot.
    return jsonify(result)


@bp.delete("/api/capture/dispatches/<int:dispatch_id>")
def cancel_dispatch(dispatch_id):
    db = get_db()
    if not db.execute(
        "UPDATE capture_dispatches SET status='cancelled' WHERE id=? AND status='pending'",
        (dispatch_id,),
    ).rowcount:
        abort(404, description="拍摄单不存在或已取消")
    db.commit()
    return jsonify(ok=True)
