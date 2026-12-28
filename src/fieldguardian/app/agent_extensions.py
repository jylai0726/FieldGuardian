"""Agronomy Agent Extensions: Multi-Photo Consultation + Soil Deficiency Joint Prescription & 48h Multi-Zone Fleet Planner."""

from __future__ import annotations

import math
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fieldguardian.app.flight_ml import assess_zone_flight
from fieldguardian.app.registry import predict_with_registered_model
from fieldguardian.app.weather import WeatherUnavailable

TZ = timezone(timedelta(hours=8))

_GRADE_LABELS = {
    0: "0级-健康",
    1: "1级-轻度",
    2: "2级-中度",
    3: "3级-重度",
    4: "4级-极重度",
}

_HEALTHY_KEYWORDS = ("健康", "healthy", "normal", "无病")


def _is_healthy_label(label: str | None) -> bool:
    low = str(label or "").strip().lower()
    if not low:
        return True
    return any(k in low for k in _HEALTHY_KEYWORDS)


def _grade_label(level: Any, fallback: str = "") -> str:
    try:
        return _GRADE_LABELS[int(level)]
    except (TypeError, ValueError, KeyError):
        return fallback or "待分级"


def _row_val(row: Any, key: str, default: Any = None) -> Any:
    if row is None:
        return default
    try:
        v = row[key]
        return default if v is None else v
    except (KeyError, IndexError, TypeError):
        return default


def analyze_soil_profile(zone: Any) -> dict[str, Any]:
    """Evaluate 5 Henan farmland soil nutrient factors (N, Zn, B, Fe, pH) and generate quantitative foliar plan."""
    soil_type = str(_row_val(zone, "soil_type", "潮土"))
    ph = float(_row_val(zone, "soil_ph", 7.1))
    n_val = float(_row_val(zone, "soil_n_mgkg", 92.0))
    zn_val = float(_row_val(zone, "soil_zn_mgkg", 1.35))
    b_val = float(_row_val(zone, "soil_b_mgkg", 0.65))
    fe_val = float(_row_val(zone, "soil_fe_mgkg", 14.5))
    area_mu = float(_row_val(zone, "area_mu", 10.0))

    deficiencies: list[dict[str, Any]] = []
    foliar_plan: list[dict[str, Any]] = []
    soil_notes: list[str] = []

    # 1. Available Zinc (Zn) — high fixation in calcareous Henan alluvial soil (潮土 pH >= 7.5)
    if zn_val < 1.0:
        sev = "重度缺锌" if zn_val < 0.6 else "轻中度缺锌"
        alk_note = "（土壤偏碱进一步固定有效锌）" if ph >= 7.5 else ""
        deficiencies.append(
            {
                "element": "Zn",
                "name": "有效锌",
                "value": round(zn_val, 2),
                "unit": "mg/kg",
                "threshold": "≥ 1.0 mg/kg",
                "status": sev,
                "field_symptom": f"叶脉间出现黄白褪绿条纹、节间缩短{alk_note}，易与病毒花叶或早期锈病失绿混淆",
            }
        )
        rate_g = 25.0 if zn_val < 0.6 else 20.0
        foliar_plan.append(
            {
                "element": "Zn",
                "product": "EDTA-螯合锌叶面微肥（纯锌 ≥ 14%）",
                "rate_per_mu": rate_g,
                "unit": "g",
                "total_amount": round(rate_g * area_mu, 1),
                "reason": f"有效锌 {zn_val:.2f} mg/kg < 1.0 临界值",
            }
        )

    # 2. Alkaline-hydrolyzable Nitrogen (N)
    if n_val < 75.0:
        sev = "明显缺氮" if n_val < 55.0 else "轻度偏低"
        deficiencies.append(
            {
                "element": "N",
                "name": "碱解氮",
                "value": round(n_val, 1),
                "unit": "mg/kg",
                "threshold": "≥ 75.0 mg/kg",
                "status": sev,
                "field_symptom": "下部老叶自叶尖向下均匀褪绿黄化、长势弱，易与生理早衰或叶枯病初期混淆",
            }
        )
        rate_g = 150.0
        foliar_plan.append(
            {
                "element": "N",
                "product": "叶面尿素（1%）+ 磷酸二氢钾（0.3%）复合营养液",
                "rate_per_mu": rate_g,
                "unit": "g",
                "total_amount": round(rate_g * area_mu, 1),
                "reason": f"碱解氮 {n_val:.1f} mg/kg < 75.0 临界值",
            }
        )

    # 3. Available Boron (B)
    if b_val < 0.55:
        sev = "明显缺硼" if b_val < 0.35 else "轻度偏低"
        deficiencies.append(
            {
                "element": "B",
                "name": "有效硼",
                "value": round(b_val, 2),
                "unit": "mg/kg",
                "threshold": "≥ 0.55 mg/kg",
                "status": sev,
                "field_symptom": "新叶卷曲皱缩、花而不实或穗部结实率下降，抗逆性变差",
            }
        )
        rate_ml = 15.0
        foliar_plan.append(
            {
                "element": "B",
                "product": "流体硼 / 四水八硼酸钠叶面肥（纯硼 ≥ 150 g/L）",
                "rate_per_mu": rate_ml,
                "unit": "mL",
                "total_amount": round(rate_ml * area_mu, 1),
                "reason": f"有效硼 {b_val:.2f} mg/kg < 0.55 临界值",
            }
        )

    # 4. Available Iron (Fe) — susceptible to lime-induced chlorosis when pH >= 7.8
    if fe_val < 5.0 or (ph >= 7.8 and fe_val < 12.0):
        sev = "明显缺铁" if fe_val < 5.0 else "碱性诱发潜在缺铁"
        deficiencies.append(
            {
                "element": "Fe",
                "name": "有效铁",
                "value": round(fe_val, 1),
                "unit": "mg/kg",
                "threshold": "≥ 5.0 mg/kg (pH≥7.8 需 ≥ 12.0)",
                "status": sev,
                "field_symptom": "上部幼叶脉间失绿发黄发白、叶脉保持绿色网纹，易与病毒黄化花叶混淆",
            }
        )
        rate_g = 25.0
        foliar_plan.append(
            {
                "element": "Fe",
                "product": "EDTA-螯合铁叶面肥（纯铁 ≥ 13%）",
                "rate_per_mu": rate_g,
                "unit": "g",
                "total_amount": round(rate_g * area_mu, 1),
                "reason": f"有效铁 {fe_val:.1f} mg/kg（pH {ph:.1f}）存在失绿风险",
            }
        )

    # 5. Soil pH buffering notes
    if ph > 7.8:
        soil_notes.append(
            f"土壤偏碱（pH {ph:.1f}），根际易固定 Zn/Fe 微量元素，建议叶面螯合补微并配合增施腐熟有机肥。"
        )
    elif ph < 5.8:
        soil_notes.append(
            f"土壤偏酸（pH {ph:.1f}），易影响根系活力与养分吸收，建议下季整地配施钙镁磷肥调节酸度。"
        )

    if not deficiencies:
        status = "balanced"
        status_label = "养分均衡（无明显微素缺乏）"
    elif len(deficiencies) == 1:
        status = "mild_deficiency"
        status_label = f"单项微素偏低（{deficiencies[0]['name']}）"
    else:
        status = "multi_deficiency"
        status_label = f"多项微素偏低（{' / '.join(d['name'] for d in deficiencies)}）"

    tank_mix_guidance = (
        "二次稀释桶混规范：先溶解螯合微肥/水溶肥，再加入悬浮剂（SC）或水分散粒剂（WG），最后加乳油；"
        "切勿与波尔多液等强碱性铜制剂混配，药液 pH 控制在 6.0–7.0 现配现用。"
        if foliar_plan
        else "土壤微素指标均衡，无需额外添加叶面微肥，按标准杀菌剂单剂/复配方案执行即可。"
    )

    return {
        "soil_type": soil_type,
        "soil_ph": round(ph, 2),
        "soil_n_mgkg": round(n_val, 1),
        "soil_zn_mgkg": round(zn_val, 2),
        "soil_b_mgkg": round(b_val, 2),
        "soil_fe_mgkg": round(fe_val, 1),
        "area_mu": area_mu,
        "status": status,
        "status_label": status_label,
        "deficiencies": deficiencies,
        "foliar_plan": foliar_plan,
        "foliar_water_liters": round(area_mu * 2.0, 2) if foliar_plan else 0.0,
        "soil_notes": soil_notes,
        "tank_mix_guidance": tank_mix_guidance,
    }


