"""Hourly weather adapter. No images or personal field names leave this machine."""

import json
import math
import threading
import time
from datetime import datetime, timedelta
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from fieldguardian.app.scheduling import SHANGHAI

VARIABLES = {
    "temperature_2m": ("temperature", -80, 70),
    "wind_speed_10m": ("wind", 0, 120),
    "wind_gusts_10m": ("gust", 0, 150),
    "precipitation": ("rain", 0, 500),
    "visibility": ("visibility", 0, 1000000),
    "weather_code": ("code", 0, 99),
    "is_day": ("is_day", 0, 1),
}

EXTENDED_VARIABLES = {
    "relative_humidity_2m": ("humidity", 0, 100),
    "shortwave_radiation": ("radiation", 0, 1500),
    "soil_moisture_0_to_1cm": ("soil_moisture", 0, 1),
}

CITY_PRESETS = [
    {
        "name": "郑州·东区",
        "region": "河南郑州",
        "latitude": 34.75,
        "longitude": 113.65,
        "soil_type": "潮土",
        "soil_ph": 7.6,
        "soil_n_mgkg": 96.0,
        "soil_zn_mgkg": 0.85,
        "soil_b_mgkg": 0.62,
        "soil_fe_mgkg": 12.4,
    },
    {
        "name": "郑州·西区",
        "region": "河南郑州",
        "latitude": 34.81,
        "longitude": 113.52,
        "soil_type": "砂壤土",
        "soil_ph": 6.9,
        "soil_n_mgkg": 88.0,
        "soil_zn_mgkg": 1.45,
        "soil_b_mgkg": 0.72,
        "soil_fe_mgkg": 15.8,
    },
    {
        "name": "周口农区",
        "region": "河南周口",
        "latitude": 33.62,
        "longitude": 114.65,
        "soil_type": "砂姜黑土",
        "soil_ph": 7.2,
        "soil_n_mgkg": 102.0,
        "soil_zn_mgkg": 1.10,
        "soil_b_mgkg": 0.58,
        "soil_fe_mgkg": 14.0,
    },
    {
        "name": "商丘农区",
        "region": "河南商丘",
        "latitude": 34.41,
        "longitude": 115.65,
        "soil_type": "砂壤土",
        "soil_ph": 7.8,
        "soil_n_mgkg": 84.0,
        "soil_zn_mgkg": 0.90,
        "soil_b_mgkg": 0.48,
        "soil_fe_mgkg": 10.5,
    },
    {
        "name": "新乡农区",
        "region": "河南新乡",
        "latitude": 35.30,
        "longitude": 113.93,
        "soil_type": "盐碱土",
        "soil_ph": 8.2,
        "soil_n_mgkg": 78.0,
        "soil_zn_mgkg": 0.78,
        "soil_b_mgkg": 0.55,
        "soil_fe_mgkg": 6.8,
    },
    {
        "name": "驻马店农区",
        "region": "河南驻马店",
        "latitude": 32.98,
        "longitude": 114.02,
        "soil_type": "褐土",
        "soil_ph": 6.6,
        "soil_n_mgkg": 98.0,
        "soil_zn_mgkg": 1.32,
        "soil_b_mgkg": 0.68,
        "soil_fe_mgkg": 16.5,
    },
    {
        "name": "南阳盆地",
        "region": "河南南阳",
        "latitude": 32.99,
        "longitude": 112.53,
        "soil_type": "黄褐土",
        "soil_ph": 6.5,
        "soil_n_mgkg": 105.0,
        "soil_zn_mgkg": 1.25,
        "soil_b_mgkg": 0.64,
        "soil_fe_mgkg": 18.2,
    },
    {
        "name": "济南农区",
        "region": "山东济南",
        "latitude": 36.65,
        "longitude": 117.12,
        "soil_type": "褐土",
        "soil_ph": 7.5,
        "soil_n_mgkg": 94.0,
        "soil_zn_mgkg": 0.95,
        "soil_b_mgkg": 0.52,
        "soil_fe_mgkg": 11.8,
    },
    {
        "name": "石家庄农区",
        "region": "河北石家庄",
        "latitude": 38.04,
        "longitude": 114.51,
        "soil_type": "褐土",
        "soil_ph": 7.7,
        "soil_n_mgkg": 90.0,
        "soil_zn_mgkg": 0.88,
        "soil_b_mgkg": 0.56,
        "soil_fe_mgkg": 11.0,
    },
    {
        "name": "南京农区",
        "region": "江苏南京",
        "latitude": 32.06,
        "longitude": 118.80,
        "soil_type": "黏土",
        "soil_ph": 6.2,
        "soil_n_mgkg": 118.0,
        "soil_zn_mgkg": 1.65,
        "soil_b_mgkg": 0.75,
        "soil_fe_mgkg": 24.0,
    },
    {
        "name": "武汉农区",
        "region": "湖北武汉",
        "latitude": 30.59,
        "longitude": 114.31,
        "soil_type": "黏土",
        "soil_ph": 6.1,
        "soil_n_mgkg": 112.0,
        "soil_zn_mgkg": 1.50,
        "soil_b_mgkg": 0.45,
        "soil_fe_mgkg": 22.5,
    },
    {
        "name": "成都平原",
        "region": "四川成都",
        "latitude": 30.67,
        "longitude": 104.07,
        "soil_type": "紫色土",
        "soil_ph": 6.8,
        "soil_n_mgkg": 122.0,
        "soil_zn_mgkg": 1.55,
        "soil_b_mgkg": 0.60,
        "soil_fe_mgkg": 19.6,
    },
    {
        "name": "哈尔滨农区",
        "region": "黑龙江哈尔滨",
        "latitude": 45.80,
        "longitude": 126.53,
        "soil_type": "黑土",
        "soil_ph": 6.7,
        "soil_n_mgkg": 148.0,
        "soil_zn_mgkg": 1.80,
        "soil_b_mgkg": 0.85,
        "soil_fe_mgkg": 26.0,
    },
    {
        "name": "北京昌平",
        "region": "北京",
        "latitude": 40.22,
        "longitude": 116.23,
        "soil_type": "褐土",
        "soil_ph": 7.4,
        "soil_n_mgkg": 89.0,
        "soil_zn_mgkg": 1.15,
        "soil_b_mgkg": 0.60,
        "soil_fe_mgkg": 13.5,
    },
]


