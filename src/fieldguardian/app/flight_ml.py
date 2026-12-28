"""Hybrid flight suitability engine: Layer-1 hard safety gate + Layer-2 scikit-learn ML grader (A/B/C/D)."""

import json
import os
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import joblib
import numpy as np

TZ = timezone(timedelta(hours=8))

GRADE_META = {
    "A": {
        "label": "极佳适飞",
        "color": "excellent",
        "summary": "气象与田间微气候极佳，支持自动间隔派发巡检/作业。",
    },
    "B": {
        "label": "良好可飞",
        "color": "good",
        "summary": "各项指标处于安全作业窗内，支持自动派发。",
    },
    "C": {
        "label": "临界谨慎",
        "color": "warn",
        "summary": "部分气象指标接近作业边界，暂停自动派发，可由人工复核后派发。",
    },
    "D": {
        "label": "禁止飞行",
        "color": "stop",
        "summary": "触发安全护栏或综合适飞评分过低，禁止自动起飞。",
    },
}

GRADE_WEIGHTS = {"A": 95.0, "B": 78.0, "C": 58.0, "D": 22.0}

ENV_FLIGHT_MODEL_DIR = "FG_FLIGHT_MODEL_DIR"

_MODEL_LOCK = threading.Lock()
_CACHED_MODEL = None
_CACHED_PATH = None
_CACHED_MTIME_NS = None


def now_iso():
    return datetime.now(TZ).isoformat(timespec="seconds")


