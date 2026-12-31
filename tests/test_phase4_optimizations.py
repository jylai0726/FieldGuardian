"""Phase 4 Optimization Tests: ONNX Runtime, Calibration, OOD, Active Learning, Camera MP4/Smoothing, Desktop UX & Flight v3."""

from __future__ import annotations

import io
import os
import re
import time
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image

from fieldguardian.app.camera_service import PredictionSmoother
from fieldguardian.app.desktop_config import load_desktop_settings, save_desktop_settings
from fieldguardian.app.desktop_runtime import (
    detect_webview2_runtime,
)
from fieldguardian.app.desktop_tray import DesktopTrayController
from fieldguardian.app.flight_ml import load_flight_model, load_flight_report
from fieldguardian.app.onnx_engine import (
    apply_temperature_scaling,
    coerce_rgb_pil,
    compute_ood_metrics,
    onnx_runtime_available,
)
from fieldguardian.app.severity import analyze_lesions_from_image
from fieldguardian.app.web import create_app
from fieldguardian.app.yolo_adapter import YoloCropAdapter

ROOT = Path(__file__).resolve().parents[1]


def _login(client, username="404", password="123456"):
    page = client.get("/login").get_data(as_text=True)
    tok = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
    r = client.post("/login", data={"username": username, "password": password, "csrf_token": tok})
    assert r.status_code == 303
    home = client.get("/").get_data(as_text=True)
    csrf = re.search(r'name="csrf-token" content="([^"]+)"', home).group(1)
    return {"X-CSRF-Token": csrf}


def test_temperature_scaling_and_ood_detection():
    sharp = np.array([0.96, 0.03, 0.01])
    cal = apply_temperature_scaling(sharp, temperature=1.325)
    assert np.isclose(np.sum(cal), 1.0, atol=1e-6)
    assert int(np.argmax(cal)) == 0
    assert cal[0] < sharp[0]  # T > 1 softens overconfidence

    ood_sharp = compute_ood_metrics(sharp, review_threshold=0.65, is_router=True)
    assert ood_sharp["ood_suspected"] is False

    uniform = np.array([0.34, 0.33, 0.33])
    ood_flat = compute_ood_metrics(uniform, review_threshold=0.65, is_router=True)
    assert ood_flat["ood_suspected"] is True
    assert ood_flat["normalized_entropy"] > 0.99
    assert "OOD" in (ood_flat["ood_reason"] or "")


def test_in_memory_ndarray_coercion_and_lesion_severity():
    # Create an in-memory OpenCV BGR leaf image with brown-orange lesion spots
    bgr = np.zeros((224, 224, 3), dtype=np.uint8)
    bgr[:, :] = (40, 150, 50)  # green leaf in BGR
    bgr[60:120, 60:120] = (20, 95, 190)  # orange-brown rust patch in BGR

    pil = coerce_rgb_pil(bgr, bgr_array=True)
    assert pil.mode == "RGB" and pil.size == (224, 224)

    sev = analyze_lesions_from_image(bgr, "条锈病", 0.88)
    assert sev["severity_level"] >= 1
    assert sev["detection_count"] >= 1
    assert sev["lesion_area_ratio"] > 0.0


def test_onnx_runtime_inference_and_warmup():
    if (
        not onnx_runtime_available()
        or not (ROOT / "models" / "onnx" / "manifest.onnx.json").is_file()
    ):
        return
    prev = os.environ.get("FARMGUARD_INFER_BACKEND")
    try:
        os.environ["FARMGUARD_INFER_BACKEND"] = "onnx"
        adapter = YoloCropAdapter(ROOT / "models" / "release")
        warm = adapter.warmup(("router", "wheat"))
        assert warm["done"] is True
        assert "onnx_runtime" in warm["backends"]

        demo_img = next((ROOT / "training" / "demo" / "wheat").rglob("*.jpg"))
        res = adapter.predict(demo_img, crop_hint="wheat")
        assert res["inference_backend"] == "onnx_runtime"
        assert res["model_family"] == "YOLOv8n-cls"
        assert res["temperature"] > 1.0
        assert "raw_confidence" in res and "calibrated_confidence" in res
        assert "normalized_entropy" in res and "ood_suspected" in res

        # Also verify direct in-memory PIL input matches file path input
        pil = Image.open(demo_img).convert("RGB")
        res_mem = adapter.predict(pil, crop_hint="wheat")
        assert res_mem["disease_candidates"][0]["label"] == res["disease_candidates"][0]["label"]
        assert abs(res_mem["calibrated_confidence"] - res["calibrated_confidence"]) < 1e-4
    finally:
        if prev is None:
            os.environ.pop("FARMGUARD_INFER_BACKEND", None)
        else:
            os.environ["FARMGUARD_INFER_BACKEND"] = prev


