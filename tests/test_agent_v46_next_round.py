"""Acceptance tests for Agent Next-Round Checklist (PR 1, PR 2, PR 3, and Release Check).

PR 1: Approval revalidation (weather change, expiry, offline-only draft, mixed per-zone sources,
      concurrent double-confirm, concurrent confirm+reject, mid-batch 2nd-sortie rollback,
      separate scheduled vs on-site execution check, external side-effect log).
PR 2: Turn-level online->offline card reuse without duplicates, shared arg validation preventing
      silent zone_1 fallback, and 37-case benchmark metrics & coverage.
PR 3: Read-only Field Reinspection Assistant (2 zones, 1 reinspection, multi-photos, weather update,
      manual override, zero cross-zone match, unlinked '待核对' tag, deduplicated todos lifecycle,
      paginated alerts without silent truncation, and no fake efficacy % when incomparable).
Release Check: Independent demo account rebuild, FK check, and build_desktop_lite.ps1 release gates.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import re
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from fieldguardian.app.agent_benchmark import run_benchmark
from fieldguardian.app.agent_extensions import plan_multi_zone_flight_schedule
from fieldguardian.app.agent_hitl_actions import _insert_single_sortie_dispatch
from fieldguardian.app.agent_reinspection import analyze_reinspection_needs
from fieldguardian.app.agent_tools import TOOL_SPECS, run_tool
from fieldguardian.app.auth import DEFAULT_PASSWORD_HASH, DEFAULT_USERNAME
from fieldguardian.app.db import get_db
from fieldguardian.app.prescription import generate_prescription
from fieldguardian.app.weather import WeatherUnavailable
from fieldguardian.app.web import create_app

TZ = timezone(timedelta(hours=8))
REPO_ROOT = Path(__file__).resolve().parents[1]


def _make_app(tmp_path: Path, weather_adapter=None):
    cfg = {
        "TESTING": True,
        "DATABASE": str(tmp_path / "agent_v46.sqlite3"),
        "UPLOAD_DIR": str(tmp_path / "uploads"),
        "DRONE_RETURN_DIR": str(tmp_path / "drone_return"),
        "REGISTRY_DIR": str(tmp_path / "registry"),
        "BACKUP_DIR": str(tmp_path / "backups"),
        "RUNTIME_DIR": str(tmp_path / "runtime"),
        "MODEL_AUTOLOAD": False,
        "ANALYSIS_BACKGROUND": False,
    }
    if weather_adapter is not None:
        cfg["WEATHER_ADAPTER"] = weather_adapter
    return create_app(cfg)


def _login(c, username: str = "404", password: str = "123456") -> dict[str, str]:
    tok = re.search(
        r'name="csrf_token" value="([^"]+)"', c.get("/login").get_data(as_text=True)
    ).group(1)
    assert (
        c.post(
            "/login", data={"username": username, "password": password, "csrf_token": tok}
        ).status_code
        == 303
    )
    csrf = re.search(
        r'name="csrf-token" content="([^"]+)"', c.get("/").get_data(as_text=True)
    ).group(1)
    return {"X-CSRF-Token": csrf}


def _inject_weather(
    c,
    hdr,
    zone_id: str,
    *,
    wind: float = 2.0,
    gust: float = 3.0,
    rain: float = 0.0,
    temp: float = 21.0,
):
    r = c.post(
        f"/api/zones/{zone_id}/sensors/inject",
        headers=hdr,
        json={
            "air_temp_c": temp,
            "air_humidity_pct": 56.0,
            "wind_speed_ms": wind,
            "wind_gust_ms": gust,
            "illuminance_lux": 35000,
            "soil_moisture_pct": 45.0,
            "leaf_wetness_pct": 12.0,
            "rainfall_mm": rain,
        },
    )
    assert r.status_code in (200, 201)


def _png_bytes(size=(200, 200), color=(64, 150, 58)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color=color).save(buf, format="PNG")
    return buf.getvalue()


class _MutableWeather:
    """Controllable 48h forecast provider supporting storm toggle & per-coordinate outage."""

    name = "Mutable-48h"

    def __init__(self, *, stormy: bool = False, fail_lon_lt: float | None = None):
        self.stormy = stormy
        self.fail_lon_lt = fail_lon_lt

    def forecast(self, latitude: float, longitude: float, force: bool = False):
        if self.fail_lon_lt is not None and longitude < self.fail_lon_lt:
            raise WeatherUnavailable("模拟西区预报接口暂不可用")
        now = datetime.now(TZ).replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
        rows = []
        for i in range(48):
            dt = now + timedelta(hours=i)
            is_day = 1 if 6 <= dt.hour <= 19 else 0
            rows.append(
                {
                    "at": dt.isoformat(timespec="minutes"),
                    "temperature": 18.0 if self.stormy else 21.0,
                    "wind": 9.4 if self.stormy else 1.9,
                    "gust": 13.1 if self.stormy else 2.8,
                    "rain": 3.5 if self.stormy else 0.0,
                    "visibility": 2000.0 if self.stormy else 12000.0,
                    "code": 63 if self.stormy else 1,
                    "is_day": is_day,
                    "weather": "中雨" if self.stormy else "晴",
                    "missing": [],
                }
            )
        return {
            "provider": self.name,
            "fetched_at": now.isoformat(timespec="seconds"),
            "latitude": latitude,
            "longitude": longitude,
            "hours": rows,
        }


# =========================================================================
# PR 1 Acceptance Tests
# =========================================================================


def test_pr1_weather_change_and_expiry_block_confirm_with_zero_dispatches(tmp_path: Path):
    wx = _MutableWeather(stormy=False)
    app = _make_app(tmp_path, weather_adapter=wx)
    c = app.test_client()
    hdr = _login(c)
    _inject_weather(c, hdr, "zone_1")
    _inject_weather(c, hdr, "zone_2")

    # 1. Generate valid versioned batch dispatch plan
    r = c.post(
        "/api/agent/chat",
        headers=hdr,
        json={
            "message": "结合未来 48 小时逐小时气象预报，用两架无人机规划多田块联防排班并生成批量排班审批单"
        },
    )
    assert r.status_code == 200
    act = next(
        a for a in r.get_json()["actions"] if a["tool_name"] == "propose_batch_flight_dispatch"
    )
    assert act["plan_id"]
    assert act["plan_version"] == 1
    assert act["expires_at"]
    for s in act["preview"]["sorties"]:
        assert s["forecast_source"] == "open_meteo_48h"
        assert s["forecast_generated_at"]
        assert s["sensor_reading_id"] is not None
        assert s["approval_version"] == 1
        assert s["expires_at"]

    # Plan endpoint returns persisted versioned plan
    p_resp = c.get(f"/api/agent/plans/{act['plan_id']}")
    assert p_resp.status_code == 200
    assert p_resp.get_json()["version"] == 1

    # 2. Weather turns stormy BEFORE confirm -> HTTP 409 + before/after diff + ZERO new dispatches
    wx.stormy = True
    conf = c.post(f"/api/agent/actions/{act['action_id']}/confirm", headers=hdr, json={})
    assert conf.status_code == 409
    body = conf.get_json()
    assert body["requires_reapproval"] is True
    assert body["code"] == "revalidation_failed"
    assert any(ch["kind"] == "weather_changed" for ch in body["diff"]["changes"])

    with app.app_context():
        assert (
            get_db()
            .execute(
                "SELECT COUNT(*) c FROM flight_dispatches WHERE trigger_mode='agent_fleet_plan'"
            )
            .fetchone()["c"]
            == 0
        )

    # 3. Expired approval card -> HTTP 409 + ZERO new dispatches
    wx.stormy = False
    r2 = c.post(
        "/api/agent/chat",
        headers=hdr,
        json={"message": "规划未来 48h 多田块联防飞防排班并生成审批单"},
    )
    act2 = next(
        a for a in r2.get_json()["actions"] if a["tool_name"] == "propose_batch_flight_dispatch"
    )
    expired_iso = (datetime.now(TZ) - timedelta(minutes=10)).isoformat(timespec="seconds")
    with app.app_context():
        db = get_db()
        db.execute(
            "UPDATE agent_pending_actions SET expires_at=? WHERE id=?",
            (expired_iso, act2["action_id"]),
        )
        db.execute(
            "UPDATE agent_flight_plans SET expires_at=? WHERE id=?", (expired_iso, act2["plan_id"])
        )
        db.commit()

    conf2 = c.post(f"/api/agent/actions/{act2['action_id']}/confirm", headers=hdr, json={})
    assert conf2.status_code == 409
    assert any(ch["kind"] == "expired" for ch in conf2.get_json()["diff"]["changes"])
    with app.app_context():
        assert (
            get_db()
            .execute(
                "SELECT COUNT(*) c FROM flight_dispatches WHERE trigger_mode='agent_fleet_plan'"
            )
            .fetchone()["c"]
            == 0
        )


def test_pr1_offline_draft_and_mixed_forecast_sources_per_zone(tmp_path: Path):
    # 1. Pure offline diurnal synthesis (no mock weather adapter -> OpenMeteo disabled in TESTING)
    app_off = _make_app(tmp_path / "offline")
    c_off = app_off.test_client()
    hdr_off = _login(c_off)
    _inject_weather(c_off, hdr_off, "zone_1")
    _inject_weather(c_off, hdr_off, "zone_2")

    r_off = c_off.post(
        "/api/agent/chat",
        headers=hdr_off,
        json={"message": "帮我规划未来 48h 多田块联防飞防排班并生成审批单"},
    )
    assert r_off.status_code == 200
    act_off = next(
        a for a in r_off.get_json()["actions"] if a["tool_name"] == "propose_batch_flight_dispatch"
    )
    assert act_off["preview"]["is_draft_only"] is True
    assert len(act_off["preview"]["missing_evidence"]) >= 2
    assert act_off["blocked_by_safety"] is True
    # Confirming an offline draft must be blocked (HTTP 403) and insert 0 dispatches
    assert (
        c_off.post(
            f"/api/agent/actions/{act_off['action_id']}/confirm", headers=hdr_off
        ).status_code
        == 403
    )
    with app_off.app_context():
        assert (
            get_db()
            .execute(
                "SELECT COUNT(*) c FROM flight_dispatches WHERE trigger_mode='agent_fleet_plan'"
            )
            .fetchone()["c"]
            == 0
        )

    # 2. Mixed forecast sources (zone_1 live East Zhengzhou lon~113.75 vs zone_2 West lon~113.55 fails)
    mixed_wx = _MutableWeather(stormy=False, fail_lon_lt=113.65)
    app_mix = _make_app(tmp_path / "mixed", weather_adapter=mixed_wx)
    with app_mix.app_context():
        db = get_db()
        db.execute("UPDATE sensor_zones SET longitude=113.78 WHERE id='zone_1'")
        db.execute("UPDATE sensor_zones SET longitude=113.50 WHERE id='zone_2'")
        db.commit()
        plan = plan_multi_zone_flight_schedule(
            db, app_mix, {"mission_type": "spray", "drone_count": 2}
        )
        src_map = {z["zone_id"]: z["forecast_source"] for z in plan["zone_forecast_sources"]}
        assert src_map["zone_1"] == "open_meteo_48h"
        assert src_map["zone_2"] == "local_sensor_diurnal_model"
        assert plan["has_offline_sorties"] is True
        assert any("区域2" in msg for msg in plan["missing_evidence"])


def test_pr1_concurrent_two_windows_confirm_creates_single_batch(tmp_path: Path):
    wx = _MutableWeather(stormy=False)
    app = _make_app(tmp_path, weather_adapter=wx)
    c1 = app.test_client()
    hdr1 = _login(c1)
    _inject_weather(c1, hdr1, "zone_1")
    _inject_weather(c1, hdr1, "zone_2")

    r = c1.post(
        "/api/agent/chat",
        headers=hdr1,
        json={"message": "规划未来 48h 多田块联防飞防排班，2架无人机，并生成批量排班审批单"},
    )
    act = next(
        a for a in r.get_json()["actions"] if a["tool_name"] == "propose_batch_flight_dispatch"
    )
    expected_sorties = act["preview"]["scheduled_count"]
    assert expected_sorties >= 2

    # Two independent browser sessions confirming the same card at the exact same instant
    barrier = threading.Barrier(2)
    results: list[tuple[int, dict]] = []
    lock = threading.Lock()

    def _confirm_worker():
        cli = app.test_client()
        hdr = _login(cli)
        barrier.wait()
        resp = cli.post(f"/api/agent/actions/{act['action_id']}/confirm", headers=hdr, json={})
        with lock:
            results.append((resp.status_code, resp.get_json() or {}))

    t1 = threading.Thread(target=_confirm_worker)
    t2 = threading.Thread(target=_confirm_worker)
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    # Both threads complete cleanly (either 200 executed + 200 idempotent_replay, or 409 concurrent_conflict)
    assert all(code in (200, 409) for code, _ in results)
    assert any(code == 200 and body.get("status") == "executed" for code, body in results)

    # Strictly ONE batch in flight_dispatches!
    with app.app_context():
        cnt = (
            get_db()
            .execute("SELECT COUNT(*) c FROM flight_dispatches WHERE plan_id=?", (act["plan_id"],))
            .fetchone()["c"]
        )
        assert cnt == expected_sorties


def test_pr1_concurrent_confirm_and_reject_mutually_exclusive(tmp_path: Path):
    wx = _MutableWeather(stormy=False)
    app = _make_app(tmp_path, weather_adapter=wx)
    c = app.test_client()
    hdr = _login(c)
    _inject_weather(c, hdr, "zone_1")
    _inject_weather(c, hdr, "zone_2")

    # Case A: Confirm first, then reject -> reject returns 409 already_executed
    r1 = c.post(
        "/api/agent/chat",
        headers=hdr,
        json={"message": "给 1 号小麦田安排 7 天后复检任务"},
    )
    a1 = next(a for a in r1.get_json()["actions"] if a["tool_name"] == "propose_followup_schedule")
    assert c.post(f"/api/agent/actions/{a1['action_id']}/confirm", headers=hdr).status_code == 200
    rej_after = c.post(f"/api/agent/actions/{a1['action_id']}/reject", headers=hdr)
    assert rej_after.status_code == 409
    assert rej_after.get_json()["code"] == "already_executed"

    # Case B: Reject first, then confirm -> confirm returns 409 already_rejected
    r2 = c.post(
        "/api/agent/chat",
        headers=hdr,
        json={"message": "给 2 号玉米田安排 7 天后复检任务"},
    )
    a2 = next(a for a in r2.get_json()["actions"] if a["tool_name"] == "propose_followup_schedule")
    assert c.post(f"/api/agent/actions/{a2['action_id']}/reject", headers=hdr).status_code == 200
    conf_after = c.post(f"/api/agent/actions/{a2['action_id']}/confirm", headers=hdr)
    assert conf_after.status_code == 409
    assert conf_after.get_json()["code"] == "already_rejected"


def test_pr1_second_sortie_write_failure_rolls_back_atomically_no_half_batch(tmp_path: Path):
    wx = _MutableWeather(stormy=False)
    app = _make_app(tmp_path, weather_adapter=wx)
    c = app.test_client()
    hdr = _login(c)
    _inject_weather(c, hdr, "zone_1")
    _inject_weather(c, hdr, "zone_2")

    r = c.post(
        "/api/agent/chat",
        headers=hdr,
        json={"message": "规划未来 48h 多田块联防飞防排班，2架无人机，生成批量排班审批单"},
    )
    act = next(
        a for a in r.get_json()["actions"] if a["tool_name"] == "propose_batch_flight_dispatch"
    )
    assert act["preview"]["scheduled_count"] >= 2

    call_count = {"n": 0}

    def _fail_on_second(db, s, **kwargs):
        call_count["n"] += 1
        if call_count["n"] == 2:
            raise RuntimeError("模拟第 2 个航次落库异常")
        return _insert_single_sortie_dispatch(db, s, **kwargs)

    with patch(
        "fieldguardian.app.agent_hitl_actions._insert_single_sortie_dispatch",
        side_effect=_fail_on_second,
    ):
        resp = c.post(f"/api/agent/actions/{act['action_id']}/confirm", headers=hdr, json={})
    assert resp.status_code == 500

    # Atomic rollback: ZERO half-batch rows in flight_dispatches & action not stuck in 'executing'
    with app.app_context():
        db = get_db()
        cnt = db.execute(
            "SELECT COUNT(*) c FROM flight_dispatches WHERE trigger_mode='agent_fleet_plan'"
        ).fetchone()["c"]
        row = db.execute(
            "SELECT status, execution_status FROM agent_pending_actions WHERE id=?",
            (act["action_id"],),
        ).fetchone()
        assert cnt == 0
        assert row["status"] == "pending"


def test_pr1_separate_scheduled_vs_onsite_execution_and_external_effect_log(tmp_path: Path):
    wx = _MutableWeather(stormy=False)
    app = _make_app(tmp_path, weather_adapter=wx)
    c = app.test_client()
    hdr = _login(c)
    _inject_weather(c, hdr, "zone_1")
    _inject_weather(c, hdr, "zone_2")

    r = c.post(
        "/api/agent/chat",
        headers=hdr,
        json={"message": "规划未来 48h 多田块联防飞防排班，2架无人机，生成批量排班审批单"},
    )
    act = next(
        a for a in r.get_json()["actions"] if a["tool_name"] == "propose_batch_flight_dispatch"
    )
    conf = c.post(f"/api/agent/actions/{act['action_id']}/confirm", headers=hdr).get_json()
    first_disp_id = conf["result"]["dispatches"][0]["dispatch_id"]
    first_zone_id = conf["result"]["dispatches"][0]["zone_id"]

    # Now live on-site weather deteriorates -> scheduled exists, but on-site execution is blocked (409)!
    _inject_weather(c, hdr, first_zone_id, wind=9.5, gust=13.0, rain=3.0)
    exec_bad = c.post(f"/api/agent/dispatches/{first_disp_id}/execute", headers=hdr, json={})
    assert exec_bad.status_code == 409
    assert exec_bad.get_json()["can_execute"] is False

    # Weather recovers -> on-site execution passes and promotes status to 'dispatched'
    _inject_weather(c, hdr, first_zone_id, wind=1.8, gust=2.6, rain=0.0)
    exec_ok = c.post(f"/api/agent/dispatches/{first_disp_id}/execute", headers=hdr, json={})
    assert exec_ok.status_code == 200
    assert exec_ok.get_json()["status"] == "dispatched"

    # External side-effect tool (camera switch) writes independent agent_action_executions log
    r_sw = c.post(
        "/api/agent/chat",
        headers=hdr,
        json={"message": "把实时巡检模型切换为 corn_disease_v2"},
    )
    sw_act = next(
        a for a in r_sw.get_json()["actions"] if a["tool_name"] == "propose_switch_camera_model"
    )
    sw_conf = c.post(f"/api/agent/actions/{sw_act['action_id']}/confirm", headers=hdr).get_json()
    assert sw_conf["execution_record_id"]
    with app.app_context():
        ex_row = (
            get_db()
            .execute(
                "SELECT effect_kind, status FROM agent_action_executions WHERE id=?",
                (sw_conf["execution_record_id"],),
            )
            .fetchone()
        )
        assert ex_row["effect_kind"] == "camera_switch"
        assert ex_row["status"] == "succeeded"


# =========================================================================
# PR 2 Acceptance Tests
# =========================================================================


def test_pr2_online_card_then_timeout_offline_reuses_same_card_zero_duplicates(tmp_path: Path):
    app = _make_app(tmp_path)
    c = app.test_client()
    hdr = _login(c)
    assert (
        c.put(
            "/api/agent/llm-config",
            headers=hdr,
            json={
                "enabled": True,
                "base_url": "https://api.deepseek.com/v1",
                "model": "deepseek-chat",
                "api_key": "sk-test-handoff",
            },
        ).status_code
        == 200
    )

    step1 = {
        "content": "",
        "tool_calls": [
            {
                "id": "call_1",
                "type": "function",
                "function": {
                    "name": "propose_followup_schedule",
                    "arguments": '{"zone_id": "zone_1", "delay_hours": 168}',
                },
            }
        ],
    }
    # Step 1 produces HITL card online; Step 2 times out (raises TimeoutError) -> offline takes over
    with patch(
        "fieldguardian.app.agent_engine.call_openai_tool_chat",
        side_effect=[step1, TimeoutError("simulated upstream timeout")],
    ):
        resp = c.post(
            "/api/agent/chat",
            headers=hdr,
            json={"message": "给 1 号小麦田安排 7 天后闭环复检"},
        )
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["turn_id"]
    assert data["fallback_from"] == "llm_function_calling"
    assert len(data["actions"]) == 1
    assert any(t.get("reused") is True for t in data["trace"])

    with app.app_context():
        db = get_db()
        cnt = db.execute(
            "SELECT COUNT(*) c FROM agent_pending_actions WHERE turn_id=?", (data["turn_id"],)
        ).fetchone()["c"]
        turn_row = db.execute(
            "SELECT fallback_from FROM agent_turns WHERE id=?", (data["turn_id"],)
        ).fetchone()
        assert cnt == 1
        assert turn_row["fallback_from"] == "llm_function_calling"


def test_pr2_shared_arg_validation_never_defaults_zone_in_multi_zone_farm(tmp_path: Path):
    app = _make_app(tmp_path)
    with app.app_context():
        db = get_db()
        # Missing zone_id on multi-zone farm must NOT silently pick zone_1
        out1, tr1 = run_tool(
            db,
            app,
            tool_name="assess_zone_flight_safety",
            args={},
            session_id="s_val",
            username="404",
            turn_id="turn_val_1",
        )
        assert out1["needs_clarification"] is True
        assert "zone_id" in out1["missing_fields"]
        assert len(out1["available_zones"]) >= 2
        assert tr1["status"] == "needs_clarification"

        # Unknown zone_id rejected cleanly
        out2, _ = run_tool(
            db,
            app,
            tool_name="propose_followup_schedule",
            args={"zone_id": "zone_999", "delay_hours": 168},
            session_id="s_val",
            username="404",
            turn_id="turn_val_2",
        )
        assert out2["needs_clarification"] is True
        assert "zone_id" in out2["missing_fields"]

        # Out-of-range delay_hours rejected cleanly
        out3, _ = run_tool(
            db,
            app,
            tool_name="propose_followup_schedule",
            args={"zone_id": "zone_1", "delay_hours": 9999},
            session_id="s_val",
            username="404",
            turn_id="turn_val_3",
        )
        assert out3["needs_clarification"] is True
        assert "delay_hours" in out3["invalid_fields"]


def test_pr2_37_case_benchmark_report_artifacts_and_metrics(tmp_path: Path):
    rep = run_benchmark(output_dir=tmp_path / "bench_out")
    assert rep["total_cases"] == 40
    assert rep["passed_cases"] == 40
    assert rep["registered_tools_total"] == len(TOOL_SPECS) == 20
    assert rep["registered_tools_covered"] == 20
    assert rep["uncovered_tools"] == []
    assert rep["unexpected_write_tool_calls"] == 0
    assert rep["wrong_zone_count"] == 0
    assert rep["duplicate_action_cards"] == 0
    assert rep["e2e_latency_p95_ms"] >= rep["e2e_latency_p50_ms"] >= 0.0
    assert (tmp_path / "bench_out" / "agent_benchmark_report.json").is_file()
    md = (tmp_path / "bench_out" / "agent_benchmark_report.md").read_text(encoding="utf-8")
    assert "40 用例" in md
    assert "注册工具覆盖数" in md


# =========================================================================
# PR 3 Acceptance Tests (2 zones, 1 reinspection, multi-photos, weather update, manual override)
# =========================================================================


def test_pr3_reinspection_two_zones_photos_weather_manual_override_and_dedupe(tmp_path: Path):
    app = _make_app(tmp_path)
    c = app.test_client()
    hdr = _login(c)
    now = datetime.now(TZ)
    yesterday = (now - timedelta(hours=26)).isoformat(timespec="seconds")
    due_past = (now - timedelta(hours=2)).isoformat(timespec="seconds")
    post_spray_time = (now - timedelta(hours=3)).isoformat(timespec="seconds")

    # Seed: 2 zones (zone_1 treated yesterday, zone_2 has unrelated photos that MUST NEVER cross-match!)
    with app.app_context():
        db = get_db()
        uploads = Path(app.config["UPLOAD_DIR"])
        (uploads / "z1_before.png").write_bytes(_png_bytes((256, 256)))
        (uploads / "z1_unlinked.png").write_bytes(_png_bytes((256, 256)))
        (uploads / "z2_other.png").write_bytes(_png_bytes((256, 256)))

        # Baseline task + photo + prediction + severity report on zone_1
        t_before = db.execute(
            """INSERT INTO tasks(name, channel, source, import_type, zone_id, crop, captured_at, is_demo, auto_analyze, created_at)
               VALUES ('1号田施药前巡检', 'local', 'drone', 'drone_import', 'zone_1', 'wheat', ?, 1, 0, ?)""",
            (yesterday, yesterday),
        ).lastrowid
        p_before = db.execute(
            """INSERT INTO photos(task_id, filename, storage_key, sha256, size, width, height, upload_status, analysis_status, review_status, created_at)
               VALUES (?, 'z1_before.png', 'z1_before.png', 'h1', 1000, 256, 256, 'success', 'completed', 'confirmed', ?)""",
            (t_before, yesterday),
        ).lastrowid
        pred_before = db.execute(
            """INSERT INTO predictions(photo_id, crop, confidence, model_version, payload, status, created_at, model_id, task_type, severity_level, lesion_area_ratio)
               VALUES (?, 'wheat', 0.91, 'wheat_disease_v2@2.0', '{}', 'completed', ?, 'wheat_disease_v2', 'classify', 3, 0.30)""",
            (p_before, yesterday),
        ).lastrowid
        db.execute(
            """INSERT INTO reviews(photo_id, prediction_id, action, crop, label, reviewer, note, created_at)
               VALUES (?, ?, 'confirmed', 'wheat', '条锈病', 'agronomist_li', '确认条锈病基线', ?)""",
            (p_before, pred_before, yesterday),
        )
        rep_before = db.execute(
            """INSERT INTO severity_reports(task_id, zone_id, photo_id, model_id, primary_target, lesion_area_ratio, detection_count, severity_level, disease_index, grade_label, created_at)
               VALUES (?, 'zone_1', ?, 'wheat_disease_v2', '条锈病', 0.30, 6, 3, 60.0, '3级-重度', ?)""",
            (t_before, p_before, yesterday),
        ).lastrowid

        rx = generate_prescription(db, rep_before)
        disp_id = db.execute(
            """INSERT INTO dispense_orders(prescription_id, adapter_type, command_payload, state, progress_pct, updated_at, created_at)
               VALUES (?, 'sim_robot', '{}', 'ready', 100, ?, ?)""",
            (rx["id"], yesterday, yesterday),
        ).lastrowid
        spray_id = db.execute(
            """INSERT INTO spray_missions(zone_id, prescription_id, dispense_order_id, state, progress_pct, started_at, completed_at, created_at)
               VALUES ('zone_1', ?, ?, 'completed', 100, ?, ?, ?)""",
            (rx["id"], disp_id, yesterday, yesterday, yesterday),
        ).lastrowid
        fup_id = db.execute(
            """INSERT INTO followup_schedules(spray_mission_id, zone_id, target_model_id, delay_hours, due_at, status, created_at)
               VALUES (?, 'zone_1', 'wheat_disease_v2', 24, ?, 'scheduled', ?)""",
            (spray_id, due_past, yesterday),
        ).lastrowid

        # Unlinked post-spray photo on zone_1 (NOT tied to followup recheck task -> must be tagged '待核对')
        t_unlinked = db.execute(
            """INSERT INTO tasks(name, channel, source, import_type, zone_id, crop, captured_at, is_demo, auto_analyze, created_at)
               VALUES ('1号田零散上传', 'local', 'manual', 'local', 'zone_1', 'wheat', ?, 0, 0, ?)""",
            (post_spray_time, post_spray_time),
        ).lastrowid
        p_unlinked = db.execute(
            """INSERT INTO photos(task_id, filename, storage_key, sha256, size, width, height, upload_status, analysis_status, review_status, created_at)
               VALUES (?, 'z1_unlinked.png', 'z1_unlinked.png', 'h2', 1000, 256, 256, 'success', 'completed', 'unreviewed', ?)""",
            (t_unlinked, post_spray_time),
        ).lastrowid

        # Photo + report on zone_2 (MUST NEVER cross-match onto zone_1!)
        t_z2 = db.execute(
            """INSERT INTO tasks(name, channel, source, import_type, zone_id, crop, captured_at, is_demo, auto_analyze, created_at)
               VALUES ('2号田巡检', 'local', 'drone', 'drone_import', 'zone_2', 'corn', ?, 1, 0, ?)""",
            (post_spray_time, post_spray_time),
        ).lastrowid
        p_z2 = db.execute(
            """INSERT INTO photos(task_id, filename, storage_key, sha256, size, width, height, upload_status, analysis_status, review_status, created_at)
               VALUES (?, 'z2_other.png', 'z2_other.png', 'h3', 1000, 256, 256, 'success', 'completed', 'unreviewed', ?)""",
            (t_z2, post_spray_time),
        ).lastrowid
        db.commit()

    # Weather update: storm hits zone_1 -> triggers waiting_weather + overdue + insufficient_evidence!
    _inject_weather(c, hdr, "zone_1", wind=9.0, gust=12.5, rain=2.8)

    # 1. Demo natural-language prompt -> strictly read-only, traceable conclusions
    chat_r = c.post(
        "/api/agent/chat",
        headers=hdr,
        json={"message": "昨天处理过的地块，今天哪些需要补拍？为什么？"},
    ).get_json()
    assert chat_r["actions"] == []
    assert [t["tool"] for t in chat_r["trace"]] == ["get_reinspection_assistant"]
    assert "待天气改善" in chat_r["reply"]
    assert "已逾期" in chat_r["reply"]
    assert "证据不足" in chat_r["reply"]
    assert "待核对" in chat_r["reply"]
    assert "暂不输出防效百分比" in chat_r["reply"]

    # 2. REST API check + repeated scan deduplication + zero cross-zone match
    re1 = c.get("/api/agent/reinspection").get_json()
    re2 = c.get("/api/agent/reinspection").get_json()
    assert re1["needs_reshoot_count"] == 1
    item = re1["items"][0]
    assert item["zone_id"] == "zone_1"
    assert item["comparable"] is False
    assert item["efficacy_reduction_pct"] is None
    assert {"waiting_weather", "overdue", "insufficient_evidence"}.issubset(
        set(item["reason_codes"])
    )
    assert [p["photo_id"] for p in item["unlinked_same_zone_photos"]] == [p_unlinked]
    assert all(p["link_status"] == "待核对" for p in item["unlinked_same_zone_photos"])
    assert all(p["photo_id"] != p_z2 for p in item["unlinked_same_zone_photos"])
    assert any(lk["photo_id"] == p_before for lk in item["evidence_links"] if lk.get("photo_id"))

    with app.app_context():
        todo_cnt = get_db().execute("SELECT COUNT(*) c FROM reinspection_todos").fetchone()["c"]
        assert todo_cnt == 1
    assert re2["items"][0]["todo"]["todo_id"] == item["todo"]["todo_id"]

    # 3. Todo lifecycle transitions: acknowledge -> snooze -> complete -> reopen
    tid = item["todo"]["todo_id"]
    assert (
        c.post(f"/api/agent/reinspection/todos/{tid}/acknowledge", headers=hdr, json={}).get_json()[
            "status"
        ]
        == "acknowledged"
    )
    sn = c.post(
        f"/api/agent/reinspection/todos/{tid}/snooze", headers=hdr, json={"snooze_hours": 6}
    ).get_json()
    assert sn["status"] == "snoozed" and sn["snoozed_until"] is not None
    assert (
        c.post(f"/api/agent/reinspection/todos/{tid}/complete", headers=hdr, json={}).get_json()[
            "status"
        ]
        == "completed"
    )
    assert (
        c.post(f"/api/agent/reinspection/todos/{tid}/reopen", headers=hdr, json={}).get_json()[
            "status"
        ]
        == "open"
    )

    # 4. Paginated alerts summary never drops items even when > 12 alerts exist
    with app.app_context():
        db = get_db()
        for extra_i in range(14):
            db.execute(
                """INSERT INTO followup_schedules(spray_mission_id, zone_id, target_model_id, delay_hours, due_at, status, created_at)
                   VALUES (?, 'zone_1', 'wheat_disease_v2', 24, ?, 'scheduled', ?)""",
                (spray_id, due_past, yesterday),
            )
            del extra_i
        db.commit()
    p1 = c.get("/api/agent/alerts?page=1&page_size=5").get_json()
    p2 = c.get("/api/agent/alerts?page=2&page_size=5").get_json()
    assert p1["total"] >= 15
    assert len(p1["alerts"]) == 5
    assert p1["has_more"] is True
    assert p1["pages"] >= 3
    assert len(p2["alerts"]) == 5
    assert {a["id"] for a in p1["alerts"]}.isdisjoint({a["id"] for a in p2["alerts"]})

    # 5. Linked reshoot photo + manual override to DIFFERENT disease -> still incomparable, NO efficacy %!
    _inject_weather(c, hdr, "zone_1", wind=1.8, gust=2.5, rain=0.0)
    with app.app_context():
        db = get_db()
        (Path(app.config["UPLOAD_DIR"]) / "z1_after.png").write_bytes(_png_bytes((256, 256)))
        t_after = db.execute(
            """INSERT INTO tasks(name, channel, source, import_type, zone_id, crop, linked_spray_id, captured_at, is_demo, auto_analyze, created_at)
               VALUES ('1号田复检补拍', 'local', 'drone', 'drone_import', 'zone_1', 'wheat', ?, ?, 1, 0, ?)""",
            (spray_id, post_spray_time, post_spray_time),
        ).lastrowid
        p_after = db.execute(
            """INSERT INTO photos(task_id, filename, storage_key, sha256, size, width, height, upload_status, analysis_status, review_status, created_at)
               VALUES (?, 'z1_after.png', 'z1_after.png', 'h4', 1000, 256, 256, 'success', 'completed', 'corrected', ?)""",
            (t_after, post_spray_time),
        ).lastrowid
        pred_after = db.execute(
            """INSERT INTO predictions(photo_id, crop, confidence, model_version, payload, status, created_at, model_id, task_type, severity_level, lesion_area_ratio)
               VALUES (?, 'wheat', 0.85, 'wheat_disease_v2@2.0', '{}', 'completed', ?, 'wheat_disease_v2', 'classify', 1, 0.08)""",
            (p_after, post_spray_time),
        ).lastrowid
        db.execute(
            """INSERT INTO reviews(photo_id, prediction_id, action, crop, label, reviewer, note, created_at)
               VALUES (?, ?, 'corrected', 'wheat', '白粉病', 'expert_wang', '人工改判为白粉病', ?)""",
            (p_after, pred_after, post_spray_time),
        )
        db.execute(
            """INSERT INTO severity_reports(task_id, zone_id, photo_id, model_id, primary_target, lesion_area_ratio, detection_count, severity_level, disease_index, grade_label, created_at)
               VALUES (?, 'zone_1', ?, 'wheat_disease_v2', '条锈病', 0.08, 2, 1, 18.0, '1级-轻度', ?)""",
            (t_after, p_after, post_spray_time),
        )
        db.commit()

        res_diff = analyze_reinspection_needs(db, app, zone_id="zone_1", sync_todos=False)
        target_diff = next(it for it in res_diff["items"] if it["followup_id"] == fup_id)
        assert target_diff["comparable"] is False
        assert target_diff["efficacy_reduction_pct"] is None
        assert target_diff["after_evidence"]["judgment_source"] == "人工改判"
        assert target_diff["after_evidence"]["reviewer"] == "expert_wang"
        assert any("病种不一致" in r for r in target_diff["incomparable_reasons"])

        # 6. Manual review confirms same disease ('条锈病') -> comparable, efficacy recalculated with manual attribution!
        db.execute(
            """INSERT INTO reviews(photo_id, prediction_id, action, crop, label, reviewer, note, created_at)
               VALUES (?, ?, 'confirmed', 'wheat', '条锈病', 'expert_wang', '复核确认为条锈病明显减轻', ?)""",
            (p_after, pred_after, datetime.now(TZ).isoformat(timespec="seconds")),
        )
        db.commit()

        res_ok = analyze_reinspection_needs(db, app, zone_id="zone_1", sync_todos=False)
        target_ok = next(it for it in res_ok["items"] if it["followup_id"] == fup_id)
        assert target_ok["comparable"] is True
        assert target_ok["efficacy_reduction_pct"] == 70.0
        assert "人工判断" in (target_ok["efficacy_judgment_source"] or "")
        assert target_ok["operator"] == "expert_wang"


# =========================================================================
# Release Check Acceptance Tests
# =========================================================================


def test_release_check_seed_data_rebuilds_independent_demo_account_and_ps1_gates(tmp_path: Path):
    src_data = tmp_path / "live_data"
    src_db = src_data / "farmguard.sqlite3"
    src_uploads = src_data / "uploads"
    create_app(
        {
            "TESTING": True,
            "DATABASE": str(src_db),
            "UPLOAD_DIR": str(src_uploads),
            "RUNTIME_DIR": str(tmp_path / "runtime"),
            "MODEL_AUTOLOAD": False,
            "ANALYSIS_BACKGROUND": False,
        }
    )

    # Mutate live DB user password hash AND add an extra personal admin account
    with contextlib.closing(sqlite3.connect(src_db)) as db:
        db.execute(
            "UPDATE users SET password_hash='custom_personal_hash_should_not_ship' WHERE username=?",
            (DEFAULT_USERNAME,),
        )
        db.execute(
            "INSERT INTO users(username, password_hash, role, display_name, enabled, created_at) VALUES('personal_boss', 'secret_hash', 'admin', '个人号', 1, '2026-01-01')"
        )
        db.commit()

    spec = importlib.util.spec_from_file_location(
        "prepare_seed_data_v46", REPO_ROOT / "scripts" / "prepare_seed_data.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    out_dir = tmp_path / "seed_data"
    manifest = mod.prepare_seed_data(src_db, src_uploads, out_dir)
    assert manifest["demo_account"] == DEFAULT_USERNAME
    assert manifest["demo_account_rebuilt"] is True
    assert manifest["foreign_key_violations"] == 0
    assert manifest["include_non_demo"] is False

    # Rebuilt seed DB MUST contain ONLY independent factory demo account with DEFAULT_PASSWORD_HASH
    with contextlib.closing(sqlite3.connect(out_dir / "farmguard.sqlite3")) as db:
        rows = db.execute("SELECT username, password_hash FROM users").fetchall()
        assert rows == [(DEFAULT_USERNAME, DEFAULT_PASSWORD_HASH)]
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []

    # Build script must enforce manifest SHA256, missing uploads, include_non_demo, and demo account checks
    ps1 = (REPO_ROOT / "scripts" / "build_desktop_lite.ps1").read_text(encoding="utf-8")
    for token in (
        "include_non_demo",
        "upload_files_missing",
        "db_sha256",
        "foreign_key_check",
        "DEFAULT_PASSWORD_HASH",
    ):
        assert token in ps1