def resolve_flight_model_dir(workspace_root=None, assets_root=None) -> Path:
    """解析适飞决策模型目录（按优先级）：

    1. 显式环境变量 ``FG_FLIGHT_MODEL_DIR``；
    2. 当前工作区自训练模型 ``<workspace_root>/models/flight``（当 ``flight_suitability.joblib`` 存在时自动启用）；
    3. 内置只读资源模型 ``<assets_root>/models/flight``。
    """
    env_dir = os.environ.get(ENV_FLIGHT_MODEL_DIR, "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    if workspace_root is not None:
        ws_dir = Path(workspace_root).expanduser().resolve() / "models" / "flight"
        if (ws_dir / "flight_suitability.joblib").is_file():
            return ws_dir
    from fieldguardian.common.paths import resolve_resource_root

    assets = (
        Path(assets_root).expanduser().resolve()
        if assets_root is not None
        else resolve_resource_root()
    )
    return assets / "models" / "flight"


def _default_model_dir():
    from fieldguardian.common.paths import resolve_app_workspace, resolve_resource_root

    assets = resolve_resource_root()
    try:
        ws = resolve_app_workspace(resource_root=assets)
    except Exception:
        ws = None
    return resolve_flight_model_dir(workspace_root=ws, assets_root=assets)


def load_flight_model(model_dir=None):
    global _CACHED_MODEL, _CACHED_PATH, _CACHED_MTIME_NS
    directory = Path(model_dir) if model_dir else _default_model_dir()
    model_path = (directory / "flight_suitability.joblib").resolve()
    with _MODEL_LOCK:
        if not model_path.is_file():
            from fieldguardian.common.errors import ConfigError

            raise ConfigError(
                f"未找到无人机适飞决策模型：{model_path}",
                hint="请执行 `uv run fg train flight` 训练并导出 models/flight/flight_suitability.joblib",
            )
        mtime_ns = model_path.stat().st_mtime_ns
        if (
            _CACHED_MODEL is not None
            and model_path == _CACHED_PATH
            and mtime_ns == _CACHED_MTIME_NS
        ):
            return _CACHED_MODEL
        _CACHED_MODEL = joblib.load(model_path)
        _CACHED_PATH = model_path
        _CACHED_MTIME_NS = mtime_ns
        return _CACHED_MODEL


def load_flight_report(model_dir=None):
    directory = Path(model_dir) if model_dir else _default_model_dir()
    report_path = directory / "report.json"
    if not report_path.is_file():
        load_flight_model(directory)
    if report_path.is_file():
        return json.loads(report_path.read_text(encoding="utf-8"))
    return {"status": "not_trained"}


def _hard_safety_checks(reading, fc, mission_type, now):
    reasons = []
    at = datetime.fromisoformat(reading["recorded_at"])
    if at.tzinfo is None:
        at = at.replace(tzinfo=TZ)
    age_sec = (now - at).total_seconds()
    if age_sec > 3600 or age_sec < -120:
        reasons.append("传感数据已超过 60 分钟，请先同步最新天气/传感数据")

    if reading["rainfall_mm"] > 0.15:
        reasons.append(f"现场监测降雨 {reading['rainfall_mm']:.1f} mm/h（超限 0.15）")
    if reading["wind_speed_ms"] > 7.0:
        reasons.append(f"近地持续风速 {reading['wind_speed_ms']:.1f} m/s（航拍上限 7.0）")
    if reading["wind_gust_ms"] > 10.0:
        reasons.append(f"近地阵风 {reading['wind_gust_ms']:.1f} m/s（航拍上限 10.0）")
    if mission_type != "spray" and reading["illuminance_lux"] < 800:
        reasons.append(f"光照强度 {reading['illuminance_lux']:.0f} lux 过低，不满足航拍成像要求")

    if fc.get("is_day") == 0 and mission_type != "spray":
        reasons.append("当前为夜间时段，禁止常规光学航拍")
    if fc.get("weather_code") in (45, 48, 95, 96, 99):
        reasons.append(f"气象 API 预警危险天气（{fc.get('weather', '雾/雷暴')}）")
    if fc.get("next2h_total_rain", 0.0) > 0.3:
        reasons.append(f"天气 API 预报未来 2 小时降雨 {fc['next2h_total_rain']:.1f} mm")
    if fc.get("visibility_m") is not None and fc["visibility_m"] < 1500:
        reasons.append(f"能见度仅 {fc['visibility_m']:.0f} m（下限 1500 m）")

    if mission_type == "spray":
        if reading["wind_speed_ms"] > 4.5:
            reasons.append(f"喷洒防漂移风速超限（{reading['wind_speed_ms']:.1f} > 4.5 m/s）")
        if reading["wind_gust_ms"] > 6.5:
            reasons.append(f"喷洒阵风超限（{reading['wind_gust_ms']:.1f} > 6.5 m/s）")
        if fc.get("next6h_total_rain", fc.get("next2h_total_rain", 0.0)) > 0.2:
            reasons.append("未来 6 小时存在降雨风险，喷药易被雨水冲刷")
        if reading["air_temp_c"] > 32.0:
            reasons.append(f"气温 {reading['air_temp_c']:.1f}℃ 过高，喷药易蒸发产生药害")
        if reading["leaf_wetness_pct"] > 85.0:
            reasons.append(f"叶面露水过重（{reading['leaf_wetness_pct']:.0f}%），药液易滑落")
    return reasons


def evaluate_soil_factors(zone, reading):
    """Evaluate soil texture/moisture physical impact on flight & imaging + micronutrient agronomic advisory."""

    def _z(key, default):
        try:
            v = zone[key]
            return default if v is None else v
        except (KeyError, IndexError, TypeError):
            return default

    soil_type = str(_z("soil_type", "潮土"))
    ph = float(_z("soil_ph", 7.1))
    n_val = float(_z("soil_n_mgkg", 92.0))
    zn = float(_z("soil_zn_mgkg", 1.35))
    b_val = float(_z("soil_b_mgkg", 0.65))
    fe = float(_z("soil_fe_mgkg", 14.5))
    moisture = float(reading["soil_moisture_pct"])
    wind = float(reading["wind_speed_ms"])

    # 1. Physical soil coupling (affects dust/optics and low-altitude landing/machinery access)
    phys_penalty = 0.0
    phys_status = "ok"
    phys_note = "墒情适中"
    if soil_type in ("砂壤土", "盐碱土") and moisture < 18.0 and wind > 3.5:
        phys_penalty = round(min(14.0, (wind - 3.0) * 3.2 + (18.0 - moisture) * 0.45), 1)
        phys_status = "fail" if wind > 5.5 else "warn"
        phys_note = "干燥扬尘风险"
    elif soil_type in ("黏土", "砂姜黑土") and moisture > 70.0:
        phys_penalty = round(min(10.0, (moisture - 70.0) * 0.35), 1)
        phys_status = "warn"
        phys_note = "积水反光/泥泞"
    elif moisture < 12.0:
        phys_penalty = 3.5
        phys_status = "warn"
        phys_note = "表土偏干"

    phys_card = {
        "key": "soil_physical",
        "label": "土壤质地与墒情",
        "value": f"{soil_type} · 含水 {moisture:.0f}% · {phys_note}",
        "penalty": phys_penalty,
        "status": phys_status,
    }

    # 2. Chemical & trace elements (affects crop resistance, visual chlorosis lookalikes & foliar advice)
    alerts = []
    if ph < 5.5:
        alerts.append(f"偏酸(pH {ph:.1f})")
    elif ph > 8.0:
        alerts.append(f"偏碱(pH {ph:.1f})")
    if n_val > 140.0:
        alerts.append("高氮易徒长感病")
    elif n_val < 50.0:
        alerts.append("速效氮偏低")
    if zn < 1.0:
        alerts.append("有效锌偏低")
    if b_val < 0.5:
        alerts.append("有效硼偏低")
    if fe < 4.5:
        alerts.append("有效铁偏低")

    nut_status = "ok" if not alerts else ("warn" if len(alerts) <= 2 else "fail")
    nut_summary = "养分均衡" if not alerts else "、".join(alerts[:2])
    nut_card = {
        "key": "soil_nutrients",
        "label": "土壤pH与微量元素",
        "value": f"pH {ph:.1f} · N{n_val:.0f} · Zn{zn:.2f} · B{b_val:.2f} · Fe{fe:.1f}",
        "penalty": 0.0,
        "status": nut_status,
        "tag": nut_summary,
    }

    advisory = (
        "土壤理化与微量元素状态均衡，有利于作物维持抗病力。"
        if not alerts
        else f"土壤提示（{soil_type}）：{'、'.join(alerts)}；"
        + (
            "航拍发现黄斑时需注意区分缺素黄化与真菌病害，施药可协同补施叶面微肥。"
            if (zn < 1.0 or fe < 4.5 or b_val < 0.5)
            else "建议结合田间墒情优化水肥管理。"
        )
    )
    profile = {
        "soil_type": soil_type,
        "soil_ph": ph,
        "soil_n_mgkg": n_val,
        "soil_zn_mgkg": zn,
        "soil_b_mgkg": b_val,
        "soil_fe_mgkg": fe,
        "soil_moisture_pct": moisture,
        "alerts": alerts,
        "physical_penalty": phys_penalty,
        "advisory": advisory,
    }
    return phys_card, nut_card, phys_penalty, profile


def _feature_breakdown(reading, fc, mission_type, zone=None):
    """Per-factor explainable scoring breakdown (6 weather/flight cards + 2 soil cards = 4x2 grid)."""
    is_spray = mission_type == "spray"
    wind_lim = 4.5 if is_spray else 7.0
    gust_lim = 6.5 if is_spray else 10.0

    def item(key, label, value_text, penalty, status_ok):
        return {
            "key": key,
            "label": label,
            "value": value_text,
            "penalty": round(penalty, 1),
            "status": "ok" if status_ok and penalty < 8 else ("warn" if status_ok else "fail"),
        }

    items = [
        item(
            "wind",
            "近地风速",
            f"{reading['wind_speed_ms']:.1f} m/s",
            max(0.0, (reading["wind_speed_ms"] - 1.2) / wind_lim) * 26.0,
            reading["wind_speed_ms"] <= wind_lim,
        ),
        item(
            "gust",
            "阵风峰值",
            f"{reading['wind_gust_ms']:.1f} m/s",
            max(0.0, (reading["wind_gust_ms"] - 2.0) / gust_lim) * 18.0,
            reading["wind_gust_ms"] <= gust_lim,
        ),
        item(
            "rain",
            "实测与预报降水",
            f"{reading['rainfall_mm']:.1f} / 2h:{fc.get('next2h_total_rain', 0.0):.1f} mm",
            reading["rainfall_mm"] * 25.0 + fc.get("next2h_total_rain", 0.0) * 18.0,
            reading["rainfall_mm"] <= 0.15 and fc.get("next2h_total_rain", 0.0) <= 0.3,
        ),
        item(
            "light",
            "光照与能见度",
            f"{reading['illuminance_lux']:.0f} lux · {fc.get('visibility_m', 15000):.0f} m",
            (max(0.0, (8000 - reading["illuminance_lux"]) / 8000) * 20.0 if not is_spray else 0.0),
            reading["illuminance_lux"] >= 800 or is_spray,
        ),
        item(
            "temp",
            "冠层气温",
            f"{reading['air_temp_c']:.1f} ℃",
            max(0.0, abs(reading["air_temp_c"] - 22.0) - 6.0) * 1.5,
            (not is_spray or reading["air_temp_c"] <= 32.0),
        ),
        item(
            "humidity",
            "湿度与叶面露水",
            f"{reading['air_humidity_pct']:.0f}% · 露水 {reading['leaf_wetness_pct']:.0f}%",
            max(0.0, reading["air_humidity_pct"] - 75.0) * 0.4
            + (reading["leaf_wetness_pct"] * 0.18 if is_spray else 0.0),
            (not is_spray or reading["leaf_wetness_pct"] <= 85.0),
        ),
    ]
    phys_card, nut_card, phys_penalty, soil_profile = evaluate_soil_factors(zone, reading)
    items.extend([phys_card, nut_card])
    return items, phys_penalty, soil_profile


def assess_zone_flight(db, zone, mission_type="scout", model_dir=None, now=None):
    reading = db.execute(
        "SELECT * FROM sensor_readings WHERE zone_id=? ORDER BY recorded_at DESC, id DESC LIMIT 1",
        (zone["id"],),
    ).fetchone()
    if not reading:
        raise ValueError("该区域暂无传感或实时天气数据，请先同步天气或录入传感指标")

    now = now or datetime.now(TZ)
    fc = json.loads(reading["weather_api_json"] or "{}")
    hard_reasons = _hard_safety_checks(reading, fc, mission_type, now)
    hard_passed = len(hard_reasons) == 0

    artifact = load_flight_model(model_dir)
    clf = artifact["model"]
    vec = np.array(
        [
            [
                reading["air_temp_c"],
                reading["air_humidity_pct"],
                reading["wind_speed_ms"],
                reading["wind_gust_ms"],
                reading["illuminance_lux"],
                reading["soil_moisture_pct"],
                reading["leaf_wetness_pct"],
                reading["rainfall_mm"],
                float(fc.get("next2h_max_wind", reading["wind_speed_ms"])),
                float(fc.get("next2h_max_gust", reading["wind_gust_ms"])),
                float(fc.get("next2h_total_rain", reading["rainfall_mm"])),
                float(fc.get("visibility_m", 15000.0)),
                float(fc.get("is_day", 1 if reading["illuminance_lux"] >= 800 else 0)),
                1.0 if mission_type == "spray" else 0.0,
            ]
        ],
        dtype=np.float32,
    )

    probs_arr = clf.predict_proba(vec)[0]
    prob_map = {
        grade: round(float(p), 4) for grade, p in zip(clf.classes_, probs_arr, strict=False)
    }
    raw_score = sum(GRADE_WEIGHTS[g] * prob_map.get(g, 0.0) for g in ("A", "B", "C", "D"))
    ml_grade = max(prob_map, key=prob_map.get)

    breakdown, soil_phys_penalty, soil_profile = _feature_breakdown(
        reading, fc, mission_type, zone=zone
    )
    adjusted_score = max(0.0, raw_score - soil_phys_penalty)

    if not hard_passed:
        grade = "D"
        ml_score = round(min(adjusted_score, 38.0), 1)
    else:
        grade = ml_grade
        if soil_phys_penalty >= 6.0:
            if adjusted_score < 67.0 and grade in ("A", "B"):
                grade = "C"
            elif adjusted_score < 82.0 and grade == "A":
                grade = "B"
        if grade == "D" and adjusted_score >= 52.0:
            grade = "C"
        ml_score = round(float(np.clip(adjusted_score, 0.0, 100.0)), 1)

    flyable_prob = round(
        prob_map.get("A", 0.0) + prob_map.get("B", 0.0) + 0.35 * prob_map.get("C", 0.0), 4
    )
    if not hard_passed:
        flyable_prob = round(min(flyable_prob, 0.15), 4)

    contributions_payload = {
        "probabilities": prob_map,
        "breakdown": breakdown,
        "soil_profile": soil_profile,
        "weather_summary": {
            "provider": fc.get("provider", "本地传感"),
            "weather": fc.get("weather", "晴"),
            "observed_at": fc.get("observed_at", reading["recorded_at"]),
            "next2h_max_wind": fc.get("next2h_max_wind"),
            "next2h_total_rain": fc.get("next2h_total_rain"),
            "next6h_total_rain": fc.get("next6h_total_rain"),
            "visibility_m": fc.get("visibility_m"),
            "hourly_preview": fc.get("hourly_preview", []),
        },
    }

    assessed_at = now_iso()
    cur = db.execute(
        """INSERT INTO flight_assessments
        (zone_id, reading_id, mission_type, hard_gate_passed, hard_gate_reasons,
         ml_score, ml_probability, grade, feature_contributions, model_version, assessed_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            zone["id"],
            reading["id"],
            mission_type,
            int(hard_passed),
            json.dumps(hard_reasons, ensure_ascii=False),
            ml_score,
            flyable_prob,
            grade,
            json.dumps(contributions_payload, ensure_ascii=False),
            artifact["version"],
            assessed_at,
        ),
    )
    row = db.execute("SELECT * FROM flight_assessments WHERE id=?", (cur.lastrowid,)).fetchone()
    meta = GRADE_META[grade]
    result = dict(row)
    result["hard_gate_reasons"] = hard_reasons
    result["feature_contributions"] = contributions_payload
    result["grade_label"] = meta["label"]
    result["grade_color"] = meta["color"]
    result["summary"] = meta["summary"]
    result["can_auto_dispatch"] = bool(hard_passed and grade in ("A", "B"))
    result["can_manual_dispatch"] = bool(hard_passed and grade in ("A", "B", "C"))
    result["reading"] = dict(reading)
    return row, result


def execute_dispatch(
    db,
    zone,
    assessment_row,
    assessment_dict,
    mode,
    operator,
    mission_type="scout",
    reason=None,
    force_override=False,
    linked_spray_id=None,
):
    """Evaluate interval constraints and flight grade to create a dispatch + linked task."""
    required = 24.0 if mission_type == "recheck" else float(zone["scout_interval_hours"])
    last = db.execute(
        """SELECT MAX(created_at) FROM flight_dispatches
        WHERE zone_id=? AND mission_type=? AND status IN ('dispatched', 'completed')""",
        (zone["id"], mission_type),
    ).fetchone()[0]

    hours = None
    if last:
        last_dt = datetime.fromisoformat(last)
        if last_dt.tzinfo is None:
            last_dt = last_dt.replace(tzinfo=TZ)
        hours = round((datetime.now(TZ) - last_dt).total_seconds() / 3600.0, 2)

    grade = assessment_dict["grade"]
    hard_passed = bool(assessment_dict["hard_gate_passed"])

    if mode == "auto":
        flight_ok = hard_passed and grade in ("A", "B")
        interval_ok = (mission_type == "recheck") or (hours is None) or (hours >= required)
    else:
        # Manual dispatch allows C-grade (caution) directly; D-grade requires explicit force_override drill flag
        flight_ok = (hard_passed and grade in ("A", "B", "C")) or bool(force_override)
        interval_ok = True  # Manual operator can override regular interval

    if not flight_ok:
        status = "blocked"
        why = reason or (
            f"适飞等级 {grade}（{GRADE_META[grade]['label']}）不满足{('自动' if mode == 'auto' else '人工')}起飞条件"
        )
    elif not interval_ok:
        status = "skipped_interval"
        remain = max(0.0, required - (hours or 0.0))
        why = f"当前适飞等级 {grade}，但距上次巡田仅 {hours:.1f}h，冷却期剩余 {remain:.1f}h"
    else:
        status = "dispatched"
        if mode == "auto":
            why = f"ML 评估 {grade} 级（{assessment_dict['ml_score']}分）且满足飞行间隔，自动派发{'24h复检' if mission_type == 'recheck' else '巡田'}任务"
        else:
            why = reason or f"人工确认派发（当前 {grade} 级，{assessment_dict['ml_score']}分）"

    task_id = None
    if status == "dispatched":
        mission_cn = {"scout": "自动巡田", "recheck": "24h药效复检", "spray": "植保喷洒"}.get(
            mission_type, mission_type
        )
        batch_code = f"FG-{datetime.now(TZ):%Y%m%d%H%M%S}"
        cur = db.execute(
            """INSERT INTO tasks
            (name, channel, source, import_type, field_id, crop, captured_at, drone_id, batch,
             is_demo, auto_analyze, created_at, zone_id, mission_type, linked_spray_id)
            VALUES (?, 'local', 'drone', 'drone_import', NULL, ?, ?, 'DRONE-AUTO-01', ?, 1, 1, ?, ?, ?, ?)""",
            (
                f"{zone['name']} · {mission_cn}",
                zone["crop"],
                now_iso(),
                batch_code,
                now_iso(),
                zone["id"],
                mission_type,
                linked_spray_id,
            ),
        )
        task_id = cur.lastrowid

    trigger_mode = (
        "manual_override" if (mode != "auto" and (force_override or grade == "C")) else mode
    )
    cur = db.execute(
        """INSERT INTO flight_dispatches
        (zone_id, assessment_id, mission_type, trigger_mode, interval_check_passed,
         hours_since_last, required_interval_hours, status, task_id, linked_spray_id,
         operator, reason, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            zone["id"],
            assessment_row["id"],
            mission_type,
            trigger_mode,
            int(interval_ok),
            hours,
            required,
            status,
            task_id,
            linked_spray_id,
            operator,
            why,
            now_iso(),
        ),
    )
    dispatch_id = cur.lastrowid
    if task_id:
        db.execute("UPDATE tasks SET dispatch_id=? WHERE id=?", (dispatch_id, task_id))
    return dict(db.execute("SELECT * FROM flight_dispatches WHERE id=?", (dispatch_id,)).fetchone())
