"""Read-only Field Reinspection Assistant (PR 3).

Associates spray missions, followup schedules, baseline/after severity reports, photos,
manual reviews, and efficacy evaluations strictly within each zone (never cross-zone).
Enforces comparability checks, outputs reshoot checklists without fake efficacy percentages
when evidence is incomparable, and maintains a persistent deduplicated todo queue.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

from fieldguardian.app.audit import record_audit
from fieldguardian.app.flight_ml import _hard_safety_checks

TZ = timezone(timedelta(hours=8))

REASON_LABELS: dict[str, str] = {
    "waiting_weather": "待天气改善",
    "overdue": "已逾期",
    "insufficient_evidence": "证据不足",
}

TODO_STATUS_LABELS: dict[str, str] = {
    "open": "待处理",
    "acknowledged": "已确认",
    "snoozed": "稍后提醒",
    "completed": "已完成",
}


def _now_iso(now_dt: datetime | None = None) -> str:
    return (now_dt or datetime.now(TZ)).isoformat(timespec="seconds")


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


def _safe_json(raw: Any, default: Any) -> Any:
    if isinstance(raw, (dict, list)):
        return raw
    if not raw:
        return default
    try:
        return json.loads(raw)
    except Exception:
        return default


def _major_version(ver: str | None) -> str:
    if not ver:
        return ""
    text = str(ver).strip().lower()
    if "v" in text:
        idx = text.rfind("v")
        tail = text[idx + 1 :].split(".")[0]
        if tail.isdigit():
            return f"{text[:idx]}v{tail}"
    return text.split(".")[0]


def _inspect_photo_evidence(db, photo_id: int | None) -> dict[str, Any] | None:
    if photo_id is None:
        return None
    photo = db.execute(
        """SELECT p.*, t.zone_id, t.captured_at, t.name AS task_name
           FROM photos p JOIN tasks t ON t.id = p.task_id
           WHERE p.id = ? AND p.deleted_at IS NULL""",
        (int(photo_id),),
    ).fetchone()
    if not photo:
        return None
    pred = db.execute(
        "SELECT * FROM predictions WHERE photo_id=? ORDER BY id DESC LIMIT 1",
        (photo["id"],),
    ).fetchone()
    rev = db.execute(
        "SELECT * FROM reviews WHERE photo_id=? ORDER BY id DESC LIMIT 1",
        (photo["id"],),
    ).fetchone()
    pred_payload = _safe_json(pred["payload"], {}) if pred else {}
    ood_flag = bool(pred_payload.get("ood_flag", False))
    width = photo["width"]
    height = photo["height"]
    low_res = bool(width and height and (int(width) < 120 or int(height) < 120))
    review_action = rev["action"] if rev else None
    quality_issues: list[str] = []
    if photo["upload_status"] != "success":
        quality_issues.append("原图未保存成功")
    if photo["analysis_status"] == "failed":
        quality_issues.append("图像分析失败")
    if ood_flag:
        quality_issues.append("触发 OOD 异常/非农田叶片预警")
    if low_res:
        quality_issues.append(f"分辨率偏低（{width}x{height}）")
    if review_action in ("reshoot", "uncertain"):
        quality_issues.append(
            "人工复核要求补拍" if review_action == "reshoot" else "人工复核结论存疑"
        )

    return {
        "photo_id": int(photo["id"]),
        "filename": photo["filename"],
        "photo_url": f"/api/photos/{photo['id']}/image",
        "detail_url": f"/api/photos/{photo['id']}",
        "task_id": int(photo["task_id"]),
        "task_name": photo["task_name"],
        "zone_id": photo["zone_id"],
        "captured_at": photo["captured_at"] or photo["created_at"],
        "created_at": photo["created_at"],
        "analysis_status": photo["analysis_status"],
        "review_status": photo["review_status"],
        "review_action": review_action,
        "review_label": rev["label"] if rev else None,
        "reviewer": rev["reviewer"] if rev else None,
        "review_note": rev["note"] if rev else None,
        "reviewed_at": rev["created_at"] if rev else None,
        "model_id": pred["model_id"] if pred else None,
        "model_version": pred["model_version"] if pred else None,
        "ood_flag": ood_flag,
        "quality_ok": len(quality_issues) == 0,
        "quality_issues": quality_issues,
    }


def _build_report_evidence(db, rep_row, zone_name: str) -> dict[str, Any] | None:
    if rep_row is None:
        return None
    photo_id = rep_row["photo_id"]
    if photo_id is None and rep_row["task_id"] is not None:
        p_row = db.execute(
            """SELECT id FROM photos
               WHERE task_id=? AND deleted_at IS NULL AND upload_status='success'
               ORDER BY id DESC LIMIT 1""",
            (rep_row["task_id"],),
        ).fetchone()
        if p_row:
            photo_id = p_row["id"]
    photo_ev = _inspect_photo_evidence(db, photo_id)

    algo_disease = str(rep_row["primary_target"] or "").strip()
    effective_disease = algo_disease
    judgment_source = "算法估计"
    is_manual = False
    operator = None
    judgment_time = rep_row["created_at"]

    if photo_ev and photo_ev.get("review_action") in ("confirmed", "corrected"):
        is_manual = True
        operator = photo_ev.get("reviewer")
        judgment_time = photo_ev.get("reviewed_at") or rep_row["created_at"]
        if photo_ev["review_action"] == "corrected" and photo_ev.get("review_label"):
            effective_disease = str(photo_ev["review_label"]).strip()
            judgment_source = "人工改判"
        else:
            if photo_ev.get("review_label"):
                effective_disease = str(photo_ev["review_label"]).strip()
            judgment_source = "人工复核确认"
    elif rep_row["manual_override_level"] is not None:
        is_manual = True
        judgment_source = "人工调级"

    eff_level = (
        int(rep_row["manual_override_level"])
        if rep_row["manual_override_level"] is not None
        else int(rep_row["severity_level"] or 0)
    )
    di_val = (
        float(rep_row["disease_index"])
        if rep_row["disease_index"] is not None
        else float(eff_level * 25.0)
    )

    model_id = rep_row["model_id"] or (photo_ev.get("model_id") if photo_ev else None)
    model_version = (photo_ev.get("model_version") if photo_ev else None) or model_id or ""
    if not model_version and model_id:
        m_row = db.execute(
            "SELECT version FROM registered_models WHERE model_id=?", (model_id,)
        ).fetchone()
        if m_row:
            model_version = f"{model_id}@{m_row['version']}"

    return {
        "report_id": int(rep_row["id"]),
        "report_url": f"#closedloop?report_id={rep_row['id']}",
        "task_id": int(rep_row["task_id"]) if rep_row["task_id"] is not None else None,
        "zone_id": rep_row["zone_id"],
        "zone_name": zone_name,
        "photo_id": photo_ev["photo_id"] if photo_ev else None,
        "photo_url": photo_ev["photo_url"] if photo_ev else None,
        "photo_time": photo_ev["captured_at"] if photo_ev else rep_row["created_at"],
        "report_time": rep_row["created_at"],
        "disease": effective_disease,
        "algorithm_disease": algo_disease,
        "severity_level": eff_level,
        "disease_index": round(di_val, 2),
        "grade_label": rep_row["grade_label"],
        "model_id": model_id,
        "model_version": model_version,
        "review_status": photo_ev["review_status"] if photo_ev else "unreviewed",
        "review_action": photo_ev["review_action"] if photo_ev else None,
        "reviewer": operator,
        "judgment_source": judgment_source,
        "is_manual_judgment": is_manual,
        "judgment_time": judgment_time,
        "quality_ok": photo_ev["quality_ok"] if photo_ev else True,
        "quality_issues": photo_ev["quality_issues"] if photo_ev else [],
    }


def _find_unlinked_same_zone_photos(
    db,
    zone_id: str,
    *,
    since_iso: str | None,
    excluded_task_ids: set[int],
) -> list[dict[str, Any]]:
    """Find same-zone post-spray photos NOT linked to the mission/recheck task; tag as '待核对'."""
    rows = db.execute(
        """SELECT p.id, p.task_id, p.filename, p.created_at, p.analysis_status, p.review_status,
                  t.name AS task_name, t.captured_at, t.zone_id
           FROM photos p
           JOIN tasks t ON t.id = p.task_id
           WHERE t.zone_id = ?
             AND p.deleted_at IS NULL
             AND p.upload_status = 'success'
           ORDER BY p.id DESC LIMIT 20""",
        (zone_id,),
    ).fetchall()
    since_dt = _parse_dt(since_iso)
    out: list[dict[str, Any]] = []
    for r in rows:
        if int(r["task_id"]) in excluded_task_ids:
            continue
        p_dt = _parse_dt(r["captured_at"] or r["created_at"])
        if since_dt is not None and p_dt is not None and p_dt < since_dt:
            continue
        out.append(
            {
                "photo_id": int(r["id"]),
                "task_id": int(r["task_id"]),
                "task_name": r["task_name"],
                "zone_id": r["zone_id"],
                "filename": r["filename"],
                "captured_at": r["captured_at"] or r["created_at"],
                "photo_url": f"/api/photos/{r['id']}/image",
                "analysis_status": r["analysis_status"],
                "review_status": r["review_status"],
                "link_status": "待核对",
                "note": "同地块施药后上传但尚未关联至该复检任务 ID，需人工核对后方可计入防效",
            }
        )
    return out


def _sync_reinspection_todo(
    db,
    *,
    dedupe_key: str,
    followup_id: int | None,
    spray_mission_id: int | None,
    zone_id: str,
    reason_code: str,
    summary: str,
    evidence: dict[str, Any],
    now_iso: str,
) -> dict[str, Any]:
    """Idempotently upsert one persistent todo per followup/mission (never creates duplicates)."""
    existing = db.execute(
        "SELECT * FROM reinspection_todos WHERE dedupe_key=?", (dedupe_key,)
    ).fetchone()
    ev_str = json.dumps(evidence, ensure_ascii=False)
    if existing:
        db.execute(
            """UPDATE reinspection_todos
                  SET reason_code=?, summary=?, evidence_json=?, data_as_of=?, updated_at=?
                WHERE id=?""",
            (reason_code, summary, ev_str, now_iso, now_iso, existing["id"]),
        )
        row = db.execute(
            "SELECT * FROM reinspection_todos WHERE id=?", (existing["id"],)
        ).fetchone()
    else:
        todo_id = (
            f"ritodo_f{followup_id}" if followup_id is not None else f"ritodo_s{spray_mission_id}"
        )
        db.execute(
            """INSERT INTO reinspection_todos(
                 id, dedupe_key, followup_id, spray_mission_id, zone_id, reason_code,
                 status, summary, evidence_json, data_as_of, created_at, updated_at
               ) VALUES (?, ?, ?, ?, ?, ?, 'open', ?, ?, ?, ?, ?)""",
            (
                todo_id,
                dedupe_key,
                followup_id,
                spray_mission_id,
                zone_id,
                reason_code,
                summary,
                ev_str,
                now_iso,
                now_iso,
                now_iso,
            ),
        )
        row = db.execute("SELECT * FROM reinspection_todos WHERE id=?", (todo_id,)).fetchone()
    return {
        "todo_id": row["id"],
        "dedupe_key": row["dedupe_key"],
        "status": row["status"],
        "status_label": TODO_STATUS_LABELS.get(row["status"], row["status"]),
        "snoozed_until": row["snoozed_until"],
        "updated_by": row["updated_by"],
        "updated_at": row["updated_at"],
    }


def analyze_reinspection_needs(
    db,
    app,
    *,
    zone_id: str | None = None,
    window_hours: int = 72,
    now_dt: datetime | None = None,
    sync_todos: bool = True,
    page: int = 1,
    page_size: int = 20,
    include_completed: bool = False,
) -> dict[str, Any]:
    """Evaluate treated plots and followup schedules to determine which need reshooting and why."""
    now = now_dt or datetime.now(TZ)
    now_iso = _now_iso(now)

    params: list[Any] = []
    zone_where = ""
    if zone_id:
        zone_where = "AND f.zone_id = ?"
        params.append(zone_id)

    rows = db.execute(
        f"""SELECT f.id AS followup_id, f.spray_mission_id, f.zone_id, f.target_model_id,
                   f.delay_hours, f.due_at, f.status AS followup_status,
                   f.recheck_dispatch_id, f.created_at AS followup_created_at,
                   sm.prescription_id, sm.state AS spray_state,
                   sm.started_at AS spray_started_at, sm.completed_at AS spray_completed_at,
                   sm.created_at AS spray_created_at,
                   pr.severity_report_id AS before_report_id, pr.pesticide_id,
                   pr.approved_by AS prescription_approver, pr.approved_at AS prescription_approved_at,
                   c.name AS pesticide_name,
                   z.name AS zone_name, z.crop AS zone_crop
            FROM followup_schedules f
            JOIN spray_missions sm ON sm.id = f.spray_mission_id
            JOIN prescriptions pr ON pr.id = sm.prescription_id
            LEFT JOIN pesticide_catalog c ON c.id = pr.pesticide_id
            JOIN sensor_zones z ON z.id = f.zone_id
            WHERE z.enabled = 1 {zone_where}
            ORDER BY f.due_at ASC, f.id DESC""",
        tuple(params),
    ).fetchall()

    items: list[dict[str, Any]] = []
    reshoot_list: list[dict[str, Any]] = []

    for row in rows:
        fid = int(row["followup_id"])
        sid = int(row["spray_mission_id"])
        zid = row["zone_id"]
        zname = row["zone_name"]

        # 1. Baseline (before-spray) report & photo strictly via prescription.severity_report_id
        before_rep = (
            db.execute(
                "SELECT * FROM severity_reports WHERE id=? AND zone_id=?",
                (row["before_report_id"], zid),
            ).fetchone()
            if row["before_report_id"] is not None
            else None
        )
        before_ev = _build_report_evidence(db, before_rep, zname)

        # 2. Recheck (after-spray) report & photo strictly via recheck_dispatch_id -> task_id (or efficacy_evaluations)
        eval_row = db.execute(
            "SELECT * FROM efficacy_evaluations WHERE followup_id=? ORDER BY id DESC LIMIT 1",
            (fid,),
        ).fetchone()

        recheck_task_id: int | None = None
        if row["recheck_dispatch_id"] is not None:
            disp = db.execute(
                "SELECT task_id, zone_id FROM flight_dispatches WHERE id=?",
                (row["recheck_dispatch_id"],),
            ).fetchone()
            if disp and disp["zone_id"] == zid and disp["task_id"] is not None:
                recheck_task_id = int(disp["task_id"])

        after_rep = None
        if eval_row and eval_row["after_report_id"] is not None:
            after_rep = db.execute(
                "SELECT * FROM severity_reports WHERE id=? AND zone_id=?",
                (eval_row["after_report_id"], zid),
            ).fetchone()
        if after_rep is None and recheck_task_id is not None:
            after_rep = db.execute(
                """SELECT * FROM severity_reports
                   WHERE task_id=? AND zone_id=?
                   ORDER BY photo_id IS NOT NULL DESC, id DESC LIMIT 1""",
                (recheck_task_id, zid),
            ).fetchone()
        # Also allow tasks explicitly tagged with linked_spray_id on the SAME zone
        if after_rep is None:
            linked_task = db.execute(
                """SELECT id FROM tasks
                   WHERE linked_spray_id=? AND zone_id=?
                   ORDER BY id DESC LIMIT 1""",
                (sid, zid),
            ).fetchone()
            if linked_task:
                recheck_task_id = int(linked_task["id"])
                after_rep = db.execute(
                    """SELECT * FROM severity_reports
                       WHERE task_id=? AND zone_id=?
                       ORDER BY photo_id IS NOT NULL DESC, id DESC LIMIT 1""",
                    (recheck_task_id, zid),
                ).fetchone()

        after_ev = _build_report_evidence(db, after_rep, zname)

        # Fallback: if recheck_task_id has a photo without a severity_report yet, inspect that photo
        after_photo_only = None
        if after_ev is None and recheck_task_id is not None:
            p_only = db.execute(
                """SELECT id FROM photos
                   WHERE task_id=? AND deleted_at IS NULL AND upload_status='success'
                   ORDER BY id DESC LIMIT 1""",
                (recheck_task_id,),
            ).fetchone()
            if p_only:
                after_photo_only = _inspect_photo_evidence(db, p_only["id"])

        # 3. Same-zone unlinked photos after spray completion -> tag as "待核对"
        excluded_tasks: set[int] = set()
        if before_ev and before_ev.get("task_id") is not None:
            excluded_tasks.add(int(before_ev["task_id"]))
        if recheck_task_id is not None:
            excluded_tasks.add(recheck_task_id)
        if after_ev and after_ev.get("task_id") is not None:
            excluded_tasks.add(int(after_ev["task_id"]))

        unlinked_photos = _find_unlinked_same_zone_photos(
            db,
            zid,
            since_iso=row["spray_completed_at"] or row["spray_created_at"],
            excluded_task_ids=excluded_tasks,
        )

        # 4. Weather check on this zone for recheck flight
        reading = db.execute(
            "SELECT * FROM sensor_readings WHERE zone_id=? ORDER BY id DESC LIMIT 1",
            (zid,),
        ).fetchone()
        weather_blocks: list[str] = []
        if reading:
            raw_blocks = _hard_safety_checks(dict(reading), {}, "recheck", now)
            weather_blocks = [b for b in raw_blocks if "已超过 60 分钟" not in b]

        # 5. Comparability & reason determination
        due_dt = _parse_dt(row["due_at"])
        is_overdue = bool(
            due_dt is not None and now > due_dt and row["followup_status"] != "completed"
        )
        is_waiting_weather = bool(row["followup_status"] == "waiting_weather" or weather_blocks)

        incomparable_reasons: list[str] = []
        if before_ev is None:
            incomparable_reasons.append("缺少施药前基线病情报告与原图")
        elif not before_ev["quality_ok"]:
            incomparable_reasons.append(
                f"施药前基线照片质量不足（{'；'.join(before_ev['quality_issues'])}）"
            )

        if after_ev is None:
            if after_photo_only is not None:
                if not after_photo_only["quality_ok"]:
                    incomparable_reasons.append(
                        f"复检照片质量不足（{'；'.join(after_photo_only['quality_issues'])}）"
                    )
                else:
                    incomparable_reasons.append("复检照片尚未生成病情严重度报告")
            else:
                incomparable_reasons.append("尚无关联至该复检任务的复检照片与病情报告")
        else:
            if not after_ev["quality_ok"]:
                incomparable_reasons.append(
                    f"复检照片质量不足（{'；'.join(after_ev['quality_issues'])}）"
                )
            if before_ev is not None:
                if (
                    before_ev["disease"]
                    and after_ev["disease"]
                    and before_ev["disease"] != after_ev["disease"]
                    and "健康" not in after_ev["disease"]
                ):
                    incomparable_reasons.append(
                        f"前后病种不一致（基线：{before_ev['disease']}，复检：{after_ev['disease']}），不可直接计算防效"
                    )
                # Model version compatibility (unless both/after manually reviewed by agronomist)
                b_mid = before_ev.get("model_id") or ""
                a_mid = after_ev.get("model_id") or ""
                b_mv = _major_version(before_ev.get("model_version"))
                a_mv = _major_version(after_ev.get("model_version"))
                manual_confirmed = bool(after_ev.get("is_manual_judgment"))
                if not manual_confirmed and (
                    (b_mid and a_mid and b_mid != a_mid) or (b_mv and a_mv and b_mv != a_mv)
                ):
                    incomparable_reasons.append(
                        f"前后分析模型版本不可比（基线：{before_ev.get('model_version') or b_mid}，"
                        f"复检：{after_ev.get('model_version') or a_mid}），需统一模型重跑或人工复核"
                    )

        comparable = (
            len(incomparable_reasons) == 0 and before_ev is not None and after_ev is not None
        )

        reason_codes: list[str] = []
        if is_waiting_weather:
            reason_codes.append("waiting_weather")
        if is_overdue:
            reason_codes.append("overdue")
        if not comparable:
            reason_codes.append("insufficient_evidence")

        needs_reshoot = bool(not comparable or is_overdue or is_waiting_weather)

        # Efficacy calculation: STRICTLY None when not comparable!
        efficacy_reduction_pct: float | None = None
        efficacy_verdict: str | None = None
        efficacy_judgment_source: str | None = None
        if comparable and before_ev is not None and after_ev is not None:
            if eval_row is not None and not after_ev.get("is_manual_judgment"):
                efficacy_reduction_pct = round(float(eval_row["reduction_rate_pct"]), 1)
                efficacy_verdict = eval_row["verdict"]
                efficacy_judgment_source = "闭环防效评估记录（算法估计）"
            else:
                b_di = float(before_ev["disease_index"])
                a_di = float(after_ev["disease_index"])
                efficacy_reduction_pct = (
                    round(((b_di - a_di) / b_di) * 100.0, 1) if b_di > 0 else 0.0
                )
                efficacy_verdict = (
                    "excellent"
                    if efficacy_reduction_pct >= 70
                    else "effective"
                    if efficacy_reduction_pct >= 40
                    else "poor"
                    if efficacy_reduction_pct >= 0
                    else "worsened"
                )
                efficacy_judgment_source = (
                    f"人工判断（{after_ev['judgment_source']} · {after_ev.get('reviewer') or '复核员'}）"
                    if after_ev.get("is_manual_judgment")
                    else "算法估计"
                )

        primary_reason = reason_codes[0] if reason_codes else "comparable_ready"
        reason_labels = [REASON_LABELS[rc] for rc in reason_codes if rc in REASON_LABELS]

        explanation_parts: list[str] = []
        if is_waiting_weather:
            explanation_parts.append(
                f"待天气改善（{'；'.join(weather_blocks) if weather_blocks else '复检排期等待气象转好'}）"
            )
        if is_overdue:
            overdue_h = round((now - due_dt).total_seconds() / 3600.0, 1) if due_dt else 0.0
            explanation_parts.append(f"已逾期 {overdue_h:.1f} 小时（应复检时间 {row['due_at']}）")
        if incomparable_reasons:
            explanation_parts.append(f"证据不足（{'；'.join(incomparable_reasons)}）")
        if unlinked_photos:
            explanation_parts.append(
                f"另有 {len(unlinked_photos)} 张同地块施药后照片标注「待核对」（未关联当前复检任务）"
            )
        summary_text = (
            "；".join(explanation_parts)
            if explanation_parts
            else "复检证据完整且前后可比，可核查防效结果"
        )

        evidence_links: list[dict[str, Any]] = []
        if before_ev:
            if before_ev.get("photo_id"):
                evidence_links.append(
                    {
                        "kind": "before_photo",
                        "label": f"施药前原图 #{before_ev['photo_id']}",
                        "url": before_ev["photo_url"],
                        "photo_id": before_ev["photo_id"],
                    }
                )
            evidence_links.append(
                {
                    "kind": "before_report",
                    "label": f"施药前报告 #{before_ev['report_id']}",
                    "url": before_ev["report_url"],
                    "report_id": before_ev["report_id"],
                }
            )
        if after_ev:
            if after_ev.get("photo_id"):
                evidence_links.append(
                    {
                        "kind": "after_photo",
                        "label": f"复检原图 #{after_ev['photo_id']}",
                        "url": after_ev["photo_url"],
                        "photo_id": after_ev["photo_id"],
                    }
                )
            evidence_links.append(
                {
                    "kind": "after_report",
                    "label": f"复检报告 #{after_ev['report_id']}",
                    "url": after_ev["report_url"],
                    "report_id": after_ev["report_id"],
                }
            )
        elif after_photo_only:
            evidence_links.append(
                {
                    "kind": "after_photo",
                    "label": f"复检原图 #{after_photo_only['photo_id']}",
                    "url": after_photo_only["photo_url"],
                    "photo_id": after_photo_only["photo_id"],
                }
            )

        reshoot_guidance: list[str] = []
        if not comparable:
            if before_ev is None:
                reshoot_guidance.append("补录施药前基准照片与严重度报告")
            if after_ev is None:
                reshoot_guidance.append(
                    f"对「{zname}」按复检任务 #{fid} 执行航拍/近景补拍并入库分析"
                )
            for ir in incomparable_reasons:
                if "病种不一致" in ir:
                    reshoot_guidance.append("人工核对病种或补拍典型病叶确认是否混发其他病害")
                elif "模型版本不可比" in ir:
                    reshoot_guidance.append("使用与基线一致的模型版本重跑分析或由植保专家人工复核")
                elif "质量不足" in ir:
                    reshoot_guidance.append("剔除低质量/OOD 图像并重新拍摄清晰叶片近照")
        if is_waiting_weather:
            reshoot_guidance.append("等待风速/降水回落至适飞安全阈值后再放飞复检无人机")

        item_payload: dict[str, Any] = {
            "followup_id": fid,
            "spray_mission_id": sid,
            "zone_id": zid,
            "zone_name": zname,
            "pesticide_name": row["pesticide_name"],
            "sprayed_at": row["spray_completed_at"] or row["spray_created_at"],
            "due_at": row["due_at"],
            "followup_status": row["followup_status"],
            "needs_reshoot": needs_reshoot,
            "comparable": comparable,
            "reason_code": primary_reason,
            "reason_codes": reason_codes,
            "reason_labels": reason_labels,
            "incomparable_reasons": incomparable_reasons,
            "weather_blocks": weather_blocks,
            "summary": summary_text,
            "before_evidence": before_ev,
            "after_evidence": after_ev,
            "after_photo_only": after_photo_only,
            "unlinked_same_zone_photos": unlinked_photos,
            "evidence_links": evidence_links,
            "efficacy_reduction_pct": efficacy_reduction_pct,
            "efficacy_verdict": efficacy_verdict,
            "efficacy_judgment_source": efficacy_judgment_source,
            "reshoot_guidance": reshoot_guidance,
            "operator": (after_ev.get("reviewer") if after_ev else None)
            or row["prescription_approver"],
            "data_as_of": now_iso,
        }

        todo_info = None
        if sync_todos and needs_reshoot:
            todo_info = _sync_reinspection_todo(
                db,
                dedupe_key=f"followup:{fid}",
                followup_id=fid,
                spray_mission_id=sid,
                zone_id=zid,
                reason_code=primary_reason
                if primary_reason in REASON_LABELS
                else "insufficient_evidence",
                summary=summary_text,
                evidence={
                    "reason_codes": reason_codes,
                    "before_evidence": before_ev,
                    "after_evidence": after_ev,
                    "unlinked_same_zone_photos": unlinked_photos,
                    "evidence_links": evidence_links,
                    "reshoot_guidance": reshoot_guidance,
                },
                now_iso=now_iso,
            )
        else:
            existing_todo = db.execute(
                "SELECT * FROM reinspection_todos WHERE dedupe_key=?", (f"followup:{fid}",)
            ).fetchone()
            if existing_todo:
                todo_info = {
                    "todo_id": existing_todo["id"],
                    "dedupe_key": existing_todo["dedupe_key"],
                    "status": existing_todo["status"],
                    "status_label": TODO_STATUS_LABELS.get(
                        existing_todo["status"], existing_todo["status"]
                    ),
                    "snoozed_until": existing_todo["snoozed_until"],
                    "updated_by": existing_todo["updated_by"],
                    "updated_at": existing_todo["updated_at"],
                }

        item_payload["todo"] = todo_info
        if not include_completed and todo_info and todo_info["status"] == "completed":
            continue
        items.append(item_payload)
        if needs_reshoot:
            reshoot_list.append(item_payload)

    total = len(items)
    p_size = max(1, min(100, int(page_size)))
    p_num = max(1, int(page))
    pages = max(1, (total + p_size - 1) // p_size)
    offset = (p_num - 1) * p_size
    paged_items = items[offset : offset + p_size]

    return {
        "generated_at": now_iso,
        "zone_filter": zone_id or "all",
        "window_hours": window_hours,
        "total": total,
        "needs_reshoot_count": len(reshoot_list),
        "comparable_count": sum(1 for i in items if i["comparable"]),
        "reason_counts": {
            "waiting_weather": sum(1 for i in items if "waiting_weather" in i["reason_codes"]),
            "overdue": sum(1 for i in items if "overdue" in i["reason_codes"]),
            "insufficient_evidence": sum(
                1 for i in items if "insufficient_evidence" in i["reason_codes"]
            ),
        },
        "page": p_num,
        "page_size": p_size,
        "pages": pages,
        "has_more": p_num < pages,
        "items": paged_items,
        "reshoot_checklist": [
            {
                "followup_id": r["followup_id"],
                "todo_id": (r["todo"] or {}).get("todo_id"),
                "zone_id": r["zone_id"],
                "zone_name": r["zone_name"],
                "reason_codes": r["reason_codes"],
                "reason_labels": r["reason_labels"],
                "summary": r["summary"],
                "reshoot_guidance": r["reshoot_guidance"],
                "evidence_links": r["evidence_links"],
            }
            for r in reshoot_list
        ],
    }


def update_reinspection_todo(
    db,
    todo_id: str,
    action: str,
    *,
    username: str,
    snooze_hours: int = 4,
    now_dt: datetime | None = None,
) -> dict[str, Any]:
    """Transition a reinspection todo: acknowledge / snooze / complete / reopen."""
    if action not in ("acknowledge", "snooze", "complete", "reopen"):
        raise ValueError(f"不支持的待办操作：{action}")
    row = db.execute("SELECT * FROM reinspection_todos WHERE id=?", (todo_id,)).fetchone()
    if not row:
        raise ValueError("复检待办不存在")

    now = now_dt or datetime.now(TZ)
    now_str = _now_iso(now)
    snoozed_until = None
    if action == "acknowledge":
        new_status = "acknowledged"
    elif action == "snooze":
        new_status = "snoozed"
        hrs = max(1, min(168, int(snooze_hours or 4)))
        snoozed_until = (now + timedelta(hours=hrs)).isoformat(timespec="seconds")
    elif action == "complete":
        new_status = "completed"
    else:
        new_status = "open"

    db.execute(
        """UPDATE reinspection_todos
              SET status=?, snoozed_until=?, updated_by=?, updated_at=?
            WHERE id=?""",
        (new_status, snoozed_until, username, now_str, todo_id),
    )
    record_audit(
        f"reinspection.todo.{action}",
        "reinspection_todo",
        todo_id,
        status="ok",
        detail=json.dumps(
            {"status": new_status, "snoozed_until": snoozed_until, "zone_id": row["zone_id"]},
            ensure_ascii=False,
        ),
    )
    updated = db.execute("SELECT * FROM reinspection_todos WHERE id=?", (todo_id,)).fetchone()
    return {
        "todo_id": updated["id"],
        "followup_id": updated["followup_id"],
        "zone_id": updated["zone_id"],
        "reason_code": updated["reason_code"],
        "status": updated["status"],
        "status_label": TODO_STATUS_LABELS.get(updated["status"], updated["status"]),
        "snoozed_until": updated["snoozed_until"],
        "updated_by": updated["updated_by"],
        "updated_at": updated["updated_at"],
    }


def get_field_reinspection_timeline(
    db,
    *,
    zone_id: str | None = None,
    field_id: int | None = None,
    scope: str = "real",
    limit: int = 40,
) -> dict[str, Any]:
    """G3 Read-Only Field Reinspection Timeline: chronological photos, predictions & reviews without inferring progression."""
    clauses = ["p.deleted_at IS NULL", "p.upload_status='success'"]
    params: list[Any] = []
    if scope == "real":
        clauses.append("t.is_demo=0")
    elif scope == "demo":
        clauses.append("t.is_demo=1")
    if zone_id:
        clauses.append("t.zone_id=?")
        params.append(zone_id)
    if field_id is not None:
        clauses.append("t.field_id=?")
        params.append(int(field_id))

    lim = max(1, min(100, int(limit or 40)))
    rows = db.execute(
        f"""SELECT p.id, p.filename, p.created_at, p.analysis_status, p.review_status,
                   t.id AS task_id, t.name AS task_name, t.captured_at, t.is_demo,
                   t.zone_id, t.field_id, t.crop AS registered_crop,
                   COALESCE(z.name, f.name, '未关联田块') AS parcel_name,
                   COALESCE(NULLIF(TRIM(z.region), ''), NULLIF(TRIM(f.region), ''), '') AS region,
                   pr.id AS prediction_id, pr.crop AS pred_crop, pr.model_version, pr.payload,
                   pr.created_at AS predicted_at,
                   r.id AS review_id, r.action AS review_action, r.crop AS review_crop,
                   r.label AS review_label, r.reviewer, r.note AS review_note,
                   r.prediction_id AS review_prediction_id, r.created_at AS reviewed_at
            FROM photos p
            JOIN tasks t ON t.id = p.task_id
            LEFT JOIN sensor_zones z ON z.id = t.zone_id
            LEFT JOIN fields f ON f.id = t.field_id
            LEFT JOIN predictions pr ON pr.id = (SELECT MAX(x.id) FROM predictions x WHERE x.photo_id = p.id)
            LEFT JOIN reviews r ON r.id = (SELECT MAX(x.id) FROM reviews x WHERE x.photo_id = p.id)
            WHERE {" AND ".join(clauses)}
            ORDER BY COALESCE(NULLIF(TRIM(t.captured_at), ''), p.created_at) ASC, p.id ASC
            LIMIT ?""",
        [*params, lim],
    ).fetchall()

    timeline: list[dict[str, Any]] = []
    for row in rows:
        has_captured = bool(row["captured_at"] and str(row["captured_at"]).strip())
        display_time = str(row["captured_at"]).strip() if has_captured else row["created_at"]
        payload = _safe_json(row["payload"], {})
        cands = payload.get("disease_candidates") or []
        top = max(cands, key=lambda c: c.get("confidence", -1), default={}) if cands else {}
        review_current = bool(
            row["prediction_id"] is not None
            and row["review_prediction_id"] == row["prediction_id"]
            and row["review_action"] in ("confirmed", "corrected")
        )
        timeline.append(
            {
                "photo_id": row["id"],
                "filename": row["filename"],
                "photo_url": f"/api/photos/{row['id']}/image",
                "parcel_name": row["parcel_name"],
                "zone_id": row["zone_id"],
                "field_id": row["field_id"],
                "region": row["region"],
                "is_demo": bool(row["is_demo"]),
                "display_time": display_time,
                "time_basis": "captured_at" if has_captured else "upload_time_only",
                "time_basis_label": "实采/巡检时间" if has_captured else "仅上传时间（无实采时间）",
                "captured_at": row["captured_at"] if has_captured else None,
                "uploaded_at": row["created_at"],
                "prediction": {
                    "prediction_id": row["prediction_id"],
                    "model_version": row["model_version"],
                    "crop": row["pred_crop"] or row["registered_crop"],
                    "label": top.get("label"),
                    "confidence": top.get("confidence"),
                    "predicted_at": row["predicted_at"],
                }
                if row["prediction_id"] is not None
                else None,
                "review": {
                    "review_id": row["review_id"],
                    "action": row["review_action"],
                    "label": row["review_label"],
                    "reviewer": row["reviewer"],
                    "note": row["review_note"],
                    "reviewed_at": row["reviewed_at"],
                    "review_current": review_current,
                }
                if row["review_id"] is not None
                else None,
            }
        )

    return {
        "zone_id": zone_id,
        "field_id": field_id,
        "scope": scope,
        "total": len(timeline),
        "items": timeline,
        "inferred_progression": None,
        "progression_guard_note": "仅按真实拍摄或上传时间并排展示历史原图、模型输出与人工复核记录；缺少实采时间时已明确标为「仅上传时间」，严禁自动推断病情轻重演变趋势。",
    }
