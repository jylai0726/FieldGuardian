"""HITL write-action proposal builders and RBAC-guarded executors for FieldGuardian Agent."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import quote
from uuid import uuid4

from fieldguardian.app.agent_extensions import (
    analyze_soil_profile,
    plan_multi_zone_flight_schedule,
)
from fieldguardian.app.agent_read_tools import (
    TZ,
    grade_label,
    now_iso,
    resolve_zone,
    safe_json,
    tool_assess_zone_flight_safety,
    tool_check_spray_compliance,
)
from fieldguardian.app.agent_tool_schemas import TOOL_MAP
from fieldguardian.app.audit import record_audit
from fieldguardian.app.prescription import generate_prescription

# ---- Per-Tool Proposal Builders ----


def _propose_prescription_order(db, app, clean_args: dict[str, Any]) -> dict[str, Any]:
    zone = resolve_zone(db, clean_args.get("zone_id"))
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
    comp = tool_check_spray_compliance(
        db,
        app,
        {"zone_id": zone["id"], "disease_label": rep["primary_target"], "severity_level": lvl},
    )
    safety_notes: list[str] = []
    blocked = False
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
    return {
        "title": f"{'⛔ 安全拦截 · ' if blocked else '💊 '}起草配药处方（{zone['name']}）",
        "summary": (
            f"针对「{rep['primary_target']} · {comp['grade_label']}」（报告 #{rep['id']}），"
            f"面积 {zone['area_mu']} 亩，拟选药剂：{top_pest.get('name', '系统优选合规药剂')} "
            f"（预估原药 {top_pest.get('est_concentrate_ml', '-')} mL / 兑水 {top_pest.get('est_water_liters', '-')} L）。"
        ),
        "args": clean_args,
        "preview": {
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
        },
        "safety_notes": safety_notes,
        "blocked": blocked,
    }


def _propose_followup_schedule(db, _app, clean_args: dict[str, Any]) -> dict[str, Any]:
    zone = resolve_zone(db, clean_args.get("zone_id"))
    if not zone:
        return {"error": "未找到目标监测区"}
    delay_h = max(1, min(720, int(clean_args.get("delay_hours") or 168)))
    clean_args["zone_id"] = zone["id"]
    clean_args["delay_hours"] = delay_h
    due_dt = (datetime.now(TZ) + timedelta(hours=delay_h)).isoformat(timespec="seconds")
    days_label = f"{delay_h // 24} 天" if delay_h >= 24 and delay_h % 24 == 0 else f"{delay_h} 小时"
    return {
        "title": f"📅 排程闭环复检（{zone['name']} · {days_label}后）",
        "summary": f"计划于 {due_dt[:16].replace('T', ' ')} 对「{zone['name']}」执行无人机复检并评估病斑下降率。",
        "args": clean_args,
        "preview": {"zone_name": zone["name"], "delay_hours": delay_h, "due_at": due_dt},
        "safety_notes": ["复检起飞前仍将自动复核届时气象适飞硬阈值。"],
        "blocked": False,
    }


def _propose_switch_camera_model(db, _app, clean_args: dict[str, Any]) -> dict[str, Any]:
    mid = str(clean_args.get("model_id") or "").strip()
    row = db.execute(
        "SELECT model_id, name, task_type, enabled FROM registered_models WHERE model_id=?",
        (mid,),
    ).fetchone()
    if not row or not row["enabled"]:
        return {"error": f"注册模型 {mid} 不存在或未启用"}
    return {
        "title": f"📹 热切换实时巡检模型 → {row['name']}",
        "summary": f"将实时摄像头推理模型切换为 `{row['model_id']}`（{row['task_type']}），立即生效无需重启。",
        "args": clean_args,
        "preview": {
            "model_id": row["model_id"],
            "model_name": row["name"],
            "task_type": row["task_type"],
        },
        "safety_notes": ["仅影响实时图传推理模型，不会改动已入库历史照片记录。"],
        "blocked": False,
    }


def _propose_export_pdf_report(db, _app, clean_args: dict[str, Any]) -> dict[str, Any]:
    rx_id = clean_args.get("prescription_id")
    if rx_id:
        rx = db.execute(
            "SELECT id, zone_id, severity_level, created_at FROM prescriptions WHERE id=?",
            (int(rx_id),),
        ).fetchone()
    elif clean_args.get("zone_id"):
        zone = resolve_zone(db, clean_args.get("zone_id"))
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
    return {
        "title": f"📄 导出诊断与处方 PDF 报告（处方 #{rx['id']}）",
        "summary": f"导出监测区 `{rx['zone_id']}` 处方 #{rx['id']} 的完整可打印 PDF 审计报告（含病害标注图、配药方案与 AI 副驾驶农艺研判摘要）。",
        "args": clean_args,
        "preview": {
            "prescription_id": rx["id"],
            "zone_id": rx["zone_id"],
            "pdf_url": f"/api/prescriptions/{rx['id']}/report.pdf?include_agent=1",
        },
        "safety_notes": ["只读导出操作，生成后自动附带 AI 农艺副驾驶研判与安全复核摘要。"],
        "blocked": False,
    }


def _propose_joint_prescription_order(db, app, clean_args: dict[str, Any]) -> dict[str, Any]:
    zone = resolve_zone(db, clean_args.get("zone_id"))
    if not zone:
        return {"error": "未找到目标监测区，无法起草联合处方"}
    clean_args["zone_id"] = zone["id"]
    soil_audit = analyze_soil_profile(zone)
    foliar_plan = clean_args.get("foliar_plan")
    if not isinstance(foliar_plan, list):
        foliar_plan = soil_audit["foliar_plan"]
    clean_args["foliar_plan"] = foliar_plan
    clean_args["soil_audit"] = {
        "soil_type": soil_audit["soil_type"],
        "soil_ph": soil_audit["soil_ph"],
        "deficiencies": soil_audit["deficiencies"],
        "foliar_water_liters": soil_audit["foliar_water_liters"],
        "tank_mix_guidance": soil_audit["tank_mix_guidance"],
    }

    rep_id = clean_args.get("severity_report_id")
    rep = (
        db.execute("SELECT * FROM severity_reports WHERE id=?", (int(rep_id),)).fetchone()
        if rep_id
        else db.execute(
            "SELECT * FROM severity_reports WHERE zone_id=? ORDER BY id DESC LIMIT 1",
            (zone["id"],),
        ).fetchone()
    )
    sev = clean_args.get("severity_level")
    if sev is None:
        if rep:
            sev = (
                rep["manual_override_level"]
                if rep["manual_override_level"] is not None
                else rep["severity_level"]
            )
        else:
            sev = 0
    sev = max(0, min(4, int(sev)))
    disease_label = str(
        clean_args.get("disease_label")
        or (rep["primary_target"] if rep else ("生理缺素黄化" if foliar_plan else "健康"))
    )
    parcel_di = float(
        clean_args.get("disease_index")
        if clean_args.get("disease_index") is not None
        else (rep["disease_index"] if rep and rep["disease_index"] is not None else sev * 25.0)
    )
    photo_count = int(clean_args.get("photo_count") or (1 if rep else 0))
    if rep and not clean_args.get("severity_report_id") and photo_count <= 1:
        clean_args["severity_report_id"] = rep["id"]
    clean_args["severity_level"] = sev
    clean_args["disease_label"] = disease_label
    clean_args["disease_index"] = round(parcel_di, 1)
    clean_args["photo_count"] = photo_count

    foliar_only = sev == 0 and len(foliar_plan) > 0
    clean_args["foliar_only"] = foliar_only

    foliar_summary = (
        " + ".join(
            f"{f['product'].split('（')[0]} {f['total_amount']}{f['unit']}" for f in foliar_plan
        )
        if foliar_plan
        else "无需额外补微（土壤均衡）"
    )

    safety_notes: list[str] = []
    blocked = False
    if sev == 0 and not foliar_plan:
        blocked = True
        safety_notes.append("叶片健康（0 级）且地块土壤氮锌硼铁均衡，无需施用杀菌剂或叶面微肥。")
        title = f"⛔ 无需施药 · 联合处方评估（{zone['name']}）"
        summary = f"监测区「{zone['name']}」当前健康且土壤微素均衡，维持 48h 常规巡检即可。"
        preview = {
            "kind": "joint_prescription",
            "zone_name": zone["name"],
            "disease": disease_label,
            "severity_level": 0,
            "grade_label": grade_label(0),
            "parcel_disease_index": round(parcel_di, 1),
            "photo_count": photo_count,
            "foliar_items": [],
        }
    elif foliar_only:
        fl = tool_assess_zone_flight_safety(
            db, app, {"zone_id": zone["id"], "mission_type": "spray"}
        )
        if not fl.get("hard_gate_passed"):
            blocked = True
            safety_notes.extend(fl.get("hard_gate_reasons") or ["气象未通过无人机叶面喷施硬阈值"])
            safety_notes.append("已拦截无人机喷施叶面肥：请待风速/降雨回落或改用人工喷雾矫正。")
        else:
            safety_notes.append(
                f"已通过安全校验：适飞 {fl['grade']} 级（{fl['ml_score']} 分）；未检出侵染性病害，仅下发叶面微肥矫正方案，避免无效农药投入。"
            )
        title = f"{'⛔ 安全拦截 · ' if blocked else '🌿 '}叶面微肥缺素矫正处方（{zone['name']}）"
        summary = (
            f"多图/土壤鉴别提示生理性缺素为主（不施杀菌剂），针对 {zone['area_mu']} 亩「{zone['soil_type']}」："
            f"推荐 {foliar_summary}，兑水 {soil_audit['foliar_water_liters']} L。"
        )
        preview = {
            "kind": "joint_prescription",
            "mode": "foliar_only",
            "zone_name": zone["name"],
            "disease": "生理性缺素（不施杀菌剂）",
            "severity_level": 0,
            "grade_label": "0级-仅缺素矫正",
            "parcel_disease_index": round(parcel_di, 1),
            "photo_count": photo_count,
            "area_mu": zone["area_mu"],
            "flight_grade": fl.get("grade", "-"),
            "recommended_pesticide": "不施杀菌剂（省药防抗性）",
            "est_water_liters": soil_audit["foliar_water_liters"],
            "foliar_items": foliar_plan,
            "tank_mix_guidance": soil_audit["tank_mix_guidance"],
        }
    else:
        comp = tool_check_spray_compliance(
            db,
            app,
            {"zone_id": zone["id"], "disease_label": disease_label, "severity_level": sev},
        )
        if not comp.get("compliant_for_uav_spray"):
            blocked = True
            safety_notes.extend(comp.get("safety_blocks") or ["未通过施药安全硬阈值校验"])
            safety_notes.append(
                "安全护栏已阻断联合处方无人机喷洒：建议延后至低风/低温窗口或改地面点喷。"
            )
        else:
            safety_notes.append(
                f"已通过安全校验：适飞 {comp['flight_grade']} 级，气温/风速/MoA 抗性轮换均合规。"
            )
            if foliar_plan:
                safety_notes.append(soil_audit["tank_mix_guidance"])
        top_pest = (comp.get("recommended_pesticides") or [{}])[0]
        has_foliar = len(foliar_plan) > 0
        title = (
            f"{'⛔ 安全拦截 · ' if blocked else ('🧪 ' if has_foliar else '💊 ')}"
            f"{'杀菌剂 + 叶面微肥联合处方' if has_foliar else '多图会诊分级配药处方'}（{zone['name']}）"
        )
        summary = (
            f"综合 {max(1, photo_count)} 份样本会诊「{disease_label} · {comp['grade_label']}」（DI={parcel_di:.1f}），"
            f"面积 {zone['area_mu']} 亩：杀菌剂拟选 {top_pest.get('name', '合规优选药剂')}"
            f"（{top_pest.get('est_concentrate_ml', '-')} mL / 兑水 {top_pest.get('est_water_liters', '-')} L）；"
            f"土壤协同：{foliar_summary}。"
        )
        preview = {
            "kind": "joint_prescription",
            "mode": "joint_fungicide_foliar" if has_foliar else "fungicide_only",
            "zone_name": zone["name"],
            "disease": disease_label,
            "severity_level": sev,
            "grade_label": comp["grade_label"],
            "parcel_disease_index": round(parcel_di, 1),
            "photo_count": photo_count,
            "area_mu": zone["area_mu"],
            "flight_grade": comp["flight_grade"],
            "recommended_pesticide": top_pest.get("name"),
            "est_concentrate_ml": top_pest.get("est_concentrate_ml"),
            "est_water_liters": top_pest.get("est_water_liters"),
            "foliar_items": foliar_plan,
            "tank_mix_guidance": soil_audit["tank_mix_guidance"],
        }

    return {
        "title": title,
        "summary": summary,
        "args": clean_args,
        "preview": preview,
        "safety_notes": safety_notes,
        "blocked": blocked,
    }


def _propose_batch_flight_dispatch(db, app, clean_args: dict[str, Any]) -> dict[str, Any]:
    plan = clean_args.get("schedule_snapshot")
    if not isinstance(plan, dict) or "scheduled_sorties" not in plan:
        plan = plan_multi_zone_flight_schedule(db, app, clean_args)
    if plan.get("error"):
        return {"error": plan["error"]}
    sorties = plan.get("scheduled_sorties") or []
    deferred = plan.get("deferred_zones") or []
    normalized_args = {
        "mission_type": plan["mission_type"],
        "horizon_hours": plan["horizon_hours"],
        "drone_count": plan["drone_count"],
        "sorties": sorties,
        "deferred_zones": deferred,
    }
    safety_notes: list[str] = []
    blocked = False
    if not sorties:
        blocked = True
        safety_notes.append(
            f"未来 {plan['horizon_hours']} 小时内所有 {plan['total_zones']} 个监测区均触及气象红线，无可安全起飞窗口，已拦截批量排班。"
        )
        for dz in deferred[:3]:
            safety_notes.append(f"{dz['zone_name']}：{'；'.join(dz.get('blocking_reasons') or [])}")
        title = f"⛔ 气象拦截 · {plan['horizon_hours']}h 联防排班单（0 航次可飞）"
        summary = (
            f"全部 {plan['total_zones']} 个监测区均被未来气象硬阈值拦截，建议等待天气转好后重算。"
        )
    else:
        safety_notes.append(
            f"全部 {len(sorties)} 个排班航次均通过物理风速/阵风/降水/昼间安全硬阈值校验，且已预留 15 分钟换电与补液缓冲。"
        )
        if plan.get("conflict_resolutions"):
            safety_notes.extend(plan["conflict_resolutions"][:2])
        if deferred:
            safety_notes.append(
                f"另有 {len(deferred)} 个监测区因气象窗口不足已自动延后："
                + "、".join(d["zone_name"] for d in deferred)
            )
        title = f"🚁 批量联防排班审批（{len(sorties)} 航次 · {plan['total_area_mu']} 亩 · {plan['mission_label']}）"
        sortie_brief = " → ".join(
            f"{s['uav_id']} {s['window_label']} {s['zone_name']}" for s in sorties[:4]
        )
        summary = (
            f"未来 {plan['horizon_hours']}h 共规划 {len(sorties)} 个无冲突航次（总面积 {plan['total_area_mu']} 亩，"
            f"约 {plan['total_flight_minutes']} 分钟，需电池 {plan['total_battery_packs']} 组"
            + (
                f"，补液 {plan['total_tank_refills']} 次/{plan['total_water_liters']} L"
                if plan["mission_type"] == "spray"
                else ""
            )
            + f"）：{sortie_brief}。"
        )
    preview = {
        "kind": "batch_flight_dispatch",
        "mission_type": plan["mission_type"],
        "mission_label": plan["mission_label"],
        "horizon_hours": plan["horizon_hours"],
        "scheduled_count": len(sorties),
        "deferred_count": len(deferred),
        "total_area_mu": plan["total_area_mu"],
        "total_flight_minutes": plan["total_flight_minutes"],
        "total_battery_packs": plan["total_battery_packs"],
        "total_tank_refills": plan["total_tank_refills"],
        "total_water_liters": plan["total_water_liters"],
        "sorties": [
            {
                "sortie_no": s["sortie_no"],
                "uav_id": s["uav_id"],
                "zone_id": s["zone_id"],
                "zone_name": s["zone_name"],
                "window_label": s["window_label"],
                "area_mu": s["area_mu"],
                "window_score": s["window_score"],
                "battery_packs": s["battery_packs"],
                "tank_refills": s["tank_refills"],
            }
            for s in sorties
        ],
    }
    return {
        "title": title,
        "summary": summary,
        "args": normalized_args,
        "preview": preview,
        "safety_notes": safety_notes,
        "blocked": blocked,
    }


_PROPOSAL_BUILDERS = {
    "propose_prescription_order": _propose_prescription_order,
    "propose_followup_schedule": _propose_followup_schedule,
    "propose_switch_camera_model": _propose_switch_camera_model,
    "propose_export_pdf_report": _propose_export_pdf_report,
    "propose_joint_prescription_order": _propose_joint_prescription_order,
    "propose_batch_flight_dispatch": _propose_batch_flight_dispatch,
}


# ---- Per-Tool Confirmed Executors ----


def _execute_prescription_order(
    db, _app, args: dict[str, Any], _username: str
) -> tuple[dict[str, Any], str]:
    rx = generate_prescription(
        db,
        int(args["severity_report_id"]),
        force_rotate_moa=bool(args.get("force_rotate_moa", False)),
    )
    return (
        {
            "prescription_id": rx["id"],
            "zone_id": rx["zone_id"],
            "concentrate_ml": rx["concentrate_ml"],
            "water_liters": rx["water_liters"],
            "dilution_ratio": rx["dilution_ratio"],
            "approval_status": rx["approval_status"],
            "pdf_url": f"/api/prescriptions/{rx['id']}/report.pdf",
        },
        "closedloop",
    )


def _execute_followup_schedule(
    db, _app, args: dict[str, Any], _username: str
) -> tuple[dict[str, Any], str]:
    zone_id = args["zone_id"]
    delay_h = int(args.get("delay_hours") or 168)
    due_at = (datetime.now(TZ) + timedelta(hours=delay_h)).isoformat(timespec="seconds")
    mission = db.execute(
        "SELECT id FROM spray_missions WHERE zone_id=? ORDER BY id DESC LIMIT 1", (zone_id,)
    ).fetchone()
    if not mission:
        mission = db.execute("SELECT id FROM spray_missions ORDER BY id DESC LIMIT 1").fetchone()
    if mission:
        cur = db.execute(
            """INSERT INTO followup_schedules(spray_mission_id, zone_id, delay_hours, due_at, status, created_at)
               VALUES (?, ?, ?, ?, 'scheduled', ?)""",
            (mission["id"], zone_id, delay_h, due_at, now_iso()),
        )
        return (
            {
                "followup_id": cur.lastrowid,
                "zone_id": zone_id,
                "delay_hours": delay_h,
                "due_at": due_at,
                "status": "scheduled",
            },
            "closedloop",
        )
    cur = db.execute(
        "INSERT INTO events(kind, detail, created_at) VALUES ('agent_followup_scheduled', ?, ?)",
        (f"Agent 排程监测区 {zone_id} 复检（{delay_h}h 后，截止 {due_at}）", now_iso()),
    )
    return (
        {
            "event_id": cur.lastrowid,
            "zone_id": zone_id,
            "delay_hours": delay_h,
            "due_at": due_at,
            "status": "scheduled_event",
        },
        "closedloop",
    )


def _execute_switch_camera_model(
    _db, app, args: dict[str, Any], _username: str
) -> tuple[dict[str, Any], str]:
    cam_mgr = app.config.get("CAMERA_MANAGER")
    mid = args["model_id"]
    if cam_mgr is not None:
        cam_mgr.update_options(model_id=mid)
        return (
            {
                "model_id": mid,
                "camera_running": bool(cam_mgr.status().get("running")),
                "applied": True,
            },
            "capture",
        )
    return (
        {
            "model_id": mid,
            "camera_running": False,
            "applied": False,
            "note": "摄像头服务尚未启动，启动后可在图传页选择该模型",
        },
        "capture",
    )


def _execute_export_pdf_report(
    _db, _app, args: dict[str, Any], _username: str
) -> tuple[dict[str, Any], str]:
    rx_id = int(args["prescription_id"])
    pdf_url = f"/api/prescriptions/{rx_id}/report.pdf?include_agent=1"
    if args.get("agent_summary"):
        pdf_url += "&agent_summary=" + quote(str(args["agent_summary"])[:480])
    return (
        {
            "prescription_id": rx_id,
            "pdf_url": pdf_url,
            "ready": True,
            "includes_agent_summary": True,
        },
        "closedloop",
    )


def _execute_joint_prescription_order(
    db, _app, args: dict[str, Any], _username: str
) -> tuple[dict[str, Any], str]:
    zone_id = args["zone_id"]
    zone = db.execute("SELECT * FROM sensor_zones WHERE id=?", (zone_id,)).fetchone()
    if not zone:
        raise ValueError(f"目标监测区 {zone_id} 不存在")
    foliar_plan = args.get("foliar_plan") or []
    soil_meta = args.get("soil_audit") or {}
    if args.get("foliar_only"):
        foliar_txt = " + ".join(
            f"{f['product'].split('（')[0]} {f['total_amount']}{f['unit']}" for f in foliar_plan
        )
        cur = db.execute(
            "INSERT INTO events(kind, detail, created_at) VALUES ('agent_foliar_prescription', ?, ?)",
            (
                f"Agent 缺素矫正叶面微肥处方（{zone['name']} · {zone['area_mu']} 亩）：{foliar_txt}；"
                f"兑水 {soil_meta.get('foliar_water_liters', round(float(zone['area_mu']) * 2.0, 1))} L（不施杀菌剂）",
                now_iso(),
            ),
        )
        return (
            {
                "mode": "foliar_only",
                "event_id": cur.lastrowid,
                "zone_id": zone_id,
                "foliar_plan": foliar_plan,
                "water_liters": soil_meta.get("foliar_water_liters", 0.0),
            },
            "closedloop",
        )

    rep_id = args.get("severity_report_id")
    if not rep_id:
        now_str = now_iso()
        t_cur = db.execute(
            """INSERT INTO tasks(name, channel, source, import_type, crop, auto_analyze, created_at)
               VALUES (?, 'agent', 'agent_consult', 'multi_photo', ?, 0, ?)""",
            (
                f"AI 多图会诊 · {zone['name']} ({args.get('photo_count', 1)}图)",
                zone["crop"],
                now_str,
            ),
        )
        task_id = t_cur.lastrowid
        sev_lvl = max(1, min(4, int(args.get("severity_level") or 2)))
        di_val = float(args.get("disease_index") or sev_lvl * 25.0)
        model_row = db.execute(
            "SELECT model_id FROM registered_models WHERE enabled=1 ORDER BY is_builtin DESC LIMIT 1"
        ).fetchone()
        rep_cur = db.execute(
            """INSERT INTO severity_reports(
                 task_id, zone_id, photo_id, model_id, primary_target,
                 lesion_area_ratio, detection_count, severity_level,
                 disease_index, grade_label, created_at
               ) VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                task_id,
                zone_id,
                model_row["model_id"] if model_row else None,
                str(args.get("disease_label") or "田间病害"),
                round(min(0.95, di_val / 100.0), 4),
                max(1, int(args.get("photo_count") or 1)),
                sev_lvl,
                round(di_val, 1),
                grade_label(sev_lvl),
                now_str,
            ),
        )
        rep_id = rep_cur.lastrowid

    rx = generate_prescription(
        db,
        int(rep_id),
        force_rotate_moa=bool(args.get("force_rotate_moa", False)),
    )
    basis = safe_json(rx["decision_basis"], {})
    basis["joint_consultation"] = {
        "photo_count": int(args.get("photo_count") or 1),
        "parcel_disease_index": args.get("disease_index"),
        "foliar_plan": foliar_plan,
        "soil_deficiencies": soil_meta.get("deficiencies") or [],
        "tank_mix_guidance": soil_meta.get("tank_mix_guidance") or "",
    }
    if foliar_plan:
        foliar_txt = " + ".join(
            f"{f['product'].split('（')[0]} {f['total_amount']}{f['unit']}" for f in foliar_plan
        )
        notes = list(basis.get("notes") or [])
        notes.append(
            f"AI 多图+土壤联合处方协同叶面肥：{foliar_txt}（{soil_meta.get('tank_mix_guidance', '')}）"
        )
        basis["notes"] = notes
    db.execute(
        "UPDATE prescriptions SET decision_basis=? WHERE id=?",
        (json.dumps(basis, ensure_ascii=False), rx["id"]),
    )
    return (
        {
            "mode": "joint_fungicide_foliar" if foliar_plan else "fungicide_only",
            "prescription_id": rx["id"],
            "severity_report_id": int(rep_id),
            "zone_id": rx["zone_id"],
            "concentrate_ml": rx["concentrate_ml"],
            "water_liters": rx["water_liters"],
            "dilution_ratio": rx["dilution_ratio"],
            "foliar_plan": foliar_plan,
            "pdf_url": f"/api/prescriptions/{rx['id']}/report.pdf?include_agent=1",
        },
        "closedloop",
    )