def _select_model_for_photo(
    db, app, image_path: Path, crop_hint: str, requested_model_id: str
) -> str:
    if requested_model_id:
        return requested_model_id
    crop_to_model = {
        "wheat": "wheat_disease_v2",
        "corn": "corn_disease_v2",
        "soybean": "soybean_disease_v2",
    }
    routed_crop = crop_hint
    adapter = app.config.get("MODEL_ADAPTER")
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
    if exists:
        return model_id
    first_m = db.execute(
        "SELECT model_id FROM registered_models WHERE enabled=1 ORDER BY is_builtin DESC LIMIT 1"
    ).fetchone()
    return first_m["model_id"] if first_m else model_id


def consult_multi_photos_with_soil(
    db, app, zone: Any, *, image_paths: list[Path] | None = None, model_id: str = ""
) -> dict[str, Any]:
    """Run batch ONNX inference across 1–5 parcel photos, aggregate parcel DI, and cross-check soil nutrients."""
    if not zone:
        return {"error": "未找到目标监测区，无法执行多图会诊与土壤缺素鉴别"}

    soil_audit = analyze_soil_profile(zone)
    adapter = app.config.get("MODEL_ADAPTER")
    valid_paths = [p for p in (image_paths or []) if p.is_file()][:5]

    photo_results: list[dict[str, Any]] = []
    source_mode = "multi_photo_batch" if valid_paths else "parcel_history_reports"

    if valid_paths:
        for idx, p in enumerate(valid_paths, start=1):
            mid = _select_model_for_photo(db, app, p, zone["crop"] or "wheat", model_id.strip())
            res = predict_with_registered_model(db, mid, p, fallback_adapter=adapter)
            sev = int(res.get("severity_level") or 0)
            di = float(
                res.get("disease_index") if res.get("disease_index") is not None else sev * 25.0
            )
            disp_name = re.sub(r"^[0-9a-f]{8}_", "", p.name)
            photo_results.append(
                {
                    "index": idx,
                    "file_name": disp_name,
                    "model_id": mid,
                    "inference_backend": res.get("inference_backend"),
                    "inference_ms": round(float(res.get("inference_ms") or 0.0), 1),
                    "primary_label": res.get("primary_label") or "未知",
                    "confidence": round(float(res.get("confidence") or 0.0), 4),
                    "severity_level": sev,
                    "grade_label": res.get("grade_label") or _grade_label(sev),
                    "disease_index": round(di, 1),
                    "lesion_area_ratio": round(float(res.get("lesion_area_ratio") or 0.0), 4),
                    "detection_count": int(res.get("detection_count") or 0),
                    "ood_flag": bool(res.get("ood_flag", False)),
                    "needs_review": bool(res.get("needs_review", False)),
                }
            )
    else:
        # Fallback cleanly to recent parcel severity reports when user runs soil differential audit without uploading
        reps = db.execute(
            """SELECT id, model_id, primary_target, lesion_area_ratio, detection_count,
                      severity_level, manual_override_level, disease_index, grade_label, created_at
               FROM severity_reports
               WHERE zone_id=?
               ORDER BY id DESC LIMIT 3""",
            (zone["id"],),
        ).fetchall()
        for idx, rep in enumerate(reps, start=1):
            lvl = (
                int(rep["manual_override_level"])
                if rep["manual_override_level"] is not None
                else int(rep["severity_level"] or 0)
            )
            di = float(rep["disease_index"] if rep["disease_index"] is not None else lvl * 25.0)
            photo_results.append(
                {
                    "index": idx,
                    "file_name": f"历史病情报告 #{rep['id']}",
                    "report_id": rep["id"],
                    "model_id": rep["model_id"] or "parcel_history",
                    "inference_backend": "historical_report",
                    "inference_ms": 0.0,
                    "primary_label": rep["primary_target"],
                    "confidence": 0.85,
                    "severity_level": lvl,
                    "grade_label": _grade_label(lvl, rep["grade_label"]),
                    "disease_index": round(di, 1),
                    "lesion_area_ratio": round(float(rep["lesion_area_ratio"] or 0.0), 4),
                    "detection_count": int(rep["detection_count"] or 0),
                    "ood_flag": False,
                    "needs_review": False,
                }
            )

    # ---- Parcel-level visual consensus aggregation ----
    photo_count = len(photo_results)
    ood_count = sum(1 for r in photo_results if r["ood_flag"] or r["needs_review"])
    diseased_items = [
        r
        for r in photo_results
        if not _is_healthy_label(r["primary_label"]) and r["severity_level"] >= 1
    ]
    non_ood_diseased = [r for r in diseased_items if not r["ood_flag"]]

    if photo_count == 0:
        primary_target = "未检出病害（尚无近期巡检图像）"
        parcel_di = 0.0
        max_sev = 0
        rec_sev = 0
        mean_conf = 0.0
        agreement_count = 0
        agreement_ratio = 0.0
    else:
        weight_pool = non_ood_diseased or diseased_items or photo_results
        label_scores: dict[str, float] = {}
        for item in weight_pool:
            lbl = str(item["primary_label"])
            label_scores[lbl] = label_scores.get(lbl, 0.0) + max(0.1, float(item["confidence"]))
        primary_target = max(label_scores.items(), key=lambda kv: kv[1])[0]
        agreement_count = sum(1 for r in photo_results if r["primary_label"] == primary_target)
        agreement_ratio = round(agreement_count / photo_count, 2)

        total_w = sum(max(0.1, float(r["confidence"])) for r in photo_results)
        parcel_di = round(
            sum(float(r["disease_index"]) * max(0.1, float(r["confidence"])) for r in photo_results)
            / max(total_w, 1e-6),
            1,
        )
        mean_conf = round(
            sum(float(r["confidence"]) for r in photo_results) / photo_count,
            4,
        )
        max_sev = max(int(r["severity_level"]) for r in photo_results)
        if non_ood_diseased:
            avg_d_sev = sum(int(r["severity_level"]) for r in non_ood_diseased) / len(
                non_ood_diseased
            )
            rec_sev = min(4, max(1, math.ceil(avg_d_sev)))
        elif diseased_items and ood_count < photo_count:
            rec_sev = max_sev
        else:
            rec_sev = 0

    needs_manual_review = photo_count > 0 and (
        ood_count > photo_count / 2 or (mean_conf < 0.55 and source_mode == "multi_photo_batch")
    )

    consensus = {
        "source_mode": source_mode,
        "photo_count": photo_count,
        "ood_count": ood_count,
        "agreement_count": agreement_count,
        "agreement_ratio": agreement_ratio,
        "primary_target": primary_target,
        "parcel_disease_index": parcel_di,
        "max_severity_level": max_sev,
        "recommended_severity_level": rec_sev,
        "grade_label": _grade_label(rec_sev),
        "mean_confidence": mean_conf,
        "needs_manual_review": needs_manual_review,
        "latest_report_id": photo_results[0].get("report_id") if photo_results else None,
    }

    # ---- Differential Diagnosis: Infectious Disease vs Soil Nutrient Deficiency ----
    has_disease = rec_sev >= 1 and not _is_healthy_label(primary_target)
    has_deficiency = len(soil_audit["deficiencies"]) > 0
    def_names = "、".join(d["name"] for d in soil_audit["deficiencies"])
    reasons: list[str] = []

    if has_disease and has_deficiency:
        verdict_code = "co_stress_fungal_and_deficiency"
        verdict_title = "侵染性病害 + 土壤缺素复合胁迫（建议杀菌剂 + 叶面微肥联合处方）"
        recommended_action = "joint_fungicide_foliar"
        reasons.append(
            f"视觉会诊检出「{primary_target}」（地块综合 DI={parcel_di}，推荐处置等级 {_grade_label(rec_sev)}）"
        )
        reasons.append(
            f"地块土壤（{soil_audit['soil_type']}，pH {soil_audit['soil_ph']}）检出 {def_names} 偏低，叶片抗逆能力下降会加速病斑扩展"
        )
        reasons.append(
            "采用「针对性杀菌剂 + 螯合叶面微肥」一次飞防桶混联施，可兼顾控病与促健复壮，减少一次无人机作业成本"
        )
    elif (not has_disease) and has_deficiency:
        verdict_code = "suspected_nutrient_deficiency_only"
        verdict_title = "疑似生理性缺素黄化（未检出明确侵染性病害，建议仅施叶面微肥矫正）"
        recommended_action = "foliar_only"
        if ood_count > 0:
            reasons.append(
                f"视觉模型对 {ood_count}/{photo_count} 张样本触发 OOD/低置信度预警，无典型真菌孢子堆或水渍坏死斑特征"
            )
        else:
            reasons.append(
                "多图会诊未检出侵染性病害病斑，田间黄化/长势偏弱大概率为非侵染性生理症状"
            )
        reasons.append(
            f"土壤档案显示 {def_names} 低于临界阈值（{soil_audit['soil_type']}，pH {soil_audit['soil_ph']}），与田间失绿表型高度吻合"
        )
        reasons.append(
            "切勿盲目喷施杀菌剂（既增加药耗又易诱发抗性），建议先实施叶面微肥矫正并在 5–7 天后复查转绿情况"
        )
    elif has_disease and (not has_deficiency):
        verdict_code = "infectious_disease_only"
        verdict_title = "明确侵染性病害（土壤养分均衡，按分级杀菌剂处方精准防控）"
        recommended_action = "fungicide_only"
        reasons.append(
            f"视觉会诊明确检出「{primary_target}」（地块综合 DI={parcel_di}，推荐处置等级 {_grade_label(rec_sev)}）"
        )
        reasons.append(
            f"土壤微素指标（N {soil_audit['soil_n_mgkg']} / Zn {soil_audit['soil_zn_mgkg']} / B {soil_audit['soil_b_mgkg']} / Fe {soil_audit['soil_fe_mgkg']}）均处健康区间"
        )
    else:
        verdict_code = "healthy_balanced"
        verdict_title = "叶片健康且土壤养分均衡（无需施药，维持常规巡检）"
        recommended_action = "observe_only"
        reasons.append(
            "当前未检出侵染性病害，且地块土壤氮锌硼铁与 pH 均处于适宜区间，建议维持 48h 常规无人机巡田。"
        )

    return {
        "zone_id": zone["id"],
        "zone_name": zone["name"],
        "crop": zone["crop"],
        "area_mu": zone["area_mu"],
        "photo_results": photo_results,
        "consensus": consensus,
        "soil_audit": soil_audit,
        "differential_diagnosis": {
            "verdict_code": verdict_code,
            "verdict_title": verdict_title,
            "recommended_action": recommended_action,
            "needs_fungicide": has_disease,
            "needs_foliar": has_deficiency,
            "reasoning": reasons,
        },
    }


