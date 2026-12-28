"""End-to-end automated tests for FieldGuardian v2 full closed-loop architecture."""

import io
import re

from PIL import Image, ImageDraw

from fieldguardian.app.web import create_app


def _login(client):
    token = re.search(r'name="csrf_token" value="([^"]+)"', client.get("/login").text).group(1)
    assert (
        client.post(
            "/login", data={"username": "404", "password": "123456", "csrf_token": token}
        ).status_code
        == 303
    )
    with client.session_transaction() as sess:
        client.environ_base["HTTP_X_CSRF_TOKEN"] = sess["csrf_token"]


def _make_diseased_leaf_png():
    """Generate a synthetic green leaf image with rust-orange lesion patches for repeatable testing."""
    img = Image.new("RGB", (256, 256), (34, 138, 42))
    draw = ImageDraw.Draw(img)
    for box in ((40, 40, 95, 95), (120, 60, 175, 115), (70, 140, 130, 195), (160, 150, 210, 200)):
        draw.ellipse(box, fill=(196, 118, 28))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return buf


class _StubWeather:
    name = "MockLiveOpenMeteo"

    def live_environment(self, lat, lon, force=False):
        return {
            "provider": self.name,
            "fetched_at": "2026-12-08T10:00:00+08:00",
            "cached": False,
            "latitude": lat,
            "longitude": lon,
            "current": {
                "observed_at": "2026-12-08T10:00",
                "temperature": 21.5,
                "humidity": 64.0,
                "wind": 2.1,
                "gust": 3.2,
                "rain": 0.0,
                "visibility": 16000.0,
                "radiation": 360.0,
                "soil_moisture": 36.0,
                "is_day": 1,
                "code": 1,
                "weather": "多云",
            },
            "forecast": {
                "provider": self.name,
                "fetched_at": "2026-12-08T10:00:00+08:00",
                "observed_at": "2026-12-08T10:00",
                "weather": "多云",
                "weather_code": 1,
                "is_day": 1,
                "visibility_m": 16000.0,
                "next2h_max_wind": 2.4,
                "next2h_max_gust": 3.6,
                "next2h_total_rain": 0.0,
                "next6h_total_rain": 0.0,
                "hourly_preview": [],
            },
        }

    def geocode(self, q):
        return [{"name": "洛阳", "region": "河南洛阳", "latitude": 34.6197, "longitude": 112.454}]


class _StubVisionAdapter:
    review_threshold = 0.6

    def probe(self, path):
        return {"wheat": 0.94, "corn": 0.04, "soybean": 0.02}

    def predict(self, path, crop_hint=None):
        return {
            "analysis_status": "completed",
            "crop": crop_hint or "wheat",
            "confidence": 0.94,
            "model_version": "stub-wheat-v2",
            "disease_candidates": [
                {"label": "条锈病", "confidence": 0.91},
                {"label": "白粉病", "confidence": 0.06},
            ],
        }


def _make_app(tmp_path):
    return create_app(
        {
            "TESTING": True,
            "DATABASE": str(tmp_path / "v2.sqlite3"),
            "UPLOAD_DIR": str(tmp_path / "uploads"),
            "REGISTRY_DIR": str(tmp_path / "registry"),
            "WEATHER_ADAPTER": _StubWeather(),
            "MODEL_ADAPTER": _StubVisionAdapter(),
        }
    )


