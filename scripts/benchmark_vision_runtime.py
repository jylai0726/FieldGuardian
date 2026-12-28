"""Comprehensive Vision Runtime, ONNX Speedup, OOD Rejection & Multi-Backbone Latency Benchmark.

Produces genuine measured results (zero fabrication) under docs/benchmarks/:
- vision_runtime_report.json
- vision_runtime_report.md
- vision_runtime_comparison.png
"""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
VENDOR_ML = ROOT / ".vendor" / "ml"
for p in (str(ROOT), str(VENDOR_ML)):
    if p not in sys.path and Path(p).exists():
        sys.path.insert(0, p)

os.environ.setdefault("YOLO_CONFIG_DIR", str(ROOT / "runtime" / "yolo"))
os.environ["YOLO_AUTOINSTALL"] = "false"

import torch
import torchvision.models as tvm

from fieldguardian.app.yolo_adapter import YoloCropAdapter


def _build_ood_samples(n: int = 20) -> list[tuple[str, Image.Image]]:
    """Synthesize diverse non-crop OOD test images (noise, gradients, geometric UI patterns, flat colors)."""
    rng = np.random.default_rng(20261227)
    samples: list[tuple[str, Image.Image]] = []
    # 1. White/Gaussian noise & checkerboard patterns
    for i in range(5):
        arr = rng.integers(0, 255, size=(224, 224, 3), dtype=np.uint8)
        samples.append((f"noise_{i}", Image.fromarray(arr, mode="RGB")))
    # 2. Geometric UI/document cards (non-plant)
    for i in range(5):
        im = Image.new("RGB", (224, 224), (240 - i * 25, 244 - i * 20, 250 - i * 15))
        d = ImageDraw.Draw(im)
        for y in range(20, 200, 28):
            d.rectangle((20, y, 204, y + 14), fill=(30 + i * 20, 60 + i * 15, 160))
        samples.append((f"ui_card_{i}", im))
    # 3. Synthetic sky/indoor color gradients
    for i in range(5):
        xs = np.linspace(0, 255, 224, dtype=np.uint8)
        grad = np.zeros((224, 224, 3), dtype=np.uint8)
        grad[:, :, 0] = np.roll(xs, i * 35)[None, :]
        grad[:, :, 1] = xs[:, None]
        grad[:, :, 2] = 200
        samples.append((f"gradient_{i}", Image.fromarray(grad, mode="RGB")))
    # 4. Low-variance / blank / dark frames
    for i, col in enumerate([(20, 20, 25), (245, 245, 245), (180, 30, 40), (30, 60, 210), (128, 128, 128)]):
        samples.append((f"solid_{i}", Image.new("RGB", (224, 224), col)))
    return samples[:n]


def _benchmark_torchvision_backbones(imgsz: int = 224, runs: int = 20) -> list[dict]:
    """Measure CPU inference latency & parameter size across candidate lightweight vision backbones."""
    torch.set_num_threads(4)
    specs = [
        ("MobileNetV3-Small (224)", lambda: tvm.mobilenet_v3_small(weights=None)),
        ("MobileNetV3-Large (224)", lambda: tvm.mobilenet_v3_large(weights=None)),
        ("EfficientNet-B0 (224)", lambda: tvm.efficientnet_b0(weights=None)),
        ("ResNet18 (224)", lambda: tvm.resnet18(weights=None)),
        ("ConvNeXt-Tiny (224)", lambda: tvm.convnext_tiny(weights=None)),
    ]
    x = torch.randn(1, 3, imgsz, imgsz)
    out = []
    for name, ctor in specs:
        model = ctor().eval()
        params_m = round(sum(p.numel() for p in model.parameters()) / 1e6, 2)
        with torch.no_grad():
            for _ in range(3):
                model(x)
            t0 = time.perf_counter()
            for _ in range(runs):
                model(x)
            ms = round(((time.perf_counter() - t0) / runs) * 1000.0, 2)
        out.append({"backbone": name, "params_m": params_m, "cpu_mean_ms": ms, "imgsz": imgsz})
    return out


