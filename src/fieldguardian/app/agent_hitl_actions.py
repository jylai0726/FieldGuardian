"""HITL write-action proposal builders and RBAC-guarded executors for FieldGuardian Agent."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import quote
from uuid import uuid4

from fieldguardian.app.agent_extensions import (
    analyze_soil_profile,
    plan_multi_zone_flight_schedule,
    revalidate_flight_plan,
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

EXTERNAL_EFFECT_TOOLS = {
    "propose_export_pdf_report": "export_pdf",
    "propose_switch_camera_model": "camera_switch",
}


class ActionConflictError(Exception):
    """Raised when HITL confirm/reject hits revalidation diff, expiry, or concurrent state change (HTTP 409)."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "action_conflict",
        diff: dict[str, Any] | None = None,
        action_id: str | None = None,
    ):
        super().__init__(message)
        self.message = message
        self.code = code
        self.diff = diff
        self.action_id = action_id


def _row_get(row: Any, key: str, default: Any = None) -> Any:
    if row is None:
        return default
    try:
        val = row[key]
        return default if val is None else val
    except (KeyError, IndexError, TypeError):
        return default


def _parse_iso(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=TZ)
        return dt
    except ValueError:
        return None


def _compute_dedupe_key(
    turn_id: str | None, tool_name: str, clean_args: dict[str, Any]
) -> str | None:
    """Stable per-turn fingerprint for (turn_id, tool_name, business object, normalized params)."""
    if not turn_id:
        return None
    norm: dict[str, Any] = {}
    for k in sorted(clean_args.keys()):
        if k in ("schedule_snapshot", "plan_id", "plan_version", "expires_at", "soil_audit"):
            continue
        v = clean_args[k]
        if k == "sorties" and isinstance(v, list):
            norm[k] = [
                (s.get("zone_id"), s.get("uav_id"), s.get("start_at"), s.get("end_at"))
                for s in v
                if isinstance(s, dict)
            ]
        elif k == "deferred_zones" and isinstance(v, list):
            norm[k] = [d.get("zone_id") for d in v if isinstance(d, dict)]
        else:
            norm[k] = v
    raw = json.dumps(
        {"turn_id": turn_id, "tool": tool_name, "args": norm},
        ensure_ascii=False,
        sort_keys=True,
        default=str,
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def persist_flight_plan(
    db,
    plan: dict[str, Any],
    *,
    session_id: str | None,
    username: str,
    version: int = 1,
) -> tuple[str, int, str]:
    """Persist a versioned multi-zone schedule plan server-side and return (plan_id, version, expires_at)."""
    plan_id = f"plan_{uuid4().hex[:12]}"
    created_at = str(plan.get("generated_at") or now_iso())
    expires_at = str(
        plan.get("expires_at")
        or (datetime.now(TZ) + timedelta(minutes=30)).isoformat(timespec="seconds")
    )
    stamped_plan = dict(plan)
    stamped_plan["plan_id"] = plan_id
    stamped_plan["approval_version"] = version
    stamped_plan["expires_at"] = expires_at
    for s in stamped_plan.get("scheduled_sorties") or []:
        s["approval_version"] = version
        s.setdefault("expires_at", expires_at)

    is_draft = 1 if stamped_plan.get("is_draft_only") else 0
    status = "draft" if is_draft else "pending_approval"
    db.execute(
        """INSERT INTO agent_flight_plans(
             id, version, session_id, mission_type, horizon_hours, drone_count,
             is_draft_only, missing_evidence_json, plan_json, status,
             created_by, created_at, expires_at
           ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            plan_id,
            version,
            session_id,
            str(stamped_plan.get("mission_type") or "spray"),
            int(stamped_plan.get("horizon_hours") or 48),
            int(stamped_plan.get("drone_count") or 1),
            is_draft,
            json.dumps(stamped_plan.get("missing_evidence") or [], ensure_ascii=False),
            json.dumps(stamped_plan, ensure_ascii=False),
            status,
            username,
            created_at,
            expires_at,
        ),
    )
    return plan_id, version, expires_at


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


def _propose_batch_flight_dispatch(
    db, app, clean_args: dict[str, Any], *, session_id: str | None = None, username: str = "system"
) -> dict[str, Any]:
    plan = clean_args.get("schedule_snapshot")
    if not isinstance(plan, dict) or "scheduled_sorties" not in plan:
        plan = plan_multi_zone_flight_schedule(db, app, clean_args)
    if plan.get("error"):
        return {"error": plan["error"]}
    sorties = plan.get("scheduled_sorties") or []
    deferred = plan.get("deferred_zones") or []
    zone_sources = plan.get("zone_forecast_sources") or []
    missing_evidence = plan.get("missing_evidence") or []
    is_draft_only = bool(plan.get("is_draft_only", False))
    has_offline = bool(plan.get("has_offline_sorties", False))

    plan_id, plan_version, expires_at = persist_flight_plan(
        db, plan, session_id=session_id, username=username, version=1
    )
    normalized_args = {
        "plan_id": plan_id,
        "plan_version": plan_version,
        "expires_at": expires_at,
        "mission_type": plan["mission_type"],
        "horizon_hours": plan["horizon_hours"],
        "drone_count": plan["drone_count"],
        "is_draft_only": is_draft_only,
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
    elif is_draft_only or has_offline:
        blocked = True
        safety_notes.append(
            "离线推演草案拦截：部分或全部航次缺少实测 48h 气象预报依据，当前仅保留排班草案，禁止直接落库正式派单。"
        )
        for me in missing_evidence[:4]:
            safety_notes.append(f"缺失依据：{me}")
        title = (
            f"📝 离线草案（不可直接派单）· {plan['horizon_hours']}h 联防排班（{len(sorties)} 航次）"
        )
        summary = (
            f"计划 {plan_id} (v{plan_version}) 基于离线传感昼夜推演生成 {len(sorties)} 个草案航次，"
            "请接入实时气象预报并重新规划后再审批下发。"
        )
    else:
        safety_notes.append(
            f"计划 {plan_id} (v{plan_version}，有效期至 {expires_at[:16].replace('T', ' ')})："
            f"全部 {len(sorties)} 个航次均基于实测预报通过物理安全硬阈值校验，确认时将二次复核实时气象与排班冲突。"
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
        "plan_id": plan_id,
        "plan_version": plan_version,
        "expires_at": expires_at,
        "is_draft_only": is_draft_only or has_offline,
        "missing_evidence": missing_evidence,
        "zone_forecast_sources": zone_sources,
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
                "start_at": s.get("start_at"),
                "end_at": s.get("end_at"),
                "window_label": s["window_label"],
                "area_mu": s["area_mu"],
                "window_score": s["window_score"],
                "forecast_source": s.get("forecast_source"),
                "forecast_source_label": s.get("forecast_source_label"),
                "forecast_generated_at": s.get("forecast_generated_at"),
                "sensor_reading_id": s.get("sensor_reading_id"),
                "approval_version": plan_version,
                "expires_at": s.get("expires_at") or expires_at,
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
        "plan_id": plan_id,
        "plan_version": plan_version,
        "expires_at": expires_at,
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


def _insert_single_sortie_dispatch(
    db,
    s: dict[str, Any],
    *,
    mission_type: str,
    username: str,
    plan_id: str | None,
    plan_version: int,
    now_str: str,
) -> dict[str, Any]:
    """Insert one scheduled sortie row (factored cleanly for transactional testing & atomic rollback)."""
    zid = s["zone_id"]
    a_row = db.execute(
        "SELECT id FROM flight_assessments WHERE zone_id=? ORDER BY id DESC LIMIT 1",
        (zid,),
    ).fetchone()
    assessment_id = a_row["id"] if a_row else None
    req_interval = float(s.get("required_interval_hours") or 48)
    reason_txt = (
        f"[{s['uav_id']}] 48h 协同窗口 {s['window_label']}（评分 {s['window_score']} · "
        f"{s.get('forecast_source_label') or s.get('forecast_source') or '实测预报'}）· "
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
             status, operator, reason, created_at,
             plan_id, plan_version, planned_start_at, planned_end_at, uav_id,
             forecast_source, execution_stage
           ) VALUES (?, ?, ?, 'agent_fleet_plan', 1, NULL, ?, 'scheduled', ?, ?, ?, ?, ?, ?, ?, ?, ?, 'scheduled')""",
        (
            zid,
            assessment_id,
            mission_type,
            req_interval,
            username,
            reason_txt,
            now_str,
            plan_id,
            plan_version,
            s.get("start_at"),
            s.get("end_at"),
            s.get("uav_id"),
            s.get("forecast_source"),
        ),
    )
    return {
        "dispatch_id": cur.lastrowid,
        "uav_id": s["uav_id"],
        "zone_id": zid,
        "zone_name": s["zone_name"],
        "window_label": s["window_label"],
        "planned_start_at": s.get("start_at"),
        "planned_end_at": s.get("end_at"),
        "forecast_source": s.get("forecast_source"),
        "execution_stage": "scheduled",
    }


def _execute_batch_flight_dispatch(
    db, _app, args: dict[str, Any], username: str
) -> tuple[dict[str, Any], str]:
    sorties = args.get("sorties") or []
    mission_type = str(args.get("mission_type") or "spray")
    plan_id = args.get("plan_id")
    plan_version = int(args.get("plan_version") or 1)
    created_dispatches: list[dict[str, Any]] = []
    now_str = now_iso()

    # In-lock duplicate check to prevent concurrent overlapping plans
    if plan_id:
        existing_same_plan = db.execute(
            "SELECT COUNT(*) c FROM flight_dispatches WHERE plan_id=?", (plan_id,)
        ).fetchone()["c"]
        if existing_same_plan:
            raise ActionConflictError(
                f"计划 {plan_id} 已写入派单记录，请勿重复下发",
                code="duplicate_plan",
            )

    for s in sorties:
        zid = s["zone_id"]
        st_dt = _parse_iso(s.get("start_at"))
        en_dt = _parse_iso(s.get("end_at"))
        if st_dt and en_dt:
            ov_rows = db.execute(
                """SELECT id, planned_start_at, planned_end_at FROM flight_dispatches
                   WHERE status IN ('scheduled', 'dispatched')
                     AND (zone_id=? OR (uav_id IS NOT NULL AND uav_id=?))
                     AND planned_start_at IS NOT NULL AND planned_end_at IS NOT NULL""",
                (zid, s.get("uav_id") or ""),
            ).fetchall()
            for ov in ov_rows:
                ov_s = _parse_iso(ov["planned_start_at"])
                ov_e = _parse_iso(ov["planned_end_at"])
                if ov_s and ov_e and not (en_dt <= ov_s or st_dt >= ov_e):
                    raise ActionConflictError(
                        f"监测区 {s.get('zone_name', zid)} 与既有排班 #{ov['id']} 冲突，已中止整批写入",
                        code="duplicate_schedule",
                    )

        created_dispatches.append(
            _insert_single_sortie_dispatch(
                db,
                s,
                mission_type=mission_type,
                username=username,
                plan_id=plan_id,
                plan_version=plan_version,
                now_str=now_str,
            )
        )

    return (
        {
            "plan_id": plan_id,
            "plan_version": plan_version,
            "dispatched_count": len(created_dispatches),
            "dispatches": created_dispatches,
            "deferred_count": len(args.get("deferred_zones") or []),
            "mission_type": mission_type,
            "execution_stage": "scheduled",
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


# ---- Pre-Confirm Revalidation Hooks (run BEFORE acquiring DB write lock) ----


def _revalidate_action_before_confirm(
    db,
    app,
    action_row,
    args: dict[str, Any],
    *,
    now_dt: datetime | None = None,
) -> dict[str, Any]:
    """Revalidate weather, expiry, plan version, and business constraints prior to write lock."""
    now = now_dt or datetime.now(TZ)
    tool_name = action_row["tool_name"]
    expires_at = _row_get(action_row, "expires_at")
    exp_dt = _parse_iso(expires_at)

    if tool_name == "propose_batch_flight_dispatch":
        plan_id = _row_get(action_row, "plan_id") or args.get("plan_id")
        action_ver = int(_row_get(action_row, "plan_version") or args.get("plan_version") or 1)
        plan_dict = {
            "mission_type": args.get("mission_type", "spray"),
            "horizon_hours": args.get("horizon_hours", 48),
            "is_draft_only": args.get("is_draft_only", False),
            "expires_at": expires_at or args.get("expires_at"),
            "scheduled_sorties": args.get("sorties") or [],
        }
        if plan_id:
            plan_row = db.execute(
                "SELECT * FROM agent_flight_plans WHERE id=?", (plan_id,)
            ).fetchone()
            if not plan_row:
                return {
                    "valid": False,
                    "requires_reapproval": True,
                    "reasons": [f"引用的排班计划 {plan_id} 不存在"],
                    "changes": [],
                    "revalidated_at": now.isoformat(timespec="seconds"),
                }
            if int(plan_row["version"]) != action_ver:
                return {
                    "valid": False,
                    "requires_reapproval": True,
                    "reasons": [
                        f"排班计划版本已变更（审批卡 v{action_ver} ≠ 当前计划 v{plan_row['version']}），请重新确认"
                    ],
                    "changes": [
                        {
                            "zone_id": "*",
                            "zone_name": "全局计划",
                            "kind": "version_mismatch",
                            "field": "plan_version",
                            "before": action_ver,
                            "after": int(plan_row["version"]),
                            "reason": "服务端计划版本已更新",
                        }
                    ],
                    "revalidated_at": now.isoformat(timespec="seconds"),
                }
            plan_dict = safe_json(plan_row["plan_json"], plan_dict)
            expires_at = expires_at or plan_row["expires_at"]
        return revalidate_flight_plan(
            db,
            app,
            plan_dict,
            plan_id=plan_id,
            plan_version=action_ver,
            expires_at=expires_at,
            now_dt=now,
        )

    reasons: list[str] = []
    changes: list[dict[str, Any]] = []
    if exp_dt is not None and now > exp_dt:
        reasons.append(f"审批卡片已过期（截止 {expires_at}），请重新生成审批建议")
        changes.append(
            {
                "zone_id": args.get("zone_id") or "*",
                "zone_name": "审批有效期",
                "kind": "expired",
                "field": "expires_at",
                "before": expires_at,
                "after": now.isoformat(timespec="seconds"),
                "reason": "超出审批有效期",
            }
        )

    if tool_name in ("propose_prescription_order", "propose_joint_prescription_order"):
        zid = args.get("zone_id")
        if zid:
            zone = db.execute(
                "SELECT * FROM sensor_zones WHERE id=? AND enabled=1", (zid,)
            ).fetchone()
            if not zone:
                reasons.append(f"目标监测区 {zid} 不存在或已停用")
            elif args.get("foliar_only"):
                fl = tool_assess_zone_flight_safety(
                    db, app, {"zone_id": zid, "mission_type": "spray"}
                )
                if not fl.get("hard_gate_passed"):
                    blocks = fl.get("hard_gate_reasons") or ["当前气象未通过喷洒硬阈值"]
                    reasons.append(f"审批复核发现气象已变化：{'；'.join(blocks)}")
                    changes.append(
                        {
                            "zone_id": zid,
                            "zone_name": zone["name"],
                            "kind": "weather_changed",
                            "field": "flight_hard_gate",
                            "before": "通过",
                            "after": "；".join(blocks),
                            "reason": "最新气象已不满足无人机叶面喷施条件",
                        }
                    )
            else:
                comp = tool_check_spray_compliance(
                    db,
                    app,
                    {
                        "zone_id": zid,
                        "disease_label": args.get("disease_label") or "",
                        "severity_level": args.get("severity_level"),
                    },
                )
                if not comp.get("compliant_for_uav_spray"):
                    blocks = comp.get("safety_blocks") or ["施药合规复核未通过"]
                    reasons.append(f"审批复核发现施药依据已变化：{'；'.join(blocks)}")
                    changes.append(
                        {
                            "zone_id": zid,
                            "zone_name": zone["name"],
                            "kind": "compliance_changed",
                            "field": "spray_compliance",
                            "before": "合规可喷洒",
                            "after": "；".join(blocks),
                            "reason": "最新气象或安全条件已不满足施药要求",
                        }
                    )

    if tool_name == "propose_switch_camera_model":
        mid = args.get("model_id")
        if not db.execute(
            "SELECT 1 FROM registered_models WHERE model_id=? AND enabled=1", (mid,)
        ).fetchone():
            reasons.append(f"目标模型 {mid} 已被停用或卸载")

    return {
        "valid": len(reasons) == 0,
        "requires_reapproval": len(reasons) > 0,
        "reasons": reasons,
        "changes": changes,
        "revalidated_at": now.isoformat(timespec="seconds"),
    }


def _record_external_effect(
    db,
    *,
    action_id: str,
    tool_name: str,
    effect_kind: str,
    status: str,
    payload: dict[str, Any],
    operator: str,
    exec_id: str | None = None,
) -> str:
    now = now_iso()
    if exec_id is None:
        exec_id = f"exec_{uuid4().hex[:12]}"
        db.execute(
            """INSERT INTO agent_action_executions(
                 id, action_id, tool_name, effect_kind, status, payload_json, operator, created_at, finished_at
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                exec_id,
                action_id,
                tool_name,
                effect_kind,
                status,
                json.dumps(payload, ensure_ascii=False),
                operator,
                now,
                now if status in ("succeeded", "failed") else None,
            ),
        )
    else:
        db.execute(
            "UPDATE agent_action_executions SET status=?, payload_json=?, finished_at=? WHERE id=?",
            (status, json.dumps(payload, ensure_ascii=False), now, exec_id),
        )
    return exec_id


# ---- Public HITL Entrypoints ----


def create_hitl_action(
    db,
    app,
    *,
    session_id: str,
    username: str,
    tool_name: str,
    args: dict[str, Any],
    turn_id: str | None = None,
) -> dict[str, Any]:
    """Validate parameters & safety guardrails, deduplicate per turn, and persist a HITL approval card."""
    spec = TOOL_MAP.get(tool_name)
    builder = _PROPOSAL_BUILDERS.get(tool_name)
    if not spec or spec["access"] != "write_hitl" or builder is None:
        return {"error": f"不支持的审批动作：{tool_name}"}

    if tool_name == "propose_batch_flight_dispatch":
        built = _propose_batch_flight_dispatch(
            db, app, dict(args or {}), session_id=session_id, username=username
        )
    else:
        built = builder(db, app, dict(args or {}))
    if built.get("error"):
        return {"error": built["error"]}

    clean_args = built["args"]
    dedupe_key = _compute_dedupe_key(turn_id, tool_name, clean_args)
    if turn_id and dedupe_key:
        existing = db.execute(
            "SELECT * FROM agent_pending_actions WHERE turn_id=? AND dedupe_key=? ORDER BY created_at DESC LIMIT 1",
            (turn_id, dedupe_key),
        ).fetchone()
        if existing:
            return {
                "action_id": existing["id"],
                "turn_id": existing["turn_id"],
                "tool_name": existing["tool_name"],
                "title": existing["title"],
                "summary": existing["summary"],
                "args": safe_json(existing["args_json"], {}),
                "preview": safe_json(existing["preview_json"], {}),
                "safety_notes": safe_json(existing["safety_notes_json"], []),
                "blocked_by_safety": bool(existing["blocked_by_safety"]),
                "status": existing["status"],
                "plan_id": existing["plan_id"],
                "plan_version": existing["plan_version"],
                "expires_at": existing["expires_at"],
                "created_at": existing["created_at"],
                "reused": True,
            }

    action_id = f"act_{uuid4().hex[:12]}"
    blocked = bool(built.get("blocked", False))
    preview = built["preview"]
    safety_notes = built["safety_notes"]
    title = built["title"]
    summary = built["summary"]
    plan_id = built.get("plan_id")
    plan_version = int(built.get("plan_version") or 1)
    now_dt = datetime.now(TZ)
    now = now_dt.isoformat(timespec="seconds")
    expires_at = str(
        built.get("expires_at") or (now_dt + timedelta(hours=2)).isoformat(timespec="seconds")
    )
    status = "blocked" if blocked else "pending"
    db.execute(
        """INSERT INTO agent_pending_actions(
             id, session_id, tool_name, title, summary, args_json, preview_json,
             safety_notes_json, blocked_by_safety, status, created_by, created_at,
             turn_id, dedupe_key, plan_id, plan_version, expires_at, execution_status
           ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'idle')""",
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
            turn_id,
            dedupe_key,
            plan_id,
            plan_version,
            expires_at,
        ),
    )
    return {
        "action_id": action_id,
        "turn_id": turn_id,
        "tool_name": tool_name,
        "title": title,
        "summary": summary,
        "args": clean_args,
        "preview": preview,
        "safety_notes": safety_notes,
        "blocked_by_safety": blocked,
        "status": status,
        "plan_id": plan_id,
        "plan_version": plan_version,
        "expires_at": expires_at,
        "created_at": now,
        "reused": False,
    }


def _idempotent_replay_payload(row) -> dict[str, Any]:
    tool_name = row["tool_name"]
    refresh_map = {
        "propose_batch_flight_dispatch": "cockpit",
        "propose_switch_camera_model": "capture",
    }
    return {
        "action_id": row["id"],
        "status": "executed",
        "decided_by": row["decided_by"],
        "decided_at": row["decided_at"],
        "result": safe_json(row["result_json"], {}),
        "refresh_hint": refresh_map.get(tool_name, "closedloop"),
        "idempotent_replay": True,
    }


def execute_confirmed_action(
    db,
    app,
    action_row,
    *,
    username: str,
    user_role: str,
    now_dt: datetime | None = None,
) -> dict[str, Any]:
    """Execute an approved HITL action with pre-lock revalidation, atomic conditional ownership, and idempotency."""
    action_id = action_row["id"]
    tool_name = action_row["tool_name"]
    spec = TOOL_MAP.get(tool_name)
    executor = _ACTION_EXECUTORS.get(tool_name)
    if not spec or executor is None:
        raise ValueError(f"未知操作类型：{tool_name}")

    req_roles = spec.get("required_roles", ("admin",))
    if user_role not in req_roles:
        raise PermissionError(
            f"当前角色无权确认执行「{spec['title']}」，需要角色：{', '.join(req_roles)}"
        )

    if action_row["status"] == "executed":
        return _idempotent_replay_payload(action_row)
    if action_row["blocked_by_safety"]:
        raise PermissionError("该操作已触发安全红线拦截或为离线草案（缺少实测依据），禁止直接执行")
    if action_row["status"] == "rejected":
        raise ActionConflictError(
            "该审批单已被取消/拒绝，无法执行", code="already_rejected", action_id=action_id
        )
    if action_row["status"] == "needs_reapproval":
        diff = safe_json(_row_get(action_row, "revalidation_diff_json"), {})
        raise ActionConflictError(
            "审批依据已变化，请核对前后对照并重新生成审批单",
            code="revalidation_failed",
            diff=diff,
            action_id=action_id,
        )
    if action_row["status"] != "pending":
        raise ActionConflictError(
            f"该审批单当前状态为 {action_row['status']}，不可重复执行",
            code="state_changed",
            action_id=action_id,
        )

    args = safe_json(action_row["args_json"], {})
    expected_version = int(_row_get(action_row, "plan_version") or 1)

    # Phase 1: Revalidate OUTSIDE write lock (safe for external weather fetches)
    reval = _revalidate_action_before_confirm(db, app, action_row, args, now_dt=now_dt)
    if not reval.get("valid", True):
        db.execute(
            "UPDATE agent_pending_actions SET status='needs_reapproval', revalidation_diff_json=? WHERE id=? AND status='pending'",
            (json.dumps(reval, ensure_ascii=False), action_id),
        )
        db.commit()
        raise ActionConflictError(
            "；".join(reval.get("reasons") or ["审批复核未通过，依据已变化，请重新确认"]),
            code="revalidation_failed",
            diff=reval,
            action_id=action_id,
        )

    # Phase 2: Acquire atomic write lock, re-check state/version, conditionally claim ownership
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")

    fresh = db.execute("SELECT * FROM agent_pending_actions WHERE id=?", (action_id,)).fetchone()
    if not fresh:
        raise ValueError("审批动作不存在")
    if fresh["status"] == "executed":
        return _idempotent_replay_payload(fresh)
    if fresh["status"] == "rejected":
        raise ActionConflictError(
            "该审批单已被其他窗口拒绝/取消，无法执行",
            code="already_rejected",
            action_id=action_id,
        )
    if fresh["status"] != "pending":
        raise ActionConflictError(
            f"审批单状态已变更为 {fresh['status']}，已中止本次执行",
            code="state_changed",
            action_id=action_id,
        )

    claim = db.execute(
        """UPDATE agent_pending_actions
              SET status='executing', execution_status='processing'
            WHERE id=? AND status='pending' AND plan_version=?""",
        (action_id, expected_version),
    )
    if claim.rowcount != 1:
        recheck = db.execute(
            "SELECT * FROM agent_pending_actions WHERE id=?", (action_id,)
        ).fetchone()
        if recheck and recheck["status"] == "executed":
            return _idempotent_replay_payload(recheck)
        raise ActionConflictError(
            "并发审批冲突：审批单状态或版本已被更新，请刷新后重试",
            code="concurrent_conflict",
            action_id=action_id,
        )

    effect_kind = EXTERNAL_EFFECT_TOOLS.get(tool_name)
    exec_record_id: str | None = None
    db.execute("SAVEPOINT hitl_exec")
    try:
        if effect_kind:
            exec_record_id = _record_external_effect(
                db,
                action_id=action_id,
                tool_name=tool_name,
                effect_kind=effect_kind,
                status="started",
                payload={"args": args},
                operator=username,
            )

        result, refresh_hint = executor(db, app, args, username)

        if exec_record_id is not None:
            _record_external_effect(
                db,
                action_id=action_id,
                tool_name=tool_name,
                effect_kind=effect_kind or "external",
                status="succeeded",
                payload={"args": args, "result": result},
                operator=username,
                exec_id=exec_record_id,
            )

        now = now_iso()
        db.execute(
            """UPDATE agent_pending_actions
                  SET status='executed', execution_status='succeeded',
                      decided_by=?, decided_at=?, result_json=?
                WHERE id=? AND status='executing'""",
            (username, now, json.dumps(result, ensure_ascii=False), action_id),
        )
        plan_id = _row_get(fresh, "plan_id") or args.get("plan_id")
        if plan_id:
            db.execute(
                "UPDATE agent_flight_plans SET status='committed' WHERE id=?",
                (plan_id,),
            )
        record_audit(
            f"agent.action.{tool_name}",
            "agent_action",
            action_id,
            status="ok",
            detail=json.dumps({"args": args, "result": result}, ensure_ascii=False),
        )
        db.execute("RELEASE SAVEPOINT hitl_exec")
    except Exception as exc:
        db.execute("ROLLBACK TO SAVEPOINT hitl_exec")
        db.execute("RELEASE SAVEPOINT hitl_exec")
        # Restore pending state so partial writes never leak and action isn't stuck in 'executing'
        db.execute(
            "UPDATE agent_pending_actions SET status='pending', execution_status='failed' WHERE id=? AND status='executing'",
            (action_id,),
        )
        if effect_kind:
            _record_external_effect(
                db,
                action_id=action_id,
                tool_name=tool_name,
                effect_kind=effect_kind,
                status="failed",
                payload={"args": args, "error": str(exc)},
                operator=username,
            )
        raise

    return {
        "action_id": action_id,
        "status": "executed",
        "decided_by": username,
        "decided_at": now,
        "result": result,
        "refresh_hint": refresh_hint,
        "idempotent_replay": False,
        "execution_record_id": exec_record_id,
    }


def reject_pending_action(db, action_id: str, *, username: str) -> dict[str, Any]:
    """Conditionally reject a pending HITL action without clobbering a concurrently executed action."""
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    row = db.execute("SELECT * FROM agent_pending_actions WHERE id=?", (action_id,)).fetchone()
    if not row:
        raise ValueError("审批动作不存在")
    if row["status"] == "executed":
        raise ActionConflictError(
            "该审批单已被确认执行，无法再取消",
            code="already_executed",
            action_id=action_id,
        )
    if row["status"] == "rejected":
        return {
            "action_id": action_id,
            "status": "rejected",
            "decided_by": row["decided_by"],
            "decided_at": row["decided_at"],
            "idempotent_replay": True,
        }

    now = now_iso()
    cur = db.execute(
        """UPDATE agent_pending_actions
              SET status='rejected', decided_by=?, decided_at=?
            WHERE id=? AND status IN ('pending', 'needs_reapproval')""",
        (username, now, action_id),
    )
    if cur.rowcount != 1:
        recheck = db.execute(
            "SELECT * FROM agent_pending_actions WHERE id=?", (action_id,)
        ).fetchone()
        if recheck and recheck["status"] == "executed":
            raise ActionConflictError(
                "该审批单已被其他窗口确认执行，无法取消",
                code="already_executed",
                action_id=action_id,
            )
        raise ActionConflictError(
            f"当前状态为 {recheck['status'] if recheck else 'unknown'}，无法取消",
            code="state_changed",
            action_id=action_id,
        )

    plan_id = _row_get(row, "plan_id")
    if plan_id:
        db.execute("UPDATE agent_flight_plans SET status='rejected' WHERE id=?", (plan_id,))
    record_audit(
        "agent.action.rejected", "agent_action", action_id, status="ok", detail=row["tool_name"]
    )
    return {
        "action_id": action_id,
        "status": "rejected",
        "decided_by": username,
        "decided_at": now,
        "idempotent_replay": False,
    }
