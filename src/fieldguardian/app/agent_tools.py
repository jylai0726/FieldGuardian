"""FieldGuardian Domain Agent Tool Registry (8 Read-Only + 4 HITL Write-Approved Tools)."""

from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from fieldguardian.app.audit import record_audit
from fieldguardian.app.catalog import CROPS
from fieldguardian.app.disease_profiles import PROFILES
from fieldguardian.app.flight_ml import assess_zone_flight
from fieldguardian.app.prescription import generate_prescription
from fieldguardian.app.registry import predict_with_registered_model
from fieldguardian.app.severity import GRADE_LABELS

TZ = timezone(timedelta(hours=8))


def _now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def _grade_label(level: Any, fallback: str = "") -> str:
    try:
        idx = int(level)
        if 0 <= idx < len(GRADE_LABELS):
            return GRADE_LABELS[idx]
    except (TypeError, ValueError):
        pass
    return fallback or f"{level}级"


def _safe_json(val: Any, default: Any) -> Any:
    if isinstance(val, (dict, list)):
        return val
    if not val:
        return default
    try:
        return json.loads(val)
    except Exception:
        return default


def _resolve_zone(db, zone_hint: str | None) -> Any:
    """Resolve zone by ID, name substring, crop keyword, or fallback to first enabled zone."""
    rows = db.execute("SELECT * FROM sensor_zones WHERE enabled=1 ORDER BY id").fetchall()
    if not rows:
        return None
    if not zone_hint:
        return rows[0]
    hint = str(zone_hint).strip().lower()
    for r in rows:
        if r["id"].lower() == hint:
            return r
    for r in rows:
        if hint in (r["name"] or "").lower() or hint in (r["region"] or "").lower():
            return r
    # Match crop aliases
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
    return rows[0]


# ---- OpenAI Function Calling Tool Schemas (12 Grounded Domain Tools) ----