def test_prediction_smoother_prevents_single_frame_flicker():
    smoother = PredictionSmoother(window_size=5)
    base = {
        "primary_label": "条锈病",
        "severity_level": 3,
        "lesion_area_ratio": 0.25,
        "disease_confidence": 0.90,
    }
    r1 = smoother.update(base)
    assert r1["primary_label"] == "条锈病"
    smoother.update(base)
    smoother.update(base)
    # Single noisy frame should not flip the stabilized label
    flicker = {
        "primary_label": "健康",
        "severity_level": 0,
        "lesion_area_ratio": 0.0,
        "disease_confidence": 0.52,
    }
    r4 = smoother.update(flicker)
    assert r4["smoothed"] is True
    assert r4["primary_label"] == "条锈病"
    assert r4["raw_primary_label"] == "健康"
    assert r4["severity_level"] >= 2


def test_active_learning_stats_export_and_rbac(tmp_path):
    app = create_app(
        {
            "DATABASE": str(tmp_path / "al.sqlite3"),
            "UPLOAD_DIR": str(tmp_path / "uploads"),
            "DRONE_RETURN_DIR": str(tmp_path / "drone_return"),
            "MODEL_REGISTRY_DIR": str(tmp_path / "registry"),
            "MODEL_AUTOLOAD": False,
            "ANALYSIS_BACKGROUND": False,
        }
    )
    c = app.test_client()
    hdrs = _login(c)

    # Check runtime status API
    rt = c.get("/api/ml/runtime/status")
    assert rt.status_code == 200
    assert "onnx_runtime_installed" in rt.get_json()

    # Upload a photo, insert a mock review correction, and export active learning zip
    t = c.post(
        "/api/tasks", json={"name": "AL任务", "crop": "wheat", "is_demo": False}, headers=hdrs
    ).get_json()
    buf = io.BytesIO()
    Image.new("RGB", (200, 200), (60, 140, 50)).save(buf, format="JPEG")
    buf.seek(0)
    up = c.post(
        f"/api/tasks/{t['id']}/photos",
        data={"file": (buf, "leaf1.jpg")},
        content_type="multipart/form-data",
        headers=hdrs,
    )
    assert up.status_code == 201
    photo_id = up.get_json()["id"]

    rev = c.post(
        f"/api/photos/{photo_id}/reviews",
        json={
            "action": "corrected",
            "crop": "wheat",
            "label": "条锈病",
            "reviewer": "李农艺师",
            "note": "人工复核确认为条锈病",
        },
        headers=hdrs,
    )
    assert rev.status_code == 201

    st = c.get("/api/ml/active-learning/stats").get_json()
    assert st["exportable_samples"] >= 1
    assert st["human_corrections"] >= 1

    exp = c.post("/api/ml/active-learning/export", json={"only_corrections": True}, headers=hdrs)
    assert exp.status_code == 201
    data = exp.get_json()
    assert data["sample_count"] == 1
    assert data["filename"].endswith(".zip")

    dl = c.get(data["download_url"])
    assert dl.status_code == 200
    with zipfile.ZipFile(io.BytesIO(dl.data)) as zf:
        names = zf.namelist()
        assert "dataset_manifest.json" in names
        assert any(n.startswith("train/wheat/") for n in names)

    # Operator should be blocked from exporting active learning dataset
    c.post(
        "/api/users",
        json={"username": "op_al", "password": "password123", "role": "operator"},
        headers=hdrs,
    )
    c.post("/api/auth/logout", headers=hdrs)
    op_hdrs = _login(c, "op_al", "password123")
    blocked = c.post("/api/ml/active-learning/export", json={}, headers=op_hdrs)
    assert blocked.status_code == 403


