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
    from fieldguardian.app.disease_atlas import list_disease_atlas

    q = str(args.get("query") or "").strip()
    atlas = list_disease_atlas(db, query=q, include_healthy=True)
    matched_profiles = []
    for item in [*atlas["diseases"], *atlas["healthy_controls"]]:
        matched_profiles.append(
            {
                "disease_id": item["disease_id"],
                "crop": item["crop_name"],
                "label": item["raw_label"],
                "canonical_name": item["canonical_name"],
                "reference_name": item["reference_name"],
                "pathogen_type": item["pathogen_type"],
                "mapping_status": item["mapping_status"],
                "parts": item["affected_parts"],
                "symptoms": "；".join(item["symptoms"]),
                "lookalikes": item["lookalikes"],
                "capture_tip": item["capture_tip"],
                "verified_image_count": item["verified_image_count"],
                "henan_time_status": item["henan_time_status"],
                "page_link": "#calendar",
            }
        )

    if not matched_profiles:
        q_low = q.lower()
        for crop_id, label_map in PROFILES.items():
            crop_name = CROPS.get(crop_id, {}).get("name", crop_id)
            for zh_name, prof in label_map.items():
                sym_text = "；".join(prof.get("symptoms") or [])
                haystack = f"{crop_name} {crop_id} {zh_name} {prof.get('reference_name', '')} {sym_text}".lower()
                if (
                    not q_low
                    or q_low in haystack
                    or any(tok in haystack for tok in q_low.split() if len(tok) >= 2)
                ):
                    matched_profiles.append(
                        {
                            "disease_id": f"{crop_id}:{zh_name}",
                            "crop": crop_name,
                            "label": zh_name,
                            "reference_name": prof.get("reference_name"),
                            "parts": prof.get("parts"),
                            "symptoms": sym_text,
                            "lookalikes": prof.get("lookalikes"),
                            "capture_tip": prof.get("capture_tip"),
                            "page_link": "#calendar",
                        }
                    )

    pests = db.execute("SELECT * FROM pesticide_catalog WHERE enabled=1").fetchall()
    q_low = q.lower()
    matched_pests = []
    for p in pests:
        targets = safe_json(p["target_labels"], [])
        crops = safe_json(p["target_crops"], [])
        hay = f"{p['name']} {p['active_ingredient']} {' '.join(targets)} {' '.join(crops)}".lower()
        if not q_low or q_low in hay or any(tok in hay for tok in q_low.split() if len(tok) >= 2):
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
        "query": q,
        "page_link": "#calendar",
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


def tool_query_model_archive(db, _app, args: dict[str, Any]) -> dict[str, Any]:
    """G1 Read-Only: Query grounded model archive counts, metrics & verification boundaries."""
    from fieldguardian.app.model_archives import (
        enrich_registered_models,
        get_model_archive_detail,
        get_pipeline_overview,
    )
    from fieldguardian.app.v2 import _decode

    hint = str(args.get("model_id") or "").strip().lower()
    req_ver = str(args.get("version") or "").strip() or None
    rows = db.execute(
        "SELECT * FROM registered_models ORDER BY is_builtin DESC, model_id"
    ).fetchall()
    models = enrich_registered_models(db, [_decode(r) for r in rows])

    def _matches(m: dict[str, Any]) -> bool:
        if not hint:
            return True
        if hint in m["model_id"].lower() or hint in m["name"].lower():
            return True
        if ("检测" in hint or "det" in hint or "病斑" in hint) and m["task_type"] == "detect":
            return True
        if (
            "小麦" in hint
            and "wheat" in (m.get("applicable_crops") or [])
            and m["task_type"] == "classify"
        ):
            return True
        if "玉米" in hint and "corn" in (m.get("applicable_crops") or []):
            return True
        return "大豆" in hint and "soybean" in (m.get("applicable_crops") or [])

    selected = [m for m in models if _matches(m)] or models
    out_models = []
    for m in selected:
        detail = get_model_archive_detail(db, m["model_id"], version=req_ver)
        if not detail:
            continue
        ov = detail["overview"]
        td = detail.get("training_data") or {}
        st = td.get("split_totals") or {}
        ds = td.get("dataset") or {}
        test_ev = next(
            (x for x in detail.get("evaluations") or [] if x["split_name"] == "test"), None
        )
        pseudo_ev = next(
            (x for x in detail.get("evaluations") or [] if x["split_name"] == "pseudo_val"), None
        )
        out_models.append(
            {
                "model_id": m["model_id"],
                "display_name": ov["display_name"],
                "version": ov["version"],
                "release_batch": ov.get("release_batch"),
                "task_type": ov["task_type"],
                "image_size": ov.get("image_size"),
                "class_count": ov.get("class_count"),
                "is_weakly_supervised": bool(ov.get("is_weakly_supervised")),
                "train_images": st.get("train", {}).get("image_count"),
                "val_images": st.get("val", {}).get("image_count"),
                "test_images": st.get("test", {}).get("image_count"),
                "demo_images": st.get("demo", {}).get("image_count"),
                "test_top1": test_ev["top1"] if test_ev else None,
                "test_macro_f1": test_ev["macro_f1"] if test_ev else None,
                "pseudo_val_map50": pseudo_ev["map50"] if pseudo_ev else None,
                "independent_eval_status": ov.get("independent_eval_status")
                or ("已独立留出测试" if test_ev else "暂无独立评测"),
                "capture_time_status": ds.get("capture_time_status", "暂无记录"),
                "location_status": ds.get("location_status", "暂无记录"),
                "dataset_version": ds.get("id"),
                "source_ref": test_ev["source_ref"]
                if test_ev
                else (
                    pseudo_ev["source_ref"]
                    if pseudo_ev
                    else "models/release/model-archives-v2.json"
                ),
                "page_link": "#registry",
            }
        )
    return {
        "models": out_models,
        "pipeline_overview": get_pipeline_overview(db),
        "page_link": "#registry",
        "evidence_note": "所有数据均直接读取自本地版本化模型档案表；缺失采集时间、地点或独立人工框评测时显式返回「暂无记录 / 待核实 / 暂无独立评测」。",
    }