TOOL_SPECS: list[dict[str, Any]] = [
    {
        "name": "get_cockpit_overview",
        "access": "read",
        "title": "读取多监测区态势与适飞总览",
        "description": "获取全部启用农田监测区的气象、土壤、ML 适飞评级与待复核/待处方统计总览。",
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "assess_zone_flight_safety",
        "access": "read",
        "title": "评估指定监测区无人机适飞安全",
        "description": "调用物理安全硬阈值与 HGB+MLP v3.0 集成模型，评估指定区域当前是否适合巡检(scout)或喷洒(spray)。",
        "parameters": {
            "type": "object",
            "properties": {
                "zone_id": {
                    "type": "string",
                    "description": "监测区 ID 或名称，如 zone_1、郑州东区小麦",
                },
                "mission_type": {
                    "type": "string",
                    "enum": ["scout", "spray"],
                    "description": "作业类型：scout 巡检 / spray 喷洒",
                },
            },
            "required": [],
        },
    },
    {
        "name": "get_zone_disease_status",
        "access": "read",
        "title": "查询监测区近期病害与严重度报告",
        "description": "查询指定监测区或全局最新的病害严重度评估报告、待人工复核照片与路由决策状态。",
        "parameters": {
            "type": "object",
            "properties": {
                "zone_id": {"type": "string", "description": "可选，监测区 ID 或名称"},
                "limit": {"type": "integer", "description": "返回记录条数上限（默认 6）"},
            },
            "required": [],
        },
    },
    {
        "name": "diagnose_uploaded_image",
        "access": "read",
        "title": "调用本地 ONNX 视觉引擎识别病叶图片",
        "description": "使用本地已注册 ONNX/YOLO 模型对用户拖入的叶片图片进行识别、温度缩放校准、OOD 拒识与病斑严重度分级。",
        "parameters": {
            "type": "object",
            "properties": {
                "image_path": {"type": "string", "description": "本地图片路径（系统自动注入）"},
                "model_id": {
                    "type": "string",
                    "description": "可选，指定注册模型 ID（默认自动路由）",
                },
                "zone_id": {"type": "string", "description": "关联监测区 ID"},
            },
            "required": ["image_path"],
        },
    },
    {
        "name": "query_disease_knowledge",
        "access": "read",
        "title": "检索病害知识库与合规药剂档案",
        "description": "检索小麦/玉米/大豆病害的田间症状、易混淆病害、拍摄建议，以及合规推荐农药、作用机理(MoA)与安全间隔期。",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "病害名称、作物名或药剂关键词，如 条锈病、北方叶枯病",
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "get_closed_loop_history",
        "access": "read",
        "title": "查询处方工单、喷洒与复检防效闭环",
        "description": "查看指定区域或全局的配药处方、执行进度、24h/7d 复检排期与历史防效评估（病情指数下降率）。",
        "parameters": {
            "type": "object",
            "properties": {
                "zone_id": {"type": "string", "description": "可选，监测区 ID 或名称"},
            },
            "required": [],
        },
    },
    {
        "name": "get_camera_and_models_status",
        "access": "read",
        "title": "读取实时摄像头巡检与注册模型清单",
        "description": "获取当前外接/演示摄像头实时运行状态、当前热切换模型，以及全部可用 ONNX/YOLO 注册模型与指标。",
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "check_spray_compliance",
        "access": "read",
        "title": "校核施药安全红线、温度上限与抗性轮换",
        "description": "综合气象风速/降雨硬阈值、气温上限、近期 MoA 作用机理轮换记录，给出确定性合规判定与预估配药方案。",
        "parameters": {
            "type": "object",
            "properties": {
                "zone_id": {"type": "string", "description": "监测区 ID 或名称"},
                "disease_label": {"type": "string", "description": "目标病害名称，如 条锈病"},
                "severity_level": {"type": "integer", "description": "可选，严重度等级 0-4"},
            },
            "required": [],
        },
    },
    # ---- 4 HITL Write-Approved Tools ----
    {
        "name": "propose_prescription_order",
        "access": "write_hitl",
        "required_roles": ("admin", "agronomist"),
        "title": "起草分级配药处方工单（需人工审批）",
        "description": "基于指定监测区最新严重度报告与合规药剂库起草分级配药处方；若气象违反安全硬阈值则拦截无人机喷洒。",
        "parameters": {
            "type": "object",
            "properties": {
                "zone_id": {"type": "string", "description": "监测区 ID 或名称"},
                "severity_report_id": {"type": "integer", "description": "可选，指定严重度报告 ID"},
                "force_rotate_moa": {"type": "boolean", "description": "是否强制轮换抗性机理分组"},
            },
            "required": [],
        },
    },
    {
        "name": "propose_followup_schedule",
        "access": "write_hitl",
        "required_roles": ("admin", "agronomist", "operator"),
        "title": "排程闭环复检任务（需人工审批）",
        "description": "为指定监测区安排 24 小时、7 天（168h）或 14 天（336h）后的无人机闭环复检任务。",
        "parameters": {
            "type": "object",
            "properties": {
                "zone_id": {"type": "string", "description": "监测区 ID 或名称"},
                "delay_hours": {
                    "type": "integer",
                    "description": "复检间隔小时数（常见 24 / 168 / 336）",
                },
                "note": {"type": "string", "description": "复检备注说明"},
            },
            "required": [],
        },
    },
    {
        "name": "propose_switch_camera_model",
        "access": "write_hitl",
        "required_roles": ("admin", "agronomist", "operator"),
        "title": "热切换实时巡检视觉模型（需人工审批）",
        "description": "将实时摄像头图传推理切换至指定的已注册模型（如 wheat_lesion_det_v1 或 corn_disease_v2）。",
        "parameters": {
            "type": "object",
            "properties": {
                "model_id": {"type": "string", "description": "目标注册模型 ID"},
            },
            "required": ["model_id"],
        },
    },
    {
        "name": "propose_export_pdf_report",
        "access": "write_hitl",
        "required_roles": ("admin", "agronomist", "operator", "viewer"),
        "title": "生成巡检与处方 PDF 审计报告（需确认）",
        "description": "定位指定或最新的处方记录，生成可供下载归档的 PDF 诊断与配药报告。",
        "parameters": {
            "type": "object",
            "properties": {
                "prescription_id": {
                    "type": "integer",
                    "description": "可选，指定处方 ID（默认最新）",
                },
                "zone_id": {"type": "string", "description": "可选，按监测区筛选最新处方"},
            },
            "required": [],
        },
    },
]

TOOL_MAP: dict[str, dict[str, Any]] = {t["name"]: t for t in TOOL_SPECS}


