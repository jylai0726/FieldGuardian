"""FieldGuardian v2 full closed-loop blueprint:
- Multi-zone real-time weather API + 8-indicator sensor database
- Hybrid Hard-Gate + scikit-learn ML flight suitability grader (A/B/C/D) & auto/manual dispatch
- Pluggable vision model registry (classify / detect / segment + live test & .pt upload)
- Local simulated 5-step Agent model router with batch human confirmation
- Lesion severity grading (0-4 & batch DI), history/MOA-rotation prescription engine
- Automatic dispensing adapter, secondary spray-weather check + unmanned spray state machine
- T+24h automatic recheck and closed-loop efficacy feedback
"""

import contextlib
import hashlib
import json
import secrets
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from flask import Blueprint, abort, g, jsonify, request

from fieldguardian.app.audit import record_audit
from fieldguardian.app.closed_loop import (
    advance_dispense_order,
    advance_spray_mission,
    dispatch_spray_mission,
    evaluate_efficacy_closed_loop,
    fast_forward_followup,
    start_dispense_order,
    trigger_followup_recheck,
)
from fieldguardian.app.db import get_db
from fieldguardian.app.flight_ml import (
    GRADE_META,
    assess_zone_flight,
    execute_dispatch,
    load_flight_model,
    load_flight_report,
)
from fieldguardian.app.migrations import run_migrations
from fieldguardian.app.prescription import (
    approve_prescription,
    generate_prescription,
    seed_pesticide_catalog,
)
from fieldguardian.app.registry import (
    predict_with_registered_model,
    registry_root,
    scan_plugin_directory,
    sync_registry,
)
from fieldguardian.app.router import route_batch
from fieldguardian.app.sensors import (
    SCENARIO_PRESETS,
    SOIL_TYPES,
    insert_reading,
    live_tick_zone,
    now_iso,
    seed_default_zones,
    sync_zone_from_weather,
    validate_soil_profile,
)
from fieldguardian.app.severity import GRADE_LABELS, recompute_batch_severity
from fieldguardian.app.weather import CITY_PRESETS, OpenMeteo, WeatherUnavailable

TZ = timezone(timedelta(hours=8))

JSON_COLUMNS = (
    "microclimate_offset_json",
    "weather_api_json",
    "hard_gate_reasons",
    "feature_contributions",
    "applicable_crops",
    "applicable_months",
    "climate_profile",
    "labels_json",
    "metrics_json",
    "context_snapshot",
    "agent_trace",
    "candidates_json",
    "overlay_json",
    "decision_basis",
    "command_payload",
    "target_crops",
    "target_labels",
    "dosage_by_level",
)


def _reject(message, status=400):
    abort(status, description=message)


def _body():
    val = request.get_json(silent=True)
    if not isinstance(val, dict):
        _reject("请提交有效的 JSON 对象")
    return val


def _decode(row):
    if row is None:
        return None
    d = dict(row)
    for k in JSON_COLUMNS:
        if k in d and isinstance(d[k], str) and d[k]:
            with contextlib.suppress(TypeError, ValueError):
                d[k] = json.loads(d[k])
    return d


def _migrate_v2(db):
    run_migrations(db)
    db.execute("BEGIN IMMEDIATE")
    seed_default_zones(db)
    seed_pesticide_catalog(db)
    db.commit()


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


class _AutoScheduler:
    """Lightweight background scheduler checking due 24h followups when enabled."""

    def __init__(self, app):
        self.app = app
        self.stop_event = threading.Event()
        self.thread = None

    def run(self):
        while not self.stop_event.wait(60):
            try:
                with self.app.app_context():
                    db = get_db()
                    now_str = now_iso()
                    due_rows = db.execute(
                        "SELECT id FROM followup_schedules WHERE status IN ('scheduled','waiting_weather') AND due_at<=?",
                        (now_str,),
                    ).fetchall()
                    for r in due_rows:
                        try:
                            trigger_followup_recheck(
                                db,
                                r["id"],
                                operator="scheduler",
                                model_dir=self.app.config.get("FLIGHT_MODEL_DIR"),
                            )
                            db.commit()
                        except Exception as exc:
                            self.app.logger.warning(
                                "Followup #%s auto-recheck skipped: %s", r["id"], exc
                            )
                            db.rollback()
            except Exception as exc:
                self.app.logger.warning("AutoScheduler tick failed: %s", exc)