# ---------------------------------------------------------------------------
# Direction #1: Multi-Zone Collaborative Fleet & 48h Weather Window Planner
# ---------------------------------------------------------------------------


def _synthesize_48h_hours_from_sensor(
    reading: Any, start_dt: datetime, horizon_hours: int
) -> list[dict[str, Any]]:
    """Build deterministic 48h diurnal forecast anchored on real zone sensor telemetry when offline."""
    base_temp = float(_row_val(reading, "air_temp_c", 20.0))
    base_wind = float(_row_val(reading, "wind_speed_ms", 2.2))
    base_gust = float(_row_val(reading, "wind_gust_ms", max(base_wind * 1.4, 3.2)))
    base_rain = float(_row_val(reading, "rainfall_mm", 0.0))

    rows: list[dict[str, Any]] = []
    cur = start_dt.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    for idx in range(horizon_hours):
        dt = cur + timedelta(hours=idx)
        hr = dt.hour
        # Diurnal curve: cooler & calmer around 06:00-09:00 and 16:00-18:00; warmer & gustier 12:00-15:00
        diurnal = math.sin((hr - 8) * math.pi / 12.0)
        temp = round(base_temp + diurnal * 4.5, 1)
        # If current reading is stormy/windy, decay gradually over 6-14h so planner finds realistic calm recovery window
        calm_decay = 1.0 if idx < 4 else max(0.38, 1.0 - (idx - 3) * 0.045)
        wind_mod = 0.72 if hr in (6, 7, 8, 17, 18) else (1.18 if 12 <= hr <= 15 else 0.92)
        wind = round(max(0.5, base_wind * calm_decay * wind_mod), 2)
        gust = round(max(wind * 1.35, base_gust * calm_decay * wind_mod), 2)
        rain = round(base_rain if (base_rain > 0 and idx < 6) else 0.0, 2)
        is_day = 1 if 6 <= hr <= 19 else 0
        rows.append(
            {
                "at": dt.isoformat(timespec="minutes"),
                "temperature": temp,
                "wind": wind,
                "gust": gust,
                "rain": rain,
                "visibility": 10000.0 if rain == 0 else 4500.0,
                "code": 61 if rain > 0 else 1,
                "is_day": is_day,
                "weather": "小雨" if rain > 0 else "多云间晴",
                "missing": [],
            }
        )
    return rows