class WeatherUnavailable(Exception):
    pass


def coordinates(data):
    values = []
    for key, low, high in [("latitude", -90, 90), ("longitude", -180, 180)]:
        value = data.get(key)
        if isinstance(value, str):
            if not value.strip():
                value = None
            else:
                try:
                    value = float(value)
                except ValueError as exc:
                    raise ValueError("经纬度需要为有效数字") from exc
        if value is not None and (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or not low <= value <= high
        ):
            raise ValueError("纬度范围为 -90—90，经度范围为 -180—180")
        values.append(value)
    if (values[0] is None) != (values[1] is None):
        raise ValueError("经度与纬度需要同时填写")
    return tuple(values)


def weather_name(code):
    if code == 0:
        return "晴"
    if code in (1, 2):
        return "多云"
    if code == 3:
        return "阴"
    if code in (45, 48):
        return "雾"
    if code >= 95:
        return "雷雨"
    if code in (71, 73, 75, 77, 85, 86):
        return "雪"
    if code in (56, 57, 66, 67):
        return "冻雨"
    return "雨"


def parse_forecast(payload):
    """Strict units and complete values: never turn null weather into fair weather."""
    units = payload.get("hourly_units", {})
    required = {
        "temperature_2m": "°C",
        "precipitation": "mm",
        "wind_speed_10m": "m/s",
        "wind_gusts_10m": "m/s",
        "visibility": "m",
        "weather_code": "wmo code",
        "time": "iso8601",
    }
    if payload.get("timezone") != "Asia/Shanghai" or any(
        units.get(k) != v for k, v in required.items()
    ):
        raise WeatherUnavailable("天气服务的时区或单位不符合要求")
    hourly = payload.get("hourly", {})
    times = hourly.get("time")
    if not isinstance(times, list) or not times or len(times) > 200:
        raise WeatherUnavailable("天气服务未返回有效逐小时预报")
    if any(not isinstance(hourly.get(k), list) or len(hourly[k]) != len(times) for k in VARIABLES):
        raise WeatherUnavailable("天气预报字段不完整")
    rows, previous = [], None
    try:
        for i, stamp in enumerate(times):
            at = datetime.fromisoformat(stamp)
            at = at.replace(tzinfo=SHANGHAI) if at.tzinfo is None else at.astimezone(SHANGHAI)
            if previous is not None and (at - previous).total_seconds() != 3600:
                raise WeatherUnavailable("逐小时预报存在缺口或重复时刻")
            previous = at
            row = {"at": at.isoformat(timespec="minutes")}
            missing = []
            for key, (alias, low, high) in VARIABLES.items():
                value = hourly[key][i]
                if (
                    isinstance(value, bool)
                    or not isinstance(value, (float, int))
                    or not math.isfinite(value)
                    or not low <= value <= high
                ):
                    missing.append(alias)
                    row[alias] = None
                else:
                    row[alias] = value
            if row["code"] is not None and row["code"] not in {
                0,
                1,
                2,
                3,
                45,
                48,
                51,
                53,
                55,
                56,
                57,
                61,
                63,
                65,
                66,
                67,
                71,
                73,
                75,
                77,
                80,
                81,
                82,
                85,
                86,
                95,
                96,
                99,
            }:
                missing.append("code")
            if row["is_day"] not in (0, 1):
                missing.append("is_day")
            row["missing"] = sorted(set(missing))
            row["weather"] = (
                weather_name(row["code"])
                if row["code"] is not None and "code" not in missing
                else "未知"
            )
            rows.append(row)
    except (TypeError, ValueError, KeyError) as exc:
        raise WeatherUnavailable("天气预报时间格式异常") from exc
    return rows


