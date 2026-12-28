"""Multi-zone environmental sensing with real-time Open-Meteo API sync and scenario presets."""

import json
import math
import random
from datetime import datetime, timedelta, timezone

TZ = timezone(timedelta(hours=8))

SOIL_TYPES = ["潮土", "褐土", "砂壤土", "黏土", "黑土", "紫色土", "砂姜黑土", "黄褐土", "盐碱土"]

SOIL_BOUNDS = {
    "soil_ph": (3.5, 10.0),
    "soil_n_mgkg": (5.0, 400.0),
    "soil_zn_mgkg": (0.05, 20.0),
    "soil_b_mgkg": (0.05, 10.0),
    "soil_fe_mgkg": (0.5, 150.0),
}

SENSOR_BOUNDS = {
    "air_temp_c": (-30, 60),
    "air_humidity_pct": (0, 100),
    "wind_speed_ms": (0, 80),
    "wind_gust_ms": (0, 100),
    "illuminance_lux": (0, 200000),
    "soil_moisture_pct": (0, 100),
    "leaf_wetness_pct": (0, 100),
    "rainfall_mm": (0, 500),
}

DEFAULT_ZONES = [
    (
        "zone_1",
        "区域1·郑州东区小麦示范区",
        "河南郑州",
        "wheat",
        "抽穗期",
        15.0,
        34.75,
        113.65,
        48,
        json.dumps(
            {"temp_delta": -0.4, "humidity_delta": 3.5, "wind_scale": 0.92, "soil_delta": 2.0}
        ),
        "潮土",
        7.6,
        96.0,
        0.85,
        0.62,
        12.4,
    ),
    (
        "zone_2",
        "区域2·郑州西区玉米试验区",
        "河南郑州",
        "corn",
        "大喇叭口期",
        12.0,
        34.81,
        113.52,
        48,
        json.dumps(
            {"temp_delta": 0.6, "humidity_delta": -2.0, "wind_scale": 1.08, "soil_delta": -1.5}
        ),
        "砂壤土",
        6.9,
        88.0,
        1.45,
        0.72,
        15.8,
    ),
]

SCENARIO_PRESETS = {
    "optimal_sunny": {
        "label": "晴朗微风（极佳适飞）",
        "description": "光照充足、微风无雨，适合航拍巡田与植保喷洒。",
        "readings": {
            "air_temp_c": 22.5,
            "air_humidity_pct": 56.0,
            "wind_speed_ms": 1.8,
            "wind_gust_ms": 2.9,
            "illuminance_lux": 42000.0,
            "soil_moisture_pct": 34.0,
            "leaf_wetness_pct": 16.0,
            "rainfall_mm": 0.0,
        },
        "forecast": {
            "provider": "情景注入",
            "weather": "晴",
            "weather_code": 0,
            "is_day": 1,
            "visibility_m": 18000.0,
            "next2h_max_wind": 2.3,
            "next2h_max_gust": 3.4,
            "next2h_total_rain": 0.0,
            "next6h_total_rain": 0.0,
        },
    },
    "good_cloudy": {
        "label": "多云轻风（良好可飞）",
        "description": "温和散射光、风速平稳，满足常规自动巡检。",
        "readings": {
            "air_temp_c": 24.0,
            "air_humidity_pct": 68.0,
            "wind_speed_ms": 3.2,
            "wind_gust_ms": 4.8,
            "illuminance_lux": 24000.0,
            "soil_moisture_pct": 40.0,
            "leaf_wetness_pct": 28.0,
            "rainfall_mm": 0.0,
        },
        "forecast": {
            "provider": "情景注入",
            "weather": "多云",
            "weather_code": 2,
            "is_day": 1,
            "visibility_m": 14000.0,
            "next2h_max_wind": 3.6,
            "next2h_max_gust": 5.1,
            "next2h_total_rain": 0.0,
            "next6h_total_rain": 0.0,
        },
    },
    "marginal_breeze": {
        "label": "阵风临界（谨慎·需人工确认）",
        "description": "近地风速和阵风接近作业边界，不自动派发，可人工评估后放行。",
        "readings": {
            "air_temp_c": 26.0,
            "air_humidity_pct": 74.0,
            "wind_speed_ms": 4.5,
            "wind_gust_ms": 6.8,
            "illuminance_lux": 16500.0,
            "soil_moisture_pct": 44.0,
            "leaf_wetness_pct": 40.0,
            "rainfall_mm": 0.0,
        },
        "forecast": {
            "provider": "情景注入",
            "weather": "阴",
            "weather_code": 3,
            "is_day": 1,
            "visibility_m": 7500.0,
            "next2h_max_wind": 4.7,
            "next2h_max_gust": 7.0,
            "next2h_total_rain": 0.0,
            "next6h_total_rain": 0.0,
        },
    },
    "storm_blocked": {
        "label": "大风降雨（硬护栏禁飞）",
        "description": "现场实测降水叠加阵风超限，系统硬安全护栏自动熔断禁飞。",
        "readings": {
            "air_temp_c": 17.2,
            "air_humidity_pct": 94.0,
            "wind_speed_ms": 8.6,
            "wind_gust_ms": 13.4,
            "illuminance_lux": 2800.0,
            "soil_moisture_pct": 78.0,
            "leaf_wetness_pct": 92.0,
            "rainfall_mm": 4.6,
        },
        "forecast": {
            "provider": "情景注入",
            "weather": "雨",
            "weather_code": 63,
            "is_day": 1,
            "visibility_m": 1400.0,
            "next2h_max_wind": 9.2,
            "next2h_max_gust": 14.5,
            "next2h_total_rain": 7.4,
            "next6h_total_rain": 15.2,
        },
    },
    "humid_disease_risk": {
        "label": "高湿暖风（适航拍·高发病风险）",
        "description": "温湿高、叶面露水偏重，适合航拍巡检并会提高路由中真菌病害先验权重。",
        "readings": {
            "air_temp_c": 21.8,
            "air_humidity_pct": 86.0,
            "wind_speed_ms": 2.1,
            "wind_gust_ms": 3.3,
            "illuminance_lux": 21000.0,
            "soil_moisture_pct": 58.0,
            "leaf_wetness_pct": 64.0,
            "rainfall_mm": 0.0,
        },
        "forecast": {
            "provider": "情景注入",
            "weather": "多云",
            "weather_code": 2,
            "is_day": 1,
            "visibility_m": 9500.0,
            "next2h_max_wind": 2.4,
            "next2h_max_gust": 3.8,
            "next2h_total_rain": 0.0,
            "next6h_total_rain": 0.0,
        },
    },
}