def _fetch_zone_48h_hours(
    app, zone: Any, reading: Any, now_dt: datetime, horizon_hours: int
) -> tuple[list[dict[str, Any]], str, str]:
    provider = app.extensions.get("weather_provider") if hasattr(app, "extensions") else None
    lat = float(_row_val(zone, "latitude", 34.75))
    lon = float(_row_val(zone, "longitude", 113.65))

    use_live = provider is not None
    # In automated unit tests without an injected mock adapter, avoid 12s external HTTP timeouts
    if use_live and app.config.get("TESTING") and type(provider).__name__ == "OpenMeteo":
        cache_key = (round(lat, 5), round(lon, 5))
        if cache_key not in getattr(provider, "cache", {}):
            use_live = False

    if use_live:
        try:
            fc = provider.forecast(lat, lon)
            raw_hours = fc.get("hours") or []
            future_rows = []
            cutoff = now_dt + timedelta(hours=horizon_hours)
            for row in raw_hours:
                try:
                    dt = datetime.fromisoformat(str(row["at"]))
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=TZ)
                except Exception:
                    continue
                if now_dt <= dt <= cutoff:
                    future_rows.append(row)
            if future_rows:
                fetched_at = str(fc.get("fetched_at") or now_dt.isoformat(timespec="seconds"))
                return future_rows[:horizon_hours], "open_meteo_48h", fetched_at
        except (WeatherUnavailable, Exception):
            pass

    gen_at = str(_row_val(reading, "recorded_at") or now_dt.isoformat(timespec="seconds"))
    return (
        _synthesize_48h_hours_from_sensor(reading, now_dt, horizon_hours),
        "local_sensor_diurnal_model",
        gen_at,
    )


def _score_forecast_hour(row: dict[str, Any], mission_type: str) -> tuple[bool, float, list[str]]:
    """Score one forecast hour strictly against physical UAV safety limits."""
    reasons: list[str] = []
    if row.get("missing"):
        return False, 0.0, ["预报字段缺失"]

    wind = float(row.get("wind") if row.get("wind") is not None else 99.0)
    gust = float(row.get("gust") if row.get("gust") is not None else 99.0)
    rain = float(row.get("rain") if row.get("rain") is not None else 99.0)
    temp = float(row.get("temperature") if row.get("temperature") is not None else 20.0)
    vis = float(row.get("visibility") if row.get("visibility") is not None else 10000.0)
    is_day = int(row.get("is_day") if row.get("is_day") is not None else 1)

    is_spray = mission_type == "spray"
    max_wind = 5.0 if is_spray else 7.0
    max_gust = 8.0 if is_spray else 10.0
    min_temp = 8.0 if is_spray else 0.0
    max_temp = 31.0 if is_spray else 38.0

    if is_day != 1:
        reasons.append("夜间低照度")
    if rain > 0.05:
        reasons.append(f"预报降水 {rain:.1f} mm")
    if wind > max_wind:
        reasons.append(f"风速 {wind:.1f} m/s > {max_wind}")
    if gust > max_gust:
        reasons.append(f"阵风 {gust:.1f} m/s > {max_gust}")
    if temp < min_temp or temp > max_temp:
        reasons.append(f"气温 {temp:.1f}℃ 超出 [{min_temp}, {max_temp}]")
    if vis < 1500:
        reasons.append(f"能见度 {int(vis)} m 偏低")

    if reasons:
        return False, 0.0, reasons

    score = 100.0
    score -= max(0.0, wind - 1.5) * (9.5 if is_spray else 6.0)
    score -= max(0.0, gust - 3.0) * (4.0 if is_spray else 2.5)
    score -= max(0.0, temp - 25.0) * (3.0 if is_spray else 1.2)
    try:
        hr = datetime.fromisoformat(str(row["at"])).hour
    except Exception:
        hr = 9
    if is_spray and 12 <= hr <= 15:
        score -= 10.0  # Midday evaporation / thermal drift penalty
    elif is_spray and hr in (7, 8, 9, 16, 17):
        score += 4.0  # Ideal calm golden spray window

    return True, round(max(35.0, min(99.5, score)), 1), []


def _parse_iso_tz(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=TZ)
        return dt
    except ValueError:
        return None


def _forecast_source_label(src: str) -> str:
    if src == "open_meteo_48h":
        return "Open-Meteo 48h 实测预报"
    return "本机传感昼夜推演（离线草案）"