def test_cockpit_weather_sync_and_ml_flight_grading(tmp_path):
    app = _make_app(tmp_path)
    c = app.test_client()
    _login(c)

    # 1. Merged cockpit returns both default zones + ML report
    cockpit = c.get("/api/v2/cockpit")
    assert cockpit.status_code == 200
    body = cockpit.get_json()
    assert len(body["zones"]) >= 2
    assert body["flight_model"]["status"] == "trained"
    assert body["flight_model"]["test_accuracy"] >= 0.85

    # 2. Live weather sync updates zone_1 sensor reading + runs ML flight grader
    sync = c.post("/api/zones/zone_1/sensors/sync", json={})
    assert sync.status_code == 200
    assert sync.get_json()["reading"]["source"] == "api_sync"
    assert sync.get_json()["assessment"]["grade"] in ("A", "B")

    # 3. Auto-dispatch succeeds first time, then skips within 48h interval!
    d1 = c.post("/api/dispatches/auto-check", json={"zone_id": "zone_1", "mission_type": "scout"})
    assert d1.status_code == 200
    assert d1.get_json()["dispatch"]["status"] == "dispatched"
    assert d1.get_json()["dispatch"]["task_id"] is not None

    d2 = c.post("/api/dispatches/auto-check", json={"zone_id": "zone_1", "mission_type": "scout"})
    assert d2.status_code == 200
    assert d2.get_json()["dispatch"]["status"] == "skipped_interval"

    # 4. C-grade marginal breeze blocks auto-dispatch, but ALLOWS manual dispatch!
    scen_c = c.post("/api/zones/zone_2/sensors/scenario", json={"scenario": "marginal_breeze"})
    assert scen_c.status_code == 201
    assert scen_c.get_json()["assessment"]["grade"] == "C"

    auto_c = c.post(
        "/api/dispatches/auto-check", json={"zone_id": "zone_2", "mission_type": "scout"}
    )
    assert auto_c.get_json()["dispatch"]["status"] == "blocked"

    manual_c = c.post(
        "/api/dispatches/manual",
        json={"zone_id": "zone_2", "mission_type": "scout", "reason": "人工现场确认风速平稳"},
    )
    assert manual_c.status_code == 201
    assert manual_c.get_json()["dispatch"]["status"] == "dispatched"

    # 5. Storm scenario triggers Layer-1 hard safety gate (D-grade blocked)
    scen_d = c.post("/api/zones/zone_2/sensors/scenario", json={"scenario": "storm_blocked"})
    assert scen_d.get_json()["assessment"]["grade"] == "D"
    assert scen_d.get_json()["assessment"]["hard_gate_passed"] == 0

    # 6. Dynamic new city zone creation + live weather sync
    nz = c.post(
        "/api/zones",
        json={
            "name": "区域3·洛阳监测区",
            "region": "河南洛阳",
            "crop": "wheat",
            "latitude": 34.6197,
            "longitude": 112.454,
            "area_mu": 20,
        },
    )
    assert nz.status_code == 201
    assert nz.get_json()["weather_synced"] is True