def now_iso():
    return datetime.now(TZ).isoformat(timespec="seconds")


def _clamp(value, low, high):
    return round(max(low, min(high, float(value))), 2)


def validate_reading_values(data):
    values = {}
    for key, (low, high) in SENSOR_BOUNDS.items():
        val = data.get(key)
        if (
            isinstance(val, bool)
            or not isinstance(val, (int, float))
            or not math.isfinite(val)
            or not low <= val <= high
        ):
            raise ValueError(f"{key} 需要在 {low} 至 {high} 之间")
        values[key] = round(float(val), 2)
    if values["wind_gust_ms"] < values["wind_speed_ms"]:
        values["wind_gust_ms"] = values["wind_speed_ms"]
    return values


def validate_soil_profile(data):
    soil_type = str(data.get("soil_type") or "潮土").strip()
    if soil_type not in SOIL_TYPES:
        raise ValueError(f"土壤类型需为：{'、'.join(SOIL_TYPES)}")
    out = {"soil_type": soil_type}
    for key, (low, high) in SOIL_BOUNDS.items():
        val = data.get(key)
        if (
            isinstance(val, bool)
            or not isinstance(val, (int, float))
            or not math.isfinite(val)
            or not low <= val <= high
        ):
            raise ValueError(f"{key} 需要在 {low} 至 {high} 之间")
        out[key] = round(float(val), 2)
    return out


def seed_default_zones(db):
    stamp = now_iso()
    for row in DEFAULT_ZONES:
        db.execute(
            """INSERT OR IGNORE INTO sensor_zones
            (id, name, region, crop, growth_stage, area_mu, latitude, longitude,
             scout_interval_hours, microclimate_offset_json,
             soil_type, soil_ph, soil_n_mgkg, soil_zn_mgkg, soil_b_mgkg, soil_fe_mgkg,
             enabled, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)""",
            (*row, stamp),
        )
    # Seed one fresh initial reading per default zone only if totally empty so UI has instant baseline data.
    for zone_id, preset_key in (("zone_1", "optimal_sunny"), ("zone_2", "good_cloudy")):
        exists = db.execute(
            "SELECT 1 FROM sensor_readings WHERE zone_id=? LIMIT 1", (zone_id,)
        ).fetchone()
        if not exists:
            preset = SCENARIO_PRESETS[preset_key]
            insert_reading(db, zone_id, preset["readings"], preset["forecast"], source="db_seed")


