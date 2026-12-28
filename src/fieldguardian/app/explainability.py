"""AI Explainability (Real PyTorch Grad-CAM) & Post-Hoc Temperature Calibration for YOLOv8-cls."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from flask import Blueprint, Response, abort, current_app, jsonify
from PIL import Image, ImageOps

from fieldguardian.app.db import get_db
from fieldguardian.app.severity import analyze_lesions_from_image

logger = logging.getLogger("fieldguardian.app.explainability")


def expected_calibration_error(
    confidences: np.ndarray, correctness: np.ndarray, n_bins: int = 10
) -> float:
    """Compute standard Expected Calibration Error (ECE) over equal-width confidence bins."""
    if len(confidences) == 0:
        return 0.0
    bins = np.linspace(0.0, 1.0, n_bins + 1)
    ece = 0.0
    total = float(len(confidences))
    for i in range(n_bins):
        lo, hi = bins[i], bins[i + 1]
        mask = (confidences >= lo) & (confidences <= hi if i == n_bins - 1 else confidences < hi)
        count = int(np.sum(mask))
        if count == 0:
            continue
        acc = float(np.mean(correctness[mask]))
        conf = float(np.mean(confidences[mask]))
        ece += (count / total) * abs(acc - conf)
    return round(float(ece), 4)


def fit_temperature_scaler(confidences: np.ndarray, correctness: np.ndarray) -> dict[str, Any]:
    """Fit post-hoc binary temperature scaling on held-out top-1 confidence scores (minimizing NLL)."""
    if len(confidences) == 0:
        return {
            "temperature": 1.0,
            "ece_before": 0.0,
            "ece_after": 0.0,
            "brier_before": 0.0,
            "brier_after": 0.0,
        }

    p = np.clip(confidences.astype(np.float64), 1e-6, 1.0 - 1e-6)
    y = correctness.astype(np.float64)
    logits = np.log(p / (1.0 - p))

    ece_before = expected_calibration_error(p, y)
    brier_before = round(float(np.mean((p - y) ** 2)), 4)

    best_t, best_nll = 1.0, float("inf")
    for t in np.linspace(0.4, 3.5, 125):
        cal_p = 1.0 / (1.0 + np.exp(-logits / t))
        cal_p = np.clip(cal_p, 1e-6, 1.0 - 1e-6)
        nll = -float(np.mean(y * np.log(cal_p) + (1.0 - y) * np.log(1.0 - cal_p)))
        if nll < best_nll:
            best_nll = nll
            best_t = float(t)

    cal_p = 1.0 / (1.0 + np.exp(-logits / best_t))
    ece_after = expected_calibration_error(cal_p, y)
    brier_after = round(float(np.mean((cal_p - y) ** 2)), 4)

    # Bin reliability points for plotting / API
    bins_out = []
    edges = np.linspace(0.0, 1.0, 11)
    for i in range(10):
        lo, hi = edges[i], edges[i + 1]
        mask = (p >= lo) & (p <= hi if i == 9 else p < hi)
        cnt = int(np.sum(mask))
        bins_out.append(
            {
                "bin": f"{lo:.1f}-{hi:.1f}",
                "count": cnt,
                "raw_conf": round(float(np.mean(p[mask])), 4) if cnt else None,
                "cal_conf": round(float(np.mean(cal_p[mask])), 4) if cnt else None,
                "accuracy": round(float(np.mean(y[mask])), 4) if cnt else None,
            }
        )

    return {
        "samples": len(y),
        "temperature": round(best_t, 3),
        "ece_before": ece_before,
        "ece_after": ece_after,
        "brier_before": brier_before,
        "brier_after": brier_after,
        "bins": bins_out,
    }


def compute_pipeline_calibration(pipeline_json_path: Path) -> dict[str, Any]:
    if not pipeline_json_path.is_file():
        return {"available": False, "reason": "pipeline.json 未找到"}
    data = json.loads(pipeline_json_path.read_text(encoding="utf-8"))
    records = data.get("records") or []
    if not records:
        return {"available": False, "reason": "pipeline.json 缺少逐样本评估记录"}
    confs = np.array([float(r["score"]) for r in records], dtype=np.float64)
    corr = np.array(
        [1.0 if r["truth"] == r["prediction"] else 0.0 for r in records], dtype=np.float64
    )
    cal = fit_temperature_scaler(confs, corr)
    return {
        "available": True,
        "top1": round(float(data.get("top1", 0.0)), 4),
        "macro_f1": round(float(data.get("macro_f1", 0.0)), 4),
        "crop_accuracy": round(float(data.get("crop_accuracy", 0.0)), 4),
        **cal,
    }


def _find_last_conv_module(nn_model):
    import torch.nn as nn

    last_conv = None
    for m in nn_model.modules():
        if isinstance(m, nn.Conv2d):
            last_conv = m
    return last_conv


def _gradcam_with_yolo(
    yolo_adapter, image_path: Path, crop_key: str | None = None
) -> tuple[np.ndarray, dict]:
    """Compute genuine PyTorch Grad-CAM heatmap from the last Conv2d layer of YOLOv8n-cls."""
    import torch

    with Image.open(image_path) as raw:
        rgb_pil = ImageOps.exif_transpose(raw).convert("RGB")
        rgb_pil.load()
    orig_bgr = cv2.cvtColor(np.asarray(rgb_pil), cv2.COLOR_RGB2BGR)
    h0, w0 = orig_bgr.shape[:2]

    with yolo_adapter._lock:
        key = crop_key if crop_key in yolo_adapter.report["models"] else None
        if key is None:
            router = yolo_adapter._load("router")
            r = router.predict(
                rgb_pil, imgsz=yolo_adapter.report["image_size"], device="cpu", verbose=False
            )[0]
            key = router.names[r.probs.top1]

        specialist = yolo_adapter._load(key)
        nn_model = specialist.model
        nn_model.eval()
        target_layer = _find_last_conv_module(nn_model)
        if target_layer is None:
            raise RuntimeError("模型中未找到 Conv2d 特征层")

        activations = []
        gradients = []

        def _fwd_hook(_mod, _inp, out):
            activations.append(out)

        def _bwd_hook(_mod, _gin, gout):
            gradients.append(gout[0])

        h_fwd = target_layer.register_forward_hook(_fwd_hook)
        h_bwd = target_layer.register_full_backward_hook(_bwd_hook)
        try:
            imgsz = int(yolo_adapter.report.get("image_size", 224))
            resized = rgb_pil.resize((imgsz, imgsz), Image.BILINEAR)
            arr = np.asarray(resized, dtype=np.float32) / 255.0
            tensor = torch.from_numpy(arr).permute(2, 0, 1).unsqueeze(0).requires_grad_(True)

            # Temporarily enable gradients on parameters for backprop to feature map
            prev_grad_flags = [p.requires_grad for p in nn_model.parameters()]
            for p in nn_model.parameters():
                p.requires_grad_(True)
            try:
                nn_model.zero_grad(set_to_none=True)
                out = nn_model(tensor)
                logits = out[0] if isinstance(out, (tuple, list)) else out
                if logits.ndim == 1:
                    logits = logits.unsqueeze(0)
                probs = torch.softmax(logits, dim=-1)
                top_idx = int(torch.argmax(probs, dim=-1).item())
                top_conf = float(probs[0, top_idx].item())
                score = logits[0, top_idx]
                score.backward()
            finally:
                for p, flag in zip(nn_model.parameters(), prev_grad_flags, strict=False):
                    p.requires_grad_(flag)
                nn_model.zero_grad(set_to_none=True)
        finally:
            h_fwd.remove()
            h_bwd.remove()

    if not activations or not gradients:
        raise RuntimeError("Grad-CAM 前向/反向钩子未捕获特征图")

    act = activations[0].detach().cpu().numpy()[0]  # (C, H, W)
    grad = gradients[0].detach().cpu().numpy()[0]  # (C, H, W)
    weights = np.mean(grad, axis=(1, 2))  # Global average pooling over H, W
    cam = np.zeros(act.shape[1:], dtype=np.float32)
    for w_k, a_k in zip(weights, act, strict=False):
        cam += float(w_k) * a_k
    cam = np.maximum(cam, 0.0)
    if cam.max() > 1e-8:
        cam = cam / cam.max()
    cam_resized = cv2.resize(cam, (w0, h0), interpolation=cv2.INTER_CUBIC)
    heatmap = cv2.applyColorMap(np.uint8(255 * cam_resized), cv2.COLORMAP_TURBO)
    blended = cv2.addWeighted(orig_bgr, 0.56, heatmap, 0.44, 0)

    raw_label = specialist.names[top_idx]
    mapped_label = yolo_adapter.report["models"][key]["names"].get(raw_label, raw_label)
    meta = {
        "method": "pytorch_gradcam",
        "crop": key,
        "target_label": mapped_label,
        "confidence": round(top_conf, 4),
    }
    return blended, meta


def _fallback_saliency_overlay(
    image_path: Path, primary_label: str = "异常"
) -> tuple[np.ndarray, dict]:
    """Explicit color/lesion saliency heatmap fallback when PyTorch weights are unavailable."""
    with Image.open(image_path) as raw:
        rgb_pil = ImageOps.exif_transpose(raw).convert("RGB")
        rgb_pil.load()
    orig_bgr = cv2.cvtColor(np.asarray(rgb_pil), cv2.COLOR_RGB2BGR)
    h0, w0 = orig_bgr.shape[:2]

    sev = analyze_lesions_from_image(image_path, primary_label or "病斑", 0.8)
    saliency = np.zeros((h0, w0), dtype=np.float32)
    for det in sev.get("detections") or []:
        x1, y1, x2, y2 = det["bbox"]
        cx, cy = int(((x1 + x2) / 2.0) * w0), int(((y1 + y2) / 2.0) * h0)
        rx = max(12, int(((x2 - x1) / 2.0) * w0))
        ry = max(12, int(((y2 - y1) / 2.0) * h0))
        yy, xx = np.ogrid[:h0, :w0]
        g = np.exp(-(((xx - cx) ** 2) / (2.0 * rx * rx) + ((yy - cy) ** 2) / (2.0 * ry * ry)))
        saliency = np.maximum(saliency, g.astype(np.float32))
    if saliency.max() > 1e-8:
        saliency = saliency / saliency.max()
    heatmap = cv2.applyColorMap(np.uint8(255 * saliency), cv2.COLORMAP_TURBO)
    blended = cv2.addWeighted(orig_bgr, 0.58, heatmap, 0.42, 0)
    return blended, {"method": "saliency_fallback", "target_label": primary_label or "病斑"}


def generate_explain_heatmap_jpeg(
    image_path: Path, adapter=None, crop_hint: str | None = None, primary_label: str = ""
) -> tuple[bytes, dict]:
    if adapter is not None and hasattr(adapter, "_load") and hasattr(adapter, "report"):
        try:
            blended, meta = _gradcam_with_yolo(adapter, image_path, crop_key=crop_hint)
        except Exception as exc:
            logger.warning("PyTorch Grad-CAM failed, falling back to saliency heatmap: %s", exc)
            blended, meta = _fallback_saliency_overlay(image_path, primary_label=primary_label)
    else:
        blended, meta = _fallback_saliency_overlay(image_path, primary_label=primary_label)

    # Cap output width to keep response crisp and fast
    h, w = blended.shape[:2]
    if w > 960:
        scale = 960.0 / w
        blended = cv2.resize(blended, (960, int(h * scale)), interpolation=cv2.INTER_AREA)

    tag = f"EXPLAIN: {meta['method'].upper()}"
    cv2.rectangle(blended, (10, 10), (270, 36), (15, 16, 42), -1)
    cv2.putText(
        blended, tag, (18, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.50, (125, 211, 252), 1, cv2.LINE_AA
    )
    ok, enc = cv2.imencode(".jpg", blended, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
    if not ok:
        raise RuntimeError("热力图 JPEG 编码失败")
    return enc.tobytes(), meta


def setup_explainability(app) -> None:
    bp = Blueprint("explainability", __name__)

    @bp.get("/api/photos/<int:photo_id>/explain.jpg")
    def photo_explain_heatmap(photo_id: int):
        """Render PyTorch Grad-CAM (or explicit saliency fallback) visual explanation overlay for a photo."""
        db = get_db()
        photo = db.execute(
            """SELECT p.*, t.crop AS registered_crop FROM photos p
               JOIN tasks t ON t.id = p.task_id
               WHERE p.id = ? AND p.deleted_at IS NULL""",
            (photo_id,),
        ).fetchone()
        if not photo or photo["upload_status"] != "success" or not photo["storage_key"]:
            abort(404, description="照片不存在或尚未保存")
        img_path = Path(current_app.config["UPLOAD_DIR"]) / photo["storage_key"]
        if not img_path.is_file():
            abort(404, description="本地原图文件不存在")

        pred = db.execute(
            "SELECT crop, payload FROM predictions WHERE photo_id=? ORDER BY id DESC LIMIT 1",
            (photo_id,),
        ).fetchone()
        crop_hint = pred["crop"] if pred and pred["crop"] else photo["registered_crop"]
        primary_label = ""
        if pred and pred["payload"]:
            try:
                p_json = json.loads(pred["payload"])
                primary_label = p_json.get("primary_label") or (
                    p_json.get("disease_candidates") or [{}]
                )[0].get("label", "")
            except Exception:
                pass

        jpg_bytes, meta = generate_explain_heatmap_jpeg(
            img_path,
            adapter=current_app.config.get("MODEL_ADAPTER"),
            crop_hint=crop_hint,
            primary_label=primary_label,
        )
        return Response(
            jpg_bytes,
            mimetype="image/jpeg",
            headers={
                "Cache-Control": "no-store",
                "X-Explain-Method": meta["method"],
            },
        )

    @bp.get("/api/ml/explainability/summary")
    def explainability_summary():
        """Return post-hoc Temperature Scaling ECE/Brier calibration and flight ML ablation summary."""
        base_root = Path(current_app.config.get("PROJECT_ROOT") or Path(app.root_path).parents[2])
        release_dir = Path(
            current_app.config.get("MODEL_RELEASE_DIR", base_root / "models" / "release")
        )
        cal = compute_pipeline_calibration(release_dir / "pipeline.json")
        bench_path = base_root / "docs" / "benchmarks" / "flight_ablation_report.json"
        flight_ablation = (
            json.loads(bench_path.read_text(encoding="utf-8")) if bench_path.is_file() else None
        )
        return jsonify(
            gradcam_available=current_app.config.get("MODEL_ADAPTER") is not None,
            calibration=cal,
            flight_ablation=flight_ablation,
        )

    app.register_blueprint(bp)
