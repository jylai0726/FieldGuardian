"""Export released Ultralytics YOLOv8 .pt weights to safe, portable ONNX format with SHA-256 manifest.

Usage:
    python scripts/export_models_onnx.py               # Export router + wheat + corn + soybean to models/onnx/
    python scripts/export_models_onnx.py --check       # Verify ONNX dependencies and release manifest only
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENDOR_ML = ROOT / ".vendor" / "ml"
for p in (str(ROOT), str(VENDOR_ML)):
    if p not in sys.path and Path(p).exists():
        sys.path.insert(0, p)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export FieldGuardian YOLO weights to ONNX")
    parser.add_argument("--check", action="store_true", help="Check onnx/onnxruntime availability and release weights")
    parser.add_argument("--out-dir", default=str(ROOT / "models" / "onnx"), help="Output directory for .onnx weights")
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

    if not status["onnx_installed"]:
        print("Missing 'onnx' package. Install first via: pip install onnx onnxruntime")
        return 2

    from ultralytics import YOLO

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    imgsz = int(manifest.get("image_size", 224))
    exported = {}
    for key, spec in manifest["models"].items():
        pt_path = ROOT / "models" / "release" / spec["weights"]
        model = YOLO(str(pt_path), task="classify")
        onnx_tmp = Path(model.export(format="onnx", imgsz=imgsz, simplify=False, opset=12))
        dest = out_dir / f"{key}.onnx"
        dest.write_bytes(onnx_tmp.read_bytes())
        if onnx_tmp != dest:
            onnx_tmp.unlink(missing_ok=True)
        sha = hashlib.sha256(dest.read_bytes()).hexdigest()
        exported[key] = {"file": dest.name, "sha256": sha, "size_bytes": dest.stat().st_size}
        print(f"Exported {key} -> {dest} ({dest.stat().st_size} bytes)")

    (out_dir / "manifest.onnx.json").write_text(
        json.dumps({"schema_version": 1, "image_size": imgsz, "models": exported}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