def _execute_batch_flight_dispatch(
    db, _app, args: dict[str, Any], username: str
) -> tuple[dict[str, Any], str]:
    sorties = args.get("sorties") or []
    mission_type = str(args.get("mission_type") or "spray")
    created_dispatches: list[dict[str, Any]] = []
    now_str = now_iso()
    for s in sorties:
        zid = s["zone_id"]
        a_row = db.execute(
            "SELECT id FROM flight_assessments WHERE zone_id=? ORDER BY id DESC LIMIT 1",
            (zid,),
        ).fetchone()
        assessment_id = a_row["id"] if a_row else None
        reason_txt = (
            f"[{s['uav_id']}] 48h 协同窗口 {s['window_label']}（评分 {s['window_score']}）· "
            f"电池 {s['battery_packs']} 组"
            + (
                f" · 补液 {s['tank_refills']} 次/{s.get('water_liters', 0)} L"
                if mission_type == "spray"
                else ""
            )
        )
        cur = db.execute(
            """INSERT INTO flight_dispatches(
                 zone_id, assessment_id, mission_type, trigger_mode,
                 interval_check_passed, hours_since_last, required_interval_hours,
                 status, operator, reason, created_at
               ) VALUES (?, ?, ?, 'agent_fleet_plan', 1, NULL, 48, 'scheduled', ?, ?, ?)""",
            (zid, assessment_id, mission_type, username, reason_txt, now_str),
        )
        created_dispatches.append(
            {
                "dispatch_id": cur.lastrowid,
                "uav_id": s["uav_id"],
                "zone_id": zid,
                "zone_name": s["zone_name"],
                "window_label": s["window_label"],
            }
        )
    return (
        {
            "dispatched_count": len(created_dispatches),
            "dispatches": created_dispatches,
            "deferred_count": len(args.get("deferred_zones") or []),
            "mission_type": mission_type,
        },
        "cockpit",
    )


