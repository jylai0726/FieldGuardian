import copy
import json
import re
from datetime import datetime, timedelta

import pytest

from fieldguardian.app.db import get_db
from fieldguardian.app.scheduling import DEFAULT_RULES, SHANGHAI, assess_window, validate_rules
from fieldguardian.app.weather import (
    VARIABLES,
    OpenMeteo,
    WeatherUnavailable,
    parse_forecast,
)
from fieldguardian.app.web import create_app

FIXED = datetime(2027, 4, 20, 8, 0, tzinfo=SHANGHAI)
FIELD = {"id": 1, "name": "测试田块", "crop": "wheat", "growth_stage": "拔节期"}


def forecast(now=FIXED):
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return {
        "provider": "Test forecast",
        "fetched_at": now.isoformat(),
        "latitude": 34.75,
        "longitude": 113.63,
        "cached": False,
        "note": "controlled fixture",
        "hours": [
            {
                "at": (start + timedelta(hours=h)).isoformat(timespec="minutes"),
                "temperature": 20,
                "wind": 2,
                "gust": 3,
                "rain": 0,
                "visibility": 10000,
                "code": 0,
                "is_day": 1,
                "missing": [],
                "weather": "晴",
            }
            for h in range(96)
        ],
    }


def data(**changes):
    return {
        "at": "2027-04-20T09:00",
        "duration_minutes": 30,
        "weather_source": "open_meteo",
        **changes,
    }


def test_whole_window_includes_following_precipitation_hour():
    f = forecast()
    assert assess_window(FIELD, data(), DEFAULT_RULES, f, now=FIXED)["eligible"]
    f["hours"][10]["rain"] = 2
    result = assess_window(FIELD, data(), DEFAULT_RULES, f, now=FIXED)
    assert not result["eligible"]
    assert next(c for c in result["checks"] if c["key"] == "rain")["status"] == "fail"
    # At 09:00 the weather is good, yet rain/gusts in the 09:00—10:00 hour block a :30 finish.
    f["hours"][10]["rain"] = 0
    f["hours"][10]["gust"] = 12
    assert not assess_window(FIELD, data(), DEFAULT_RULES, f, now=FIXED)["eligible"]


@pytest.mark.parametrize(
    "key,value",
    [
        ("temperature", 35),
        ("wind", 8),
        ("gust", 10),
        ("visibility", 500),
        ("is_day", 0),
        ("code", 95),
        ("rain", 1),
    ],
)
def test_reject_each_unsafe_metric_at_end_of_long_task(key, value):
    f = forecast()
    f["hours"][11][key] = value
    assert not assess_window(FIELD, data(duration_minutes=120), DEFAULT_RULES, f, now=FIXED)[
        "eligible"
    ]


def test_no_weather_missing_hour_null_and_stale_are_unknown():
    assert assess_window(FIELD, data(), DEFAULT_RULES, None, now=FIXED)["status"] == "unknown"
    for change in ("gap", "missing", "old", "future_fetch"):
        f = forecast()
        if change == "gap":
            f["hours"].pop(10)
        if change == "missing":
            f["hours"][10]["missing"] = ["gust"]
        if change == "old":
            f["fetched_at"] = (FIXED - timedelta(minutes=21)).isoformat()
        if change == "future_fetch":
            f["fetched_at"] = (FIXED + timedelta(minutes=2)).isoformat()
        result = assess_window(FIELD, data(), DEFAULT_RULES, f, now=FIXED)
        assert result["status"] == "unknown", change
        assert not result["eligible"]


def test_past_night_month_interval_and_end_boundary():
    f = forecast()
    for change in [
        {"at": "2027-04-20T07:00"},
        {"at": "2027-04-20T16:45"},
        {"at": "2027-04-20T23:00"},
    ]:
        assert (
            assess_window(FIELD, data(**change), DEFAULT_RULES, f, now=FIXED)["status"] == "blocked"
        )
    assert assess_window(FIELD, data(at="2027-04-20T16:30"), DEFAULT_RULES, f, now=FIXED)[
        "eligible"
    ]
    assert not assess_window(FIELD, data(), DEFAULT_RULES, f, "2027-04-19T09:00+08:00", now=FIXED)[
        "eligible"
    ]
    assert assess_window(FIELD, data(), DEFAULT_RULES, f, "2027-04-18T09:00+08:00", now=FIXED)[
        "eligible"
    ]
    assert not assess_window({**FIELD, "crop": "corn"}, data(), DEFAULT_RULES, f, now=FIXED)[
        "eligible"
    ]
    # Offset-aware input normalizes correctly to China time.
    assert assess_window(FIELD, data(at="2027-04-20T01:00+00:00"), DEFAULT_RULES, f, now=FIXED)[
        "eligible"
    ]


