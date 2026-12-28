"""Pure ONNX Runtime inference engine (zero PyTorch dependency) + Temperature Scaling + OOD metrics."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import os
import threading
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageOps

_SESSION_LOCK = threading.RLock()
_SESSIONS: dict[str, tuple[str, Any]] = {}


def onnx_runtime_available() -> bool:
    return importlib.util.find_spec("onnxruntime") is not None


def preferred_inference_backend() -> str:
    """Return configured backend preference: 'auto' (default), 'onnx', or 'pytorch'."""
    raw = os.environ.get("FARMGUARD_INFER_BACKEND", "auto").strip().lower()
    if raw in ("onnx", "onnx_runtime", "ort"):
        return "onnx"
    if raw in ("pytorch", "torch", "pt"):
        return "pytorch"
    return "auto"


def coerce_rgb_pil(image_source: Any, *, bgr_array: bool = True) -> Image.Image:
    """Convert Path/str, PIL.Image, or OpenCV/NumPy array into an RGB PIL.Image without disk I/O."""
    if isinstance(image_source, Image.Image):
        return image_source.convert("RGB")
    if isinstance(image_source, np.ndarray):
        arr = image_source
        if arr.ndim == 2:
            return Image.fromarray(arr, mode="L").convert("RGB")
        if arr.ndim == 3 and arr.shape[2] == 4:
            rgb = cv2.cvtColor(arr, cv2.COLOR_BGRA2RGB) if bgr_array else arr[:, :, :3]
            return Image.fromarray(rgb, mode="RGB")
        if arr.ndim == 3 and arr.shape[2] >= 3:
            rgb = cv2.cvtColor(arr[:, :, :3], cv2.COLOR_BGR2RGB) if bgr_array else arr[:, :, :3]
            return Image.fromarray(rgb, mode="RGB")
        raise ValueError(f"不支持的图像数组维度: {arr.shape}")
    with Image.open(image_source) as original:
        image = ImageOps.exif_transpose(original).convert("RGB")
        image.load()
        return image


def preprocess_classify_pil(image: Image.Image, imgsz: int) -> np.ndarray:
    """Match Ultralytics YOLOv8-cls preprocessing (center square crop + bilinear resize + RGB [0,1] NCHW)."""
    w, h = image.size
    side = min(w, h)
    left = (w - side) // 2
    top = (h - side) // 2
    cropped = image.crop((left, top, left + side, top + side))
    resized = cropped.resize((int(imgsz), int(imgsz)), Image.Resampling.BILINEAR)
    arr = np.asarray(resized, dtype=np.float32) / 255.0
    return np.ascontiguousarray(arr.transpose(2, 0, 1)[None, :, :, :])


def apply_temperature_scaling(
    probs: np.ndarray | list[float], temperature: float = 1.0
) -> np.ndarray:
    """Exact multiclass post-hoc temperature scaling: softmax(log(p) / T).

    Mathematically identical to softmax(logits / T) because the log-partition shift cancels out.
    """
    arr = np.asarray(probs, dtype=np.float64).ravel()
    if arr.size == 0:
        return arr
    # Handle raw logits if input does not look like a probability simplex
    if np.any(arr < -1e-4) or abs(float(np.sum(arr)) - 1.0) > 0.05:
        shifted = arr - np.max(arr)
        exp_raw = np.exp(shifted)
        arr = exp_raw / np.sum(exp_raw)
    t = float(temperature)
    if abs(t - 1.0) < 1e-4 or t <= 0.0:
        return arr
    log_p = np.log(np.clip(arr, 1e-7, 1.0))
    scaled = log_p / t
    scaled = scaled - np.max(scaled)
    exp_s = np.exp(scaled)
    return exp_s / np.sum(exp_s)


def compute_ood_metrics(
    probs: np.ndarray | list[float],
    *,
    review_threshold: float = 0.65,
    is_router: bool = False,
) -> dict[str, Any]:
    """Compute normalized Shannon entropy and top-1 margin for Out-of-Distribution (OOD) detection."""
    arr = np.asarray(probs, dtype=np.float64).ravel()
    k = int(arr.size)
    if k <= 1:
        return {
            "normalized_entropy": 0.0,
            "top1_margin": 1.0,
            "ood_suspected": False,
            "ood_reason": None,
        }
    p = np.clip(arr, 1e-9, 1.0)
    p = p / np.sum(p)
    entropy = -float(np.sum(p * np.log(p)))
    norm_entropy = round(min(1.0, max(0.0, entropy / math.log(k))), 4)
    order = np.sort(p)[::-1]
    top1 = float(order[0])
    margin = round(float(order[0] - order[1]), 4)

    ood_suspected = False
    ood_reason = None
    if is_router:
        if top1 < 0.58 or norm_entropy > 0.85 or (top1 < 0.72 and margin < 0.16):
            ood_suspected = True
            ood_reason = (
                "图像可能不属于小麦/玉米/大豆范围（OOD 分布外告警），建议人工确认或补拍叶片近景"
            )
    else:
        if norm_entropy > 0.84 and top1 < max(0.55, float(review_threshold)):
            ood_suspected = True
            ood_reason = "类别分布熵值偏高（疑似分布外样本或非典型症状），建议农艺师复核"

    return {
        "normalized_entropy": norm_entropy,
        "top1_margin": margin,
        "ood_suspected": ood_suspected,
        "ood_reason": ood_reason,
    }


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_onnx_session(
    onnx_path: Path | str, expected_sha256: str | None = None, intra_threads: int = 4
):
    """Thread-safe cached ONNX Runtime InferenceSession with SHA-256 verification on load/change."""
    path = Path(onnx_path).resolve()
    try:
        st = path.stat()
    except OSError as exc:
        raise ValueError(f"ONNX 权重文件不存在: {path}") from exc

    key = str(path)
    sig = (st.st_mtime_ns, st.st_size)
    with _SESSION_LOCK:
        cached = _SESSIONS.get(key)
        if cached and cached[0] == sig and (not expected_sha256 or cached[1] == expected_sha256):
            return cached[2]

    sha = _file_sha256(path)
    if expected_sha256 and sha != expected_sha256:
        raise ValueError(f"ONNX 权重摘要不匹配: {path.name}")

    with _SESSION_LOCK:
        cached = _SESSIONS.get(key)
        if cached and cached[0] == sig and cached[1] == sha:
            return cached[2]
        import onnxruntime as ort

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = max(1, int(intra_threads))
        opts.inter_op_num_threads = 1
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        sess = ort.InferenceSession(
            str(path), sess_options=opts, providers=["CPUExecutionProvider"]
        )
        _SESSIONS[key] = (sig, sha, sess)
        return sess


def predict_classify_onnx(
    onnx_path: Path | str,
    image_source: Any,
    imgsz: int,
    *,
    expected_sha256: str | None = None,
    temperature: float = 1.0,
) -> tuple[np.ndarray, np.ndarray]:
    """Run ONNX Runtime classification and return (raw_probs, calibrated_probs)."""
    sess = load_onnx_session(onnx_path, expected_sha256=expected_sha256)
    pil_img = coerce_rgb_pil(image_source)
    tensor = preprocess_classify_pil(pil_img, imgsz)
    input_name = sess.get_inputs()[0].name
    raw_out = sess.run(None, {input_name: tensor})[0][0]
    raw_probs = apply_temperature_scaling(raw_out, temperature=1.0)
    cal_probs = apply_temperature_scaling(raw_probs, temperature=temperature)
    return raw_probs, cal_probs


def _letterbox_bgr(bgr: np.ndarray, imgsz: int) -> tuple[np.ndarray, float, tuple[float, float]]:
    h, w = bgr.shape[:2]
    scale = min(imgsz / max(h, 1), imgsz / max(w, 1))
    nh, nw = round(h * scale), round(w * scale)
    resized = cv2.resize(bgr, (nw, nh), interpolation=cv2.INTER_LINEAR)
    dw = (imgsz - nw) / 2.0
    dh = (imgsz - nh) / 2.0
    top, bottom = round(dh - 0.1), round(dh + 0.1)
    left, right = round(dw - 0.1), round(dw + 0.1)
    padded = cv2.copyMakeBorder(
        resized, top, bottom, left, right, cv2.BORDER_CONSTANT, value=(114, 114, 114)
    )
    return padded, scale, (left, top)


def predict_detect_onnx(
    onnx_path: Path | str,
    image_source: Any,
    imgsz: int = 640,
    *,
    expected_sha256: str | None = None,
    conf_thres: float = 0.25,
    iou_thres: float = 0.45,
) -> list[dict[str, Any]]:
    """Run pure ONNX Runtime YOLOv8 object detection with OpenCV NMS (zero PyTorch)."""
    sess = load_onnx_session(onnx_path, expected_sha256=expected_sha256)
    pil_img = coerce_rgb_pil(image_source)
    rgb = np.asarray(pil_img, dtype=np.uint8)
    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    h0, w0 = bgr.shape[:2]

    padded, scale, (pad_x, pad_y) = _letterbox_bgr(bgr, int(imgsz))
    rgb_in = cv2.cvtColor(padded, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
    tensor = np.ascontiguousarray(rgb_in.transpose(2, 0, 1)[None, :, :, :])

    input_name = sess.get_inputs()[0].name
    out = sess.run(None, {input_name: tensor})[0]
    preds = out[0]
    if preds.ndim == 2 and preds.shape[0] < preds.shape[1]:
        preds = preds.T  # (N, 4 + num_classes)
    if preds.ndim != 2 or preds.shape[1] < 5:
        return []

    boxes_xywh = preds[:, :4]
    cls_scores = preds[:, 4:]
    cls_ids = np.argmax(cls_scores, axis=1)
    confs = cls_scores[np.arange(len(preds)), cls_ids]
    keep = confs >= conf_thres
    if not np.any(keep):
        return []

    boxes_xywh = boxes_xywh[keep]
    confs = confs[keep]
    cls_ids = cls_ids[keep]

    # Convert cx, cy, w, h -> x1, y1, w, h in original image coordinates for cv2.dnn.NMSBoxes
    x1 = (boxes_xywh[:, 0] - boxes_xywh[:, 2] / 2.0 - pad_x) / max(scale, 1e-6)
    y1 = (boxes_xywh[:, 1] - boxes_xywh[:, 3] / 2.0 - pad_y) / max(scale, 1e-6)
    bw = boxes_xywh[:, 2] / max(scale, 1e-6)
    bh = boxes_xywh[:, 3] / max(scale, 1e-6)

    nms_boxes = [
        [float(a), float(b), float(c), float(d)] for a, b, c, d in zip(x1, y1, bw, bh, strict=False)
    ]
    idxs = cv2.dnn.NMSBoxes(nms_boxes, confs.tolist(), float(conf_thres), float(iou_thres))
    if len(idxs) == 0:
        return []

    results = []
    for raw_i in np.asarray(idxs).ravel().tolist():
        bx1 = max(0.0, min(1.0, float(x1[raw_i]) / max(w0, 1)))
        by1 = max(0.0, min(1.0, float(y1[raw_i]) / max(h0, 1)))
        bx2 = max(bx1, min(1.0, float(x1[raw_i] + bw[raw_i]) / max(w0, 1)))
        by2 = max(by1, min(1.0, float(y1[raw_i] + bh[raw_i]) / max(h0, 1)))
        results.append(
            {
                "cls_id": int(cls_ids[raw_i]),
                "confidence": round(float(confs[raw_i]), 4),
                "bbox": [round(bx1, 4), round(by1, 4), round(bx2, 4), round(by2, 4)],
                "area_ratio": round(max(0.0, (bx2 - bx1) * (by2 - by1)), 4),
            }
        )
    results.sort(key=lambda r: r["confidence"], reverse=True)
    return results


def load_onnx_manifest(onnx_dir: Path | str) -> dict[str, Any] | None:
    manifest_path = Path(onnx_dir) / "manifest.onnx.json"
    if not manifest_path.is_file():
        return None
    try:
        return json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception:
        return None


def resolve_release_temperature(release_dir: Path | str) -> float:
    """Resolve post-hoc calibration temperature T from release manifest or calibration benchmark report."""
    rel = Path(release_dir)
    manifest_path = rel / "manifest.json"
    if manifest_path.is_file():
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            cal = data.get("calibration")
            if isinstance(cal, dict) and cal.get("temperature"):
                return float(cal["temperature"])
        except Exception:
            pass
    bench_path = rel.parent.parent / "docs" / "benchmarks" / "calibration_report.json"
    if bench_path.is_file():
        try:
            cal = json.loads(bench_path.read_text(encoding="utf-8"))
            if cal.get("available") and cal.get("temperature"):
                return float(cal["temperature"])
        except Exception:
            pass
    return 1.0