def tool_query_disease_calendar(db, _app, args: dict[str, Any]) -> dict[str, Any]:
    """G1 Read-Only: Query verified historical disease calendar events with explicit unknown handling."""
    from fieldguardian.app.disease_atlas import get_calendar_matrix

    year = int(args.get("year") or 2026)
    region = str(args.get("region") or "all").strip() or "all"
    crop = str(args.get("crop") or "").strip()
    month = args.get("month")
    month_int = int(month) if month is not None and str(month).isdigit() else None
    disease_kw = str(args.get("disease") or "").strip().lower()

    matrix = get_calendar_matrix(db, year=year, region=region, crop=crop, include_demo=False)
    matched: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in matrix["rows"]:
        if (
            disease_kw
            and disease_kw not in row["raw_label"].lower()
            and disease_kw not in row["canonical_name"].lower()
        ):
            continue
        months_to_check = [month_int] if month_int else list(range(1, 13))
        for mo in months_to_check:
            cell = row["cells"].get(str(mo)) or {}
            for ev in cell.get("events") or []:
                if ev["event_id"] in seen:
                    continue
                seen.add(ev["event_id"])
                matched.append(
                    {
                        "event_id": ev["event_id"],
                        "disease_id": ev["disease_id"],
                        "disease_label": f"{row['crop_name']}/{row['raw_label']}",
                        "region_scope": ev["region_scope"],
                        "year": ev["year"],
                        "months": ev["months"],
                        "event_type": ev["event_type"],
                        "survey_result": ev.get("survey_result"),
                        "original_time_expr": ev["original_time_expr"],
                        "published_at": ev.get("published_at"),
                        "summary": ev["summary"],
                        "source_title": ev.get("ref_title"),
                        "source_url": ev.get("ref_url"),
                        "source_publisher": ev.get("ref_publisher"),
                    }
                )
    region_label = "河南·全部已核实资料" if region == "all" else region
    return {
        "year": year,
        "region": region,
        "region_label": region_label,
        "month": month_int,
        "crop": crop or "all",
        "matched_event_count": len(matched),
        "events": matched,
        "unknown_notice": None if matched else matrix["empty_cell_message"],
        "boundary_note": matrix["boundary_note"],
        "page_link": "#calendar",
    }


def tool_query_recognition_analytics(_db, app, args: dict[str, Any]) -> dict[str, Any]:
    """G1 Read-Only: Query scoped latest-prediction recognition statistics inheriting scope & RBAC."""
    from fieldguardian.app.ml_insights import (
        _apply_post_filters,
        _build_aggregations,
        _query_base_latest_rows,
        _summarize_rows,
    )

    scope_val = str(args.get("scope") or "real").strip()
    if scope_val not in ("real", "demo", "all"):
        scope_val = "real"
    query_args = {"scope": scope_val}
    if args.get("crop") in CROPS:
        query_args["crop"] = str(args["crop"])
    if args.get("model_version"):
        query_args["model_version"] = str(args["model_version"]).strip()

    with app.test_request_context("/api/ml/insights", query_string=query_args):
        base = _query_base_latest_rows(query_args, apply_model_version=True)
        rows = _apply_post_filters(base, query_args)
        summary = _summarize_rows(rows)
        agg = _build_aggregations(rows)

    scope_label = {"real": "真实业务", "demo": "演示记录", "all": "分栏对照"}.get(
        scope_val, scope_val
    )
    return {
        "scope": scope_val,
        "scope_label": scope_label,
        **summary,
        "top_predicted_diseases": (agg.get("disease_ranking", {}).get("predicted") or [])[:5],
        "page_link": "#analytics",
        "note": "统计严格沿用最新预测优先、有效复核关联当前预测及真实/演示隔离口径；分数不表示严重度。",
    }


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
    "query_model_archive": tool_query_model_archive,
    "query_disease_calendar": tool_query_disease_calendar,
    "query_recognition_analytics": tool_query_recognition_analytics,
}