def setup_v2(app):
    from fieldguardian.common.paths import resolve_resource_root

    weather = (
        app.extensions.get("weather_provider") or app.config.get("WEATHER_ADAPTER") or OpenMeteo()
    )
    app.extensions["weather_provider"] = weather
    assets_root = resolve_resource_root()
    app.config.setdefault("FLIGHT_MODEL_DIR", str(assets_root / "models" / "flight"))
    app.config.setdefault("REGISTRY_DIR", str(registry_root(app.config.get("WORKSPACE_ROOT"))))
    app.config.setdefault("BUILTIN_REGISTRY_DIR", str(assets_root / "models" / "registry"))

    with app.app_context():
        db = get_db()
        _migrate_v2(db)
        sync_registry(
            db,
            app.config["MODEL_RELEASE_DIR"],
            app.config["REGISTRY_DIR"],
            builtin_reg_dir=app.config.get("BUILTIN_REGISTRY_DIR"),
        )
        if not app.testing:
            try:
                load_flight_model(app.config["FLIGHT_MODEL_DIR"])
            except Exception as exc:
                app.logger.warning("Flight ML model warmup skipped: %s", exc)

    if (
        not app.testing
        and not app.config.get("PHONE_GATEWAY_ONLY")
        and app.config.get("AUTO_SCHEDULER_WORKER", True)
    ):
        sched = _AutoScheduler(app)
        app.extensions["flight_scheduler"] = sched
        sched.thread = threading.Thread(
            target=sched.run, daemon=True, name="farmguard-flight-scheduler"
        )
        sched.thread.start()

    bp = Blueprint("v2", __name__)

    # ---- Merged Cockpit Overview + Environment + Flight Dashboard ----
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

    # ---- Zones & Sensors ----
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
        # Try immediate real-time weather sync for the new location; gracefully seed if offline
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

    # ---- Flight Assessment & Dispatch ----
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

    # ---- Pluggable Model Registry ----
    @bp.get("/api/registry/models")
    def list_models():
        rows = (
            get_db()
            .execute(
                "SELECT * FROM registered_models ORDER BY is_builtin DESC, enabled DESC, model_id"
            )
            .fetchall()
        )
        return jsonify([_decode(r) for r in rows])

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
            dest.write_bytes(blob)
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
        from fieldguardian.common.fileio import write_json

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
        # Ensure any new crop referenced by the plugin is registered in crops table too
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

    # ---- Simulated Agent Model Routing + Human Confirmation ----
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

        # Trigger inference for target photo or whole batch!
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

    # ---- Severity Reports ----
    @bp.get("/api/severity")
    def list_all_severity():
        rows = (
            get_db()
            .execute(
                """SELECT s.*, t.name task_name, z.name zone_name, z.crop zone_crop, z.area_mu, p.filename
            FROM severity_reports s
            JOIN tasks t ON t.id=s.task_id
            LEFT JOIN sensor_zones z ON z.id=s.zone_id
            LEFT JOIN photos p ON p.id=s.photo_id
            ORDER BY s.photo_id IS NOT NULL, s.id DESC LIMIT 100"""
            )
            .fetchall()
        )
        return jsonify([_decode(r) for r in rows])

    @bp.get("/api/severity/tasks/<int:tid>")
    def list_task_severity(tid):
        rows = (
            get_db()
            .execute(
                "SELECT * FROM severity_reports WHERE task_id=? ORDER BY photo_id IS NOT NULL, id DESC",
                (tid,),
            )
            .fetchall()
        )
        return jsonify([_decode(r) for r in rows])

    @bp.patch("/api/severity/<int:rid>")
    def override_severity(rid):
        d = _body()
        level = d.get("severity_level")
        if type(level) is not int or not 0 <= level <= 4:
            _reject("严重度等级须为 0 至 4 的整数")
        db = get_db()
        row = db.execute("SELECT * FROM severity_reports WHERE id=?", (rid,)).fetchone()
        if not row:
            _reject("分级报告不存在", 404)
        db.execute(
            "UPDATE severity_reports SET manual_override_level=?, severity_level=?, grade_label=?, disease_index=? WHERE id=?",
            (level, level, GRADE_LABELS[level], round(level * 25.0, 2), rid),
        )
        if row["photo_id"] is not None:
            recompute_batch_severity(db, row["task_id"], row["zone_id"])
        db.commit()
        return jsonify(
            _decode(db.execute("SELECT * FROM severity_reports WHERE id=?", (rid,)).fetchone())
        )

    # ---- Smart Prescriptions & Pesticide Catalog ----
    @bp.get("/api/pesticides")
    def list_pesticides():
        rows = (
            get_db()
            .execute("SELECT * FROM pesticide_catalog WHERE enabled=1 ORDER BY id")
            .fetchall()
        )
        return jsonify([_decode(r) for r in rows])

    @bp.get("/api/prescriptions")
    def list_prescriptions():
        rows = (
            get_db()
            .execute(
                """SELECT pr.*, z.name zone_name, c.name pesticide_name, c.moa_group,
              s.primary_target, s.disease_index, s.grade_label
            FROM prescriptions pr
            JOIN sensor_zones z ON z.id=pr.zone_id
            JOIN pesticide_catalog c ON c.id=pr.pesticide_id
            JOIN severity_reports s ON s.id=pr.severity_report_id
            ORDER BY pr.id DESC LIMIT 100"""
            )
            .fetchall()
        )
        return jsonify([_decode(r) for r in rows])

    @bp.post("/api/prescriptions/generate")
    def create_prescription():
        d = _body()
        db = get_db()
        try:
            row = generate_prescription(
                db, d.get("severity_report_id"), force_rotate_moa=d.get("force_rotate_moa")
            )
            db.commit()
        except ValueError as exc:
            _reject(str(exc), 400)
        return jsonify(_decode(row)), 201

    @bp.post("/api/prescriptions/<int:pid>/approve")
    def sign_prescription(pid):
        db = get_db()
        try:
            row = approve_prescription(db, pid, g.user["username"])
            record_audit(
                "prescription.approve",
                "prescription",
                pid,
                detail={"zone_id": row["zone_id"], "pesticide_id": row["pesticide_id"]},
            )
            db.commit()
        except ValueError as exc:
            _reject(str(exc), 400)
        return jsonify(_decode(row))

    # ---- Automatic Dispensing Adapter ----
    @bp.get("/api/dispense")
    def list_dispense():
        rows = (
            get_db()
            .execute(
                """SELECT o.*, pr.zone_id, z.name zone_name, c.name pesticide_name, pr.dilution_ratio, pr.total_liquid_liters
            FROM dispense_orders o
            JOIN prescriptions pr ON pr.id=o.prescription_id
            JOIN sensor_zones z ON z.id=pr.zone_id
            JOIN pesticide_catalog c ON c.id=pr.pesticide_id
            ORDER BY o.id DESC LIMIT 100"""
            )
            .fetchall()
        )
        return jsonify([_decode(r) for r in rows])

    @bp.post("/api/dispense/<int:pid>/start")
    def start_dispense(pid):
        d = request.get_json(silent=True) or {}
        db = get_db()
        try:
            row = start_dispense_order(db, pid, adapter_type=d.get("adapter_type", "sim_robot"))
            db.commit()
        except ValueError as exc:
            _reject(str(exc), 409)
        return jsonify(_decode(row)), 201

    @bp.post("/api/dispense/<int:oid>/advance")
    def step_dispense(oid):
        d = request.get_json(silent=True) or {}
        db = get_db()
        try:
            row = advance_dispense_order(db, oid, complete_now=bool(d.get("complete", False)))
            db.commit()
        except ValueError as exc:
            _reject(str(exc), 404)
        return jsonify(_decode(row))

    # ---- Automatic Unmanned Spraying ----
    @bp.get("/api/spray")
    def list_spray():
        rows = (
            get_db()
            .execute(
                """SELECT sm.*, z.name zone_name, pr.total_liquid_liters, pr.area_mu, c.name pesticide_name,
              fa.grade preflight_grade, fa.ml_score preflight_score
            FROM spray_missions sm
            JOIN sensor_zones z ON z.id=sm.zone_id
            JOIN prescriptions pr ON pr.id=sm.prescription_id
            JOIN pesticide_catalog c ON c.id=pr.pesticide_id
            LEFT JOIN flight_assessments fa ON fa.id=sm.preflight_assessment_id
            ORDER BY sm.id DESC LIMIT 100"""
            )
            .fetchall()
        )
        return jsonify([dict(r) for r in rows])

    @bp.post("/api/spray/dispatch")
    def create_spray():
        d = _body()
        db = get_db()
        try:
            mission, assess_dict = dispatch_spray_mission(
                db,
                d.get("dispense_order_id"),
                g.user["username"],
                model_dir=app.config["FLIGHT_MODEL_DIR"],
                force_override=bool(d.get("force_override", False)),
            )
            db.commit()
        except ValueError as exc:
            _reject(str(exc), 409)
        return jsonify(mission=dict(mission), preflight_assessment=assess_dict), 201

    @bp.post("/api/spray/<int:mid>/advance")
    def step_spray(mid):
        d = request.get_json(silent=True) or {}
        db = get_db()
        try:
            mission, followup = advance_spray_mission(
                db, mid, complete_now=bool(d.get("complete", False))
            )
            db.commit()
        except ValueError as exc:
            _reject(str(exc), 404)
        return jsonify(mission=dict(mission), followup=dict(followup) if followup else None)

    # ---- 24h Followup & Efficacy Closed Loop ----
    @bp.get("/api/followups")
    def list_followups():
        rows = (
            get_db()
            .execute(
                """SELECT f.*, z.name zone_name, sm.completed_at sprayed_at, pr.pesticide_id,
              c.name pesticide_name, s.primary_target, s.disease_index before_di
            FROM followup_schedules f
            JOIN sensor_zones z ON z.id=f.zone_id
            JOIN spray_missions sm ON sm.id=f.spray_mission_id
            JOIN prescriptions pr ON pr.id=sm.prescription_id
            JOIN pesticide_catalog c ON c.id=pr.pesticide_id
            JOIN severity_reports s ON s.id=pr.severity_report_id
            ORDER BY f.id DESC LIMIT 100"""
            )
            .fetchall()
        )
        return jsonify([dict(r) for r in rows])

    @bp.post("/api/followups/<int:fid>/fast-forward")
    def advance_followup_clock(fid):
        db = get_db()
        try:
            row = fast_forward_followup(db, fid)
            db.commit()
        except ValueError as exc:
            _reject(str(exc), 404)
        return jsonify(
            followup=dict(row), message="已模拟快进至 24 小时复检窗口，可立即触发闭环复飞检查"
        )

    @bp.post("/api/followups/<int:fid>/trigger")
    def trigger_followup(fid):
        d = request.get_json(silent=True) or {}
        db = get_db()
        try:
            row, disp, assess = trigger_followup_recheck(
                db,
                fid,
                operator=g.user["username"],
                model_dir=app.config["FLIGHT_MODEL_DIR"],
                force_override=bool(d.get("force_override", False)),
            )
            db.commit()
        except ValueError as exc:
            _reject(str(exc), 409)
        return jsonify(followup=dict(row), dispatch=disp, assessment=assess)

    @bp.get("/api/efficacy")
    def list_efficacy():
        rows = (
            get_db()
            .execute(
                """SELECT e.*, z.name zone_name, c.name pesticide_name, c.moa_group,
              c.measured_efficacy_score, c.efficacy_samples,
              sb.primary_target, sb.grade_label before_grade, sa.grade_label after_grade,
              sb.photo_id before_photo_id, sa.photo_id after_photo_id,
              sb.lesion_area_ratio before_ratio, sa.lesion_area_ratio after_ratio
            FROM efficacy_evaluations e
            JOIN spray_missions sm ON sm.id=e.spray_mission_id
            JOIN sensor_zones z ON z.id=sm.zone_id
            JOIN prescriptions pr ON pr.id=sm.prescription_id
            JOIN pesticide_catalog c ON c.id=pr.pesticide_id
            JOIN severity_reports sb ON sb.id=e.before_report_id
            JOIN severity_reports sa ON sa.id=e.after_report_id
            ORDER BY e.id DESC LIMIT 100"""
            )
            .fetchall()
        )
        return jsonify([dict(r) for r in rows])

    @bp.post("/api/efficacy/evaluate")
    def evaluate_efficacy():
        d = _body()
        db = get_db()
        try:
            row = evaluate_efficacy_closed_loop(
                db,
                d.get("followup_id"),
                after_report_id=d.get("after_report_id"),
                simulated_after_di=d.get("simulated_after_di"),
            )
            db.commit()
        except ValueError as exc:
            _reject(str(exc), 409)
        return jsonify(dict(row)), 201

    app.register_blueprint(bp)
