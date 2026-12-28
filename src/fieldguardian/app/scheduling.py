"""Configurable photography heuristics; dispatch records, never flight control."""

import math
from datetime import datetime, timedelta, timezone

DEFAULT_RULES = {
    "start_hour": 8,
    "end_hour": 17,
    "min_temperature": 10,
    "max_temperature": 32,
    "max_wind": 5,
    "max_rain": 0,
    "interval_hours": 48,
    "max_gust": 8,
    "min_visibility": 2000,
    "months": {"wheat": [3, 4, 5, 6, 10, 11], "corn": [6, 7, 8, 9], "soybean": [6, 7, 8, 9, 10]},
}
WEATHERS = ["晴", "多云", "阴", "小雨", "中雨", "大雨", "雷雨", "雨后", "雾"]
SHANGHAI = timezone(timedelta(hours=8))


def number(data, key, low, high):
    value = data.get(key)
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or not low <= value <= high
    ):
        raise ValueError(f"{key} 需要在 {low} 至 {high} 之间")
    return value


def validate_rules(data):
    if not isinstance(data, dict):
        raise ValueError("请填写完整的拍摄条件")
    limits = {
        "start_hour": (0, 23),
        "end_hour": (1, 24),
        "min_temperature": (-30, 50),
        "max_temperature": (-30, 50),
        "max_wind": (0, 20),
        "max_rain": (0, 30),
        "interval_hours": (1, 720),
    }
    result = {k: number(data, k, *v) for k, v in limits.items()}
    for key, limits in {"max_gust": (0, 40), "min_visibility": (100, 50000)}.items():
        result[key] = number({key: data.get(key, DEFAULT_RULES[key])}, key, *limits)
    if (
        result["start_hour"] >= result["end_hour"]
        or result["min_temperature"] >= result["max_temperature"]
    ):
        raise ValueError("开始时间和最低温度需要小于结束时间和最高温度")
    if any(result[k] != int(result[k]) for k in ("start_hour", "end_hour", "interval_hours")):
        raise ValueError("小时设置需要为整数")
    for key in ("start_hour", "end_hour", "interval_hours"):
        result[key] = int(result[key])
    months = data.get("months")
    if not isinstance(months, dict) or set(months) != set(DEFAULT_RULES["months"]):
        raise ValueError("请配置三种作物的拍摄月份")
    for values in months.values():
        if (
            not isinstance(values, list)
            or not values
            or any(type(v) is not int or not 1 <= v <= 12 for v in values)
        ):
            raise ValueError("拍摄月份需要为1至12的整数列表")
    result["months"] = {k: sorted(set(v)) for k, v in months.items()}
    return result


def plan_time(data):
    try:
        at = datetime.fromisoformat(data["at"])
        return at.replace(tzinfo=SHANGHAI) if at.tzinfo is None else at.astimezone(SHANGHAI)
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("请填写有效的计划拍摄时间") from exc


def duration(data):
    value = number(
        {"duration_minutes": data.get("duration_minutes", 30)}, "duration_minutes", 5, 180
    )
    if value != int(value):
        raise ValueError("任务时长需要为整数分钟")
    return int(value)


