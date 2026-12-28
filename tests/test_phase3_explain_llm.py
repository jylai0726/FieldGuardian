"""Phase 3 Tests: PyTorch Grad-CAM Explainability, Temperature Calibration, and Pluggable LLM Router."""

from __future__ import annotations

import io
import re
from pathlib import Path

import numpy as np
from PIL import Image

from fieldguardian.app.explainability import (
    expected_calibration_error,
    fit_temperature_scaler,
    generate_explain_heatmap_jpeg,
)
from fieldguardian.app.web import create_app


def _make_app(tmp_path, autoload=False):
    return create_app(
        {
            "TESTING": True,
            "DATABASE": str(tmp_path / "p3.sqlite3"),
            "UPLOAD_DIR": str(tmp_path / "uploads"),
            "DRONE_RETURN_DIR": str(tmp_path / "drone_return"),
            "REGISTRY_DIR": str(tmp_path / "registry"),
            "BACKUP_DIR": str(tmp_path / "backups"),
            "MODEL_AUTOLOAD": autoload,
            "ANALYSIS_BACKGROUND": False,
        }
    )


def _login(c):
    tok = re.search(
        r'name="csrf_token" value="([^"]+)"', c.get("/login").get_data(as_text=True)
    ).group(1)
    assert (
        c.post(
            "/login", data={"username": "404", "password": "123456", "csrf_token": tok}
        ).status_code
        == 303
    )
    csrf = re.search(
        r'name="csrf-token" content="([^"]+)"', c.get("/").get_data(as_text=True)
    ).group(1)
    return {"X-CSRF-Token": csrf}


def _leaf_png() -> bytes:
    img = Image.new("RGB", (224, 224), (58, 148, 52))
    for x in range(70, 160):
        for y in range(60, 150):
            img.putpixel((x, y), (204, 118, 32))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_temperature_scaling_calibration_reduces_overconfidence_ece():
    rng = np.random.default_rng(7)
    # Overconfident logits (mean conf ~0.92 while true accuracy ~0.78)
    raw_conf = np.clip(rng.normal(0.92, 0.05, size=300), 0.55, 0.995)
    correct = (rng.random(300) < 0.78).astype(np.float64)
    res = fit_temperature_scaler(raw_conf, correct)
    assert res["temperature"] > 1.0
    assert res["ece_after"] < res["ece_before"]
    assert expected_calibration_error(np.array([0.9, 0.9]), np.array([1.0, 1.0])) <= 0.11


def test_photo_explain_heatmap_endpoint_and_real_gradcam(tmp_path):
    # 1. Fallback saliency mode when MODEL_ADAPTER=None
    app = _make_app(tmp_path, autoload=False)
    c = app.test_client()
    hdrs = _login(c)
    tid = c.post(
        "/api/tasks",
        headers=hdrs,
        json={
            "name": "ExplainTask",
            "zone_id": "zone_1",
            "crop": "wheat",
            "source": "drone",
            "import_type": "local",
        },
    ).get_json()["id"]
    pid = c.post(
        f"/api/tasks/{tid}/photos",
        headers=hdrs,
        data={"file": (io.BytesIO(_leaf_png()), "leaf.png")},
        content_type="multipart/form-data",
    ).get_json()["id"]

    r_exp = c.get(f"/api/photos/{pid}/explain.jpg")
    assert r_exp.status_code == 200
    assert r_exp.mimetype == "image/jpeg"
    assert r_exp.data.startswith(b"\xff\xd8")
    assert r_exp.headers["X-Explain-Method"] == "saliency_fallback"

    r_sum = c.get("/api/ml/explainability/summary")
    assert r_sum.status_code == 200
    summary = r_sum.get_json()
    assert summary["calibration"]["available"] is True
    assert summary["calibration"]["samples"] >= 460
    assert summary["calibration"]["ece_after"] <= summary["calibration"]["ece_before"]

    # 2. Real PyTorch Grad-CAM against released YOLOv8n-cls weights
    root = Path(__file__).resolve().parents[1]
    from fieldguardian.app.yolo_adapter import YoloCropAdapter

    adapter = YoloCropAdapter(root / "models" / "release")
    sample_file = tmp_path / "gradcam_leaf.png"
    sample_file.write_bytes(_leaf_png())
    jpg, meta = generate_explain_heatmap_jpeg(
        sample_file, adapter=adapter, crop_hint="wheat", primary_label="条锈病"
    )
    assert jpg.startswith(b"\xff\xd8")
    import importlib.util

    if importlib.util.find_spec("torch") is not None:
        assert meta["method"] == "pytorch_gradcam"
        assert meta["crop"] == "wheat"
    else:
        assert meta["method"] == "saliency_fallback"


def test_llm_router_graceful_fallback_and_mock_override(tmp_path, monkeypatch):
    app = _make_app(tmp_path, autoload=False)
    c = app.test_client()
    hdrs = _login(c)
    tid = c.post(
        "/api/tasks",
        headers=hdrs,
        json={
            "name": "LLMRouteTask",
            "zone_id": "zone_1",
            "crop": "wheat",
            "source": "drone",
            "import_type": "local",
        },
    ).get_json()["id"]
    c.post(
        f"/api/tasks/{tid}/photos",
        headers=hdrs,
        data={"file": (io.BytesIO(_leaf_png()), "leaf_llm.png")},
        content_type="multipart/form-data",
    )

    # Without FARMGUARD_LLM_BASE_URL configured, llm_agent must fall back cleanly to deterministic local baseline
    monkeypatch.delenv("FARMGUARD_LLM_BASE_URL", raising=False)
    r_fb = c.post(
        f"/api/tasks/{tid}/route", headers=hdrs, json={"strategy": "llm_agent", "force": True}
    )
    assert r_fb.status_code == 201
    fb_data = r_fb.get_json()
    assert fb_data["recommended_model_id"] == "wheat_disease_v2"
    assert fb_data["context_snapshot"]["llm_used"] is False
    assert "自动降级" in fb_data["agent_trace"][-1]["result"]

    # With a mocked LLM decision returning corn_disease_v2, router adopts it and records llm_used=True
    import fieldguardian.app.router as router_mod

    monkeypatch.setattr(
        router_mod,
        "query_llm_model_selection",
        lambda **_kw: {
            "model_id": "corn_disease_v2",
            "confidence": 0.88,
            "rationale": "模拟LLM语义选择",
            "llm_model": "qwen2.5:7b",
        },
    )
    r_llm = c.post(
        f"/api/tasks/{tid}/route", headers=hdrs, json={"strategy": "llm_agent", "force": True}
    )
    assert r_llm.status_code == 201
    llm_data = r_llm.get_json()
    assert llm_data["recommended_model_id"] == "corn_disease_v2"
    assert llm_data["context_snapshot"]["llm_used"] is True
    assert llm_data["context_snapshot"]["llm_model"] == "qwen2.5:7b"
