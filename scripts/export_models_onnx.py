"""Export released Ultralytics YOLOv8 .pt weights to safe, portable ONNX format with parity & speedup benchmark.

Usage:
    python scripts/export_models_onnx.py               # Export router + wheat + corn + soybean to models/onnx/
    python scripts/export_models_onnx.py --check       # Verify ONNX dependencies and release manifest only
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
VENDOR_ML = ROOT / ".vendor" / "ml"
for p in (str(ROOT), str(VENDOR_ML)):
    if p not in sys.path and Path(p).exists():
        sys.path.insert(0, p)

os.environ.setdefault("YOLO_CONFIG_DIR", str(ROOT / "runtime" / "yolo"))
os.environ["YOLO_AUTOINSTALL"] = "false"
os.environ["WANDB_DISABLED"] = "true"


def _pick_sample_image(key: str) -> Path | None:
    demo_root = ROOT / "training" / "demo"
    if key in ("wheat", "corn", "soybean") and (demo_root / key).is_dir():
        found = sorted((demo_root / key).rglob("*.jpg"))
        if found:
            return found[0]
    found = sorted(demo_root.rglob("*.jpg"))
    return found[0] if found else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export FieldGuardian YOLO weights to ONNX with parity benchmark")
    parser.add_argument("--check", action="store_true", help="Check onnx/onnxruntime availability and release weights")
    parser.add_argument("--out-dir", default=str(ROOT / "models" / "onnx"), help="Output directory for .onnx weights")
    parser.add_argument("--bench-runs", type=int, default=20, help="Latency benchmark iterations per model")
    args = parser.parse_args(argv)

    manifest_path = ROOT / "models" / "release" / "manifest.json"
    if not manifest_path.is_file():
        print("Release manifest not found:", manifest_path)
        return 1
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    status = {
        "onnx_installed": importlib.util.find_spec("onnx") is not None,
        "onnxruntime_installed": importlib.util.find_spec("onnxruntime") is not None,
        "release_models": list(manifest.get("models", {}).keys()),
    }
    if args.check:
        print(json.dumps(status, ensure_ascii=False, indent=2))
        return 0

    if not status["onnx_installed"] or not status["onnxruntime_installed"]:
        print("Missing 'onnx' or 'onnxruntime'. Install via: pip install onnx onnxruntime")
        return 2

    import torch
    from ultralytics import YOLO, settings

    from fieldguardian.app.onnx_engine import predict_classify_onnx, resolve_release_temperature

    settings.update({"sync": False, "wandb": False, "tensorboard": False, "mlflow": False, "comet": False})
    torch.set_num_threads(4)

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    global_imgsz = int(manifest.get("image_size", 224))
    temperature = resolve_release_temperature(ROOT / "models" / "release")
    exported: dict[str, dict] = {}

    for key, spec in manifest["models"].items():
        pt_path = ROOT / "models" / "release" / spec["weights"]
        imgsz = int(spec.get("image_size", global_imgsz))
        model = YOLO(str(pt_path), task="classify")
        nn_model = model.model.float().eval().fuse()
        dest = out_dir / f"{key}.onnx"

        dummy = torch.zeros(1, 3, imgsz, imgsz, dtype=torch.float32)
        torch.onnx.export(
            nn_model,
            dummy,
            str(dest),
            opset_version=13,
            input_names=["images"],
            output_names=["output0"],
            dynamic_axes={"images": {0: "batch"}, "output0": {0: "batch"}},
            dynamo=False,
        )
        sha = hashlib.sha256(dest.read_bytes()).hexdigest()

        # Verify numerical parity and measure CPU latency (PyTorch vs ONNX Runtime)
        sample_img = _pick_sample_image(key)
        max_diff = None
        pt_ms = None
        ort_ms = None
        speedup = None
        if sample_img is not None:
            pil = Image.open(sample_img).convert("RGB")
            # Warmup both
            pt_r = model.predict(pil, imgsz=imgsz, device="cpu", verbose=False)[0]
            pt_probs = pt_r.probs.data.cpu().numpy()
            ort_probs, _ = predict_classify_onnx(dest, pil, imgsz, expected_sha256=sha, temperature=1.0)
            max_diff = float(np.max(np.abs(pt_probs - ort_probs)))

            n_runs = max(3, int(args.bench_runs))
            t0 = time.perf_counter()
            for _ in range(n_runs):
                model.predict(pil, imgsz=imgsz, device="cpu", verbose=False)
            pt_ms = round(((time.perf_counter() - t0) / n_runs) * 1000.0, 2)

            t1 = time.perf_counter()
            for _ in range(n_runs):
                predict_classify_onnx(dest, pil, imgsz, expected_sha256=sha, temperature=1.0)
            ort_ms = round(((time.perf_counter() - t1) / n_runs) * 1000.0, 2)
            speedup = round(pt_ms / max(ort_ms, 0.01), 2)

        idx_names = {str(i): str(name) for i, name in model.names.items()}
        exported[key] = {
            "file": dest.name,
            "sha256": sha,
            "size_bytes": dest.stat().st_size,
            "image_size": imgsz,
            "idx_names": idx_names,
            "names": spec.get("names", {}),
            "max_prob_diff": max_diff,
            "pt_mean_ms": pt_ms,
            "ort_mean_ms": ort_ms,
            "speedup": speedup,
        }
        print(
            f"Exported {key} -> {dest.name} ({dest.stat().st_size // 1024} KB, imgsz={imgsz}, "
            f"max_diff={max_diff:.2e}, PT={pt_ms}ms vs ORT={ort_ms}ms, {speedup}x)"
        )

    onnx_manifest = {
        "schema_version": 1,
        "release": manifest.get("release"),
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "image_size": global_imgsz,
        "temperature": temperature,
        "models": exported,
    }
    (out_dir / "manifest.onnx.json").write_text(
        json.dumps(onnx_manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"Wrote {out_dir / 'manifest.onnx.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