def test_pluggable_registry_agent_routing_and_full_24h_closed_loop(tmp_path):
    app = _make_app(tmp_path)
    c = app.test_client()
    _login(c)

    # 1. Pluggable model registry: 2 builtin active models + register a brand-new pest plugin dynamically!
    models = c.get("/api/registry/models").get_json()
    active_ids = {m["model_id"] for m in models if m["enabled"]}
    assert {"wheat_disease_v2", "corn_disease_v2"}.issubset(active_ids)

    reg = c.post(
        "/api/registry/models",
        json={
            "model_id": "pest_aphid_v1",
            "name": "麦田蚜虫检测插件",
            "task_type": "detect",
            "target_type": "pest",
            "applicable_crops": ["wheat"],
            "applicable_months": [4, 5, 6, 12],
            "labels": ["蚜虫", "健康"],
        },
    )
    assert reg.status_code == 201

    # Online live test inference on the newly plugged-in model!
    test_inf = c.post(
        "/api/registry/models/pest_aphid_v1/test",
        data={"file": (_make_diseased_leaf_png(), "leaf.png")},
    )
    assert test_inf.status_code == 200
    assert test_inf.get_json()["severity_level"] >= 1
    assert len(test_inf.get_json()["detections"]) >= 1

    # 2. Upload image to zone_1 -> triggers 5-step simulated Agent routing -> severity report!
    t_resp = c.post(
        "/api/tasks",
        json={
            "name": "区域1小麦航拍",
            "zone_id": "zone_1",
            "crop": "wheat",
            "source": "drone",
            "import_type": "drone_import",
        },
    )
    assert t_resp.status_code == 201
    tid = t_resp.get_json()["id"]

    up = c.post(
        f"/api/tasks/{tid}/photos", data={"file": (_make_diseased_leaf_png(), "wheat_rust.png")}
    )
    assert up.status_code == 201
    pid = up.get_json()["id"]

    routes = c.get("/api/routes").get_json()
    assert len(routes) >= 1
    route = routes[0]
    assert len(route["agent_trace"]) == 5
    # Approve/override route explicitly to wheat_disease_v2
    app_r = c.post(f"/api/routes/{route['id']}/approve", json={"model_id": "wheat_disease_v2"})
    assert app_r.status_code == 200

    # Photo detail should now contain completed prediction + lesion bounding boxes + severity!
    p_detail = c.get(f"/api/photos/{pid}").get_json()
    assert p_detail["analysis_status"] == "completed"
    assert p_detail["severity"] is not None
    assert p_detail["severity"]["severity_level"] >= 1

    # Batch severity DI report exists
    sevs = c.get(f"/api/severity/tasks/{tid}").get_json()
    batch_sev = next(s for s in sevs if s["photo_id"] is None)
    assert batch_sev["disease_index"] > 0

    # 3. Generate smart prescription -> Approve -> Start Auto-Dispensing -> Complete
    rx = c.post("/api/prescriptions/generate", json={"severity_report_id": batch_sev["id"]})
    assert rx.status_code == 201
    rx_id = rx.get_json()["id"]
    assert rx.get_json()["concentrate_ml"] > 0

    assert c.post(f"/api/prescriptions/{rx_id}/approve").status_code == 200

    disp = c.post(f"/api/dispense/{rx_id}/start", json={"adapter_type": "sim_robot"})
    assert disp.status_code == 201
    order_id = disp.get_json()["id"]

    ready = c.post(f"/api/dispense/{order_id}/advance", json={"complete": True})
    assert ready.status_code == 200 and ready.get_json()["state"] == "ready"

    # 4. Ensure optimal spray weather -> Dispatch unmanned spray -> Complete -> Auto-creates T+24h followup!
    c.post("/api/zones/zone_1/sensors/scenario", json={"scenario": "optimal_sunny"})
    sp = c.post("/api/spray/dispatch", json={"dispense_order_id": order_id})
    assert sp.status_code == 201
    spray_id = sp.get_json()["mission"]["id"]

    done_sp = c.post(f"/api/spray/{spray_id}/advance", json={"complete": True})
    assert done_sp.status_code == 200
    assert done_sp.get_json()["mission"]["state"] == "completed"
    fup = done_sp.get_json()["followup"]
    assert fup is not None and fup["delay_hours"] == 24

    # 5. Fast-forward 24h -> Trigger high-priority recheck dispatch -> Evaluate efficacy -> Feedback write-back!
    assert c.post(f"/api/followups/{fup['id']}/fast-forward").status_code == 200
    trig = c.post(f"/api/followups/{fup['id']}/trigger", json={})
    assert trig.status_code == 200
    assert trig.get_json()["dispatch"]["status"] == "dispatched"
    assert trig.get_json()["dispatch"]["mission_type"] == "recheck"

    ev = c.post(
        "/api/efficacy/evaluate", json={"followup_id": fup["id"], "simulated_after_di": 8.0}
    )
    assert ev.status_code == 201
    ev_data = ev.get_json()
    assert ev_data["reduction_rate_pct"] > 50.0
    assert ev_data["feedback_applied"] == 1

    # Verify pesticide catalog measured_efficacy_score was updated by the closed loop!
    pesticides = c.get("/api/pesticides").get_json()
    used = next(p for p in pesticides if p["id"] == rx.get_json()["pesticide_id"])
    assert used["efficacy_samples"] == 1
    assert used["measured_efficacy_score"] is not None


