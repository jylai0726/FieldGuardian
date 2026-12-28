"""Versioned, lazy, CPU-only classifier cascade using trusted local ONNX / PyTorch weights.

Features:
- Prefers pure ONNX Runtime (zero PyTorch cold-start) when exported models/onnx/manifest.onnx.json is present.
- Transparently falls back to PyTorch Ultralytics YOLO weights (and keeps lazy PyTorch loader for Grad-CAM).
- Supports in-memory PIL.Image / OpenCV ndarray inputs with zero disk I/O.
- Online post-hoc Temperature Scaling probability calibration + Shannon-entropy OOD rejection.
"""

import hashlib
import json
import os
import sys
import threading
import time
from pathlib import Path

from PIL import Image, ImageStat

from fieldguardian.app.catalog import CROPS
from fieldguardian.app.onnx_engine import (
    apply_temperature_scaling,
    coerce_rgb_pil,
    compute_ood_metrics,
    load_onnx_manifest,
    onnx_runtime_available,
    predict_classify_onnx,
    preferred_inference_backend,
    resolve_release_temperature,
)


def load_report(directory):
    path = Path(directory) / "manifest.json"
    if not path.is_file():
        return None
    result = json.loads(path.read_text(encoding="utf-8"))
    if result.get("schema_version") != 1 or set(result.get("models", {})) != {"router", *CROPS}:
        raise ValueError("模型发布清单不完整")
    onnx_dir = Path(directory).resolve().parent / "onnx"
    onnx_manifest = load_onnx_manifest(onnx_dir) or {}
    onnx_models = onnx_manifest.get("models") or {}
    for key, model in result["models"].items():
        expected = set(CROPS) if key == "router" else set(CROPS[key]["labels"])
        actual = (
            set(model.get("names", {})) if key == "router" else set(model.get("names", {}).values())
        )
        if actual != expected:
            raise ValueError("模型标签与系统字典不一致")
        name = model.get("weights", "")
        if Path(name).name != name or not name.endswith(".pt"):
            raise ValueError("无效权重路径")
        has_pt = (Path(directory) / name).is_file()
        onnx_file = onnx_models.get(key, {}).get("file", f"{key}.onnx")
        has_onnx = (onnx_dir / onnx_file).is_file() and onnx_runtime_available()
        if not has_pt and not has_onnx:
            raise ValueError("缺少模型权重")
    return result


