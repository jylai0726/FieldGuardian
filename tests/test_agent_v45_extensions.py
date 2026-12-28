"""Tests for Agent v4.5 Extensions:
1. Multi-Photo Field Consultation + Soil Nutrient Deficiency Joint Prescription (Direction #2).
2. Multi-Zone Collaborative Fleet & 48h Weather Window Planner (Direction #1).
"""

from __future__ import annotations

import io
import json
import re
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from PIL import Image

from fieldguardian.app.web import create_app

TZ = timezone(timedelta(hours=8))


def _make_app(tmp_path, weather_adapter=None):
    cfg = {
        "TESTING": True,
        "DATABASE": str(tmp_path / "agent_v45.sqlite3"),
        "UPLOAD_DIR": str(tmp_path / "uploads"),
        "DRONE_RETURN_DIR": str(tmp_path / "drone_return"),
        "REGISTRY_DIR": str(tmp_path / "registry"),
        "BACKUP_DIR": str(tmp_path / "backups"),
        "RUNTIME_DIR": str(tmp_path / "runtime"),
        "ANALYSIS_BACKGROUND": False,
        "MODEL_AUTOLOAD": False,
    }
    if weather_adapter is not None:
        cfg["WEATHER_ADAPTER"] = weather_adapter
    return create_app(cfg)


def _login(client, username="404", password="123456"):
    tok = re.search(
        r'name="csrf_token" value="([^"]+)"', client.get("/login").get_data(as_text=True)
    ).group(1)
    r = client.post("/login", data={"username": username, "password": password, "csrf_token": tok})
    assert r.status_code == 303
    csrf = re.search(
        r'name="csrf-token" content="([^"]+)"', client.get("/").get_data(as_text=True)
    ).group(1)
    return {"X-CSRF-Token": csrf}


def _png_bytes(color=(60, 140, 60)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (96, 96), color=color).save(buf, format="PNG")
    return buf.getvalue()


def _inject_calm_weather(client, hdr, zone_id="zone_1"):
    r = client.post(
        f"/api/zones/{zone_id}/sensors/inject",
        headers=hdr,
        json={
            "air_temp_c": 21.5,
            "air_humidity_pct": 56.0,
            "wind_speed_ms": 2.1,
            "wind_gust_ms": 3.2,
            "illuminance_lux": 36000,
            "soil_moisture_pct": 44.0,
            "leaf_wetness_pct": 10.0,
            "rainfall_mm": 0.0,
        },
    )
    assert r.status_code in (200, 201)