def openai_tool_definitions() -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t["description"],
                "parameters": t["parameters"],
            },
        }
        for t in TOOL_SPECS
    ]


# ---- Read-Only Tool Implementations ----


def _tool_get_cockpit_overview(db, app, _args: dict[str, Any]) -> dict[str, Any]:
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
            a_dict["hard_gate_reasons"] = _safe_json(a_dict.get("hard_gate_reasons"), [])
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


def _tool_assess_zone_flight_safety(db, app, args: dict[str, Any]) -> dict[str, Any]:
    zone = _resolve_zone(db, args.get("zone_id"))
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


def _tool_get_zone_disease_status(db, _app, args: dict[str, Any]) -> dict[str, Any]:
    limit = max(1, min(15, int(args.get("limit") or 6)))
    zone = _resolve_zone(db, args.get("zone_id")) if args.get("zone_id") else None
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
                "grade_label": _grade_label(lvl, r["grade_label"]),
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


def _tool_diagnose_uploaded_image(db, app, args: dict[str, Any]) -> dict[str, Any]:
    image_path = Path(str(args.get("image_path") or ""))
    if not image_path.is_file():
        return {"error": "未找到待识别图片文件，请拖入或上传农田叶片照片"}

    model_id = str(args.get("model_id") or "").strip()
    adapter = app.config.get("MODEL_ADAPTER")
    zone = _resolve_zone(db, args.get("zone_id"))
    crop_hint = zone["crop"] if zone else "wheat"

    if not model_id:
        # Auto-pick via crop router when available, else zone crop model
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

    res = predict_with_registered_model(db, model_id, image_path, fallback_adapter=adapter)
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


def _tool_query_disease_knowledge(db, _app, args: dict[str, Any]) -> dict[str, Any]:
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
        targets = _safe_json(p["target_labels"], [])
        crops = _safe_json(p["target_crops"], [])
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


def _tool_get_closed_loop_history(db, _app, args: dict[str, Any]) -> dict[str, Any]:
    zone = _resolve_zone(db, args.get("zone_id")) if args.get("zone_id") else None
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


def _tool_get_camera_and_models_status(db, app, _args: dict[str, Any]) -> dict[str, Any]:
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
        metrics = _safe_json(m["metrics_json"], {})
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


