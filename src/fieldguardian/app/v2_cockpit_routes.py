"""FieldGuardian v2 cockpit, monitoring zones, sensors, and flight dispatch routes."""

import secrets
from datetime import datetime

from flask import g, jsonify, request

from fieldguardian.app.db import get_db
from fieldguardian.app.flight_ml import (
    GRADE_META,
    assess_zone_flight,
    execute_dispatch,
    load_flight_report,
)
from fieldguardian.app.sensors import (
    SCENARIO_PRESETS,
    SOIL_TYPES,
    insert_reading,
    live_tick_zone,
    now_iso,
    sync_zone_from_weather,
    validate_soil_profile,
)
from fieldguardian.app.v2 import TZ, _body, _decode, _reject
from fieldguardian.app.weather import CITY_PRESETS, WeatherUnavailable


def _latest_zone_card(db, zone_row, model_dir=None):
    z = _decode(zone_row)
    reading = db.execute(
        "SELECT * FROM sensor_readings WHERE zone_id=? ORDER BY recorded_at DESC, id DESC LIMIT 1",
        (z["id"],),
    ).fetchone()
    assessment = db.execute(
        "SELECT * FROM flight_assessments WHERE zone_id=? AND mission_type=? ORDER BY id DESC LIMIT 1",
        (z["id"], "scout"),
    ).fetchone()
    needs_upgrade = False
    if assessment:
        tmp_fc = _decode(assessment).get("feature_contributions")
        if not isinstance(tmp_fc, dict) or "soil_profile" not in tmp_fc:
            needs_upgrade = True
    if reading and (not assessment or needs_upgrade):
        _, assess_dict = assess_zone_flight(db, zone_row, mission_type="scout", model_dir=model_dir)
        db.commit()
    elif assessment:
        assess_dict = _decode(assessment)
        meta = GRADE_META.get(assess_dict["grade"], GRADE_META["C"])
        assess_dict["grade_label"] = meta["label"]
        assess_dict["grade_color"] = meta["color"]
        assess_dict["summary"] = meta["summary"]
        assess_dict["can_auto_dispatch"] = bool(
            assess_dict["hard_gate_passed"] and assess_dict["grade"] in ("A", "B")
        )
        assess_dict["can_manual_dispatch"] = bool(
            assess_dict["hard_gate_passed"] and assess_dict["grade"] in ("A", "B", "C")
        )
    else:
        assess_dict = None

    last_dispatch = db.execute(
        """SELECT * FROM flight_dispatches WHERE zone_id=? AND status IN ('dispatched','completed')
        ORDER BY id DESC LIMIT 1""",
        (z["id"],),
    ).fetchone()
    hours_since = None
    if last_dispatch:
        dt = datetime.fromisoformat(last_dispatch["created_at"])
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=TZ)
        hours_since = round((datetime.now(TZ) - dt).total_seconds() / 3600.0, 1)

    latest_sev = db.execute(
        """SELECT id, primary_target, severity_level, manual_override_level, disease_index,
                  lesion_area_ratio, grade_label, model_id, created_at
           FROM severity_reports WHERE zone_id=? ORDER BY id DESC LIMIT 1""",
        (z["id"],),
    ).fetchone()
    if latest_sev:
        sev_d = dict(latest_sev)
        eff_lvl = (
            sev_d["manual_override_level"]
            if sev_d["manual_override_level"] is not None
            else sev_d["severity_level"]
        )
        sev_d["effective_level"] = eff_lvl
        z["latest_severity"] = sev_d
    else:
        z["latest_severity"] = None

    z["latest_reading"] = _decode(reading)
    z["latest_assessment"] = assess_dict
    z["last_dispatch"] = dict(last_dispatch) if last_dispatch else None
    z["hours_since_last_flight"] = hours_since
    return z