def plan_multi_zone_flight_schedule(db, app, args: dict[str, Any]) -> dict[str, Any]:
    """Compute conflict-free multi-zone UAV sortie schedule over next 48h with battery/tank logistics."""
    mission_type = (
        "scout" if str(args.get("mission_type") or "spray").lower() == "scout" else "spray"
    )
    horizon_hours = max(12, min(72, int(args.get("horizon_hours") or 48)))
    drone_count = max(1, min(4, int(args.get("drone_count") or 1)))
    battery_endurance_min = max(10, min(60, int(args.get("battery_endurance_min") or 25)))
    tank_capacity_l = max(5.0, min(60.0, float(args.get("tank_capacity_l") or 16.0)))
    approval_ttl_min = max(5, min(240, int(args.get("approval_ttl_minutes") or 30)))
    turnaround_min = 15

    req_zone_ids = args.get("zone_ids")
    if isinstance(req_zone_ids, list) and req_zone_ids:
        placeholders = ",".join("?" for _ in req_zone_ids)
        zones = db.execute(
            f"SELECT * FROM sensor_zones WHERE enabled=1 AND id IN ({placeholders}) ORDER BY id",
            tuple(str(z) for z in req_zone_ids),
        ).fetchall()
    else:
        zones = db.execute("SELECT * FROM sensor_zones WHERE enabled=1 ORDER BY id").fetchall()

    if not zones:
        return {"error": "未找到已启用的农田监测区，无法规划多田块排班"}

    now_dt = _parse_iso_tz(args.get("now_iso")) or datetime.now(TZ)
    zone_candidates: list[dict[str, Any]] = []
    forecast_sources: set[str] = set()
    zone_forecast_sources: list[dict[str, Any]] = []
    missing_evidence: list[str] = []

    for z in zones:
        reading = db.execute(
            "SELECT * FROM sensor_readings WHERE zone_id=? ORDER BY id DESC LIMIT 1", (z["id"],)
        ).fetchone()
        rep = db.execute(
            "SELECT * FROM severity_reports WHERE zone_id=? ORDER BY id DESC LIMIT 1", (z["id"],)
        ).fetchone()
        last_disp = db.execute(
            "SELECT created_at FROM flight_dispatches WHERE zone_id=? AND status IN ('scheduled','dispatched','completed') ORDER BY id DESC LIMIT 1",
            (z["id"],),
        ).fetchone()

        sev_lvl = 0
        primary_disease = "常规预防/待巡检"
        if rep:
            sev_lvl = (
                int(rep["manual_override_level"])
                if rep["manual_override_level"] is not None
                else int(rep["severity_level"] or 0)
            )
            primary_disease = rep["primary_target"]

        hours_since_last = 999.0
        if last_disp and last_disp["created_at"]:
            ldt = _parse_iso_tz(str(last_disp["created_at"]))
            if ldt is not None:
                hours_since_last = max(0.0, (now_dt - ldt).total_seconds() / 3600.0)
        overdue = hours_since_last >= float(z["scout_interval_hours"] or 48)

        cur_assess = None
        if reading:
            try:
                _, cur_assess = assess_zone_flight(
                    db, z, mission_type=mission_type, model_dir=app.config.get("FLIGHT_MODEL_DIR")
                )
            except Exception:
                cur_assess = None

        hours, fc_src, fc_gen_at = _fetch_zone_48h_hours(app, z, reading, now_dt, horizon_hours)
        is_live_fc = fc_src == "open_meteo_48h"
        forecast_sources.add(fc_src)
        sensor_reading_id = int(reading["id"]) if reading else None
        sensor_recorded_at = str(reading["recorded_at"]) if reading else None

        zone_forecast_sources.append(
            {
                "zone_id": z["id"],
                "zone_name": z["name"],
                "forecast_source": fc_src,
                "forecast_source_label": _forecast_source_label(fc_src),
                "is_live_forecast": is_live_fc,
                "forecast_generated_at": fc_gen_at,
                "sensor_reading_id": sensor_reading_id,
                "sensor_recorded_at": sensor_recorded_at,
            }
        )
        if not is_live_fc:
            missing_evidence.append(
                f"{z['name']}：缺少在线 48h 实测气象预报，当前仅由本机传感数据离线昼夜推演（草案）"
            )
        if not reading:
            missing_evidence.append(f"{z['name']}：缺少实测田间传感器记录")

        safe_slots: list[dict[str, Any]] = []
        blocked_samples: list[str] = []
        for row in hours:
            ok, sc, reasons = _score_forecast_hour(row, mission_type)
            slot_dt = _parse_iso_tz(str(row.get("at") or ""))
            if slot_dt is None:
                continue
            if ok:
                safe_slots.append(
                    {
                        "dt": slot_dt,
                        "at": slot_dt.isoformat(timespec="minutes"),
                        "score": sc,
                        "wind": row.get("wind"),
                        "gust": row.get("gust"),
                        "temp": row.get("temperature"),
                        "rain": row.get("rain"),
                        "weather": row.get("weather", "晴/多云"),
                    }
                )
            elif len(blocked_samples) < 3 and reasons:
                blocked_samples.append(
                    f"{slot_dt.strftime('%m-%d %H:%M')}({'/'.join(reasons[:2])})"
                )

        area_mu = float(z["area_mu"] or 10.0)
        eff_rate_mu_per_min = 1.4 if mission_type == "spray" else 2.8
        flight_min = math.ceil(area_mu / eff_rate_mu_per_min) + 8
        battery_packs = max(1, math.ceil(flight_min / battery_endurance_min))
        water_liters = round(area_mu * 2.0, 1) if mission_type == "spray" else 0.0
        tank_refills = (
            max(1, math.ceil(water_liters / tank_capacity_l)) if mission_type == "spray" else 0
        )

        urgency = round(
            sev_lvl * 25.0
            + (15.0 if overdue else 0.0)
            + min(15.0, area_mu * 0.6)
            + (8.0 if len(safe_slots) <= 6 else 0.0),
            1,
        )
        zone_candidates.append(
            {
                "zone": z,
                "area_mu": area_mu,
                "severity_level": sev_lvl,
                "primary_disease": primary_disease,
                "overdue": overdue,
                "urgency": urgency,
                "flight_minutes": flight_min,
                "battery_packs": battery_packs,
                "water_liters": water_liters,
                "tank_refills": tank_refills,
                "current_grade": cur_assess["grade"] if cur_assess else "-",
                "current_score": cur_assess["ml_score"] if cur_assess else None,
                "forecast_source": fc_src,
                "forecast_source_label": _forecast_source_label(fc_src),
                "is_live_forecast": is_live_fc,
                "forecast_generated_at": fc_gen_at,
                "sensor_reading_id": sensor_reading_id,
                "sensor_recorded_at": sensor_recorded_at,
                "required_interval_hours": float(z["scout_interval_hours"] or 48),
                "safe_slots": safe_slots,
                "blocked_samples": blocked_samples,
            }
        )

    zone_candidates.sort(
        key=lambda item: (-item["urgency"], len(item["safe_slots"]), item["zone"]["id"])
    )

    uav_busy: dict[str, list[tuple[datetime, datetime]]] = {
        f"UAV-{i}": [] for i in range(1, drone_count + 1)
    }
    scheduled: list[dict[str, Any]] = []
    deferred: list[dict[str, Any]] = []
    conflict_resolutions: list[str] = []
    default_expires_dt = now_dt + timedelta(minutes=approval_ttl_min)

    for item in zone_candidates:
        z = item["zone"]
        dur = timedelta(minutes=item["flight_minutes"])
        buf = timedelta(minutes=turnaround_min)
        slots = item["safe_slots"]

        if not slots:
            deferred.append(
                {
                    "zone_id": z["id"],
                    "zone_name": z["name"],
                    "crop": z["crop"],
                    "area_mu": item["area_mu"],
                    "severity_level": item["severity_level"],
                    "primary_disease": item["primary_disease"],
                    "forecast_source": item["forecast_source"],
                    "forecast_source_label": item["forecast_source_label"],
                    "forecast_generated_at": item["forecast_generated_at"],
                    "sensor_reading_id": item["sensor_reading_id"],
                    "status": "deferred",
                    "blocking_reasons": item["blocked_samples"]
                    or ["未来 48h 气象条件均不满足安全硬阈值"],
                }
            )
            continue

        ranked_slots = sorted(
            slots,
            key=lambda s: (
                -(s["score"] - 0.35 * max(0.0, (s["dt"] - now_dt).total_seconds() / 3600.0))
            ),
        )

        chosen = None
        chosen_uav = None
        shifted_reason = None
        best_ideal_at = ranked_slots[0]["at"]

        for s_idx, slot in enumerate(ranked_slots):
            for offset_min in (0, 30):
                start_t = slot["dt"] + timedelta(minutes=offset_min)
                end_t = start_t + dur
                end_with_buf = end_t + buf
                for uav_name, intervals in uav_busy.items():
                    overlap = any(
                        not (end_with_buf <= b_start or start_t >= b_end)
                        for b_start, b_end in intervals
                    )
                    if not overlap:
                        chosen = (slot, start_t, end_t, end_with_buf)
                        chosen_uav = uav_name
                        if s_idx > 0 or offset_min > 0:
                            shifted_reason = (
                                f"「{z['name']}」首选窗口 {best_ideal_at[5:16].replace('T', ' ')} 与前序航次冲突，"
                                f"已自动错峰排至 {chosen_uav} · {start_t.strftime('%m-%d %H:%M')}（含 {turnaround_min} min 换电/补液缓冲）"
                            )
                        break
                if chosen:
                    break
            if chosen:
                break

        if not chosen or not chosen_uav:
            deferred.append(
                {
                    "zone_id": z["id"],
                    "zone_name": z["name"],
                    "crop": z["crop"],
                    "area_mu": item["area_mu"],
                    "severity_level": item["severity_level"],
                    "primary_disease": item["primary_disease"],
                    "forecast_source": item["forecast_source"],
                    "forecast_source_label": item["forecast_source_label"],
                    "forecast_generated_at": item["forecast_generated_at"],
                    "sensor_reading_id": item["sensor_reading_id"],
                    "status": "deferred",
                    "blocking_reasons": ["可用无人机航次已排满，建议增加并发无人机或延长排班窗口"],
                }
            )
            continue

        slot, start_t, end_t, end_with_buf = chosen
        uav_busy[chosen_uav].append((start_t, end_with_buf))
        if shifted_reason:
            conflict_resolutions.append(shifted_reason)

        sortie_exp = min(default_expires_dt, start_t).isoformat(timespec="seconds")
        scheduled.append(
            {
                "sortie_no": len(scheduled) + 1,
                "uav_id": chosen_uav,
                "zone_id": z["id"],
                "zone_name": z["name"],
                "crop": z["crop"],
                "area_mu": item["area_mu"],
                "severity_level": item["severity_level"],
                "primary_disease": item["primary_disease"],
                "urgency_score": item["urgency"],
                "start_at": start_t.isoformat(timespec="minutes"),
                "end_at": end_t.isoformat(timespec="minutes"),
                "window_label": f"{start_t.strftime('%m-%d %H:%M')}–{end_t.strftime('%H:%M')}",
                "window_score": slot["score"],
                "forecast_source": item["forecast_source"],
                "forecast_source_label": item["forecast_source_label"],
                "is_live_forecast": item["is_live_forecast"],
                "forecast_generated_at": item["forecast_generated_at"],
                "sensor_reading_id": item["sensor_reading_id"],
                "sensor_recorded_at": item["sensor_recorded_at"],
                "required_interval_hours": item["required_interval_hours"],
                "approval_version": 1,
                "expires_at": sortie_exp,
                "forecast_weather": {
                    "weather": slot["weather"],
                    "wind_ms": slot["wind"],
                    "gust_ms": slot["gust"],
                    "temp_c": slot["temp"],
                    "rain_mm": slot["rain"],
                },
                "flight_minutes": item["flight_minutes"],
                "battery_packs": item["battery_packs"],
                "water_liters": item["water_liters"],
                "tank_refills": item["tank_refills"],
                "turnaround_buffer_min": turnaround_min,
                "current_grade": item["current_grade"],
            }
        )

    scheduled.sort(key=lambda s: (s["start_at"], s["uav_id"]))
    for idx, s in enumerate(scheduled, start=1):
        s["sortie_no"] = idx

    plan_expires_dt = default_expires_dt
    if scheduled:
        earliest_start = _parse_iso_tz(scheduled[0]["start_at"])
        if earliest_start is not None and earliest_start < plan_expires_dt:
            plan_expires_dt = earliest_start

    has_live_sortie = any(s["is_live_forecast"] for s in scheduled)
    has_offline_sorties = any(not s["is_live_forecast"] for s in scheduled)
    is_draft_only = bool(scheduled) and not has_live_sortie

    return {
        "mission_type": mission_type,
        "mission_label": "植保喷洒" if mission_type == "spray" else "航拍巡检",
        "horizon_hours": horizon_hours,
        "drone_count": drone_count,
        "battery_endurance_min": battery_endurance_min,
        "tank_capacity_l": tank_capacity_l,
        "approval_version": 1,
        "generated_at": now_dt.isoformat(timespec="seconds"),
        "expires_at": plan_expires_dt.isoformat(timespec="seconds"),
        "forecast_sources": sorted(forecast_sources),
        "zone_forecast_sources": zone_forecast_sources,
        "is_draft_only": is_draft_only,
        "has_offline_sorties": has_offline_sorties,
        "missing_evidence": missing_evidence,
        "total_zones": len(zones),
        "scheduled_count": len(scheduled),
        "deferred_count": len(deferred),
        "total_area_mu": round(sum(s["area_mu"] for s in scheduled), 1),
        "total_flight_minutes": sum(s["flight_minutes"] for s in scheduled),
        "total_battery_packs": sum(s["battery_packs"] for s in scheduled),
        "total_water_liters": round(sum(s["water_liters"] for s in scheduled), 1),
        "total_tank_refills": sum(s["tank_refills"] for s in scheduled),
        "scheduled_sorties": scheduled,
        "deferred_zones": deferred,
        "conflict_resolutions": conflict_resolutions,
    }