class _Fake48hWeather:
    """Deterministic 48h hourly weather adapter for fleet scheduling tests."""

    name = "Fake-48h"

    def __init__(self, *, stormy: bool = False):
        self.stormy = stormy

    def forecast(self, latitude, longitude, force=False):
        now = datetime.now(TZ).replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
        rows = []
        for i in range(48):
            dt = now + timedelta(hours=i)
            is_day = 1 if 6 <= dt.hour <= 19 else 0
            if self.stormy:
                rows.append(
                    {
                        "at": dt.isoformat(timespec="minutes"),
                        "temperature": 18.0,
                        "wind": 8.6,
                        "gust": 12.2,
                        "rain": 3.2,
                        "visibility": 3000.0,
                        "code": 63,
                        "is_day": is_day,
                        "weather": "中雨",
                        "missing": [],
                    }
                )
            else:
                # Calm windows in morning & afternoon, gusty at noon
                is_noon = 12 <= dt.hour <= 14
                rows.append(
                    {
                        "at": dt.isoformat(timespec="minutes"),
                        "temperature": 27.0 if is_noon else 20.5,
                        "wind": 4.2 if is_noon else 1.8,
                        "gust": 6.4 if is_noon else 2.9,
                        "rain": 0.0,
                        "visibility": 12000.0,
                        "code": 1,
                        "is_day": is_day,
                        "weather": "晴",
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


def test_multi_photo_batch_consultation_co_stress_and_joint_hitl_prescription(tmp_path):
    app = _make_app(tmp_path)
    c = app.test_client()
    hdr = _login(c)
    # zone_1 defaults: 潮土 pH 7.6, Zn 0.85 mg/kg (<1.0 -> Zinc deficient!)
    _inject_calm_weather(c, hdr, "zone_1")

    fake_preds = [
        {
            "inference_backend": "onnxruntime_cpu",
            "inference_ms": 18.4,
            "primary_label": "条锈病",
            "confidence": 0.91,
            "severity_level": 3,
            "grade_label": "3级-重度",
            "disease_index": 64.0,
            "lesion_area_ratio": 0.28,
            "detection_count": 4,
            "ood_flag": False,
            "needs_review": False,
        },
        {
            "inference_backend": "onnxruntime_cpu",
            "inference_ms": 19.1,
            "primary_label": "条锈病",
            "confidence": 0.86,
            "severity_level": 2,
            "grade_label": "2级-中度",
            "disease_index": 46.0,
            "lesion_area_ratio": 0.16,
            "detection_count": 3,
            "ood_flag": False,
            "needs_review": False,
        },
        {
            "inference_backend": "onnxruntime_cpu",
            "inference_ms": 17.5,
            "primary_label": "条锈病",
            "confidence": 0.89,
            "severity_level": 3,
            "grade_label": "3级-重度",
            "disease_index": 58.0,
            "lesion_area_ratio": 0.22,
            "detection_count": 5,
            "ood_flag": False,
            "needs_review": False,
        },
    ]

    with patch(
        "fieldguardian.app.agent_extensions.predict_with_registered_model",
        side_effect=fake_preds,
    ):
        resp = c.post(
            "/api/agent/chat",
            headers=hdr,
            content_type="multipart/form-data",
            data={
                "message": "帮我对 1 号小麦田这 3 张叶片做多图会诊并结合土壤起草联合处方",
                "files": [
                    (io.BytesIO(_png_bytes((150, 120, 40))), "leaf_1.png"),
                    (io.BytesIO(_png_bytes((145, 118, 42))), "leaf_2.png"),
                    (io.BytesIO(_png_bytes((155, 124, 38))), "leaf_3.png"),
                ],
            },
        )

    assert resp.status_code == 200
    body = resp.get_json()
    cons = body["consultation"]
    assert cons is not None
    assert cons["consensus"]["photo_count"] == 3
    assert cons["consensus"]["primary_target"] == "条锈病"
    assert cons["consensus"]["agreement_ratio"] == 1.0
    assert 50.0 <= cons["consensus"]["parcel_disease_index"] <= 60.0
    assert cons["differential_diagnosis"]["verdict_code"] == "co_stress_fungal_and_deficiency"
    assert any(d["element"] == "Zn" for d in cons["soil_audit"]["deficiencies"])

    # HITL joint prescription action card generated and pending
    joint_acts = [
        a for a in body["actions"] if a["tool_name"] == "propose_joint_prescription_order"
    ]
    assert len(joint_acts) == 1
    act = joint_acts[0]
    assert act["status"] == "pending"
    assert act["blocked_by_safety"] is False
    assert act["preview"]["kind"] == "joint_prescription"
    assert len(act["preview"]["foliar_items"]) >= 1

    # Confirm HITL -> real prescription created with joint_consultation metadata in decision_basis
    conf = c.post(f"/api/agent/actions/{act['action_id']}/confirm", headers=hdr)
    assert conf.status_code == 200
    cres = conf.get_json()
    assert cres["status"] == "executed"
    assert cres["result"]["mode"] == "joint_fungicide_foliar"
    assert cres["result"]["prescription_id"] > 0
    assert "/report.pdf" in cres["result"]["pdf_url"]

    with app.app_context():
        from fieldguardian.app.db import get_db

        rx_row = (
            get_db()
            .execute(
                "SELECT decision_basis FROM prescriptions WHERE id=?",
                (cres["result"]["prescription_id"],),
            )
            .fetchone()
        )
        basis = json.loads(rx_row["decision_basis"])
        assert basis["joint_consultation"]["photo_count"] == 3
        assert len(basis["joint_consultation"]["foliar_plan"]) >= 1


def test_multi_photo_foliar_only_deficiency_avoids_unnecessary_fungicide(tmp_path):
    app = _make_app(tmp_path)
    c = app.test_client()
    hdr = _login(c)
    _inject_calm_weather(c, hdr, "zone_1")

    healthy_or_ood = [
        {
            "inference_backend": "onnxruntime_cpu",
            "inference_ms": 15.0,
            "primary_label": "健康",
            "confidence": 0.88,
            "severity_level": 0,
            "grade_label": "0级-健康",
            "disease_index": 0.0,
            "lesion_area_ratio": 0.0,
            "detection_count": 0,
            "ood_flag": False,
            "needs_review": False,
        },
        {
            "inference_backend": "onnxruntime_cpu",
            "inference_ms": 14.2,
            "primary_label": "健康",
            "confidence": 0.82,
            "severity_level": 0,
            "grade_label": "0级-健康",
            "disease_index": 0.0,
            "lesion_area_ratio": 0.0,
            "detection_count": 0,
            "ood_flag": True,
            "needs_review": True,
        },
    ]

    with patch(
        "fieldguardian.app.agent_extensions.predict_with_registered_model",
        side_effect=healthy_or_ood,
    ):
        resp = c.post(
            "/api/agent/chat",
            headers=hdr,
            content_type="multipart/form-data",
            data={
                "message": "1号田叶片发黄帮我多图会诊鉴别缺素",
                "files": [
                    (io.BytesIO(_png_bytes((190, 195, 75))), "yellow_1.png"),
                    (io.BytesIO(_png_bytes((185, 190, 70))), "yellow_2.png"),
                ],
            },
        )

    assert resp.status_code == 200
    body = resp.get_json()
    diff = body["consultation"]["differential_diagnosis"]
    assert diff["verdict_code"] == "suspected_nutrient_deficiency_only"
    assert diff["recommended_action"] == "foliar_only"
    assert "切勿盲目喷施杀菌剂" in body["reply"]

    act = body["actions"][0]
    assert act["blocked_by_safety"] is False
    assert act["preview"]["mode"] == "foliar_only"

    conf = c.post(f"/api/agent/actions/{act['action_id']}/confirm", headers=hdr)
    assert conf.status_code == 200
    assert conf.get_json()["result"]["mode"] == "foliar_only"
    # Verify NO fungicide prescription was written
    with app.app_context():
        from fieldguardian.app.db import get_db

        rx_cnt = get_db().execute("SELECT COUNT(*) c FROM prescriptions").fetchone()["c"]
        ev_cnt = (
            get_db()
            .execute("SELECT COUNT(*) c FROM events WHERE kind='agent_foliar_prescription'")
            .fetchone()["c"]
        )
        assert rx_cnt == 0
        assert ev_cnt == 1


def test_multi_photo_limit_and_joint_weather_redline_block(tmp_path):
    app = _make_app(tmp_path)
    c = app.test_client()
    hdr = _login(c)

    # Exceeding 5 images returns HTTP 400
    too_many = c.post(
        "/api/agent/chat",
        headers=hdr,
        content_type="multipart/form-data",
        data={
            "message": "多图会诊",
            "files": [(io.BytesIO(_png_bytes()), f"img_{i}.png") for i in range(6)],
        },
    )
    assert too_many.status_code == 400
    assert "5 张" in too_many.get_json()["error"]

    # High wind redline blocks joint foliar/fungicide prescription
    c.post(
        "/api/zones/zone_1/sensors/inject",
        headers=hdr,
        json={
            "air_temp_c": 22.0,
            "air_humidity_pct": 52.0,
            "wind_speed_ms": 8.8,
            "wind_gust_ms": 11.5,
            "illuminance_lux": 30000,
            "soil_moisture_pct": 42.0,
            "leaf_wetness_pct": 10.0,
            "rainfall_mm": 0.0,
        },
    )
    resp = c.post(
        "/api/agent/chat",
        headers=hdr,
        json={"message": "请结合 1 号小麦田土壤微素做缺素鉴别并起草叶面微肥联合处方"},
    )
    assert resp.status_code == 200
    acts = resp.get_json()["actions"]
    assert len(acts) == 1
    assert acts[0]["blocked_by_safety"] is True
    # Attempting to confirm blocked card must be rejected with 403
    denied = c.post(f"/api/agent/actions/{acts[0]['action_id']}/confirm", headers=hdr)
    assert denied.status_code == 403


def test_multi_zone_48h_fleet_scheduler_and_batch_hitl_dispatch(tmp_path):
    app = _make_app(tmp_path, weather_adapter=_Fake48hWeather(stormy=False))
    c = app.test_client()
    hdr = _login(c)

    resp = c.post(
        "/api/agent/chat",
        headers=hdr,
        json={
            "message": "结合未来 48 小时逐小时气象预报，用两架无人机统筹规划所有监测区的联防飞防航次、电池与药箱补给，并生成批量排班审批单。"
        },
    )
    assert resp.status_code == 200
    body = resp.get_json()
    tools = [t["tool"] for t in body["trace"]]
    assert "plan_multi_zone_flight_schedule" in tools
    assert "propose_batch_flight_dispatch" in tools
    assert "Open-Meteo 48h" in body["reply"]

    acts = [a for a in body["actions"] if a["tool_name"] == "propose_batch_flight_dispatch"]
    assert len(acts) == 1
    act = acts[0]
    assert act["status"] == "pending"
    assert act["blocked_by_safety"] is False
    pv = act["preview"]
    assert pv["kind"] == "batch_flight_dispatch"
    assert pv["scheduled_count"] >= 2
    assert pv["total_battery_packs"] >= 2
    assert pv["total_tank_refills"] >= 2
    assert {s["uav_id"] for s in pv["sorties"]}.issubset({"UAV-1", "UAV-2"})

    # Confirm batch dispatch -> real flight_dispatches rows written
    conf = c.post(f"/api/agent/actions/{act['action_id']}/confirm", headers=hdr)
    assert conf.status_code == 200
    cres = conf.get_json()
    assert cres["status"] == "executed"
    assert cres["result"]["dispatched_count"] == pv["scheduled_count"]

    with app.app_context():
        from fieldguardian.app.db import get_db

        rows = (
            get_db()
            .execute(
                "SELECT zone_id, status, trigger_mode, reason FROM flight_dispatches WHERE trigger_mode='agent_fleet_plan'"
            )
            .fetchall()
        )
        assert len(rows) == pv["scheduled_count"]
        assert all(r["status"] == "scheduled" for r in rows)


def test_multi_zone_48h_fleet_scheduler_blocks_when_all_windows_stormy(tmp_path):
    app = _make_app(tmp_path, weather_adapter=_Fake48hWeather(stormy=True))
    c = app.test_client()
    hdr = _login(c)

    resp = c.post(
        "/api/agent/chat",
        headers=hdr,
        json={"message": "帮我规划未来 48h 多田块联防飞防排班并下发审批单"},
    )
    assert resp.status_code == 200
    body = resp.get_json()
    acts = [a for a in body["actions"] if a["tool_name"] == "propose_batch_flight_dispatch"]
    assert len(acts) == 1
    assert acts[0]["blocked_by_safety"] is True
    assert acts[0]["preview"]["scheduled_count"] == 0
    assert acts[0]["preview"]["deferred_count"] >= 2

    denied = c.post(f"/api/agent/actions/{acts[0]['action_id']}/confirm", headers=hdr)
    assert denied.status_code == 403