_ACTION_EXECUTORS = {
    "propose_prescription_order": _execute_prescription_order,
    "propose_followup_schedule": _execute_followup_schedule,
    "propose_switch_camera_model": _execute_switch_camera_model,
    "propose_export_pdf_report": _execute_export_pdf_report,
    "propose_joint_prescription_order": _execute_joint_prescription_order,
    "propose_batch_flight_dispatch": _execute_batch_flight_dispatch,
}


# ---- Public HITL Entrypoints ----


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
    builder = _PROPOSAL_BUILDERS.get(tool_name)
    if not spec or spec["access"] != "write_hitl" or builder is None:
        return {"error": f"不支持的审批动作：{tool_name}"}

    built = builder(db, app, dict(args or {}))
    if built.get("error"):
        return {"error": built["error"]}

    action_id = f"act_{uuid4().hex[:12]}"
    blocked = bool(built.get("blocked", False))
    clean_args = built["args"]
    preview = built["preview"]
    safety_notes = built["safety_notes"]
    title = built["title"]
    summary = built["summary"]

    now = now_iso()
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
    executor = _ACTION_EXECUTORS.get(tool_name)
    if not spec or executor is None:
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

    args = safe_json(action_row["args_json"], {})
    result, refresh_hint = executor(db, app, args, username)

    now = now_iso()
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