def revalidate_flight_plan(
    db,
    app,
    plan: dict[str, Any],
    *,
    plan_id: str | None = None,
    plan_version: int = 1,
    expires_at: str | None = None,
    now_dt: datetime | None = None,
) -> dict[str, Any]:
    """Revalidate a pending multi-zone flight schedule right before HITL confirmation.

    Checks (outside DB write lock for forecast fetches):
    1. Plan expiry & sortie window freshness
    2. Offline-only / missing live forecast draft gate
    3. Fresh per-zone forecast & latest sensor reading safety comparison (before vs after diff)
    4. Overlapping / duplicate scheduled or dispatched sorties (zone & UAV)
    5. Zone business interval constraint (`scout_interval_hours`)
    """
    now = now_dt or datetime.now(TZ)
    mission_type = str(plan.get("mission_type") or "spray")
    horizon_hours = max(12, min(72, int(plan.get("horizon_hours") or 48)))
    sorties = plan.get("scheduled_sorties") or plan.get("sorties") or []
    changes: list[dict[str, Any]] = []
    reasons: list[str] = []

    if not sorties:
        reasons.append("排班计划中无可执行的有效航次")

    exp_str = expires_at or plan.get("expires_at")
    exp_dt = _parse_iso_tz(exp_str)
    if exp_dt is not None and now > exp_dt:
        reasons.append(f"审批计划已过有效期（截止 {exp_str}），请重新规划最新窗口")
        changes.append(
            {
                "zone_id": "*",
                "zone_name": "全局计划",
                "kind": "expired",
                "field": "expires_at",
                "before": exp_str,
                "after": now.isoformat(timespec="seconds"),
                "reason": "审批卡片已超过有效期",
            }
        )

    if plan.get("is_draft_only") or any(
        s.get("forecast_source") != "open_meteo_48h" for s in sorties
    ):
        offline_zones = [
            s.get("zone_name") or s.get("zone_id")
            for s in sorties
            if s.get("forecast_source") != "open_meteo_48h"
        ]
        reasons.append(
            f"存在仅基于离线传感推演的草案航次（{'、'.join(offline_zones)}），缺少实测 48h 气象预报依据，不可直接正式派单"
        )
        for s in sorties:
            if s.get("forecast_source") != "open_meteo_48h":
                changes.append(
                    {
                        "zone_id": s["zone_id"],
                        "zone_name": s.get("zone_name", s["zone_id"]),
                        "kind": "offline_draft_only",
                        "field": "forecast_source",
                        "before": s.get("forecast_source"),
                        "after": "需要 open_meteo_48h 实测预报",
                        "reason": "离线推演仅提供草案，缺失实测气象预报依据",
                    }
                )

    for s in sorties:
        zid = s["zone_id"]
        zname = s.get("zone_name") or zid
        zone = db.execute("SELECT * FROM sensor_zones WHERE id=? AND enabled=1", (zid,)).fetchone()
        if not zone:
            reasons.append(f"监测区「{zname}」已被停用或不存在")
            changes.append(
                {
                    "zone_id": zid,
                    "zone_name": zname,
                    "kind": "zone_missing",
                    "field": "enabled",
                    "before": True,
                    "after": False,
                    "reason": "监测区不存在或已停用",
                }
            )
            continue

        start_dt = _parse_iso_tz(s.get("start_at"))
        end_dt = _parse_iso_tz(s.get("end_at"))
        if start_dt is None or end_dt is None:
            reasons.append(f"「{zname}」缺少有效计划起止时间")
            continue
        if start_dt <= now:
            reasons.append(f"「{zname}」计划起飞时间 {s.get('start_at')} 已过期")
            changes.append(
                {
                    "zone_id": zid,
                    "zone_name": zname,
                    "kind": "window_expired",
                    "field": "start_at",
                    "before": s.get("start_at"),
                    "after": now.isoformat(timespec="minutes"),
                    "reason": "计划起飞窗口已过时",
                }
            )

        # Fresh sensor reading check (detect significant deterioration since plan creation)
        latest_reading = db.execute(
            "SELECT * FROM sensor_readings WHERE zone_id=? ORDER BY id DESC LIMIT 1",
            (zid,),
        ).fetchone()
        old_rid = s.get("sensor_reading_id")
        if latest_reading and old_rid is not None and int(latest_reading["id"]) != int(old_rid):
            r_dict = dict(latest_reading)
            from fieldguardian.app.flight_ml import _hard_safety_checks

            new_blocks = [
                rs
                for rs in _hard_safety_checks(r_dict, {}, mission_type, now)
                if "已超过 60 分钟" not in rs
            ]
            if new_blocks:
                reasons.append(
                    f"「{zname}」最新传感器读数 (#{latest_reading['id']}) 触发安全变化：{'；'.join(new_blocks[:2])}"
                )
                changes.append(
                    {
                        "zone_id": zid,
                        "zone_name": zname,
                        "kind": "sensor_changed",
                        "field": "sensor_reading",
                        "before": {
                            "sensor_reading_id": old_rid,
                            "weather": s.get("forecast_weather"),
                        },
                        "after": {
                            "sensor_reading_id": int(latest_reading["id"]),
                            "wind_ms": r_dict.get("wind_speed_ms"),
                            "gust_ms": r_dict.get("wind_gust_ms"),
                            "rain_mm": r_dict.get("rainfall_mm"),
                            "temp_c": r_dict.get("air_temp_c"),
                            "blocks": new_blocks,
                        },
                        "reason": "；".join(new_blocks),
                    }
                )

        # Fresh live forecast check for the exact planned hour
        if s.get("forecast_source") == "open_meteo_48h":
            fresh_hours, fresh_src, fresh_gen = _fetch_zone_48h_hours(
                app, zone, latest_reading, now, horizon_hours
            )
            if fresh_src != "open_meteo_48h":
                reasons.append(f"「{zname}」复核时无法获取最新在线预报，依据已失效")
                changes.append(
                    {
                        "zone_id": zid,
                        "zone_name": zname,
                        "kind": "forecast_unavailable",
                        "field": "forecast_source",
                        "before": s.get("forecast_source"),
                        "after": fresh_src,
                        "reason": "复核时在线预报不可用",
                    }
                )
            else:
                target_hour_dt = start_dt.replace(minute=0, second=0, microsecond=0)
                matched_row = None
                for hr in fresh_hours:
                    hr_dt = _parse_iso_tz(str(hr.get("at") or ""))
                    if hr_dt is not None and abs((hr_dt - target_hour_dt).total_seconds()) <= 1800:
                        matched_row = hr
                        break
                if matched_row is None:
                    reasons.append(
                        f"「{zname}」原计划窗口 {s.get('window_label')} 不在最新预报范围内"
                    )
                    changes.append(
                        {
                            "zone_id": zid,
                            "zone_name": zname,
                            "kind": "window_missing_in_forecast",
                            "field": "window_label",
                            "before": s.get("window_label"),
                            "after": None,
                            "reason": "最新预报未覆盖该计划时段",
                        }
                    )
                else:
                    ok_now, score_now, block_reasons = _score_forecast_hour(
                        matched_row, mission_type
                    )
                    if not ok_now:
                        reasons.append(
                            f"「{zname}」窗口 {s.get('window_label')} 气象已变化：{'；'.join(block_reasons)}"
                        )
                        changes.append(
                            {
                                "zone_id": zid,
                                "zone_name": zname,
                                "kind": "weather_changed",
                                "field": "forecast_weather",
                                "before": {
                                    "window_score": s.get("window_score"),
                                    **(s.get("forecast_weather") or {}),
                                    "forecast_generated_at": s.get("forecast_generated_at"),
                                },
                                "after": {
                                    "window_score": score_now,
                                    "weather": matched_row.get("weather"),
                                    "wind_ms": matched_row.get("wind"),
                                    "gust_ms": matched_row.get("gust"),
                                    "temp_c": matched_row.get("temperature"),
                                    "rain_mm": matched_row.get("rain"),
                                    "forecast_generated_at": fresh_gen,
                                    "block_reasons": block_reasons,
                                },
                                "reason": "；".join(block_reasons),
                            }
                        )

        # Duplicate / overlapping schedule check
        overlaps = db.execute(
            """SELECT id, zone_id, uav_id, status, planned_start_at, planned_end_at, plan_id
               FROM flight_dispatches
               WHERE status IN ('scheduled', 'dispatched')
                 AND (zone_id = ? OR (uav_id IS NOT NULL AND uav_id = ?))
                 AND planned_start_at IS NOT NULL AND planned_end_at IS NOT NULL""",
            (zid, s.get("uav_id") or ""),
        ).fetchall()
        for ov in overlaps:
            if plan_id and ov["plan_id"] == plan_id:
                continue
            ov_s = _parse_iso_tz(ov["planned_start_at"])
            ov_e = _parse_iso_tz(ov["planned_end_at"])
            if ov_s and ov_e and not (end_dt <= ov_s or start_dt >= ov_e):
                reasons.append(
                    f"「{zname}」与现有排班 #{ov['id']}（{ov['uav_id'] or '-'} {ov['planned_start_at']}–{ov['planned_end_at']}）存在时段冲突"
                )
                changes.append(
                    {
                        "zone_id": zid,
                        "zone_name": zname,
                        "kind": "duplicate_schedule",
                        "field": "window_label",
                        "before": s.get("window_label"),
                        "after": f"冲突排班 #{ov['id']} ({ov['planned_start_at']}–{ov['planned_end_at']})",
                        "reason": "检测到重复或重叠排班",
                    }
                )
                break

        # Business interval check against recent dispatches on the same zone
        req_interval = float(zone["scout_interval_hours"] or 48)
        recent_same_zone = db.execute(
            """SELECT id, status, mission_type, planned_start_at, created_at, plan_id
               FROM flight_dispatches
               WHERE zone_id=? AND status IN ('scheduled', 'dispatched', 'completed')
               ORDER BY id DESC LIMIT 1""",
            (zid,),
        ).fetchone()
        if recent_same_zone and (not plan_id or recent_same_zone["plan_id"] != plan_id):
            ref_dt = _parse_iso_tz(recent_same_zone["planned_start_at"]) or _parse_iso_tz(
                recent_same_zone["created_at"]
            )
            if ref_dt is not None:
                gap_h = abs((start_dt - ref_dt).total_seconds()) / 3600.0
                if gap_h < req_interval:
                    reasons.append(
                        f"「{zname}」距既有派单 #{recent_same_zone['id']} 仅 {gap_h:.1f} 小时，小于业务最小间隔 {req_interval:.0f} 小时"
                    )
                    changes.append(
                        {
                            "zone_id": zid,
                            "zone_name": zname,
                            "kind": "interval_violation",
                            "field": "required_interval_hours",
                            "before": f"要求 ≥ {req_interval:.0f}h",
                            "after": f"实际间隔 {gap_h:.1f}h (既有派单 #{recent_same_zone['id']})",
                            "reason": "不满足地块业务作业间隔约束",
                        }
                    )

    return {
        "valid": len(reasons) == 0,
        "requires_reapproval": len(reasons) > 0,
        "plan_id": plan_id,
        "plan_version": plan_version,
        "revalidated_at": now.isoformat(timespec="seconds"),
        "reasons": reasons,
        "changes": changes,
    }