def test_live_tick_and_soil_factors(tmp_path):
    app = _make_app(tmp_path)
    c = app.test_client()
    _login(c)

    # 1. Live 1-min tick updates all zones, returns 8 breakdown cards (6 weather + 2 soil) & deltas
    tick = c.post("/api/zones/live-tick", json={})
    assert tick.status_code == 200
    data = tick.get_json()
    assert len(data["zones"]) >= 2
    z1 = next(z for z in data["zones"] if z["id"] == "zone_1")
    breakdown = z1["latest_assessment"]["feature_contributions"]["breakdown"]
    assert len(breakdown) == 8
    keys = [b["key"] for b in breakdown]
    assert "soil_physical" in keys and "soil_nutrients" in keys
    assert z1["latest_assessment"]["feature_contributions"]["soil_profile"]["soil_type"] == "潮土"
    assert (
        "有效锌偏低" in z1["latest_assessment"]["feature_contributions"]["soil_profile"]["alerts"]
    )

    # 2. Update zone_2 to dry sandy loam + breezy wind -> triggers dust penalty in soil_physical
    soil_upd = c.patch(
        "/api/zones/zone_2/soil",
        json={
            "soil_type": "砂壤土",
            "soil_ph": 8.2,
            "soil_n_mgkg": 150.0,
            "soil_zn_mgkg": 0.7,
            "soil_b_mgkg": 0.4,
            "soil_fe_mgkg": 3.8,
        },
    )
    assert soil_upd.status_code == 200
    inj = c.post(
        "/api/zones/zone_2/sensors/inject",
        json={
            "air_temp_c": 23.0,
            "air_humidity_pct": 40.0,
            "wind_speed_ms": 4.8,
            "wind_gust_ms": 6.2,
            "illuminance_lux": 36000.0,
            "soil_moisture_pct": 12.0,
            "leaf_wetness_pct": 10.0,
            "rainfall_mm": 0.0,
            "forecast": {
                "is_day": 1,
                "weather_code": 0,
                "next2h_total_rain": 0.0,
                "visibility_m": 12000.0,
            },
        },
    )
    assert inj.status_code == 201
    bd2 = {b["key"]: b for b in inj.get_json()["assessment"]["feature_contributions"]["breakdown"]}
    assert bd2["soil_physical"]["penalty"] > 0
    assert "扬尘" in bd2["soil_physical"]["value"]
    assert bd2["soil_nutrients"]["status"] == "fail"


def test_live_camera_stream_and_snapshot(tmp_path):
    import time

    app = _make_app(tmp_path)
    c = app.test_client()
    _login(c)

    # Start using built-in demo folder source (works cleanly even in headless CI)
    st = c.post(
        "/api/camera/start",
        json={
            "source": "demo:samples",
            "zone_id": "zone_1",
            "model_id": "wheat_disease_v2",
            "infer_enabled": True,
            "infer_interval": 0.25,
        },
    )
    assert st.status_code == 200 and st.get_json()["running"] is True

    try:
        # Wait briefly for capture + async inference thread to produce first frame & prediction
        for _ in range(20):
            cur = c.get("/api/camera/status").get_json()
            if cur["frame_seq"] >= 1 and cur["latest_result"] is not None:
                break
            time.sleep(0.15)
        cur = c.get("/api/camera/status").get_json()
        assert cur["frame_seq"] >= 1
        assert cur["latest_result"] is not None
        assert "primary_label" in cur["latest_result"]

        # Hot-switch options without restarting
        opt = c.patch("/api/camera/options", json={"overlay_enabled": False})
        assert opt.status_code == 200 and opt.get_json()["overlay_enabled"] is False

        # One-click snapshot feeds directly into task -> Agent route -> severity closed loop!
        snap = c.post("/api/camera/snapshot", json={"zone_id": "zone_1"})
        assert snap.status_code == 201
        snap_data = snap.get_json()
        assert snap_data["task_id"] is not None
        assert snap_data["photo_id"] is not None
    finally:
        stop = c.post("/api/camera/stop")
        assert stop.status_code == 200 and stop.get_json()["running"] is False