def test_manual_requires_all_inputs_and_confirmation():
    d = data(weather_source="manual_input", temperature=20, wind=2, rain=0, weather="晴")
    assert assess_window(FIELD, d, DEFAULT_RULES, now=FIXED)["status"] == "unknown"
    d.update(gust=3, visibility=10000, is_day=1, manual_confirmed=True)
    assert assess_window(FIELD, d, DEFAULT_RULES, now=FIXED)["eligible"]
    d["weather"] = "雷雨"
    assert not assess_window(FIELD, d, DEFAULT_RULES, now=FIXED)["eligible"]
    d["gust"] = 1
    with pytest.raises(ValueError):
        assess_window(FIELD, d, DEFAULT_RULES, now=FIXED)


def api_payload():
    f = forecast()
    return {
        "timezone": "Asia/Shanghai",
        "hourly_units": {
            "temperature_2m": "°C",
            "wind_speed_10m": "m/s",
            "wind_gusts_10m": "m/s",
            "visibility": "m",
            "precipitation": "mm",
            "weather_code": "wmo code",
            "time": "iso8601",
        },
        "hourly": {
            "time": [r["at"] for r in f["hours"]],
            **{k: [r[alias] for r in f["hours"]] for k, (alias, _, _) in VARIABLES.items()},
        },
    }


def test_parser_units_gaps_and_null_values():
    p = api_payload()
    assert len(parse_forecast(p)) == 96
    p["hourly"]["wind_gusts_10m"][10] = None
    assert "gust" in parse_forecast(p)[10]["missing"]
    p["hourly_units"]["wind_speed_10m"] = "km/h"
    with pytest.raises(WeatherUnavailable):
        parse_forecast(p)
    p = api_payload()
    p["hourly"]["time"][10] = p["hourly"]["time"][9]
    with pytest.raises(WeatherUnavailable):
        parse_forecast(p)
    p = api_payload()
    p["hourly"]["precipitation"].pop()
    with pytest.raises(WeatherUnavailable):
        parse_forecast(p)


def test_adapter_cache_forced_refresh_and_failure(monkeypatch):
    calls = []

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self, size):
            return json.dumps(api_payload()).encode()

    def fetch(request, timeout):
        calls.append(request.full_url)
        assert "wind_speed_unit=ms" in request.full_url
        assert "forecast_days=4" in request.full_url
        return Response()

    monkeypatch.setattr("fieldguardian.app.weather.urlopen", fetch)
    w = OpenMeteo()
    assert not w.forecast(34.75, 113.63)["cached"]
    assert w.forecast(34.75, 113.63)["cached"]
    assert not w.forecast(34.75, 113.63, force=True)["cached"]
    assert len(calls) == 2

    def fail(*args, **kwargs):
        raise OSError("offline")

    monkeypatch.setattr("fieldguardian.app.weather.urlopen", fail)
    with pytest.raises(WeatherUnavailable):
        w.forecast(34.75, 113.63, force=True)


@pytest.fixture
def weather_app(tmp_path):
    app = create_app(
        {
            "TESTING": True,
            "DATABASE": str(tmp_path / "business.sqlite3"),
            "UPLOAD_DIR": str(tmp_path / "uploads"),
        }
    )
    app.extensions["weather_provider"] = FakeProvider()
    return app


class FakeProvider:
    def __init__(self):
        self.fail = False
        self.bad = False
        self.calls = []

    def forecast(self, latitude, longitude, force=False):
        self.calls.append(force)
        if self.fail:
            raise WeatherUnavailable("测试断网")
        f = forecast(datetime.now(SHANGHAI))
        if self.bad:
            for r in f["hours"]:
                r["gust"] = 30
        return f


@pytest.fixture
def auth(weather_app):
    c = weather_app.test_client()
    page = c.get("/login")
    token = re.search('name="csrf_token" value="([^"]+)"', page.text)[1]
    c.post("/login", data={"username": "404", "password": "123456", "csrf_token": token})
    with c.session_transaction() as session:
        c.environ_base["HTTP_X_CSRF_TOKEN"] = session["csrf_token"]
    return c


def api_data(field):
    at = (datetime.now(SHANGHAI) + timedelta(days=1)).replace(
        hour=9, minute=0, second=0, microsecond=0
    )
    return {
        "field_id": field,
        "at": at.isoformat(),
        "weather_source": "open_meteo",
        "duration_minutes": 30,
    }


def configure_all_months(auth):
    r = auth.get("/api/capture/rules").json
    r["months"] = {k: list(range(1, 13)) for k in r["months"]}
    assert auth.put("/api/capture/rules", json=r).status_code == 200