def test_camera_mp4_recording_and_auto_capture_options(tmp_path):
    app = create_app(
        {
            "DATABASE": str(tmp_path / "cam.sqlite3"),
            "UPLOAD_DIR": str(tmp_path / "uploads"),
            "DRONE_RETURN_DIR": str(tmp_path / "drone_return"),
            "MODEL_REGISTRY_DIR": str(tmp_path / "registry"),
            "MODEL_AUTOLOAD": False,
            "ANALYSIS_BACKGROUND": False,
        }
    )
    c = app.test_client()
    hdrs = _login(c)

    st = c.post(
        "/api/camera/start",
        json={
            "source": "demo:samples",
            "zone_id": "zone_1",
            "infer_enabled": False,
            "auto_capture_severity": 3,
        },
        headers=hdrs,
    )
    assert st.status_code == 200
    assert st.get_json()["auto_capture_severity"] == 3
    time.sleep(0.35)

    try:
        r_start = c.post("/api/camera/record/start", json={"with_overlay": True}, headers=hdrs)
        assert r_start.status_code == 201
        assert r_start.get_json()["recording"] is True
        time.sleep(0.45)

        r_stop = c.post("/api/camera/record/stop", headers=hdrs)
        assert r_stop.status_code == 200
        stop_data = r_stop.get_json()
        assert stop_data["recording"] is False
        assert stop_data["saved_file"].endswith(".mp4")

        recs = c.get("/api/camera/recordings").get_json()["recordings"]
        assert any(item["filename"] == stop_data["saved_file"] for item in recs)
        dl = c.get(stop_data["download_url"])
        assert dl.status_code == 200 and len(dl.data) > 0
    finally:
        c.post("/api/camera/stop", headers=hdrs)


def test_desktop_geometry_settings_and_webview2_detection(tmp_path):
    saved = save_desktop_settings(
        tmp_path,
        {
            "window_width": 1600,
            "window_height": 960,
            "window_x": 80,
            "window_y": 40,
            "notify_on_alerts": False,
        },
    )
    assert saved["window_width"] == 1600
    assert saved["notify_on_alerts"] is False
    loaded = load_desktop_settings(tmp_path)
    assert loaded["window_x"] == 80 and loaded["window_y"] == 40

    wv2 = detect_webview2_runtime()
    assert isinstance(wv2, dict) and "available" in wv2

    tray = DesktopTrayController(
        title="Test",
        on_show=lambda: None,
        on_open_data=lambda: None,
        on_open_docs=lambda: None,
        on_stop_camera=lambda: None,
        on_quit=lambda: None,
    )
    # Without starting detached icon, notify should fail gracefully without raising
    assert tray.notify("T", "M") is False


def test_upgraded_flight_ml_v3_artifact():
    art = load_flight_model(ROOT / "models" / "flight")
    rep = load_flight_report(ROOT / "models" / "flight")
    assert art["version"] == "flight-hgb-mlp-v3.0"
    assert rep["test_accuracy"] >= 0.92
    assert rep["test_macro_f1"] >= 0.88
    probs = art["model"].predict_proba(
        np.array(
            [[22, 55, 2.0, 3.0, 45000, 35, 20, 0.0, 2.2, 3.2, 0.0, 18000, 1.0, 0.0]],
            dtype=np.float32,
        )
    )[0]
    assert len(probs) == 4 and np.isclose(np.sum(probs), 1.0, atol=1e-4)


