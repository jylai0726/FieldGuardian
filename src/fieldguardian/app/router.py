"""Local simulated Agent router combining crop, season, live sensor climate, history, and visual probing."""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fieldguardian.app.llm_router import query_llm_model_selection

TZ = timezone(timedelta(hours=8))


def now_iso():
    return datetime.now(TZ).isoformat(timespec="seconds")


def _climate_fit_score(model_row, reading, current_month):
    months = json.loads(model_row["applicable_months"] or "[]")
    profile = json.loads(model_row["climate_profile"] or "{}")
    month_hit = (current_month in months) if months else True
    score = 0.45 if month_hit else 0.10
    notes = [f"{'匹配' if month_hit else '非'}高发月份({current_month}月)"]

    if reading:
        temp = float(reading["air_temp_c"])
        hum = float(reading["air_humidity_pct"])
        leaf_wet = float(reading["leaf_wetness_pct"])
        t_range = profile.get("temp_range")
        if isinstance(t_range, list) and len(t_range) == 2:
            if t_range[0] <= temp <= t_range[1]:
                score += 0.28
                notes.append(f"气温{temp:.1f}℃落入高发温区")
            else:
                dist = min(abs(temp - t_range[0]), abs(temp - t_range[1]))
                score += max(0.0, 0.20 - dist * 0.025)
                notes.append(f"气温{temp:.1f}℃偏离高发区")
        h_min = profile.get("humidity_min")
        if h_min is not None:
            if hum >= h_min:
                score += 0.17
                notes.append(f"湿度{hum:.0f}%≥{h_min}%")
            else:
                score += 0.05
        lw_min = profile.get("leaf_wetness_min")
        if lw_min is not None and leaf_wet >= lw_min:
            score += 0.10
            notes.append(f"叶面露水{leaf_wet:.0f}%")
    else:
        score += 0.20
        notes.append("暂无实时传感，仅按季节先验")

    return round(min(1.0, score), 4), "；".join(notes)


