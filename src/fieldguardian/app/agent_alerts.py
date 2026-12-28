"""Proactive Field Monitoring Alert Agent (weather redlines, severe disease, live camera & due followups).

Supports full summary totals + paginated detail slices so no alert or reinspection todo is silently dropped.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fieldguardian.app.agent_reinspection import analyze_reinspection_needs
from fieldguardian.app.flight_ml import _hard_safety_checks

TZ = timezone(timedelta(hours=8))


def _now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def _parse_dt(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=TZ)
        return dt
    except ValueError:
        return None


def scan_proactive_alerts(
    db,
    app,
    *,
    page: int = 1,
    page_size: int = 20,
    include_all: bool = False,
) -> dict[str, Any]:
    """Run deterministic proactive field scan across sensors, disease severity, camera & all active followups."""
    alerts: list[dict[str, Any]] = []
    now = datetime.now(TZ)

    # 1. Live camera real-time severe disease alert
    cam_mgr = (app.extensions or {}).get("camera_manager") or app.config.get("CAMERA_MANAGER")
    if cam_mgr is not None:
        try:
            st = cam_mgr.status()
            latest = st.get("latest_result") or {}
            sev_lvl = int(latest.get("severity_level") or 0)
            label = str(latest.get("primary_label") or latest.get("label") or "").strip()
            if st.get("running") and label and ("健康" not in label) and sev_lvl >= 3:
                z_id = st.get("zone_id") or "zone_1"
                alerts.append(
                    {
                        "id": f"cam-{z_id}-{label}",
                        "severity": "critical",
                        "category": "camera_live",
                        "zone_id": z_id,
                        "zone_name": z_id,
                        "title": f"实时图传告警：{label}（{sev_lvl} 级重度）",
                        "detail": f"外接/实时巡检摄像头连续检测到高严重度病害「{label}」，建议立即核查适飞条件并起草精准配药处方。",
                        "suggested_prompt": f"实时摄像头在 {z_id} 检出 {sev_lvl} 级 {label}，请评估当前适飞安全、校核用药合规并起草配药处方。",
                        "action_label": "交由 AI 副驾驶处置",
                    }
                )
        except Exception:
            pass

    # 2. Per-zone meteorological flight redline & unaddressed severe disease scan
    zones = db.execute("SELECT * FROM sensor_zones WHERE enabled=1 ORDER BY id").fetchall()
    for z in zones:
        zid = z["id"]
        zname = z["name"]
        reading = db.execute(
            "SELECT * FROM sensor_readings WHERE zone_id=? ORDER BY id DESC LIMIT 1",
            (zid,),
        ).fetchone()
        if reading:
            r_dict = dict(reading)
            raw_reasons = _hard_safety_checks(r_dict, {}, "spray", now)
            hazard_reasons = [rs for rs in raw_reasons if "已超过 60 分钟" not in rs]
            if hazard_reasons:
                reasons = "；".join(hazard_reasons)
                wind = float(r_dict.get("wind_speed_ms") or 0.0)
                rain = float(r_dict.get("rainfall_mm") or 0.0)
                sev = "critical" if (wind >= 7.0 or rain > 1.0) else "high"
                alerts.append(
                    {
                        "id": f"wx-{zid}",
                        "severity": sev,
                        "category": "weather_redline",
                        "zone_id": zid,
                        "zone_name": zname,
                        "title": f"{zname} 触发飞防气象红线",
                        "detail": f"实时传感触发安全硬拦截（{reasons}），禁止执行无人机低空喷洒作业。",
                        "suggested_prompt": f"帮我评估 {zname} 当前气象适飞与喷洒风险，并给出安全替代作业窗口建议。",
                        "action_label": "AI 研判窗口",
                    }
                )

        rep = db.execute(
            """SELECT id, primary_target, severity_level, disease_index, grade_label, created_at
               FROM severity_reports WHERE zone_id=? ORDER BY id DESC LIMIT 1""",
            (zid,),
        ).fetchone()
        if rep and int(rep["severity_level"] or 0) >= 3:
            approved_rx = db.execute(
                """SELECT id FROM prescriptions
                   WHERE zone_id=? AND approval_status='approved' AND created_at >= ?
                   ORDER BY id DESC LIMIT 1""",
                (zid, rep["created_at"]),
            ).fetchone()
            if not approved_rx:
                lvl = int(rep["severity_level"])
                target = rep["primary_target"]
                alerts.append(
                    {
                        "id": f"disease-{zid}-{rep['id']}",
                        "severity": "critical" if lvl >= 4 else "high",
                        "category": "severe_disease",
                        "zone_id": zid,
                        "zone_name": zname,
                        "title": f"{zname} 检出 {lvl} 级{target}待处置",
                        "detail": f"最新病情指数 DI={float(rep['disease_index'] or 0):.1f}（{rep['grade_label']}），尚无签发处方工单。",
                        "suggested_prompt": f"帮我查一下 {zname} 今天适不适合飞防打药，并针对 {target} 起草合规配药处方及安排 7 天复检。",
                        "action_label": "一键起草处置方案",
                    }
                )

    # 3. ALL overdue, weather-blocked, or soon-due followup schedules (NO LIMIT 8 truncation!)
    reinspection = analyze_reinspection_needs(
        db, app, sync_todos=True, page=1, page_size=500, include_completed=False
    )
    reinsp_by_fid = {int(it["followup_id"]): it for it in reinspection.get("items") or []}

    fups = db.execute(
        """SELECT f.id, f.zone_id, f.delay_hours, f.due_at, f.status, z.name AS zone_name
           FROM followup_schedules f
           LEFT JOIN sensor_zones z ON z.id = f.zone_id
           WHERE f.status IN ('scheduled', 'waiting_weather', 'dispatched')
           ORDER BY f.due_at ASC, f.id ASC"""
    ).fetchall()
    for fu in fups:
        due_dt = _parse_dt(fu["due_at"])
        if due_dt is None:
            continue
        delta_h = (due_dt - now).total_seconds() / 3600.0
        reinsp = reinsp_by_fid.get(int(fu["id"]))
        todo = (reinsp or {}).get("todo")
        # Skip completed or actively snoozed todos in alert stream
        if todo and todo.get("status") == "completed":
            continue
        if todo and todo.get("status") == "snoozed":
            sn_dt = _parse_dt(todo.get("snoozed_until"))
            if sn_dt is not None and now < sn_dt:
                continue

        if delta_h <= 24.0 or (reinsp and reinsp.get("needs_reshoot")):
            zname = fu["zone_name"] or fu["zone_id"]
            overdue = delta_h < 0
            reason_code = (reinsp or {}).get("reason_code") or (
                "overdue" if overdue else "insufficient_evidence"
            )
            reason_labels = (reinsp or {}).get("reason_labels") or []
            suffix = (
                " / ".join(reason_labels)
                if reason_labels
                else ("已逾期" if overdue else "24h 内到期")
            )
            alerts.append(
                {
                    "id": f"followup-{fu['id']}",
                    "followup_id": int(fu["id"]),
                    "todo_id": (todo or {}).get("todo_id"),
                    "todo_status": (todo or {}).get("status", "open"),
                    "reason_code": reason_code,
                    "severity": "high" if overdue else "medium",
                    "category": "followup_due",
                    "zone_id": fu["zone_id"],
                    "zone_name": zname,
                    "title": f"{zname} 复检待核查（{suffix}）",
                    "detail": (reinsp or {}).get("summary")
                    or f"复检工单 #{fu['id']} 计划截止时间 {fu['due_at']}，请核查航拍复检进度并评估防效变化。",
                    "evidence_links": (reinsp or {}).get("evidence_links") or [],
                    "suggested_prompt": "昨天处理过的地块，今天哪些需要补拍？为什么？",
                    "action_label": "核查补拍与证据",
                }
            )

    rank = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    alerts.sort(key=lambda a: (rank.get(a["severity"], 9), a["zone_id"], a["id"]))

    total = len(alerts)
    p_size = max(1, min(100, int(page_size)))
    p_num = max(1, int(page))
    pages = max(1, (total + p_size - 1) // p_size)
    if include_all:
        sliced = alerts
    else:
        offset = (p_num - 1) * p_size
        sliced = alerts[offset : offset + p_size]

    return {
        "generated_at": _now_iso(),
        "total": total,
        "critical_count": sum(1 for a in alerts if a["severity"] == "critical"),
        "high_count": sum(1 for a in alerts if a["severity"] == "high"),
        "medium_count": sum(1 for a in alerts if a["severity"] == "medium"),
        "page": p_num,
        "page_size": p_size,
        "pages": pages,
        "has_more": (not include_all) and p_num < pages,
        "alerts": sliced,
    }