def assess_window(field, data, rules, forecast=None, last_capture=None, now=None):
    """Evaluate the entire intended photography/return window; no aircraft commands."""
    now = now or datetime.now(SHANGHAI)
    at, minutes = plan_time(data), duration(data)
    end = at + timedelta(minutes=minutes)
    source = data.get("weather_source", "manual_input")
    if source not in ("manual_input", "open_meteo"):
        raise ValueError("请选择有效的天气来源")
    checks = []

    def check(key, label, passed, detail):
        checks.append(
            {
                "key": key,
                "label": label,
                "status": "unknown" if passed is None else ("pass" if passed else "fail"),
                "detail": detail,
            }
        )

    check("future", "计划时间", at >= now, "计划须在当前时间之后，包含返航时间")
    crop_months = rules["months"].get(field["crop"], [])
    check(
        "month",
        "作物采集月份",
        at.month in crop_months and end.month in crop_months,
        "配置月份：" + "、".join(map(str, crop_months))
        if crop_months
        else "当前作物尚未配置拍摄月份",
    )
    start_hour, end_hour = rules["start_hour"], rules["end_hour"]
    day_start = at.replace(hour=start_hour, minute=0, second=0, microsecond=0)
    day_end = at.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(hours=end_hour)
    check(
        "hours",
        "日间任务窗口",
        day_start <= at < day_end and end <= day_end,
        f"整段任务须在 {start_hour:02}:00—{end_hour:02}:00 内",
    )
    if last_capture:
        last = datetime.fromisoformat(last_capture)
        last = last.replace(tzinfo=SHANGHAI) if last.tzinfo is None else last.astimezone(SHANGHAI)
        due = last + timedelta(hours=rules["interval_hours"])
        check(
            "interval",
            "采集间隔",
            at >= due,
            f"上次成功采集 {last.isoformat(timespec='minutes')}；最短间隔 {rules['interval_hours']} 小时",
        )
    else:
        check("interval", "采集间隔", True, "暂无该田块的成功采集记录，可安排首轮采集")
    meta, rows = None, []
    if source == "open_meteo":
        if forecast is not None:
            meta = {k: v for k, v in forecast.items() if k != "hours"}
            try:
                fresh = datetime.fromisoformat(forecast["fetched_at"])
                fresh = (
                    fresh.replace(tzinfo=SHANGHAI)
                    if fresh.tzinfo is None
                    else fresh.astimezone(SHANGHAI)
                )
                fresh_ok = -60 <= (now - fresh).total_seconds() <= 1200
            except (KeyError, TypeError, ValueError):
                fresh_ok = False
            check(
                "freshness",
                "预报获取时效",
                True if fresh_ok else None,
                "预报获取超过20分钟须重新获取；不采用过期预报",
            )
            if fresh_ok:
                lookup = {r["at"]: r for r in forecast["hours"]}
                cursor = at.replace(minute=0, second=0, microsecond=0)
                # Precipitation and gusts are preceding-hour values: include the next
                # hour boundary even for a task ending at :30. Otherwise rain during
                # that half hour could be missed. Other metrics use both endpoints.
                finish = end.replace(minute=0, second=0, microsecond=0)
                if finish < end:
                    finish += timedelta(hours=1)
                while cursor <= finish:
                    row = lookup.get(cursor.isoformat(timespec="minutes"))
                    if row is None or row.get("missing"):
                        rows = []
                        break
                    rows.append(row)
                    cursor += timedelta(hours=1)
        check(
            "coverage",
            "逐小时预报覆盖",
            True if rows else None,
            "检查任务两端相邻整点及中间时段；降水和阵风为前一小时统计，含结束后的首个整点，保守评估",
        )
    else:
        temp, wind, rain = (
            number(data, "temperature", -40, 60),
            number(data, "wind", 0, 60),
            number(data, "rain", 0, 200),
        )
        weather = data.get("weather")
        if weather not in WEATHERS:
            raise ValueError("请选择天气")
        # Legacy clients can still submit basic values, but cannot qualify without the full checklist.
        extras = {}
        for key, low, high in [("gust", 0, 150), ("visibility", 0, 1000000)]:
            extras[key] = number(data, key, low, high) if data.get(key) is not None else None
        daytime = data.get("is_day")
        if daytime is not None and (type(daytime) is not int or daytime not in (0, 1)):
            raise ValueError("日照状态需要为0或1")
        check(
            "manual",
            "人工核验范围",
            True if data.get("manual_confirmed") is True else None,
            "人工填报需要确认数值覆盖整段任务，并核验现场与预报",
        )
        if extras["gust"] is not None and extras["gust"] < wind:
            raise ValueError("阵风不能低于平均风速")
        rows = [
            {
                "at": at.isoformat(timespec="minutes"),
                "temperature": temp,
                "wind": wind,
                "rain": rain,
                "weather": weather,
                "gust": extras["gust"],
                "visibility": extras["visibility"],
                "is_day": daytime,
                "code": 0 if weather in ("晴", "多云", "阴", "雨后") else 95,
            }
        ]
    metrics = [
        (
            "temperature",
            "气温",
            lambda v: rules["min_temperature"] <= v <= rules["max_temperature"],
            f"{rules['min_temperature']}—{rules['max_temperature']}℃",
        ),
        ("wind", "平均风速", lambda v: v <= rules["max_wind"], f"≤ {rules['max_wind']} m/s"),
        (
            "gust",
            "阵风",
            lambda v: v <= rules.get("max_gust", 8),
            f"≤ {rules.get('max_gust', 8)} m/s",
        ),
        ("rain", "降水", lambda v: v <= rules["max_rain"], f"≤ {rules['max_rain']} mm / 预报小时"),
        (
            "visibility",
            "能见度",
            lambda v: v >= rules.get("min_visibility", 2000),
            f"≥ {rules.get('min_visibility', 2000)} m",
        ),
        ("is_day", "日照", lambda v: v == 1, "整段任务为日间"),
        ("code", "危险天气", lambda v: v in (0, 1, 2, 3), "排除雨、雪、雾、雷暴与冻雨天气码"),
    ]
    for key, label, predicate, limit in metrics:
        values = [r.get(key) for r in rows]
        known = bool(values) and all(v is not None for v in values)
        passed = all(predicate(v) for v in values) if known else None
        detail = limit
        if known and key not in ("is_day", "code"):
            detail += f"；窗口范围 {min(values):g}—{max(values):g}"
        check(key, label, passed, detail)
    failed = [c["label"] + "：" + c["detail"] for c in checks if c["status"] == "fail"]
    unknown = [c["label"] + "：" + c["detail"] for c in checks if c["status"] == "unknown"]
    state = "blocked" if failed else "unknown" if unknown else "eligible"
    conditions = None
    if rows:
        conditions = {
            "temperature": min(r["temperature"] for r in rows),
            "wind": max(r["wind"] for r in rows),
            "temperature_min": min(r["temperature"] for r in rows),
            "temperature_max": max(r["temperature"] for r in rows),
            "rain": max(r["rain"] for r in rows),
            "gust": max((r["gust"] for r in rows if r["gust"] is not None), default=None),
            "visibility": min(
                (r["visibility"] for r in rows if r["visibility"] is not None), default=None
            ),
            "weather": rows[0]["weather"],
        }
    return {
        "eligible": state == "eligible",
        "status": state,
        "checks": checks,
        "reasons": failed + unknown or ["整段任务满足当前配置，可创建待执行拍摄单"],
        "at": at.isoformat(timespec="minutes"),
        "ends_at": end.isoformat(timespec="minutes"),
        "duration_minutes": minutes,
        "field_id": field["id"],
        "field_name": field["name"],
        "crop": field["crop"],
        "weather_source": source,
        "conditions": conditions,
        "weather_meta": meta,
        "priority": {
            "growth_stage": field["growth_stage"] or "未登记",
            "basis": "按登记生育期与采集间隔安排；未使用补充样本元数据推断病害风险",
        },
        "notice": "仅评估拍摄条件，未接入飞控；执行前需复核现场、设备、电量和当地运行条件。",
    }