class YoloCropAdapter:
    def __init__(self, directory, onnx_directory=None):
        self.directory = Path(directory).resolve()
        self.report = load_report(self.directory)
        if self.report is None:
            raise ValueError("模型尚未发布")
        self.review_threshold = float(self.report["review_threshold"])
        self.temperature = resolve_release_temperature(self.directory)
        self.onnx_dir = (
            Path(onnx_directory).resolve()
            if onnx_directory
            else (self.directory.parent / "onnx").resolve()
        )
        self._onnx_manifest = load_onnx_manifest(self.onnx_dir)
        self._models = {}
        self._lock = threading.RLock()
        self._warmed_up = False
        self._last_backend = (
            "onnx_runtime" if self._can_use_onnx("router") else "pytorch_ultralytics"
        )

    def _can_use_onnx(self, key: str) -> bool:
        pref = preferred_inference_backend()
        if pref == "pytorch" or not onnx_runtime_available():
            return False
        if not self._onnx_manifest:
            return False
        spec = self._onnx_manifest.get("models", {}).get(key)
        if not spec:
            return False
        return (self.onnx_dir / spec["file"]).is_file()

    def _load(self, key):
        """Lazy PyTorch Ultralytics loader (used as fallback and by PyTorch Grad-CAM)."""
        if key not in self._models:
            spec = self.report["models"][key]
            path = self.directory / spec["weights"]
            if hashlib.sha256(path.read_bytes()).hexdigest() != spec["sha256"]:
                raise ValueError("模型权重摘要不匹配")
            from fieldguardian.common.paths import resolve_resource_root, runtime_cache_dir

            root = resolve_resource_root()
            vendor = root / ".vendor/ml"
            if vendor.is_dir() and str(vendor) not in sys.path:
                sys.path.insert(0, str(vendor))
            os.environ.setdefault("YOLO_CONFIG_DIR", str(runtime_cache_dir() / "yolo"))
            os.environ["YOLO_AUTOINSTALL"] = "false"
            from ultralytics import YOLO, settings

            settings.update(
                {
                    "sync": False,
                    "wandb": False,
                    "tensorboard": False,
                    "mlflow": False,
                    "comet": False,
                }
            )
            import torch

            torch.set_num_threads(4)
            model = YOLO(str(path), task="classify")
            if set(model.names.values()) != set(spec["names"]):
                raise ValueError("权重内置标签与发布清单不一致")
            self._models[key] = model
        return self._models[key]

    def _infer_single(self, key: str, image: Image.Image):
        """Run single model (router or specialist) via ONNX Runtime or PyTorch fallback.

        Returns (idx_to_key, raw_probs_list, cal_probs_list, backend_name).
        """
        if self._can_use_onnx(key):
            ospec = self._onnx_manifest["models"][key]
            imgsz = int(ospec.get("image_size", self.report["image_size"]))
            raw_arr, cal_arr = predict_classify_onnx(
                self.onnx_dir / ospec["file"],
                image,
                imgsz,
                expected_sha256=ospec.get("sha256"),
                temperature=self.temperature,
            )
            idx_names = {int(i): name for i, name in ospec["idx_names"].items()}
            self._last_backend = "onnx_runtime"
            return idx_names, raw_arr.tolist(), cal_arr.tolist(), "onnx_runtime"

        with self._lock:
            model = self._load(key)
            imgsz = int(self.report["models"][key].get("image_size", self.report["image_size"]))
            r = model.predict(image, imgsz=imgsz, device="cpu", verbose=False)[0]
            raw_scores = r.probs.data.cpu().numpy()
            idx_names = {int(i): name for i, name in model.names.items()}
        cal_scores = apply_temperature_scaling(raw_scores, temperature=self.temperature)
        self._last_backend = "pytorch_ultralytics"
        return idx_names, raw_scores.tolist(), cal_scores.tolist(), "pytorch_ultralytics"

    def warmup(self, keys=("router", "wheat", "corn")) -> dict:
        """Pre-warm ONNX/PyTorch sessions with a tiny blank image so first-frame latency stays <30ms."""
        begin = time.perf_counter()
        blank = Image.new("RGB", (128, 128), (60, 120, 60))
        loaded = []
        backends = set()
        for key in keys:
            if key in self.report["models"]:
                _, _, _, backend = self._infer_single(key, blank)
                loaded.append(key)
                backends.add(backend)
        self._warmed_up = True
        return {
            "done": True,
            "models": loaded,
            "backends": sorted(backends),
            "elapsed_ms": round((time.perf_counter() - begin) * 1000.0, 2),
        }

    def runtime_status(self) -> dict:
        return {
            "release": self.report.get("release"),
            "image_size": int(self.report.get("image_size", 128)),
            "active_backend": self._last_backend,
            "onnx_available": all(self._can_use_onnx(k) for k in self.report["models"]),
            "temperature": self.temperature,
            "calibration_active": abs(self.temperature - 1.0) > 1e-4,
            "review_threshold": self.review_threshold,
            "warmed_up": self._warmed_up,
        }

    def predict(self, image_source, crop_hint=None, selected_crop=None):
        begin = time.perf_counter()
        image = coerce_rgb_pil(image_source)
        low_quality = (
            min(image.size) < 96 or sum(ImageStat.Stat(image.resize((64, 64))).stddev) < 12
        )

        router_names, _router_raw, router_cal, backend_r = self._infer_single("router", image)
        top_router_idx = max(range(len(router_cal)), key=lambda i: router_cal[i])
        visual_crop = router_names[top_router_idx]
        crop = selected_crop if selected_crop in self.report["models"] else visual_crop
        crop_idx = next((i for i, name in router_names.items() if name == crop), top_router_idx)
        crop_confidence = float(router_cal[crop_idx])
        router_ood = compute_ood_metrics(
            router_cal, review_threshold=self.review_threshold, is_router=True
        )

        spec_names, spec_raw, spec_cal, backend_s = self._infer_single(crop, image)
        top = sorted(range(len(spec_cal)), key=lambda i: spec_cal[i], reverse=True)[:3]
        candidates = [
            dict(
                label=self.report["models"][crop]["names"][spec_names[i]],
                confidence=round(float(spec_cal[i]), 4),
                raw_confidence=round(float(spec_raw[i]), 4),
            )
            for i in top
        ]
        spec_ood = compute_ood_metrics(
            spec_cal, review_threshold=self.review_threshold, is_router=False
        )
        ood_suspected = bool(router_ood["ood_suspected"] or spec_ood["ood_suspected"])

        reasons = []
        if low_quality:
            reasons.append("图片尺寸或内容变化不足，请补拍清晰作物近景")
        if crop_hint and crop_hint != crop:
            reasons.append("识别作物与登记作物不一致")
        if router_ood["ood_reason"] and not selected_crop:
            reasons.append(router_ood["ood_reason"])
        elif spec_ood["ood_reason"]:
            reasons.append(spec_ood["ood_reason"])
        if crop_confidence < self.review_threshold:
            reasons.append("作物分数低于验证集复核阈值")
        if candidates[0]["confidence"] < self.review_threshold:
            reasons.append("病害分数低于验证集复核阈值")
        if len(top) > 1 and spec_cal[top[0]] - spec_cal[top[1]] < 0.10:
            reasons.append("前两类病害分数接近")

        cal_active = abs(self.temperature - 1.0) > 1e-4
        score_note = (
            f"已启用验证集温度缩放概率校准（T={self.temperature}），分数用于阈值复核，不直接表示病情严重程度"
            if cal_active
            else "模型分数未经概率校准，不表示病情严重程度"
        )
        active_backend = backend_s if backend_s == backend_r else f"{backend_r}+{backend_s}"

        return dict(
            analysis_status="needs_review" if reasons else "completed",
            crop=crop,
            confidence=round(crop_confidence, 4),
            crop_confidence=round(crop_confidence, 4),
            disease_confidence=candidates[0]["confidence"],
            raw_confidence=candidates[0]["raw_confidence"],
            calibrated_confidence=candidates[0]["confidence"],
            temperature=self.temperature,
            inference_backend=active_backend,
            normalized_entropy=spec_ood["normalized_entropy"],
            router_entropy=router_ood["normalized_entropy"],
            ood_suspected=ood_suspected,
            disease_candidates=candidates,
            model_version=self.report["release"] + ":" + crop,
            model_family="YOLOv8n-cls",
            inference_ms=round((time.perf_counter() - begin) * 1000, 2),
            review_reasons=reasons,
            image_quality="needs_review" if low_quality else "unchecked",
            score_note=score_note,
            model_scope="独立去重留出集验证，支持温度校准与分布外告警；跨地域航拍仍需农艺师复核",
        )

    def probe(self, image_source):
        image = coerce_rgb_pil(image_source)
        router_names, _, router_cal, _ = self._infer_single("router", image)
        return {name: round(float(router_cal[i]), 4) for i, name in router_names.items()}