def test_wheat_lesion_det_onnx_plugin(tmp_path):
    plugin_onnx = ROOT / "models" / "registry" / "wheat_lesion_det_v1" / "wheat_lesion_det_v1.onnx"
    if not plugin_onnx.is_file() or not onnx_runtime_available():
        return
    from fieldguardian.app.db import get_db
    from fieldguardian.app.registry import predict_with_registered_model

    app = create_app(
        {
            "DATABASE": str(tmp_path / "det.sqlite3"),
            "UPLOAD_DIR": str(tmp_path / "uploads"),
            "DRONE_RETURN_DIR": str(tmp_path / "drone_return"),
            "MODEL_AUTOLOAD": False,
            "ANALYSIS_BACKGROUND": False,
        }
    )
    with app.app_context():
        db = get_db()
        demo_img = next((ROOT / "training" / "demo" / "wheat").rglob("*.jpg"))
        res = predict_with_registered_model(db, "wheat_lesion_det_v1", demo_img, crop_hint="wheat")
        assert res["model_id"] == "wheat_lesion_det_v1"
        assert res["inference_backend"] == "onnx_runtime"
        assert res["severity_method"] == "yolo_detect_onnx"
        assert 0 <= res["severity_level"] <= 4


def test_camera_90fps_decoupled_capture_and_stream(tmp_path, monkeypatch):
    import numpy as np

    from fieldguardian.app.frame_source.core.base import FrameSource
    from fieldguardian.app.frame_source.core.config import SourceConfig
    from fieldguardian.app.frame_source.core.types import Frame, FrameInfo, SourceType

    class _Synthetic90FpsSource(FrameSource):
        def __init__(self):
            super().__init__(SourceConfig())
            self._idx = 0
            self._fps = 90.0
            self._img = np.zeros((480, 640, 3), dtype=np.uint8)
            self._img[:, :, 1] = 160
            self._last = 0.0

        def _open(self) -> None:
            self._last = time.perf_counter()

        def _read(self) -> Frame | None:
            # Pace to ~95 FPS (~10.5 ms per frame)
            target = self._last + 0.0105
            now = time.perf_counter()
            if target > now:
                time.sleep(target - now)
            self._last = time.perf_counter()
            idx = self._idx
            self._idx += 1
            return Frame(
                image=self._img,
                info=FrameInfo(
                    width=640,
                    height=480,
                    source_type=SourceType.CAMERA,
                    source="synthetic:90fps",
                    frame_index=idx,
                    total_frames=None,
                    timestamp=self._last,
                    fps=90.0,
                    filename=None,
                ),
            )

        def _close(self) -> None:
            pass

        def get_source_type(self) -> SourceType:
            return SourceType.CAMERA

    app = create_app(
        {
            "DATABASE": str(tmp_path / "cam90.sqlite3"),
            "UPLOAD_DIR": str(tmp_path / "uploads"),
            "DRONE_RETURN_DIR": str(tmp_path / "drone_return"),
            "MODEL_REGISTRY_DIR": str(tmp_path / "registry"),
            "MODEL_AUTOLOAD": False,
            "ANALYSIS_BACKGROUND": False,
        }
    )
    cam = app.extensions["camera_manager"]
    monkeypatch.setattr(cam, "_build_source", lambda: _Synthetic90FpsSource())
    c = app.test_client()
    hdrs = _login(c)

    st_res = c.post(
        "/api/camera/start",
        json={
            "source": "0",
            "backend": "msmf",
            "width": 640,
            "height": 480,
            "fps": 90,
            "codec": "MJPG",
            "infer_enabled": False,
        },
        headers=hdrs,
    )
    assert st_res.status_code == 200
    st = st_res.get_json()
    assert st["target_fps"] == 90
    assert st["codec"] == "MJPG"
    assert st["driver_fps"] == 90.0

    try:
        # Connect an MJPEG viewer briefly and ensure capture stays high-FPS without JPEG blocking
        gen = cam.mjpeg_frames()
        first_chunk = next(gen)
        assert b"Content-Type: image/jpeg" in first_chunk
        assert b"\xff\xd8" in first_chunk
        time.sleep(0.55)
        for _ in range(3):
            chunk = next(gen)
            assert b"\xff\xd8" in chunk
        gen.close()

        cur = c.get("/api/camera/status").get_json()
        assert cur["capture_fps"] >= 55.0
        assert cur["preview_fps"] > 0.0
    finally:
        c.post("/api/camera/stop", headers=hdrs)