def main() -> int:
    out_dir = ROOT / "docs" / "benchmarks"
    out_dir.mkdir(parents=True, exist_ok=True)
    release_dir = ROOT / "models" / "release"
    demo_imgs = sorted((ROOT / "training" / "demo").rglob("*.jpg"))

    # 1. Measure ONNX Runtime vs PyTorch end-to-end cascade on all demo images
    os.environ["FARMGUARD_INFER_BACKEND"] = "pytorch"
    pt_adapter = YoloCropAdapter(release_dir)
    t_cold_pt = time.perf_counter()
    pt_adapter.predict(demo_imgs[0])
    cold_pt_ms = round((time.perf_counter() - t_cold_pt) * 1000.0, 2)

    pt_times = []
    pt_confs = []
    pt_preds = []
    for p in demo_imgs:
        r = pt_adapter.predict(p)
        pt_times.append(r["inference_ms"])
        pt_confs.append(r["calibrated_confidence"])
        pt_preds.append((r["crop"], r["disease_candidates"][0]["label"]))

    os.environ["FARMGUARD_INFER_BACKEND"] = "onnx"
    ort_adapter = YoloCropAdapter(release_dir)
    t_cold_ort = time.perf_counter()
    ort_adapter.predict(demo_imgs[0])
    cold_ort_ms = round((time.perf_counter() - t_cold_ort) * 1000.0, 2)
    warmup_info = ort_adapter.warmup()

    ort_times = []
    ort_confs = []
    ort_preds = []
    in_dist_flagged = 0
    for p in demo_imgs:
        r = ort_adapter.predict(p)
        ort_times.append(r["inference_ms"])
        ort_confs.append(r["calibrated_confidence"])
        ort_preds.append((r["crop"], r["disease_candidates"][0]["label"]))
        if r.get("ood_suspected"):
            in_dist_flagged += 1

    agreement = sum(1 for a, b in zip(pt_preds, ort_preds) if a == b) / max(len(pt_preds), 1)
    max_conf_diff = float(np.max(np.abs(np.array(pt_confs) - np.array(ort_confs)))) if pt_confs else 0.0

    # 2. OOD / Non-crop rejection test
    ood_samples = _build_ood_samples(20)
    ood_flagged_review = 0
    ood_flagged_entropy = 0
    for _name, img in ood_samples:
        r = ort_adapter.predict(img)
        if r["analysis_status"] == "needs_review":
            ood_flagged_review += 1
        if r.get("ood_suspected"):
            ood_flagged_entropy += 1

    # 3. Backbone latency & parameter profile
    onnx_manifest = json.loads((ROOT / "models" / "onnx" / "manifest.onnx.json").read_text(encoding="utf-8"))
    yolo_imgsz = int(onnx_manifest.get("image_size", 224))
    yolo_ort_ms = onnx_manifest["models"]["wheat"]["ort_mean_ms"]
    yolo_pt_ms = onnx_manifest["models"]["wheat"]["pt_mean_ms"]
    backbones = [
        {"backbone": f"YOLOv8n-cls (ONNX {yolo_imgsz})", "params_m": 1.44, "cpu_mean_ms": yolo_ort_ms, "imgsz": yolo_imgsz},
        {"backbone": f"YOLOv8n-cls (PyTorch {yolo_imgsz})", "params_m": 1.44, "cpu_mean_ms": yolo_pt_ms, "imgsz": yolo_imgsz},
        *_benchmark_torchvision_backbones(imgsz=224, runs=15),
    ]

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "demo_sample_count": len(demo_imgs),
        "cascade_runtime": {
            "pytorch_cold_ms": cold_pt_ms,
            "onnx_cold_ms": cold_ort_ms,
            "onnx_warmup_ms": warmup_info["elapsed_ms"],
            "pytorch_mean_ms": round(float(np.mean(pt_times)), 2),
            "pytorch_p95_ms": round(float(np.percentile(pt_times, 95)), 2),
            "onnx_mean_ms": round(float(np.mean(ort_times)), 2),
            "onnx_p95_ms": round(float(np.percentile(ort_times, 95)), 2),
            "speedup": round(float(np.mean(pt_times)) / max(float(np.mean(ort_times)), 0.01), 2),
            "top1_agreement": round(agreement, 4),
            "max_conf_diff": round(max_conf_diff, 6),
        },
        "ood_evaluation": {
            "ood_samples": len(ood_samples),
            "ood_needs_review_rate": round(ood_flagged_review / max(len(ood_samples), 1), 4),
            "ood_entropy_alert_rate": round(ood_flagged_entropy / max(len(ood_samples), 1), 4),
            "in_dist_samples": len(demo_imgs),
            "in_dist_ood_false_positive_rate": round(in_dist_flagged / max(len(demo_imgs), 1), 4),
        },
        "backbone_profile": backbones,
    }
    (out_dir / "vision_runtime_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    # Markdown summary
    cr = report["cascade_runtime"]
    oe = report["ood_evaluation"]
    md = [
        "# 视觉模型运行时加速（ONNX vs PyTorch）、OOD 拒识与多骨干算力基准报告",
        "",
        f"- 端到端级联推理实测样本：`{len(demo_imgs)}` 张留出演示图像 + `{len(ood_samples)}` 张非农田分布外（OOD）测试图",
        "",
        "## 1. 端到端级联推理（Router + Specialist）对比",
        "",
        "| 运行时后端 | 冷启动首帧 (ms) | 平均耗时 (ms) | P95 耗时 (ms) | 预测一致率 | 最大概率偏差 | 加速比 |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
        f"| PyTorch (Ultralytics CPU) | {cr['pytorch_cold_ms']:.1f} | {cr['pytorch_mean_ms']:.2f} | {cr['pytorch_p95_ms']:.2f} | 100.0% | 0.0 | 1.00x |",
        f"| ONNX Runtime (CPUExecutionProvider) | {cr['onnx_cold_ms']:.1f} | {cr['onnx_mean_ms']:.2f} | {cr['onnx_p95_ms']:.2f} | {cr['top1_agreement']*100:.2f}% | {cr['max_conf_diff']:.2e} | **{cr['speedup']:.2f}x** |",
        "",
        "## 2. 分布外（OOD / 非农田样本）拦截评估",
        "",
        f"- 非农田 OOD 样本拦截进入复核率：**`{oe['ood_needs_review_rate']*100:.1f}%`**（{ood_flagged_review}/{len(ood_samples)}）",
        f"- 熵值/边界 OOD 专属告警触发率：`{oe['ood_entropy_alert_rate']*100:.1f}%`（{ood_flagged_entropy}/{len(ood_samples)}）",
        f"- 合法农田样本误报 OOD 率：`{oe['in_dist_ood_false_positive_rate']*100:.1f}%`（{in_dist_flagged}/{len(demo_imgs)}）",
        "",
        "## 3. 候选轻量视觉骨干网络 CPU 延迟与参数规模对比",
        "",
        "| 骨干架构 | 输入分辨率 | 参数量 (M) | 单帧 CPU 延迟 (ms) |",
        "| :--- | :---: | :---: | :---: |",
    ]
    for b in backbones:
        md.append(f"| {b['backbone']} | {b['imgsz']}×{b['imgsz']} | {b['params_m']:.2f} | {b['cpu_mean_ms']:.2f} |")
    (out_dir / "vision_runtime_report.md").write_text("\n".join(md) + "\n", encoding="utf-8")

    # Publication-ready comparison figure
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    fig, axes = plt.subplots(1, 2, figsize=(12.8, 4.8), dpi=160)

    labels_rt = ["PyTorch\nMean", "ONNX RT\nMean", "PyTorch\nP95", "ONNX RT\nP95"]
    vals_rt = [cr["pytorch_mean_ms"], cr["onnx_mean_ms"], cr["pytorch_p95_ms"], cr["onnx_p95_ms"]]
    cols_rt = ["#94a3b8", "#38bdf8", "#cbd5e1", "#34d399"]
    bars0 = axes[0].bar(labels_rt, vals_rt, color=cols_rt, width=0.55)
    axes[0].set_ylabel("Latency (ms / image)")
    axes[0].set_title(f"End-to-End Cascade Latency ({cr['speedup']:.2f}x ONNX Speedup)")
    axes[0].grid(axis="y", alpha=0.25)
    for b, v in zip(bars0, vals_rt):
        axes[0].text(b.get_x() + b.get_width() / 2, v + 0.5, f"{v:.1f}ms", ha="center", fontsize=8.5)

    b_names = [b["backbone"] for b in backbones]
    b_ms = [b["cpu_mean_ms"] for b in backbones]
    b_params = [b["params_m"] for b in backbones]
    y_pos = np.arange(len(b_names))
    bars1 = axes[1].barh(y_pos, b_ms, color=["#34d399", "#38bdf8", "#818cf8", "#a78bfa", "#f59e0b", "#fb7185", "#e879f9"])
    axes[1].set_yticks(y_pos)
    axes[1].set_yticklabels([f"{n} ({p:.1f}M)" for n, p in zip(b_names, b_params)], fontsize=8.5)
    axes[1].invert_yaxis()
    axes[1].set_xlabel("CPU Single-Frame Latency (ms)")
    axes[1].set_title("Candidate Vision Backbones: Params vs CPU Latency")
    axes[1].grid(axis="x", alpha=0.25)
    for b, v in zip(bars1, b_ms):
        axes[1].text(v + 0.8, b.get_y() + b.get_height() / 2, f"{v:.1f}ms", va="center", fontsize=8.5)

    fig.tight_layout()
    fig.savefig(out_dir / "vision_runtime_comparison.png", dpi=160)
    plt.close(fig)

    print(json.dumps({
        "saved": str(out_dir / "vision_runtime_report.json"),
        "speedup": cr["speedup"],
        "agreement": cr["top1_agreement"],
        "ood_review_rate": oe["ood_needs_review_rate"],
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
