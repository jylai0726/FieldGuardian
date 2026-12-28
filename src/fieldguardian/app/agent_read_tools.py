"""Read-only domain query & diagnostic handlers for FieldGuardian AI Agronomy Agent."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fieldguardian.app.agent_extensions import (
    consult_multi_photos_with_soil,
    plan_multi_zone_flight_schedule,
)
from fieldguardian.app.agent_reinspection import analyze_reinspection_needs
from fieldguardian.app.catalog import CROPS
from fieldguardian.app.disease_profiles import PROFILES
from fieldguardian.app.flight_ml import assess_zone_flight
from fieldguardian.app.registry import predict_with_registered_model
from fieldguardian.app.severity import GRADE_LABELS

TZ = timezone(timedelta(hours=8))


def now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def grade_label(level: Any, fallback: str = "") -> str:
    try:
        idx = int(level)
        if 0 <= idx < len(GRADE_LABELS):
            return GRADE_LABELS[idx]
    except (TypeError, ValueError):
        pass
    return fallback or f"{level}级"


def safe_json(val: Any, default: Any) -> Any:
    if isinstance(val, (dict, list)):
        return val
    if not val:
        return default
    try:
        return json.loads(val)
    except Exception:
        return default


def resolve_zone_strict(db, zone_hint: str | None) -> Any:
    """Resolve zone strictly by ID, name substring, or crop keyword; returns None if unmatched."""
    rows = db.execute("SELECT * FROM sensor_zones WHERE enabled=1 ORDER BY id").fetchall()
    if not rows or not zone_hint:
        return None
    hint = str(zone_hint).strip().lower()
    for r in rows:
        if r["id"].lower() == hint:
            return r
    for r in rows:
        if hint in (r["name"] or "").lower() or hint in (r["region"] or "").lower():
            return r
    crop_aliases = {
        "wheat": ("小麦", "麦田", "zone_1", "1号", "一号"),
        "corn": ("玉米", "苞米", "zone_2", "2号", "二号"),
        "soybean": ("大豆", "黄豆", "zone_3", "3号", "三号"),
    }
    for crop_id, aliases in crop_aliases.items():
        if any(a in hint for a in aliases):
            for r in rows:
                if (r["crop"] or "").lower() == crop_id or any(
                    a in (r["name"] or "").lower() for a in aliases
                ):
                    return r
    return None


def resolve_zone(db, zone_hint: str | None) -> Any:
    """Resolve zone by ID/name/crop; if hint is non-empty and unmatched, returns None instead of silent fallback."""
    rows = db.execute("SELECT * FROM sensor_zones WHERE enabled=1 ORDER BY id").fetchall()
    if not rows:
        return None
    if not zone_hint:
        return rows[0]
    return resolve_zone_strict(db, zone_hint)


def tool_get_cockpit_overview(db, app, _args: dict[str, Any]) -> dict[str, Any]:
    zones = db.execute("SELECT * FROM sensor_zones WHERE enabled=1 ORDER BY id").fetchall()
    zone_summaries = []
    for z in zones:
        r = db.execute(
            "SELECT * FROM sensor_readings WHERE zone_id=? ORDER BY id DESC LIMIT 1", (z["id"],)
        ).fetchone()
        a = db.execute(
            "SELECT * FROM flight_assessments WHERE zone_id=? ORDER BY id DESC LIMIT 1", (z["id"],)
        ).fetchone()
        if not a and r:
            _, a_dict = assess_zone_flight(
                db, z, mission_type="scout", model_dir=app.config.get("FLIGHT_MODEL_DIR")
            )
        elif a:
            a_dict = dict(a)
            a_dict["hard_gate_reasons"] = safe_json(a_dict.get("hard_gate_reasons"), [])
        else:
            a_dict = None
        zone_summaries.append(
            {
                "zone_id": z["id"],
                "name": z["name"],
                "crop": CROPS.get(z["crop"], {}).get("name", z["crop"] or "未知"),
                "area_mu": z["area_mu"],
                "soil": f"{z['soil_type']} (pH {z['soil_ph']})",
                "weather": {
                    "temp_c": r["air_temp_c"],
                    "humidity_pct": r["air_humidity_pct"],
                    "wind_ms": r["wind_speed_ms"],
                    "gust_ms": r["wind_gust_ms"],
                    "rain_mm": r["rainfall_mm"],
                }
                if r
                else None,
                "flight": {
                    "grade": a_dict["grade"],
                    "ml_score": a_dict["ml_score"],
                    "hard_gate_passed": bool(a_dict["hard_gate_passed"]),
                    "hard_gate_reasons": a_dict.get("hard_gate_reasons", []),
                }
                if a_dict
                else None,
            }
        )

    pending_reviews = db.execute(
        "SELECT COUNT(*) c FROM photos WHERE deleted_at IS NULL AND review_status='unreviewed' AND analysis_status='needs_review'"
    ).fetchone()["c"]
    pending_rx = db.execute(
        "SELECT COUNT(*) c FROM prescriptions WHERE approval_status='pending'"
    ).fetchone()["c"]
    scheduled_fu = db.execute(
        "SELECT COUNT(*) c FROM followup_schedules WHERE status='scheduled'"
    ).fetchone()["c"]
    total_reports = db.execute("SELECT COUNT(*) c FROM severity_reports").fetchone()["c"]
    return {
        "zone_count": len(zone_summaries),
        "zones": zone_summaries,
        "kpis": {
            "pending_reviews": pending_reviews,
            "pending_prescriptions": pending_rx,
            "scheduled_followups": scheduled_fu,
            "severity_reports": total_reports,
        },
    }


def tool_assess_zone_flight_safety(db, app, args: dict[str, Any]) -> dict[str, Any]:
    zone = resolve_zone(db, args.get("zone_id"))
    if not zone:
        return {"error": "当前尚无启用的农田监测区"}
    mission = "spray" if str(args.get("mission_type", "spray")).lower() == "spray" else "scout"
    _, assess = assess_zone_flight(
        db, zone, mission_type=mission, model_dir=app.config.get("FLIGHT_MODEL_DIR")
    )
    reading = db.execute(
        "SELECT * FROM sensor_readings WHERE zone_id=? ORDER BY id DESC LIMIT 1", (zone["id"],)
    ).fetchone()
    return {
        "zone_id": zone["id"],
        "zone_name": zone["name"],
        "crop": CROPS.get(zone["crop"], {}).get("name", zone["crop"]),
        "mission_type": mission,
        "grade": assess["grade"],
        "ml_score": assess["ml_score"],
        "ml_probability": assess["ml_probability"],
        "hard_gate_passed": bool(assess["hard_gate_passed"]),
        "hard_gate_reasons": assess.get("hard_gate_reasons", []),
        "model_version": assess.get("model_version"),
        "reading": {
            "temp_c": reading["air_temp_c"],
            "humidity_pct": reading["air_humidity_pct"],
            "wind_ms": reading["wind_speed_ms"],
            "gust_ms": reading["wind_gust_ms"],
            "rain_mm": reading["rainfall_mm"],
            "leaf_wetness_pct": reading["leaf_wetness_pct"],
        }
        if reading
        else None,
        "soil": {
            "soil_type": zone["soil_type"],
            "soil_ph": zone["soil_ph"],
            "soil_n_mgkg": zone["soil_n_mgkg"],
        },
    }


def tool_get_zone_disease_status(db, _app, args: dict[str, Any]) -> dict[str, Any]:
    limit = max(1, min(15, int(args.get("limit") or 6)))
    zone = resolve_zone(db, args.get("zone_id")) if args.get("zone_id") else None
    if zone:
        reports = db.execute(
            """SELECT s.*, z.name zone_name, z.crop
               FROM severity_reports s JOIN sensor_zones z ON z.id=s.zone_id
               WHERE s.zone_id=? ORDER BY s.id DESC LIMIT ?""",
            (zone["id"], limit),
        ).fetchall()
    else:
        reports = db.execute(
            """SELECT s.*, z.name zone_name, z.crop
               FROM severity_reports s JOIN sensor_zones z ON z.id=s.zone_id
               ORDER BY s.id DESC LIMIT ?""",
            (limit,),
        ).fetchall()

    items = []
    for r in reports:
        lvl = (
            r["manual_override_level"]
            if r["manual_override_level"] is not None
            else r["severity_level"]
        )
        items.append(
            {
                "report_id": r["id"],
                "zone_id": r["zone_id"],
                "zone_name": r["zone_name"],
                "crop": CROPS.get(r["crop"], {}).get("name", r["crop"]),
                "primary_target": r["primary_target"],
                "severity_level": lvl,
                "grade_label": grade_label(lvl, r["grade_label"]),
                "disease_index": r["disease_index"],
                "lesion_area_ratio": r["lesion_area_ratio"],
                "model_id": r["model_id"],
                "created_at": r["created_at"],
            }
        )
    return {
        "zone_filter": zone["id"] if zone else "all",
        "count": len(items),
        "reports": items,
    }


def tool_diagnose_uploaded_image(
    db, app, args: dict[str, Any], *, predictor=None
) -> dict[str, Any]:
    image_path = Path(str(args.get("image_path") or ""))
    if not image_path.is_file():
        return {"error": "未找到待识别图片文件，请拖入或上传农田叶片照片"}

    model_id = str(args.get("model_id") or "").strip()
    adapter = app.config.get("MODEL_ADAPTER")
    zone = resolve_zone(db, args.get("zone_id"))
    crop_hint = zone["crop"] if zone else "wheat"

    if not model_id:
        crop_to_model = {
            "wheat": "wheat_disease_v2",
            "corn": "corn_disease_v2",
            "soybean": "soybean_disease_v2",
        }
        routed_crop = crop_hint
        if adapter is not None:
            try:
                router_res = adapter.predict(image_path)
                if router_res and router_res.get("crop") in crop_to_model:
                    routed_crop = router_res["crop"]
            except Exception:
                pass
        model_id = crop_to_model.get(routed_crop, "wheat_disease_v2")
        exists = db.execute(
            "SELECT model_id FROM registered_models WHERE model_id=? AND enabled=1", (model_id,)
        ).fetchone()
        if not exists:
            first_m = db.execute(
                "SELECT model_id FROM registered_models WHERE enabled=1 ORDER BY is_builtin DESC LIMIT 1"
            ).fetchone()
            model_id = first_m["model_id"] if first_m else model_id

    infer_fn = predictor or predict_with_registered_model
    res = infer_fn(db, model_id, image_path, fallback_adapter=adapter)
    return {
        "model_id": model_id,
        "inference_backend": res.get("inference_backend"),
        "inference_ms": res.get("inference_ms"),
        "primary_label": res.get("primary_label"),
        "confidence": res.get("confidence"),
        "candidates": (res.get("candidates") or [])[:3],
        "severity_level": res.get("severity_level"),
        "grade_label": res.get("grade_label"),
        "disease_index": res.get("disease_index"),
        "lesion_area_ratio": res.get("lesion_area_ratio"),
        "detection_count": res.get("detection_count", 0),
        "ood_flag": bool(res.get("ood_flag", False)),
        "needs_review": bool(res.get("needs_review", False)),
        "entropy": res.get("entropy"),
    }


def tool_query_disease_knowledge(db, _app, args: dict[str, Any]) -> dict[str, Any]:
    q = str(args.get("query") or "").strip().lower()
    matched_profiles = []
    for crop_id, label_map in PROFILES.items():
        crop_name = CROPS.get(crop_id, {}).get("name", crop_id)
        for zh_name, prof in label_map.items():
            sym_text = (
                "；".join(prof.get("symptoms") or [])
                if isinstance(prof.get("symptoms"), list)
                else str(prof.get("symptoms") or "")
            )
            haystack = f"{crop_name} {crop_id} {zh_name} {prof.get('reference_name', '')} {sym_text}".lower()
            if not q or q in haystack or any(tok in haystack for tok in q.split() if len(tok) >= 2):
                matched_profiles.append(
                    {
                        "crop": crop_name,
                        "label": zh_name,
                        "reference_name": prof.get("reference_name"),
                        "parts": prof.get("parts"),
                        "symptoms": sym_text,
                        "lookalikes": prof.get("lookalikes"),
                        "capture_tip": prof.get("capture_tip"),
                    }
                )

    pests = db.execute("SELECT * FROM pesticide_catalog WHERE enabled=1").fetchall()
    matched_pests = []
    for p in pests:
        targets = safe_json(p["target_labels"], [])
        crops = safe_json(p["target_crops"], [])
        hay = f"{p['name']} {p['active_ingredient']} {' '.join(targets)} {' '.join(crops)}".lower()
        if not q or q in hay or any(tok in hay for tok in q.split() if len(tok) >= 2):
            matched_pests.append(
                {
                    "id": p["id"],
                    "name": p["name"],
                    "active_ingredient": p["active_ingredient"],
                    "moa_group": p["moa_group"],
                    "target_labels": targets,
                    "max_temp_c": p["max_temp_c"],
                    "safety_interval_days": p["safety_interval_days"],
                    "base_efficacy_score": p["base_efficacy_score"],
                    "measured_efficacy_score": p["measured_efficacy_score"],
                }
            )

    return {
        "query": args.get("query") or "",
        "disease_profiles": matched_profiles[:4],
        "pesticides": matched_pests[:5],
    }


def tool_get_closed_loop_history(db, _app, args: dict[str, Any]) -> dict[str, Any]:
    zone = resolve_zone(db, args.get("zone_id")) if args.get("zone_id") else None
    where = "WHERE p.zone_id=?" if zone else ""
    params = (zone["id"],) if zone else ()
    rx_rows = db.execute(
        f"""SELECT p.id, p.zone_id, z.name zone_name, c.name pesticide_name, c.moa_group,
                   p.severity_level, p.area_mu, p.concentrate_ml, p.water_liters, p.approval_status, p.created_at
            FROM prescriptions p
            JOIN sensor_zones z ON z.id=p.zone_id
            JOIN pesticide_catalog c ON c.id=p.pesticide_id
            {where} ORDER BY p.id DESC LIMIT 6""",
        params,
    ).fetchall()
    eval_rows = db.execute(
        """SELECT e.id, e.spray_mission_id, e.before_di, e.after_di, e.reduction_rate_pct, e.verdict, e.evaluated_at
           FROM efficacy_evaluations e ORDER BY e.id DESC LIMIT 5"""
    ).fetchall()
    fu_rows = db.execute(
        """SELECT f.id, f.zone_id, f.delay_hours, f.due_at, f.status
           FROM followup_schedules f ORDER BY f.id DESC LIMIT 5"""
    ).fetchall()
    return {
        "zone_filter": zone["id"] if zone else "all",
        "prescriptions": [dict(r) for r in rx_rows],
        "followups": [dict(r) for r in fu_rows],
        "efficacy_evaluations": [dict(r) for r in eval_rows],
    }


def tool_get_camera_and_models_status(db, app, _args: dict[str, Any]) -> dict[str, Any]:
    cam_mgr = app.config.get("CAMERA_MANAGER")
    cam_status = (
        cam_mgr.status()
        if cam_mgr is not None
        else {"running": False, "note": "摄像头服务未初始化"}
    )
    models = db.execute(
        "SELECT model_id, name, version, task_type, runtime, enabled, is_builtin, metrics_json FROM registered_models ORDER BY is_builtin DESC, model_id"
    ).fetchall()
    model_list = []
    for m in models:
        metrics = safe_json(m["metrics_json"], {})
        model_list.append(
            {
                "model_id": m["model_id"],
                "name": m["name"],
                "version": m["version"],
                "task_type": m["task_type"],
                "runtime": m["runtime"],
                "enabled": bool(m["enabled"]),
                "top1": metrics.get("top1") or metrics.get("map50"),
            }
        )
    return {
        "camera": {
            "running": bool(cam_status.get("running")),
            "source": cam_status.get("source"),
            "model_id": cam_status.get("model_id"),
            "zone_id": cam_status.get("zone_id"),
            "last_label": (cam_status.get("last_result") or {}).get("primary_label"),
            "fps": cam_status.get("fps"),
        },
        "models": model_list,
    }


def tool_check_spray_compliance(db, app, args: dict[str, Any]) -> dict[str, Any]:
    zone = resolve_zone(db, args.get("zone_id"))
    if not zone:
        return {"error": "未找到目标监测区"}
    flight = tool_assess_zone_flight_safety(
        db, app, {"zone_id": zone["id"], "mission_type": "spray"}
    )
    disease = str(args.get("disease_label") or "").strip()
    latest_rep = db.execute(
        "SELECT * FROM severity_reports WHERE zone_id=? ORDER BY id DESC LIMIT 1", (zone["id"],)
    ).fetchone()
    if not disease and latest_rep:
        disease = latest_rep["primary_target"]
    level = args.get("severity_level")
    if level is None and latest_rep:
        level = (
            latest_rep["manual_override_level"]
            if latest_rep["manual_override_level"] is not None
            else latest_rep["severity_level"]
        )
    level = int(level) if level is not None else 2

    last_rx = db.execute(
        """SELECT p.id, c.name, c.moa_group, p.created_at
           FROM prescriptions p JOIN pesticide_catalog c ON c.id=p.pesticide_id
           WHERE p.zone_id=? ORDER BY p.id DESC LIMIT 1""",
        (zone["id"],),
    ).fetchone()
    candidates = db.execute("SELECT * FROM pesticide_catalog WHERE enabled=1").fetchall()
    matched = []
    temp_c = (flight.get("reading") or {}).get("temp_c", 22.0)
    for c in candidates:
        targets = safe_json(c["target_labels"], [])
        if not disease or disease in targets or any(disease in t or t in disease for t in targets):
            dosage = (
                safe_json(c["dosage_by_level"], {}).get(str(level))
                or safe_json(c["dosage_by_level"], {}).get("2")
                or {}
            )
            temp_ok = temp_c <= float(c["max_temp_c"] or 32.0)
            matched.append(
                {
                    "pesticide_id": c["id"],
                    "name": c["name"],
                    "moa_group": c["moa_group"],
                    "max_temp_c": c["max_temp_c"],
                    "temp_ok": temp_ok,
                    "safety_interval_days": c["safety_interval_days"],
                    "est_concentrate_ml": round(
                        float(dosage.get("ml_per_mu", 20)) * float(zone["area_mu"]), 1
                    ),
                    "est_water_liters": round(
                        float(dosage.get("water_l_per_mu", 1.5)) * float(zone["area_mu"]), 1
                    ),
                }
            )

    safety_blocks = []
    if not flight.get("hard_gate_passed"):
        safety_blocks.extend(
            flight.get("hard_gate_reasons") or ["当前气象未通过无人机喷洒硬安全阈值"]
        )
    if matched and not any(m["temp_ok"] for m in matched):
        safety_blocks.append(f"当前气温 {temp_c}℃ 超过推荐药剂安全施药温度上限，存在药害与挥发风险")
    if level <= 0:
        safety_blocks.append("当前判定为 0 级健康状态，禁止预防性盲目施药")

    return {
        "zone_id": zone["id"],
        "zone_name": zone["name"],
        "area_mu": zone["area_mu"],
        "disease_label": disease or "未指定",
        "severity_level": level,
        "grade_label": grade_label(level),
        "flight_grade": flight.get("grade"),
        "flight_hard_gate_passed": bool(flight.get("hard_gate_passed")),
        "compliant_for_uav_spray": len(safety_blocks) == 0,
        "safety_blocks": safety_blocks,
        "last_moa_used": dict(last_rx) if last_rx else None,
        "recommended_pesticides": matched[:3],
    }


def tool_consult_multi_photos_with_soil(db, app, args: dict[str, Any]) -> dict[str, Any]:
    zone = resolve_zone(db, args.get("zone_id"))
    if not zone:
        return {"error": "未找到目标农田监测区"}
    raw_paths = args.get("image_paths") or []
    if isinstance(raw_paths, str):
        raw_paths = [raw_paths]
    if not raw_paths and args.get("image_path"):
        raw_paths = [str(args["image_path"])]
    paths = [Path(str(p)) for p in raw_paths if str(p).strip()]
    return consult_multi_photos_with_soil(
        db,
        app,
        zone,
        image_paths=paths,
        model_id=str(args.get("model_id") or ""),
    )


def tool_plan_multi_zone_flight_schedule(db, app, args: dict[str, Any]) -> dict[str, Any]:
    return plan_multi_zone_flight_schedule(db, app, args or {})


def tool_get_reinspection_assistant(db, app, args: dict[str, Any]) -> dict[str, Any]:
    return analyze_reinspection_needs(
        db,
        app,
        zone_id=args.get("zone_id") or None,
        window_hours=int(args.get("window_hours") or 72),
        sync_todos=True,
        page=int(args.get("page") or 1),
        page_size=int(args.get("page_size") or 20),
    )


READ_HANDLERS = {
    "get_cockpit_overview": tool_get_cockpit_overview,
    "assess_zone_flight_safety": tool_assess_zone_flight_safety,
    "get_zone_disease_status": tool_get_zone_disease_status,
    "diagnose_uploaded_image": tool_diagnose_uploaded_image,
    "query_disease_knowledge": tool_query_disease_knowledge,
    "get_closed_loop_history": tool_get_closed_loop_history,
    "get_camera_and_models_status": tool_get_camera_and_models_status,
    "check_spray_compliance": tool_check_spray_compliance,
    "consult_multi_photos_with_soil": tool_consult_multi_photos_with_soil,
    "plan_multi_zone_flight_schedule": tool_plan_multi_zone_flight_schedule,
    "get_reinspection_assistant": tool_get_reinspection_assistant,
}