def route_batch(
    db, task, photos, adapter=None, upload_dir=None, strategy="local_agent", force_recompute=False
):
    """Run the 5-step simulated Agent reasoning pipeline for a task batch and persist route_decisions."""
    if not force_recompute:
        existing = db.execute(
            "SELECT * FROM route_decisions WHERE task_id=? AND photo_id IS NULL ORDER BY id DESC LIMIT 1",
            (task["id"],),
        ).fetchone()
        if existing:
            return existing

    # Step 1: Retrieve enabled models from the pluggable registry
    models = db.execute(
        "SELECT * FROM registered_models WHERE enabled=1 ORDER BY is_builtin DESC, model_id"
    ).fetchall()
    if not models:
        raise ValueError("模型注册表中暂无已启用的监测模型，请先在「模型注册中心」启用至少一个模型")

    # Step 2: Query zone profile & crop context
    zone = None
    if task["zone_id"]:
        zone = db.execute("SELECT * FROM sensor_zones WHERE id=?", (task["zone_id"],)).fetchone()
    registered_crop = task["crop"] or (zone["crop"] if zone else None)
    current_month = datetime.now(TZ).month

    # Step 3: Fetch latest zone sensor reading + climate context
    reading = None
    if zone:
        reading = db.execute(
            "SELECT * FROM sensor_readings WHERE zone_id=? ORDER BY recorded_at DESC, id DESC LIMIT 1",
            (zone["id"],),
        ).fetchone()

    # Step 4a: Probe up to 3 representative photos visually using the lightweight crop router
    visual_avg = {}
    probed_count = 0
    if adapter and hasattr(adapter, "probe") and upload_dir and photos:
        accum = {}
        for photo in photos[:3]:
            if not photo["storage_key"]:
                continue
            path = Path(upload_dir) / photo["storage_key"]
            if not path.is_file():
                continue
            try:
                probs = adapter.probe(path)
                for k, v in probs.items():
                    accum[k] = accum.get(k, 0.0) + float(v)
                probed_count += 1
            except Exception:
                continue
        if probed_count > 0:
            visual_avg = {k: round(v / probed_count, 4) for k, v in accum.items()}

    # Step 4b: Query zone's recent 30-day disease history
    recent_history = {}
    if zone:
        since = (datetime.now(TZ) - timedelta(days=30)).isoformat(timespec="seconds")
        for row in db.execute(
            """SELECT model_id, primary_target, COUNT(*) cnt FROM severity_reports
            WHERE zone_id=? AND photo_id IS NULL AND severity_level>0 AND created_at>=?
            GROUP BY model_id, primary_target""",
            (zone["id"], since),
        ).fetchall():
            if row["model_id"]:
                recent_history[row["model_id"]] = recent_history.get(row["model_id"], 0) + int(
                    row["cnt"]
                )

    # Step 5: Multi-source weighted synthesis
    candidates = []
    for m in models:
        crops = json.loads(m["applicable_crops"] or "[]")
        crop_score = (
            1.0
            if (registered_crop and registered_crop in crops)
            else (0.35 if not registered_crop else 0.0)
        )
        climate_score, climate_note = _climate_fit_score(m, reading, current_month)
        visual_score = (
            max((visual_avg.get(c, 0.0) for c in crops), default=0.0)
            if visual_avg
            else (0.85 if crop_score == 1.0 else 0.25)
        )
        hist_hits = recent_history.get(m["model_id"], 0)
        hist_score = min(1.0, hist_hits * 0.4) if hist_hits else 0.2

        # Weights: crop prior 0.40, climate/season 0.25, visual probe 0.25, zone history 0.10
        metrics_meta = json.loads(m["metrics_json"] or "{}")
        proto_penalty = 0.12 if metrics_meta.get("weakly_supervised") else 0.0
        total = round(
            max(
                0.0,
                0.40 * crop_score
                + 0.25 * climate_score
                + 0.25 * visual_score
                + 0.10 * hist_score
                - proto_penalty,
            ),
            4,
        )
        reasons = []
        if crop_score == 1.0:
            reasons.append(f"作物先验匹配({registered_crop})")
        elif registered_crop:
            reasons.append(f"非登记作物({registered_crop})")
        reasons.append(climate_note)
        if proto_penalty > 0:
            reasons.append("弱监督检测原型（备选插件）")
        if visual_avg:
            reasons.append(f"视觉初判 {visual_score * 100:.0f}%")
        if hist_hits:
            reasons.append(f"近30天该区历史命中 {hist_hits} 次")

        candidates.append(
            {
                "model_id": m["model_id"],
                "name": m["name"],
                "task_type": m["task_type"],
                "target_type": m["target_type"],
                "applicable_crops": crops,
                "score": total,
                "breakdown": {
                    "crop_prior": round(crop_score, 3),
                    "climate_season": round(climate_score, 3),
                    "visual_probe": round(visual_score, 3),
                    "history_prior": round(hist_score, 3),
                },
                "reason": " · ".join(reasons),
            }
        )

    candidates.sort(key=lambda item: item["score"], reverse=True)
    top = candidates[0]
    visual_top_crop = max(visual_avg, key=visual_avg.get) if visual_avg else None
    conflict = bool(
        registered_crop
        and visual_top_crop
        and visual_top_crop != registered_crop
        and visual_avg.get(visual_top_crop, 0) >= 0.6
    )
    close_margin = len(candidates) > 1 and (candidates[0]["score"] - candidates[1]["score"]) < 0.12
    needs_human = bool(conflict or close_margin or not registered_crop or top["score"] < 0.72)

    # For recheck missions linked to a spray, lock to the exact original model automatically if enabled
    linked_model_id = None
    if task["mission_type"] == "recheck" and task["linked_spray_id"]:
        fs = db.execute(
            "SELECT target_model_id FROM followup_schedules WHERE spray_mission_id=? ORDER BY id DESC LIMIT 1",
            (task["linked_spray_id"],),
        ).fetchone()
        if (
            fs
            and fs["target_model_id"]
            and any(c["model_id"] == fs["target_model_id"] for c in candidates)
        ):
            linked_model_id = fs["target_model_id"]
            needs_human = False

    chosen_id = linked_model_id or top["model_id"]
    llm_result = None
    if strategy == "llm_agent" and not linked_model_id:
        llm_ctx = {
            "zone_name": zone["name"] if zone else None,
            "crop": registered_crop,
            "month": current_month,
            "visual_probe": visual_avg,
            "conflict": conflict,
        }
        llm_result = query_llm_model_selection(context_summary=llm_ctx, candidates=candidates)
        if llm_result:
            chosen_id = llm_result["model_id"]
            needs_human = bool(conflict or llm_result["confidence"] < 0.72)

    approval_status = (
        "auto_approved" if (not needs_human and strategy != "human_always") else "pending"
    )

    climate_summary = (
        f"气温 {reading['air_temp_c']}℃ / 湿度 {reading['air_humidity_pct']}% / 叶面露水 {reading['leaf_wetness_pct']}%"
        if reading
        else "暂无传感实测，按季节先验评估"
    )
    soil_tip = ""
    if zone:
        try:
            st = zone["soil_type"] or "潮土"
            zn = float(zone["soil_zn_mgkg"] if zone["soil_zn_mgkg"] is not None else 1.35)
            fe = float(zone["soil_fe_mgkg"] if zone["soil_fe_mgkg"] is not None else 14.5)
            soil_tip = f"；土壤={st}(pH {zone['soil_ph']})"
            if zn < 1.0 or fe < 4.5:
                soil_tip += "，微量元素偏低(复核黄斑需注意区分缺素黄化)"
        except (KeyError, IndexError, TypeError, ValueError):
            soil_tip = ""
    agent_trace = [
        {
            "step": 1,
            "tool": "list_active_models",
            "title": "检索插件式模型注册表",
            "result": f"共发现 {len(models)} 个已启用模型：{', '.join(m['model_id'] for m in models)}",
        },
        {
            "step": 2,
            "tool": "query_zone_profile",
            "title": "读取监测区域、作物与土壤档案",
            "result": f"区域={zone['name'] if zone else '未绑定'}；登记作物={registered_crop or '未登记'}；生育期={zone['growth_stage'] if zone else '未知'}{soil_tip}",
        },
        {
            "step": 3,
            "tool": "evaluate_climate_fit",
            "title": "融合当前月份与田间气候先验",
            "result": f"当前 {current_month} 月 · {climate_summary}；首选气候契合度 {top['breakdown']['climate_season'] * 100:.0f}%",
        },
        {
            "step": 4,
            "tool": "visual_probe_and_history",
            "title": "代表样本视觉初判与历史病史检索",
            "result": (
                f"抽检 {probed_count} 张图视觉首选={visual_top_crop}({visual_avg.get(visual_top_crop, 0) * 100:.1f}%)"
                if probed_count
                else "未执行视觉预判，依据作物与气候先验排序"
            )
            + (
                f"；区域近30天历史记录命中 {sum(recent_history.values())} 批"
                if recent_history
                else ""
            ),
        },
        {
            "step": 5,
            "tool": "llm_synthesize_decision" if llm_result else "synthesize_decision",
            "title": "LLM 智能体决策与冲突检验" if llm_result else "冲突检验与模型路由合成",
            "result": (
                f"复检任务自动锁定施药前同口径模型 {chosen_id}"
                if linked_model_id
                else (
                    f"外部 LLM ({llm_result['llm_model']}) 推荐 {chosen_id}（置信 {llm_result['confidence'] * 100:.0f}%）：{llm_result['rationale']}"
                    if llm_result
                    else (
                        f"{'LLM 未配置/离线已自动降级至本地确定性基线；' if strategy == 'llm_agent' else ''}"
                        + (
                            f"检测到{'作物与视觉冲突' if conflict else '多候选接近或低置信'}，推荐 {chosen_id}（综合分 {top['score']}），等待人工审核确认"
                            if approval_status == "pending"
                            else f"多源证据一致，自动路由至 {chosen_id}（综合分 {top['score']}），支持人工随时改选"
                        )
                    )
                )
            ),
        },
    ]

    context_snapshot = {
        "zone_id": task["zone_id"],
        "zone_name": zone["name"] if zone else None,
        "crop": registered_crop,
        "month": current_month,
        "sensor_reading": {
            "air_temp_c": reading["air_temp_c"],
            "air_humidity_pct": reading["air_humidity_pct"],
            "leaf_wetness_pct": reading["leaf_wetness_pct"],
        }
        if reading
        else None,
        "visual_probe": visual_avg,
        "conflict": conflict,
        "llm_used": bool(llm_result),
        "llm_model": llm_result["llm_model"] if llm_result else None,
    }

    cur = db.execute(
        """INSERT INTO route_decisions
        (task_id, photo_id, strategy, context_snapshot, agent_trace, candidates_json,
         recommended_model_id, selected_model_id, approval_status, created_at)
        VALUES (?, NULL, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            task["id"],
            strategy,
            json.dumps(context_snapshot, ensure_ascii=False),
            json.dumps(agent_trace, ensure_ascii=False),
            json.dumps(candidates, ensure_ascii=False),
            chosen_id,
            chosen_id,
            approval_status,
            now_iso(),
        ),
    )
    return db.execute("SELECT * FROM route_decisions WHERE id=?", (cur.lastrowid,)).fetchone()