def test_coordinates_incremental_migration_and_validation(weather_app, auth):
    field = auth.post(
        "/api/fields",
        json={"name": "实际田块", "crop": "wheat", "latitude": "34.75", "longitude": "113.63"},
    ).json["id"]
    actual = auth.get("/api/fields").json[0]
    assert (actual["latitude"], actual["longitude"]) == (34.75, 113.63)
    assert (
        auth.patch(f"/api/fields/{field}", json={"name": "改名", "crop": "wheat"}).status_code
        == 200
    )
    assert auth.get("/api/fields").json[0]["latitude"] == 34.75
    for bad in [
        {"latitude": True, "longitude": 113},
        {"latitude": 91, "longitude": 113},
        {"latitude": 34},
        {"latitude": "wrong", "longitude": 113},
    ]:
        assert auth.post("/api/fields", json={"name": "bad", **bad}).status_code == 400
    with weather_app.app_context():
        assert get_db().execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_unknown_data_cannot_dispatch_or_suggest(weather_app, auth):
    configure_all_months(auth)
    field = auth.post("/api/fields", json={"name": "位置未填", "crop": "wheat"}).json["id"]
    d = api_data(field)
    assert auth.post("/api/capture/evaluate", json=d).json["status"] == "unknown"
    assert auth.post("/api/capture/dispatches", json=d).status_code == 422
    assert auth.post("/api/capture/windows", json=d).json["status"] == "unknown"
    auth.patch(
        f"/api/fields/{field}",
        json={"name": "实际田块", "crop": "wheat", "latitude": 34.75, "longitude": 113.63},
    )
    weather_app.extensions["weather_provider"].fail = True
    assert auth.post("/api/capture/evaluate", json=d).json["status"] == "unknown"
    assert auth.post("/api/capture/dispatches", json=d).status_code == 422
    assert auth.get("/api/capture/dispatches").json == []


def test_preview_dispatch_refetch_recheck_and_no_flight(weather_app, auth):
    configure_all_months(auth)
    field = auth.post(
        "/api/fields",
        json={"name": "位置已填", "crop": "wheat", "latitude": 34.75, "longitude": 113.63},
    ).json["id"]
    d = api_data(field)
    provider = weather_app.extensions["weather_provider"]
    assert auth.post("/api/capture/evaluate", json=d).json["eligible"]
    provider.bad = True
    assert auth.post("/api/capture/dispatches", json=d).status_code == 422
    provider.bad = False
    r = auth.post("/api/capture/dispatches", json=d)
    assert r.status_code == 201 and r.json["assessment"]["eligible"]
    duplicate = auth.post("/api/capture/dispatches", json=d).json
    assert duplicate["id"] == r.json["id"] and duplicate["duplicate"]
    provider.bad = True
    assert not auth.post(f"/api/capture/dispatches/{r.json['id']}/recheck", json={}).json[
        "eligible"
    ]
    assert provider.calls == [False, True, True, True, True]
    assert auth.get("/api/tasks").json == []
    auth.delete(f"/api/capture/dispatches/{r.json['id']}")
    assert auth.post(f"/api/capture/dispatches/{r.json['id']}/recheck", json={}).status_code == 409


def test_recommendations_respect_duration_horizon_and_input_validation(weather_app, auth):
    configure_all_months(auth)
    field = auth.post(
        "/api/fields",
        json={"name": "位置已填", "crop": "wheat", "latitude": 34.75, "longitude": 113.63},
    ).json["id"]
    d = api_data(field)
    result = auth.post("/api/capture/windows", json=d).json
    assert len(result["slots"]) == 48 and result["recommendations"]
    for r in result["recommendations"]:
        assert r["eligible"] and datetime.fromisoformat(r["at"]).hour in range(8, 17)
    for bad in [
        {"duration_minutes": False},
        {"duration_minutes": 0},
        {"duration_minutes": 30.5},
        {"horizon_hours": 49},
        {"horizon_hours": True},
    ]:
        assert auth.post("/api/capture/windows", json={**d, **bad}).status_code == 400
    assert (
        auth.post("/api/capture/evaluate", json={**d, "weather_source": "invalid"}).status_code
        == 400
    )
    assert auth.post("/api/capture/evaluate", json={**d, "field_id": True}).status_code == 400


def test_rule_upgrade_is_compatible_with_existing_settings():
    r = copy.deepcopy(DEFAULT_RULES)
    r.pop("max_gust")
    r.pop("min_visibility")
    assert validate_rules(r)["max_gust"] == 8
    for bad in [{"max_gust": False}, {"min_visibility": 0}]:
        with pytest.raises(ValueError):
            validate_rules({**r, **bad})
    r.update(start_hour=8.0, end_hour=17.0, interval_hours=48.0)
    normalized = validate_rules(r)
    assert type(normalized["start_hour"]) is int


def test_concurrent_startup_migrates_old_field_schema_once(tmp_path):
    import sqlite3
    from concurrent.futures import ThreadPoolExecutor

    from fieldguardian.app.db import SCHEMA

    path = tmp_path / "old.sqlite3"
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    db.execute("PRAGMA journal_mode=WAL")
    db.close()
    config = {
        "TESTING": True,
        "SECRET_KEY": "migration-test",
        "DATABASE": str(path),
        "UPLOAD_DIR": str(tmp_path / "uploads"),
    }
    with ThreadPoolExecutor(max_workers=2) as pool:
        apps = list(pool.map(lambda _: create_app(config), range(2)))
    with apps[0].app_context():
        names = [r["name"] for r in get_db().execute("PRAGMA table_info(fields)")]
        assert names.count("latitude") == names.count("longitude") == 1
        assert get_db().execute("PRAGMA integrity_check").fetchone()[0] == "ok"