def validate_dispatch_on_site_execution(
    db, app, dispatch_id: int, *, operator: str, force_override: bool = False
) -> dict[str, Any]:
    """Validate on-site actual execution separately from initial `scheduled` record creation."""
    disp = db.execute("SELECT * FROM flight_dispatches WHERE id=?", (dispatch_id,)).fetchone()
    if not disp:
        raise ValueError("派单记录不存在")
    if disp["status"] in ("dispatched", "completed"):
        return {
            "dispatch_id": disp["id"],
            "status": disp["status"],
            "execution_stage": disp["execution_stage"] or disp["status"],
            "idempotent_replay": True,
        }
    if disp["status"] != "scheduled":
        raise ValueError(f"派单当前状态为 {disp['status']}，仅 scheduled 状态可执行现场起飞校验")

    zone = db.execute(
        "SELECT * FROM sensor_zones WHERE id=? AND enabled=1", (disp["zone_id"],)
    ).fetchone()
    if not zone:
        raise ValueError("目标监测区不存在或已停用")

    _, assess_dict = assess_zone_flight(
        db,
        zone,
        mission_type=disp["mission_type"] or "scout",
        model_dir=app.config.get("FLIGHT_MODEL_DIR"),
    )
    can_fly = bool(assess_dict["hard_gate_passed"] and assess_dict["grade"] in ("A", "B", "C"))
    if not can_fly and not force_override:
        return {
            "dispatch_id": disp["id"],
            "status": "scheduled",
            "execution_stage": "blocked_on_site",
            "can_execute": False,
            "assessment": assess_dict,
            "reasons": assess_dict.get("hard_gate_reasons") or [assess_dict.get("summary", "")],
        }

    db.execute(
        "UPDATE flight_dispatches SET status='dispatched', execution_stage='dispatched', operator=? WHERE id=? AND status='scheduled'",
        (operator, dispatch_id),
    )
    return {
        "dispatch_id": disp["id"],
        "status": "dispatched",
        "execution_stage": "dispatched",
        "can_execute": True,
        "assessment": assess_dict,
    }