class OpenMeteo:
    name = "Open-Meteo"

    def __init__(self):
        self.cache = {}
        self.lock = threading.Lock()

    def forecast(self, latitude, longitude, force=False):
        key = (round(latitude, 5), round(longitude, 5))
        # Keep one request per location in flight and bound memory for local use.
        with self.lock:
            old = self.cache.get(key)
            if old and not force and time.monotonic() - old[0] < 600:
                return dict(old[1], cached=True)
            query = urlencode(
                {
                    "latitude": key[0],
                    "longitude": key[1],
                    "hourly": ",".join(VARIABLES),
                    "wind_speed_unit": "ms",
                    "timezone": "Asia/Shanghai",
                    "forecast_days": 4,
                }
            )
            request = Request(
                "https://api.open-meteo.com/v1/forecast?" + query,
                headers={"User-Agent": "FarmGuardDemo/1.0"},
            )
            try:
                with urlopen(request, timeout=12) as response:
                    raw = response.read(1000001)
                if len(raw) > 1000000:
                    raise WeatherUnavailable("天气服务响应过大")
                payload = json.loads(raw)
                rows = parse_forecast(payload)
            except (URLError, TimeoutError, OSError, ValueError, TypeError, AttributeError) as exc:
                raise WeatherUnavailable(
                    "天气服务暂时无法连接或响应异常，请稍后重试或人工填报"
                ) from exc
            result = {
                "provider": self.name,
                "source_url": "https://open-meteo.com/",
                "fetched_at": datetime.now(SHANGHAI).isoformat(timespec="seconds"),
                "cached": False,
                "latitude": key[0],
                "longitude": key[1],
                "hours": rows,
                "note": "数值天气预报，非田间实测；获取时间不等于模型起报时间。",
            }
            if len(self.cache) >= 64:
                self.cache.pop(next(iter(self.cache)))
            self.cache[key] = (time.monotonic(), result)
            return dict(result)

    def live_environment(self, latitude, longitude, force=False):
        """Fetch real-time current + upcoming hourly weather from Open-Meteo for any location."""
        key = ("live", round(latitude, 4), round(longitude, 4))
        with self.lock:
            old = self.cache.get(key)
            if old and not force and time.monotonic() - old[0] < 300:
                return dict(old[1], cached=True)
            hourly_vars = list(VARIABLES) + list(EXTENDED_VARIABLES)
            current_vars = [
                "temperature_2m",
                "relative_humidity_2m",
                "precipitation",
                "weather_code",
                "wind_speed_10m",
                "wind_gusts_10m",
                "is_day",
            ]
            query = urlencode(
                {
                    "latitude": key[1],
                    "longitude": key[2],
                    "current": ",".join(current_vars),
                    "hourly": ",".join(hourly_vars),
                    "wind_speed_unit": "ms",
                    "timezone": "Asia/Shanghai",
                    "forecast_days": 2,
                }
            )
            request = Request(
                "https://api.open-meteo.com/v1/forecast?" + query,
                headers={"User-Agent": "FarmGuardV2/2.0"},
            )
            try:
                with urlopen(request, timeout=12) as response:
                    raw = response.read(1200001)
                if len(raw) > 1200000:
                    raise WeatherUnavailable("天气服务响应过大")
                payload = json.loads(raw)
                rows = parse_forecast(payload)
                hourly = payload.get("hourly", {})
                for idx, row in enumerate(rows):
                    for ext_key, (alias, low, high) in EXTENDED_VARIABLES.items():
                        arr = hourly.get(ext_key)
                        val = arr[idx] if isinstance(arr, list) and idx < len(arr) else None
                        if (
                            isinstance(val, (int, float))
                            and not isinstance(val, bool)
                            and math.isfinite(val)
                            and low <= val <= high
                        ):
                            row[alias] = float(val)
                        else:
                            row[alias] = None
                cur = payload.get("current") or {}
                now = datetime.now(SHANGHAI)
                cur_hour = now.replace(minute=0, second=0, microsecond=0)
                matched = next(
                    (r for r in rows if datetime.fromisoformat(r["at"]) == cur_hour), rows[0]
                )
                upcoming = [
                    r
                    for r in rows
                    if cur_hour <= datetime.fromisoformat(r["at"]) < cur_hour + timedelta(hours=7)
                ]
                if len(upcoming) < 3:
                    upcoming = rows[:7]
                next2 = upcoming[1:3] if len(upcoming) >= 3 else upcoming
                next6 = upcoming[1:7] if len(upcoming) >= 2 else upcoming
                code = int(cur.get("weather_code", matched["code"] or 0))
                current_data = {
                    "observed_at": cur.get("time") or matched["at"],
                    "temperature": float(cur.get("temperature_2m", matched["temperature"])),
                    "humidity": float(
                        cur.get(
                            "relative_humidity_2m",
                            matched.get("humidity")
                            if matched.get("humidity") is not None
                            else 55.0,
                        )
                    ),
                    "wind": float(cur.get("wind_speed_10m", matched["wind"])),
                    "gust": float(cur.get("wind_gusts_10m", matched["gust"])),
                    "rain": float(cur.get("precipitation", matched["rain"])),
                    "visibility": float(
                        matched["visibility"] if matched["visibility"] is not None else 15000.0
                    ),
                    "radiation": float(
                        matched["radiation"]
                        if matched.get("radiation") is not None
                        else (320.0 if cur.get("is_day", matched["is_day"]) == 1 else 0.0)
                    ),
                    "soil_moisture": float(
                        matched["soil_moisture"] * 100.0
                        if matched.get("soil_moisture") is not None
                        else 32.0
                    ),
                    "is_day": int(
                        cur.get("is_day", matched["is_day"] if matched["is_day"] is not None else 1)
                    ),
                    "code": code,
                    "weather": weather_name(code),
                }
                dangerous_code = next(
                    (r["code"] for r in upcoming[:3] if r["code"] in (45, 48, 95, 96, 99)), code
                )
                forecast_summary = {
                    "provider": self.name,
                    "fetched_at": now.isoformat(timespec="seconds"),
                    "observed_at": current_data["observed_at"],
                    "weather": current_data["weather"],
                    "weather_code": dangerous_code,
                    "is_day": current_data["is_day"],
                    "visibility_m": round(
                        min(r["visibility"] for r in upcoming[:3] if r["visibility"] is not None)
                        if any(r["visibility"] is not None for r in upcoming[:3])
                        else current_data["visibility"],
                        1,
                    ),
                    "next2h_max_wind": round(
                        max(r["wind"] for r in upcoming[:3] if r["wind"] is not None), 2
                    ),
                    "next2h_max_gust": round(
                        max(r["gust"] for r in upcoming[:3] if r["gust"] is not None), 2
                    ),
                    "next2h_total_rain": round(
                        sum(r["rain"] for r in next2 if r["rain"] is not None), 2
                    ),
                    "next6h_total_rain": round(
                        sum(r["rain"] for r in next6 if r["rain"] is not None), 2
                    ),
                    "hourly_preview": [
                        {
                            "at": r["at"],
                            "temperature": r["temperature"],
                            "wind": r["wind"],
                            "gust": r["gust"],
                            "rain": r["rain"],
                            "humidity": r.get("humidity"),
                            "weather": r["weather"],
                        }
                        for r in upcoming[:6]
                    ],
                }
            except (
                URLError,
                TimeoutError,
                OSError,
                ValueError,
                TypeError,
                AttributeError,
                KeyError,
            ) as exc:
                raise WeatherUnavailable(
                    "实时天气 API 暂时无法连接或响应异常，可使用本地工况或稍后重试"
                ) from exc
            result = {
                "provider": self.name,
                "fetched_at": datetime.now(SHANGHAI).isoformat(timespec="seconds"),
                "cached": False,
                "latitude": key[1],
                "longitude": key[2],
                "current": current_data,
                "forecast": forecast_summary,
            }
            if len(self.cache) >= 64:
                self.cache.pop(next(iter(self.cache)))
            self.cache[key] = (time.monotonic(), result)
            return dict(result)

    def geocode(self, query_text):
        """Resolve a place name to latitude/longitude using built-in presets + Open-Meteo Geocoding API."""
        q = (query_text or "").strip()
        if not q:
            return CITY_PRESETS[:8]
        local_hits = [c for c in CITY_PRESETS if q.lower() in (c["name"] + c["region"]).lower()]
        try:
            url = "https://geocoding-api.open-meteo.com/v1/search?" + urlencode(
                {"name": q, "count": 6, "language": "zh", "format": "json"}
            )
            req = Request(url, headers={"User-Agent": "FarmGuardV2/2.0"})
            with urlopen(req, timeout=8) as resp:
                data = json.loads(resp.read(200000))
            remote = []
            for item in data.get("results") or []:
                region = " · ".join(filter(None, [item.get("country"), item.get("admin1")]))
                remote.append(
                    {
                        "name": item.get("name", q),
                        "region": region,
                        "latitude": round(float(item["latitude"]), 4),
                        "longitude": round(float(item["longitude"]), 4),
                    }
                )
            return (local_hits + remote)[:8]
        except Exception:
            return local_hits