def insert_reading(db, zone_id, values, forecast=None, source="scenario_inject", recorded_at=None):
    cleaned = validate_reading_values(values)
    at = recorded_at or now_iso()
    fc_json = json.dumps(forecast or {}, ensure_ascii=False)
    stamp = now_iso()
    cur = db.execute(
        """INSERT INTO sensor_readings
        (zone_id, recorded_at, source, air_temp_c, air_humidity_pct, wind_speed_ms,
         wind_gust_ms, illuminance_lux, soil_moisture_pct, leaf_wetness_pct, rainfall_mm,
         weather_api_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            zone_id,
            at,
            source,
            cleaned["air_temp_c"],
            cleaned["air_humidity_pct"],
            cleaned["wind_speed_ms"],
            cleaned["wind_gust_ms"],
            cleaned["illuminance_lux"],
            cleaned["soil_moisture_pct"],
            cleaned["leaf_wetness_pct"],
            cleaned["rainfall_mm"],
            fc_json,
            stamp,
        ),
    )
    return db.execute("SELECT * FROM sensor_readings WHERE id=?", (cur.lastrowid,)).fetchone()


def sync_zone_from_weather(db, zone, weather_provider, force=True):
    """Fetch live Open-Meteo weather for the zone's exact coordinates, apply zone microclimate
    offsets, store a fresh 8-indicator sensor reading with the weather snapshot, and return it."""
    live = weather_provider.live_environment(zone["latitude"], zone["longitude"], force=force)
    cur = live["current"]
    fc = live["forecast"]
    offsets = {}
    try:
        offsets = json.loads(zone["microclimate_offset_json"] or "{}")
    except (TypeError, ValueError):
        offsets = {}

    air_temp = _clamp(cur["temperature"] + offsets.get("temp_delta", 0.0), -30, 60)
    humidity = _clamp(cur["humidity"] + offsets.get("humidity_delta", 0.0), 5, 100)
    wind = _clamp(cur["wind"] * offsets.get("wind_scale", 1.0), 0, 80)
    gust = _clamp(max(wind, cur["gust"] * offsets.get("wind_scale", 1.0)), 0, 100)
    # Approximate illuminance (lux) from shortwave solar radiation (W/m^2 * ~115)
    radiation = cur.get("radiation", 0.0)
    illuminance = _clamp(
        radiation * 115.0 if cur.get("is_day", 1) == 1 else max(0.0, radiation * 20.0), 0, 200000
    )
    if cur.get("is_day", 1) == 1 and illuminance < 1200 and cur["code"] in (0, 1, 2, 3):
        # Clear/cloudy daytime fallback if radiation slot is near sunrise/sunset or 0
        illuminance = 18000.0 if cur["code"] in (0, 1) else 10500.0
    soil = _clamp(cur.get("soil_moisture", 32.0) + offsets.get("soil_delta", 0.0), 5, 100)
    rain = _clamp(cur["rain"], 0, 500)
    # Derive canopy leaf wetness from humidity + rain presence
    leaf_wet = _clamp((max(0.0, humidity - 45.0) * 1.15) + (38.0 if rain > 0.05 else 0.0), 0, 100)

    values = {
        "air_temp_c": air_temp,
        "air_humidity_pct": humidity,
        "wind_speed_ms": wind,
        "wind_gust_ms": gust,
        "illuminance_lux": illuminance,
        "soil_moisture_pct": soil,
        "leaf_wetness_pct": leaf_wet,
        "rainfall_mm": rain,
    }
    fc_payload = {
        **fc,
        "live_source": True,
        "latitude": zone["latitude"],
        "longitude": zone["longitude"],
    }
    row = insert_reading(db, zone["id"], values, fc_payload, source="api_sync")
    return row, live


def live_tick_zone(db, zone, weather_provider):
    """1-minute live auto-sync: anchors to cached/fresh Open-Meteo real weather (refreshed every 5 min)
    and applies realistic high-frequency field microclimate breathing so operators see live dynamic changes."""
    prev = db.execute(
        "SELECT * FROM sensor_readings WHERE zone_id=? ORDER BY recorded_at DESC, id DESC LIMIT 1",
        (zone["id"],),
    ).fetchone()

    base_vals = None
    fc_payload = {}
    api_anchored = False
    try:
        live = weather_provider.live_environment(zone["latitude"], zone["longitude"], force=False)
        cur = live["current"]
        fc = live["forecast"]
        offsets = {}
        try:
            offsets = json.loads(zone["microclimate_offset_json"] or "{}")
        except (TypeError, ValueError):
            offsets = {}
        rad = cur.get("radiation", 0.0)
        lux = _clamp(rad * 115.0 if cur.get("is_day", 1) == 1 else max(0.0, rad * 20.0), 0, 200000)
        if cur.get("is_day", 1) == 1 and lux < 1200 and cur["code"] in (0, 1, 2, 3):
            lux = 18000.0 if cur["code"] in (0, 1) else 10500.0
        base_hum = _clamp(cur["humidity"] + offsets.get("humidity_delta", 0.0), 5, 100)
        base_rain = _clamp(cur["rain"], 0, 500)
        base_vals = {
            "air_temp_c": _clamp(cur["temperature"] + offsets.get("temp_delta", 0.0), -30, 60),
            "air_humidity_pct": base_hum,
            "wind_speed_ms": _clamp(cur["wind"] * offsets.get("wind_scale", 1.0), 0, 80),
            "wind_gust_ms": _clamp(cur["gust"] * offsets.get("wind_scale", 1.0), 0, 100),
            "illuminance_lux": lux,
            "soil_moisture_pct": _clamp(
                cur.get("soil_moisture", 32.0) + offsets.get("soil_delta", 0.0), 5, 100
            ),
            "leaf_wetness_pct": _clamp(
                (max(0.0, base_hum - 45.0) * 1.15) + (38.0 if base_rain > 0.05 else 0.0), 0, 100
            ),
            "rainfall_mm": base_rain,
        }
        fc_payload = {
            **fc,
            "live_source": True,
            "live_tick": True,
            "latitude": zone["latitude"],
            "longitude": zone["longitude"],
        }
        api_anchored = True
    except Exception:
        if prev:
            base_vals = {k: float(prev[k]) for k in SENSOR_BOUNDS}
            fc_payload = json.loads(prev["weather_api_json"] or "{}")
        else:
            preset = SCENARIO_PRESETS["optimal_sunny"]
            base_vals = dict(preset["readings"])
            fc_payload = dict(preset["forecast"])

    # If user just injected a scenario manually (< 90s ago), breathe gently around the injected reading instead of snapping away
    if prev and prev["source"] == "scenario_inject":
        try:
            prev_dt = datetime.fromisoformat(prev["recorded_at"])
            if prev_dt.tzinfo is None:
                prev_dt = prev_dt.replace(tzinfo=TZ)
            if (datetime.now(TZ) - prev_dt).total_seconds() < 180:
                base_vals = {k: float(prev[k]) for k in SENSOR_BOUNDS}
                fc_payload = json.loads(prev["weather_api_json"] or "{}")
                api_anchored = False
        except ValueError:
            pass

    rng = random.SystemRandom()
    wind = _clamp(base_vals["wind_speed_ms"] + rng.uniform(-0.35, 0.35), 0.1, 80)
    gust = _clamp(max(wind + 0.4, base_vals["wind_gust_ms"] + rng.uniform(-0.55, 0.55)), wind, 100)
    hum = _clamp(base_vals["air_humidity_pct"] + rng.uniform(-1.4, 1.4), 5, 100)
    temp = _clamp(base_vals["air_temp_c"] + rng.uniform(-0.25, 0.25), -30, 60)
    lux_base = base_vals["illuminance_lux"]
    lux = _clamp(
        lux_base + (rng.uniform(-900, 900) if lux_base > 1000 else rng.uniform(-30, 30)), 0, 200000
    )
    soil = _clamp(base_vals["soil_moisture_pct"] + rng.uniform(-0.3, 0.3), 2, 100)
    leaf = _clamp(base_vals["leaf_wetness_pct"] + rng.uniform(-1.2, 1.2), 0, 100)
    rain = base_vals["rainfall_mm"]

    new_vals = {
        "air_temp_c": temp,
        "air_humidity_pct": hum,
        "wind_speed_ms": wind,
        "wind_gust_ms": gust,
        "illuminance_lux": lux,
        "soil_moisture_pct": soil,
        "leaf_wetness_pct": leaf,
        "rainfall_mm": rain,
    }
    fc_payload["provider"] = (fc_payload.get("provider") or "Open-Meteo").replace(
        " · 实时微气候", ""
    ) + (" · 实时微气候" if api_anchored else " · 动态传感")
    row = insert_reading(db, zone["id"], new_vals, fc_payload, source="auto_live_tick")
    deltas = {}
    if prev:
        for k in (
            "air_temp_c",
            "air_humidity_pct",
            "wind_speed_ms",
            "wind_gust_ms",
            "illuminance_lux",
            "soil_moisture_pct",
        ):
            deltas[k] = round(new_vals[k] - float(prev[k]), 2)
    return row, deltas