def _tool_check_spray_compliance(db, app, args: dict[str, Any]) -> dict[str, Any]:
    zone = _resolve_zone(db, args.get("zone_id"))
    if not zone:
        return {"error": "未找到目标监测区"}
    flight = _tool_assess_zone_flight_safety(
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

    # Check MoA rotation & pesticide temp limit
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
        targets = _safe_json(c["target_labels"], [])
        if not disease or disease in targets or any(disease in t or t in disease for t in targets):
            dosage = (
                _safe_json(c["dosage_by_level"], {}).get(str(level))
                or _safe_json(c["dosage_by_level"], {}).get("2")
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
        "grade_label": _grade_label(level),
        "flight_grade": flight.get("grade"),
        "flight_hard_gate_passed": bool(flight.get("hard_gate_passed")),
        "compliant_for_uav_spray": len(safety_blocks) == 0,
        "safety_blocks": safety_blocks,
        "last_moa_used": dict(last_rx) if last_rx else None,
        "recommended_pesticides": matched[:3],
    }


# ---- HITL Write Action Proposals (Create Pending Approval Card, NEVER Mutate Immediately) ----


def create_hitl_action(
    db,
    app,
    *,
    session_id: str,
    username: str,
    tool_name: str,
    args: dict[str, Any],
) -> dict[str, Any]:
    """Validate parameters & safety guardrails and persist a pending HITL approval card."""
    spec = TOOL_MAP.get(tool_name)
    if not spec or spec["access"] != "write_hitl":
        return {"error": f"不支持的审批动作：{tool_name}"}

    action_id = f"act_{uuid4().hex[:12]}"
    safety_notes: list[str] = []
    blocked = False
    preview: dict[str, Any] = {}
    title = spec["title"]
    summary = ""
    clean_args = dict(args or {})

    if tool_name == "propose_prescription_order":
        zone = _resolve_zone(db, clean_args.get("zone_id"))
        if not zone:
            return {"error": "未找到可开具处方的监测区"}
        clean_args["zone_id"] = zone["id"]
        rep_id = clean_args.get("severity_report_id")
        rep = (
            db.execute("SELECT * FROM severity_reports WHERE id=?", (int(rep_id),)).fetchone()
            if rep_id
            else db.execute(
                "SELECT * FROM severity_reports WHERE zone_id=? ORDER BY id DESC LIMIT 1",
                (zone["id"],),
            ).fetchone()
        )
        if not rep:
            rep = db.execute("SELECT * FROM severity_reports ORDER BY id DESC LIMIT 1").fetchone()
        if not rep:
            return {
                "error": f"监测区「{zone['name']}」尚无病害严重度评估报告，请先执行巡检识别或拖图问诊"
            }
        clean_args["severity_report_id"] = rep["id"]
        lvl = (
            rep["manual_override_level"]
            if rep["manual_override_level"] is not None
            else rep["severity_level"]
        )
        comp = _tool_check_spray_compliance(
            db,
            app,
            {"zone_id": zone["id"], "disease_label": rep["primary_target"], "severity_level": lvl},
        )
        if not comp.get("compliant_for_uav_spray"):
            blocked = True
            safety_notes.extend(comp.get("safety_blocks") or ["未通过施药安全硬阈值校验"])
            safety_notes.append(
                "安全护栏已阻断一键无人机喷洒处方：建议改期至低风/低温窗口，或改为人工地面点喷。"
            )
        else:
            safety_notes.append(
                f"已通过安全校验：适飞评级 {comp['flight_grade']} 级，气温与风速均在合规区间。"
            )
        top_pest = (comp.get("recommended_pesticides") or [{}])[0]
        title = f"{'⛔ 安全拦截 · ' if blocked else '💊 '}起草配药处方（{zone['name']}）"
        summary = (
            f"针对「{rep['primary_target']} · {comp['grade_label']}」（报告 #{rep['id']}），"
            f"面积 {zone['area_mu']} 亩，拟选药剂：{top_pest.get('name', '系统优选合规药剂')} "
            f"（预估原药 {top_pest.get('est_concentrate_ml', '-')} mL / 兑水 {top_pest.get('est_water_liters', '-')} L）。"
        )
        preview = {
            "zone_name": zone["name"],
            "report_id": rep["id"],
            "disease": rep["primary_target"],
            "severity_level": lvl,
            "grade_label": comp["grade_label"],
            "area_mu": zone["area_mu"],
            "flight_grade": comp["flight_grade"],
            "recommended_pesticide": top_pest.get("name"),
            "est_concentrate_ml": top_pest.get("est_concentrate_ml"),
            "est_water_liters": top_pest.get("est_water_liters"),
        }

    elif tool_name == "propose_followup_schedule":
        zone = _resolve_zone(db, clean_args.get("zone_id"))
        if not zone:
            return {"error": "未找到目标监测区"}
        delay_h = max(1, min(720, int(clean_args.get("delay_hours") or 168)))
        clean_args["zone_id"] = zone["id"]
        clean_args["delay_hours"] = delay_h
        due_dt = (datetime.now(TZ) + timedelta(hours=delay_h)).isoformat(timespec="seconds")
        days_label = (
            f"{delay_h // 24} 天" if delay_h >= 24 and delay_h % 24 == 0 else f"{delay_h} 小时"
        )
        title = f"📅 排程闭环复检（{zone['name']} · {days_label}后）"
        summary = f"计划于 {due_dt[:16].replace('T', ' ')} 对「{zone['name']}」执行无人机复检并评估病斑下降率。"
        safety_notes.append("复检起飞前仍将自动复核届时气象适飞硬阈值。")
        preview = {"zone_name": zone["name"], "delay_hours": delay_h, "due_at": due_dt}

    elif tool_name == "propose_switch_camera_model":
        mid = str(clean_args.get("model_id") or "").strip()
        row = db.execute(
            "SELECT model_id, name, task_type, enabled FROM registered_models WHERE model_id=?",
            (mid,),
        ).fetchone()
        if not row or not row["enabled"]:
            return {"error": f"注册模型 {mid} 不存在或未启用"}
        title = f"📹 热切换实时巡检模型 → {row['name']}"
        summary = f"将实时摄像头推理模型切换为 `{row['model_id']}`（{row['task_type']}），立即生效无需重启。"
        safety_notes.append("仅影响实时图传推理模型，不会改动已入库历史照片记录。")
        preview = {
            "model_id": row["model_id"],
            "model_name": row["name"],
            "task_type": row["task_type"],
        }

    elif tool_name == "propose_export_pdf_report":
        rx_id = clean_args.get("prescription_id")
        if rx_id:
            rx = db.execute(
                "SELECT id, zone_id, severity_level, created_at FROM prescriptions WHERE id=?",
                (int(rx_id),),
            ).fetchone()
        elif clean_args.get("zone_id"):
            zone = _resolve_zone(db, clean_args.get("zone_id"))
            rx = (
                db.execute(
                    "SELECT id, zone_id, severity_level, created_at FROM prescriptions WHERE zone_id=? ORDER BY id DESC LIMIT 1",
                    (zone["id"],),
                ).fetchone()
                if zone
                else None
            )
        else:
            rx = db.execute(
                "SELECT id, zone_id, severity_level, created_at FROM prescriptions ORDER BY id DESC LIMIT 1"
            ).fetchone()
        if not rx:
            return {"error": "当前尚无已生成的配药处方记录，请先生成处方后再导出 PDF 报告"}
        clean_args["prescription_id"] = rx["id"]
        custom_note = str(clean_args.get("agent_summary") or "").strip()[:480]
        if custom_note:
            clean_args["agent_summary"] = custom_note
        title = f"📄 导出诊断与处方 PDF 报告（处方 #{rx['id']}）"
        summary = f"导出监测区 `{rx['zone_id']}` 处方 #{rx['id']} 的完整可打印 PDF 审计报告（含病害标注图、配药方案与 AI 副驾驶农艺研判摘要）。"
        safety_notes.append("只读导出操作，生成后自动附带 AI 农艺副驾驶研判与安全复核摘要。")
        preview = {
            "prescription_id": rx["id"],
            "zone_id": rx["zone_id"],
            "pdf_url": f"/api/prescriptions/{rx['id']}/report.pdf?include_agent=1",
        }

    now = _now_iso()
    status = "blocked" if blocked else "pending"
    db.execute(
        """INSERT INTO agent_pending_actions(
             id, session_id, tool_name, title, summary, args_json, preview_json,
             safety_notes_json, blocked_by_safety, status, created_by, created_at
           ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            action_id,
            session_id,
            tool_name,
            title,
            summary,
            json.dumps(clean_args, ensure_ascii=False),
            json.dumps(preview, ensure_ascii=False),
            json.dumps(safety_notes, ensure_ascii=False),
            1 if blocked else 0,
            status,
            username,
            now,
        ),
    )
    return {
        "action_id": action_id,
        "tool_name": tool_name,
        "title": title,
        "summary": summary,
        "args": clean_args,
        "preview": preview,
        "safety_notes": safety_notes,
        "blocked_by_safety": blocked,
        "status": status,
        "created_at": now,
    }


def execute_confirmed_action(
    db, app, action_row, *, username: str, user_role: str
) -> dict[str, Any]:
    """Execute an approved HITL action after RBAC & safety verification."""
    tool_name = action_row["tool_name"]
    spec = TOOL_MAP.get(tool_name)
    if not spec:
        raise ValueError(f"未知操作类型：{tool_name}")
    if action_row["blocked_by_safety"]:
        raise PermissionError(
            "该操作已触发安全红线拦截（风速/降雨/气温超限或 0 级健康无需施药），禁止强制执行"
        )
    if action_row["status"] != "pending":
        raise ValueError(f"该审批单当前状态为 {action_row['status']}，不可重复执行")

    req_roles = spec.get("required_roles", ("admin",))
    if user_role not in req_roles:
        raise PermissionError(
            f"当前角色无权确认执行「{spec['title']}」，需要角色：{', '.join(req_roles)}"
        )

    args = _safe_json(action_row["args_json"], {})
    result: dict[str, Any] = {}
    refresh_hint = "cockpit"

    if tool_name == "propose_prescription_order":
        rx = generate_prescription(
            db,
            int(args["severity_report_id"]),
            force_rotate_moa=bool(args.get("force_rotate_moa", False)),
        )
        result = {
            "prescription_id": rx["id"],
            "zone_id": rx["zone_id"],
            "concentrate_ml": rx["concentrate_ml"],
            "water_liters": rx["water_liters"],
            "dilution_ratio": rx["dilution_ratio"],
            "approval_status": rx["approval_status"],
            "pdf_url": f"/api/prescriptions/{rx['id']}/report.pdf",
        }
        refresh_hint = "closedloop"

    elif tool_name == "propose_followup_schedule":
        zone_id = args["zone_id"]
        delay_h = int(args.get("delay_hours") or 168)
        due_at = (datetime.now(TZ) + timedelta(hours=delay_h)).isoformat(timespec="seconds")
        mission = db.execute(
            "SELECT id FROM spray_missions WHERE zone_id=? ORDER BY id DESC LIMIT 1", (zone_id,)
        ).fetchone()
        if not mission:
            mission = db.execute(
                "SELECT id FROM spray_missions ORDER BY id DESC LIMIT 1"
            ).fetchone()
        if mission:
            cur = db.execute(
                """INSERT INTO followup_schedules(spray_mission_id, zone_id, delay_hours, due_at, status, created_at)
                   VALUES (?, ?, ?, ?, 'scheduled', ?)""",
                (mission["id"], zone_id, delay_h, due_at, _now_iso()),
            )
            result = {
                "followup_id": cur.lastrowid,
                "zone_id": zone_id,
                "delay_hours": delay_h,
                "due_at": due_at,
                "status": "scheduled",
            }
        else:
            # Record as scheduled event when no prior spray mission exists yet
            cur = db.execute(
                "INSERT INTO events(kind, detail, created_at) VALUES ('agent_followup_scheduled', ?, ?)",
                (f"Agent 排程监测区 {zone_id} 复检（{delay_h}h 后，截止 {due_at}）", _now_iso()),
            )
            result = {
                "event_id": cur.lastrowid,
                "zone_id": zone_id,
                "delay_hours": delay_h,
                "due_at": due_at,
                "status": "scheduled_event",
            }
        refresh_hint = "closedloop"

    elif tool_name == "propose_switch_camera_model":
        cam_mgr = app.config.get("CAMERA_MANAGER")
        mid = args["model_id"]
        if cam_mgr is not None:
            cam_mgr.update_options(model_id=mid)
            result = {
                "model_id": mid,
                "camera_running": bool(cam_mgr.status().get("running")),
                "applied": True,
            }
        else:
            result = {
                "model_id": mid,
                "camera_running": False,
                "applied": False,
                "note": "摄像头服务尚未启动，启动后可在图传页选择该模型",
            }
        refresh_hint = "capture"

    elif tool_name == "propose_export_pdf_report":
        rx_id = int(args["prescription_id"])
        pdf_url = f"/api/prescriptions/{rx_id}/report.pdf?include_agent=1"
        if args.get("agent_summary"):
            from urllib.parse import quote

            pdf_url += "&agent_summary=" + quote(str(args["agent_summary"])[:480])
        result = {
            "prescription_id": rx_id,
            "pdf_url": pdf_url,
            "ready": True,
            "includes_agent_summary": True,
        }
        refresh_hint = "closedloop"

    now = _now_iso()
    db.execute(
        "UPDATE agent_pending_actions SET status='executed', decided_by=?, decided_at=?, result_json=? WHERE id=?",
        (username, now, json.dumps(result, ensure_ascii=False), action_row["id"]),
    )
    record_audit(
        f"agent.action.{tool_name}",
        "agent_action",
        action_row["id"],
        status="ok",
        detail=json.dumps({"args": args, "result": result}, ensure_ascii=False),
    )
    return {
        "action_id": action_row["id"],
        "status": "executed",
        "decided_by": username,
        "decided_at": now,
        "result": result,
        "refresh_hint": refresh_hint,
    }


READ_HANDLERS = {
    "get_cockpit_overview": _tool_get_cockpit_overview,
    "assess_zone_flight_safety": _tool_assess_zone_flight_safety,
    "get_zone_disease_status": _tool_get_zone_disease_status,
    "diagnose_uploaded_image": _tool_diagnose_uploaded_image,
    "query_disease_knowledge": _tool_query_disease_knowledge,
    "get_closed_loop_history": _tool_get_closed_loop_history,
    "get_camera_and_models_status": _tool_get_camera_and_models_status,
    "check_spray_compliance": _tool_check_spray_compliance,
}


def run_tool(
    db,
    app,
    *,
    tool_name: str,
    args: dict[str, Any],
    session_id: str,
    username: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Execute a read tool or propose a HITL write card, returning (tool_output, trace_entry)."""
    spec = TOOL_MAP.get(tool_name)
    t0 = time.perf_counter()
    if not spec:
        out = {"error": f"未注册工具：{tool_name}"}
        return out, {
            "tool": tool_name,
            "title": tool_name,
            "access": "unknown",
            "status": "error",
            "elapsed_ms": 0.0,
            "summary": out["error"],
        }

    try:
        if spec["access"] == "read":
            out = READ_HANDLERS[tool_name](db, app, args or {})
            status = "error" if isinstance(out, dict) and out.get("error") else "ok"
        else:
            out = create_hitl_action(
                db,
                app,
                session_id=session_id,
                username=username,
                tool_name=tool_name,
                args=args or {},
            )
            if out.get("error"):
                status = "error"
            elif out.get("blocked_by_safety"):
                status = "blocked"
            else:
                status = "pending_approval"
    except Exception as exc:
        out = {"error": str(exc)}
        status = "error"

    elapsed = round((time.perf_counter() - t0) * 1000.0, 1)
    summary = _summarize_tool_output(tool_name, out)
    trace = {
        "tool": tool_name,
        "title": spec["title"],
        "access": spec["access"],
        "status": status,
        "elapsed_ms": elapsed,
        "args": {k: v for k, v in (args or {}).items() if k != "image_path"},
        "summary": summary,
    }
    return out, trace


def _summarize_tool_output(tool_name: str, out: dict[str, Any]) -> str:
    if out.get("error"):
        return f"执行失败：{out['error']}"
    if tool_name == "get_cockpit_overview":
        k = out.get("kpis", {})
        return f"已读取 {out.get('zone_count', 0)} 个监测区；待复核 {k.get('pending_reviews', 0)}、待审处方 {k.get('pending_prescriptions', 0)}、待复检 {k.get('scheduled_followups', 0)}"
    if tool_name == "assess_zone_flight_safety":
        gate = "通过" if out.get("hard_gate_passed") else "未通过（拦截）"
        return f"{out.get('zone_name')} · 适飞 {out.get('grade')} 级（{out.get('ml_score')} 分），硬阈值{gate}"
    if tool_name == "get_zone_disease_status":
        reps = out.get("reports") or []
        if not reps:
            return "暂无病害严重度评估报告"
        top = reps[0]
        return f"检出 {len(reps)} 条报告，最新：{top['zone_name']} · {top['primary_target']}（{top['grade_label']}）"
    if tool_name == "diagnose_uploaded_image":
        ood = " · 触发 OOD 拒识" if out.get("ood_flag") else ""
        return f"{out.get('inference_backend')} 识别：{out.get('primary_label')}（{round(float(out.get('confidence') or 0) * 100, 1)}%，{out.get('grade_label')}，{out.get('inference_ms')} ms{ood}）"
    if tool_name == "query_disease_knowledge":
        return f"命中 {len(out.get('disease_profiles') or [])} 条病害档案、{len(out.get('pesticides') or [])} 种合规药剂"
    if tool_name == "get_closed_loop_history":
        return f"处方 {len(out.get('prescriptions') or [])} 条、复检排期 {len(out.get('followups') or [])} 条、防效评估 {len(out.get('efficacy_evaluations') or [])} 条"
    if tool_name == "get_camera_and_models_status":
        cam = out.get("camera", {})
        return f"摄像头{'运行中' if cam.get('running') else '待机'}；已注册模型 {len(out.get('models') or [])} 个"
    if tool_name == "check_spray_compliance":
        if out.get("compliant_for_uav_spray"):
            return f"合规可喷洒：{out.get('zone_name')} · {out.get('disease_label')}（{out.get('grade_label')}）"
        return f"安全拦截：{'；'.join(out.get('safety_blocks') or [])}"
    if out.get("action_id"):
        return f"{'已安全拦截' if out.get('blocked_by_safety') else '已生成待审批卡片'}：{out.get('title')}"
    return "已完成"