def register_v2_cockpit_routes(bp, app, weather):
    """Register cockpit overview, zone/sensor telemetry, and flight dispatch routes on *bp*."""

    @bp.get("/api/v2/cockpit")
    def cockpit():
        db = get_db()
        zone_rows = db.execute("SELECT * FROM sensor_zones WHERE enabled=1 ORDER BY id").fetchall()
        zones = [_latest_zone_card(db, r, app.config["FLIGHT_MODEL_DIR"]) for r in zone_rows]
        dispatches = [
            dict(r)
            for r in db.execute(
                """SELECT d.*, z.name zone_name, t.name task_name
                FROM flight_dispatches d
                JOIN sensor_zones z ON z.id=d.zone_id
                LEFT JOIN tasks t ON t.id=d.task_id
                ORDER BY d.id DESC LIMIT 15"""
            )
        ]
        counts = {
            "zones_total": len(zones),
            "zones_flyable": sum(
                1 for z in zones if (z["latest_assessment"] or {}).get("grade") in ("A", "B")
            ),
            "pending_routes": db.execute(
                "SELECT COUNT(*) FROM route_decisions WHERE approval_status='pending'"
            ).fetchone()[0],
            "dispatched_tasks": db.execute(
                "SELECT COUNT(*) FROM flight_dispatches WHERE status='dispatched'"
            ).fetchone()[0],
            "pending_prescriptions": db.execute(
                "SELECT COUNT(*) FROM prescriptions WHERE approval_status='pending'"
            ).fetchone()[0],
            "active_sprays": db.execute(
                "SELECT COUNT(*) FROM spray_missions WHERE state NOT IN ('completed','aborted')"
            ).fetchone()[0],
            "pending_followups": db.execute(
                "SELECT COUNT(*) FROM followup_schedules WHERE status IN ('scheduled','waiting_weather','dispatched')"
            ).fetchone()[0],
            "efficacy_closed": db.execute("SELECT COUNT(*) FROM efficacy_evaluations").fetchone()[
                0
            ],
            "active_models": db.execute(
                "SELECT COUNT(*) FROM registered_models WHERE enabled=1"
            ).fetchone()[0],
        }
        return jsonify(
            zones=zones,
            counts=counts,
            dispatches=dispatches,
            scenarios={
                k: {"label": v["label"], "description": v["description"]}
                for k, v in SCENARIO_PRESETS.items()
            },
            city_presets=CITY_PRESETS,
            soil_types=SOIL_TYPES,
            flight_model=load_flight_report(app.config["FLIGHT_MODEL_DIR"]),
        )

    @bp.get("/api/weather/geocode")
    def weather_geocode():
        q = request.args.get("q", "")
        return jsonify(results=weather.geocode(q))

    @bp.get("/api/zones")
    def list_zones():
        db = get_db()
        rows = db.execute("SELECT * FROM sensor_zones WHERE enabled=1 ORDER BY id").fetchall()
        return jsonify([_latest_zone_card(db, r, app.config["FLIGHT_MODEL_DIR"]) for r in rows])

    @bp.post("/api/zones")
    def create_zone():
        d = _body()
        db = get_db()
        name = str(d.get("name") or "").strip()
        if not name or len(name) > 100:
            _reject("请填写 1 至 100 字的区域名称")
        crop = d.get("crop") or "wheat"
        if not db.execute("SELECT 1 FROM crops WHERE id=?", (crop,)).fetchone():
            _reject("作物类型不存在")
        try:
            lat = float(d.get("latitude"))
            lon = float(d.get("longitude"))
            area = float(d.get("area_mu", 10.0))
            interval = int(d.get("scout_interval_hours", 48))
        except (TypeError, ValueError):
            _reject("经纬度、面积或巡检间隔格式无效")
        if not (
            -90 <= lat <= 90
            and -180 <= lon <= 180
            and 0.1 <= area <= 100000
            and 1 <= interval <= 720
        ):
            _reject("经纬度、面积或巡检间隔超出允许范围")

        zid = "zone_" + secrets.token_hex(4)
        region = str(d.get("region") or "").strip()[:80]
        growth = str(d.get("growth_stage") or "").strip()[:60]
        try:
            soil = validate_soil_profile(
                {
                    "soil_type": d.get("soil_type", "潮土"),
                    "soil_ph": float(d.get("soil_ph", 7.1)),
                    "soil_n_mgkg": float(d.get("soil_n_mgkg", 92.0)),
                    "soil_zn_mgkg": float(d.get("soil_zn_mgkg", 1.35)),
                    "soil_b_mgkg": float(d.get("soil_b_mgkg", 0.65)),
                    "soil_fe_mgkg": float(d.get("soil_fe_mgkg", 14.5)),
                }
            )
        except (TypeError, ValueError) as exc:
            _reject(str(exc))
        db.execute(
            """INSERT INTO sensor_zones
            (id, name, region, crop, growth_stage, area_mu, latitude, longitude,
             scout_interval_hours, microclimate_offset_json,
             soil_type, soil_ph, soil_n_mgkg, soil_zn_mgkg, soil_b_mgkg, soil_fe_mgkg,
             enabled, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '{}', ?, ?, ?, ?, ?, ?, 1, ?)""",
            (
                zid,
                name,
                region,
                crop,
                growth,
                area,
                round(lat, 5),
                round(lon, 5),
                interval,
                soil["soil_type"],
                soil["soil_ph"],
                soil["soil_n_mgkg"],
                soil["soil_zn_mgkg"],
                soil["soil_b_mgkg"],
                soil["soil_fe_mgkg"],
                now_iso(),
            ),
        )
        zone = db.execute("SELECT * FROM sensor_zones WHERE id=?", (zid,)).fetchone()
        weather_synced = False
        if d.get("auto_sync", True):
            try:
                sync_zone_from_weather(db, zone, weather, force=True)
                assess_zone_flight(
                    db, zone, mission_type="scout", model_dir=app.config["FLIGHT_MODEL_DIR"]
                )
                weather_synced = True
            except Exception:
                preset = SCENARIO_PRESETS["optimal_sunny"]
                insert_reading(db, zid, preset["readings"], preset["forecast"], source="db_seed")
                assess_zone_flight(
                    db, zone, mission_type="scout", model_dir=app.config["FLIGHT_MODEL_DIR"]
                )
        db.commit()
        card = _latest_zone_card(db, zone, app.config["FLIGHT_MODEL_DIR"])
        card["weather_synced"] = weather_synced
        return jsonify(card), 201

    @bp.delete("/api/zones/<zid>")
    def delete_zone(zid):
        if zid in ("zone_1", "zone_2"):
            _reject("默认示范区域（区域1/区域2）不可删除", 409)
        db = get_db()
        if not db.execute(
            "UPDATE sensor_zones SET enabled=0 WHERE id=? AND enabled=1", (zid,)
        ).rowcount:
            _reject("监测区域不存在", 404)
        db.commit()
        return jsonify(ok=True)

    @bp.get("/api/zones/<zid>/sensors")
    def zone_sensors(zid):
        limit = request.args.get("limit", 24, type=int)
        limit = max(1, min(limit, 200))
        rows = (
            get_db()
            .execute(
                "SELECT * FROM sensor_readings WHERE zone_id=? ORDER BY recorded_at DESC, id DESC LIMIT ?",
                (zid, limit),
            )
            .fetchall()
        )
        return jsonify([_decode(r) for r in rows])

    @bp.post("/api/zones/<zid>/sensors/sync")
    def sync_zone_weather(zid):
        db = get_db()
        zone = db.execute("SELECT * FROM sensor_zones WHERE id=? AND enabled=1", (zid,)).fetchone()
        if not zone:
            _reject("监测区域不存在", 404)
        try:
            reading, live = sync_zone_from_weather(db, zone, weather, force=True)
            _, assessment = assess_zone_flight(
                db, zone, mission_type="scout", model_dir=app.config["FLIGHT_MODEL_DIR"]
            )
            db.commit()
            return jsonify(
                reading=_decode(reading),
                assessment=assessment,
                live_weather=live,
                message=f"已同步 {zone['name']} 实时天气（{live['current']['weather']} {live['current']['temperature']}℃），ML 适飞评级 {assessment['grade']}（{assessment['ml_score']}分）",
            )
        except WeatherUnavailable as exc:
            _reject(str(exc), 502)

    @bp.post("/api/zones/sync-all")
    def sync_all_zones():
        db = get_db()
        zones = db.execute("SELECT * FROM sensor_zones WHERE enabled=1 ORDER BY id").fetchall()
        results, errors = [], []
        for z in zones:
            try:
                _reading, live = sync_zone_from_weather(db, z, weather, force=True)
                _, assessment = assess_zone_flight(
                    db, z, mission_type="scout", model_dir=app.config["FLIGHT_MODEL_DIR"]
                )
                results.append(
                    {
                        "zone_id": z["id"],
                        "zone_name": z["name"],
                        "grade": assessment["grade"],
                        "score": assessment["ml_score"],
                        "weather": live["current"]["weather"],
                    }
                )
            except Exception as exc:
                errors.append({"zone_id": z["id"], "error": str(exc)})
        db.commit()
        return jsonify(synced=results, errors=errors)

    @bp.patch("/api/zones/<zid>/soil")
    def update_zone_soil(zid):
        d = _body()
        db = get_db()
        zone = db.execute("SELECT * FROM sensor_zones WHERE id=? AND enabled=1", (zid,)).fetchone()
        if not zone:
            _reject("监测区域不存在", 404)
        try:
            soil = validate_soil_profile(
                {
                    "soil_type": d.get("soil_type", zone["soil_type"]),
                    "soil_ph": float(d.get("soil_ph", zone["soil_ph"])),
                    "soil_n_mgkg": float(d.get("soil_n_mgkg", zone["soil_n_mgkg"])),
                    "soil_zn_mgkg": float(d.get("soil_zn_mgkg", zone["soil_zn_mgkg"])),
                    "soil_b_mgkg": float(d.get("soil_b_mgkg", zone["soil_b_mgkg"])),
                    "soil_fe_mgkg": float(d.get("soil_fe_mgkg", zone["soil_fe_mgkg"])),
                }
            )
        except (TypeError, ValueError) as exc:
            _reject(str(exc))
        db.execute(
            """UPDATE sensor_zones SET soil_type=?, soil_ph=?, soil_n_mgkg=?,
            soil_zn_mgkg=?, soil_b_mgkg=?, soil_fe_mgkg=? WHERE id=?""",
            (
                soil["soil_type"],
                soil["soil_ph"],
                soil["soil_n_mgkg"],
                soil["soil_zn_mgkg"],
                soil["soil_b_mgkg"],
                soil["soil_fe_mgkg"],
                zid,
            ),
        )
        updated_zone = db.execute("SELECT * FROM sensor_zones WHERE id=?", (zid,)).fetchone()
        _, assessment = assess_zone_flight(
            db, updated_zone, mission_type="scout", model_dir=app.config["FLIGHT_MODEL_DIR"]
        )
        db.commit()
        return jsonify(
            zone=_latest_zone_card(db, updated_zone, app.config["FLIGHT_MODEL_DIR"]),
            assessment=assessment,
        )

    @bp.post("/api/zones/live-tick")
    def live_tick_all_zones():
        """1-minute live auto-sync endpoint: refreshes microclimate around live Open-Meteo anchor and re-scores ML."""
        db = get_db()
        zone_rows = db.execute("SELECT * FROM sensor_zones WHERE enabled=1 ORDER BY id").fetchall()
        updated_cards = []
        deltas_map = {}
        for z in zone_rows:
            prev_assess = db.execute(
                "SELECT ml_score, grade FROM flight_assessments WHERE zone_id=? AND mission_type=? ORDER BY id DESC LIMIT 1",
                (z["id"], "scout"),
            ).fetchone()
            _, deltas = live_tick_zone(db, z, weather)
            _, new_assess = assess_zone_flight(
                db, z, mission_type="scout", model_dir=app.config["FLIGHT_MODEL_DIR"]
            )
            if prev_assess:
                deltas["score"] = round(
                    float(new_assess["ml_score"]) - float(prev_assess["ml_score"]), 1
                )
            deltas_map[z["id"]] = deltas
            updated_cards.append(_latest_zone_card(db, z, app.config["FLIGHT_MODEL_DIR"]))
        db.commit()
        flyable = sum(
            1 for c in updated_cards if (c["latest_assessment"] or {}).get("grade") in ("A", "B")
        )
        return jsonify(
            zones=updated_cards,
            deltas=deltas_map,
            zones_flyable=flyable,
            zones_total=len(updated_cards),
            synced_at=now_iso(),
        )

    @bp.post("/api/zones/<zid>/sensors/scenario")
    def inject_scenario(zid):
        d = _body()
        key = d.get("scenario")
        if key not in SCENARIO_PRESETS:
            _reject("不支持的场景预设")
        db = get_db()
        zone = db.execute("SELECT * FROM sensor_zones WHERE id=? AND enabled=1", (zid,)).fetchone()
        if not zone:
            _reject("监测区域不存在", 404)
        preset = SCENARIO_PRESETS[key]
        reading = insert_reading(
            db, zid, preset["readings"], preset["forecast"], source="scenario_inject"
        )
        _, assessment = assess_zone_flight(
            db, zone, mission_type="scout", model_dir=app.config["FLIGHT_MODEL_DIR"]
        )
        db.commit()
        return jsonify(reading=_decode(reading), assessment=assessment, scenario=key), 201

    @bp.post("/api/zones/<zid>/sensors/inject")
    @bp.post("/api/zones/<zid>/sensors/ingest")
    def ingest_sensor(zid):
        d = _body()
        db = get_db()
        zone = db.execute("SELECT * FROM sensor_zones WHERE id=? AND enabled=1", (zid,)).fetchone()
        if not zone:
            _reject("监测区域不存在", 404)
        source = "device_push" if request.path.endswith("/ingest") else "scenario_inject"
        try:
            reading = insert_reading(
                db, zid, d, d.get("forecast") or {}, source=source, recorded_at=d.get("recorded_at")
            )
            _, assessment = assess_zone_flight(
                db, zone, mission_type="scout", model_dir=app.config["FLIGHT_MODEL_DIR"]
            )
            db.commit()
        except ValueError as exc:
            _reject(str(exc), 400)
        return jsonify(reading=_decode(reading), assessment=assessment), 201

    @bp.post("/api/flight/assess")
    def flight_assess():
        d = _body()
        mission = d.get("mission_type", "scout")
        if mission not in ("scout", "spray", "recheck"):
            _reject("任务类型无效")
        db = get_db()
        zone = db.execute(
            "SELECT * FROM sensor_zones WHERE id=? AND enabled=1", (d.get("zone_id"),)
        ).fetchone()
        if not zone:
            _reject("监测区域不存在", 404)
        try:
            _, res = assess_zone_flight(
                db, zone, mission_type=mission, model_dir=app.config["FLIGHT_MODEL_DIR"]
            )
            db.commit()
        except ValueError as exc:
            _reject(str(exc), 400)
        return jsonify(res)

    @bp.get("/api/flight/model-report")
    def flight_model_report():
        return jsonify(load_flight_report(app.config["FLIGHT_MODEL_DIR"]))

    @bp.post("/api/dispatches/auto-check")
    def auto_dispatch_check():
        d = _body()
        mission = d.get("mission_type", "scout")
        if mission not in ("scout", "recheck"):
            _reject("自动检查仅支持巡田(scout)或复检(recheck)")
        db = get_db()
        zone = db.execute(
            "SELECT * FROM sensor_zones WHERE id=? AND enabled=1", (d.get("zone_id"),)
        ).fetchone()
        if not zone:
            _reject("监测区域不存在", 404)
        try:
            assess_row, assess_dict = assess_zone_flight(
                db, zone, mission_type=mission, model_dir=app.config["FLIGHT_MODEL_DIR"]
            )
            disp = execute_dispatch(
                db,
                zone,
                assess_row,
                assess_dict,
                mode="auto",
                operator="scheduler",
                mission_type=mission,
            )
            db.commit()
        except ValueError as exc:
            _reject(str(exc), 400)
        return jsonify(dispatch=disp, assessment=assess_dict)

    @bp.post("/api/dispatches/manual")
    def manual_dispatch():
        d = _body()
        mission = d.get("mission_type", "scout")
        if mission not in ("scout", "spray", "recheck"):
            _reject("任务类型无效")
        reason = str(d.get("reason") or "").strip()
        if not 2 <= len(reason) <= 200:
            _reject("请填写 2 至 200 字的人工派发原因")
        force_override = bool(d.get("force_override", False))
        db = get_db()
        zone = db.execute(
            "SELECT * FROM sensor_zones WHERE id=? AND enabled=1", (d.get("zone_id"),)
        ).fetchone()
        if not zone:
            _reject("监测区域不存在", 404)
        try:
            assess_row, assess_dict = assess_zone_flight(
                db, zone, mission_type=mission, model_dir=app.config["FLIGHT_MODEL_DIR"]
            )
            disp = execute_dispatch(
                db,
                zone,
                assess_row,
                assess_dict,
                mode="manual",
                operator=g.user["username"],
                mission_type=mission,
                reason=reason,
                force_override=force_override,
            )
            db.commit()
        except ValueError as exc:
            _reject(str(exc), 400)
        return jsonify(dispatch=disp, assessment=assess_dict), (
            201 if disp["status"] == "dispatched" else 409
        )

    @bp.get("/api/dispatches")
    def list_dispatches():
        rows = (
            get_db()
            .execute(
                """SELECT d.*, z.name zone_name, t.name task_name
            FROM flight_dispatches d
            JOIN sensor_zones z ON z.id=d.zone_id
            LEFT JOIN tasks t ON t.id=d.task_id
            ORDER BY d.id DESC LIMIT 100"""
            )
            .fetchall()
        )
        return jsonify([dict(r) for r in rows])
