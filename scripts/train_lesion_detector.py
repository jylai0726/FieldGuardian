"""YOLOv8-det Lesion Detection Plugin Trainer, Pseudo-Label Bootstrapper & ONNX Exporter.

Supports two workflows:
1. Supervised training from human-annotated YOLO detection dataset (`--data dataset.yaml`).
2. Weakly-supervised pseudo-label bootstrap (`--bootstrap-from training/demo/wheat`) to generate
   a working `models/registry/<plugin_id>/` YOLOv8n-det plugin + ONNX export for end-to-end
   detection pipeline benchmarking (transparently tagged as weakly-supervised until replaced by
   human-annotated boxes).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENDOR_ML = ROOT / ".vendor" / "ml"
for p in (str(ROOT), str(VENDOR_ML)):
    if p not in sys.path and Path(p).exists():
        sys.path.insert(0, p)

os.environ.setdefault("YOLO_CONFIG_DIR", str(ROOT / "runtime" / "yolo"))
os.environ["YOLO_AUTOINSTALL"] = "false"
os.environ["WANDB_DISABLED"] = "true"

from fieldguardian.app.severity import analyze_lesions_from_image


def bootstrap_pseudo_dataset(src_dir: Path, out_dir: Path, class_name: str = "叶部病斑") -> Path:
    """Extract normalized lesion bounding boxes into standard YOLO detect layout for pipeline prototyping."""
    if out_dir.exists():
        shutil.rmtree(out_dir)
    for split in ("train", "val"):
        (out_dir / "images" / split).mkdir(parents=True, exist_ok=True)
        (out_dir / "labels" / split).mkdir(parents=True, exist_ok=True)

    imgs = sorted(p for p in src_dir.rglob("*.jpg") if p.is_file())
    if len(imgs) < 4:
        raise RuntimeError(f"Not enough images under {src_dir}")

    kept = 0
    for idx, img_path in enumerate(imgs):
        sev = analyze_lesions_from_image(img_path, class_name, 0.8)
        dets = [d for d in sev.get("detections", []) if d.get("note") != "整图分类弱病斑提示区域"]
        if not dets:
            continue
        split = "val" if idx % 5 == 0 else "train"
        stem = f"sample_{kept:04d}"
        shutil.copy2(img_path, out_dir / "images" / split / f"{stem}.jpg")
        lines = []
        for d in dets[:10]:
            x1, y1, x2, y2 = d["bbox"]
            cx = max(0.0, min(1.0, (x1 + x2) / 2.0))
            cy = max(0.0, min(1.0, (y1 + y2) / 2.0))
            bw = max(0.005, min(1.0, x2 - x1))
            bh = max(0.005, min(1.0, y2 - y1))
            lines.append(f"0 {cx:.6f} {cy:.6f} {bw:.6f} {bh:.6f}")
        (out_dir / "labels" / split / f"{stem}.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
        kept += 1

    yaml_path = out_dir / "dataset.yaml"
    yaml_path.write_text(
        f"path: {out_dir.as_posix()}\ntrain: images/train\nval: images/val\nnames:\n  0: lesion\n",
        encoding="utf-8",
    )
    return yaml_path


def write_plugin_manifest(plugin_dir: Path, *, plugin_id: str, name: str, crop: str,
                          weights_file: str, imgsz: int, runtime: str, metrics: dict) -> Path:
    meta = {
        "model_id": plugin_id,
        "name": name,
        "version": "1.0.0",
        "task_type": "detect",
        "target_type": "disease",
        "runtime": runtime,
        "weights": weights_file,
        "image_size": imgsz,
        "applicable_crops": [crop],
        "applicable_months": list(range(1, 13)),
        "climate_profile": {"desc": "基于 YOLOv8-det 的叶部病斑目标检测插件"},
        "labels": {"0": "叶部病斑"},
        "review_threshold": 0.45,
        "metrics": metrics,
        "enabled": 1,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    meta_path = plugin_dir / "plugin.json"
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return meta_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Train and register a YOLOv8-det lesion plugin")
    parser.add_argument("--data", type=Path, help="Path to human-annotated YOLO detection dataset.yaml")
    parser.add_argument("--bootstrap-from", type=Path, help="Generate weakly-supervised pseudo-label dataset from folder")
    parser.add_argument("--plugin-id", default="wheat_lesion_det_v1")
    parser.add_argument("--crop", default="wheat")
    parser.add_argument("--epochs", type=int, default=15)
    parser.add_argument("--imgsz", type=int, default=320)
    parser.add_argument("--base-weights", default="yolov8n.pt")
    parser.add_argument("--dry-bootstrap", action="store_true", help="Only build pseudo-label YOLO dataset and verify format")
    args = parser.parse_args(argv)

    if args.bootstrap_from:
        out_ds = ROOT / "training" / "lesion_det_pseudo"
        yaml_path = bootstrap_pseudo_dataset(args.bootstrap_from.resolve(), out_ds)
        n_train = len(list((out_ds / "images" / "train").glob("*.jpg")))
        n_val = len(list((out_ds / "images" / "val").glob("*.jpg")))
        print(json.dumps({"bootstrapped": True, "yaml": str(yaml_path), "train": n_train, "val": n_val}, ensure_ascii=False))
        if args.dry_bootstrap:
            return 0
        data_yaml = yaml_path
    elif args.data:
        data_yaml = args.data.resolve()
    else:
        parser.error("Provide --data <dataset.yaml> or --bootstrap-from <image_folder>")
        return 2

    import torch
    from ultralytics import YOLO, settings

    settings.update({"sync": False, "wandb": False, "tensorboard": False, "mlflow": False, "comet": False})
    device = "0" if torch.cuda.is_available() else "cpu"
    if device == "cpu":
        torch.set_num_threads(min(12, os.cpu_count() or 8))
    model = YOLO(args.base_weights)
    model.train(
        data=str(data_yaml),
        epochs=args.epochs,
        imgsz=args.imgsz,
        batch=16,
        device=device,
        workers=0,
        project=str(ROOT / "training" / "runs"),
        name=args.plugin_id,
        exist_ok=True,
        amp=(device != "cpu"),
        verbose=False,
    )
    best_pt = Path(model.trainer.best)
    plugin_dir = ROOT / "models" / "registry" / args.plugin_id
    plugin_dir.mkdir(parents=True, exist_ok=True)

    # Export safe ONNX weight for zero-PyTorch plugin execution
    trained = YOLO(str(best_pt), task="detect")
    nn_m = trained.model.float().eval().fuse()
    onnx_dest = plugin_dir / f"{args.plugin_id}.onnx"
    torch.onnx.export(
        nn_m,
        torch.zeros(1, 3, args.imgsz, args.imgsz),
        str(onnx_dest),
        opset_version=13,
        input_names=["images"],
        output_names=["output0"],
        dynamic_axes={"images": {0: "batch"}, "output0": {0: "batch"}},
        dynamo=False,
    )
    sha = hashlib.sha256(onnx_dest.read_bytes()).hexdigest()
    write_plugin_manifest(
        plugin_dir,
        plugin_id=args.plugin_id,
        name="小麦叶部病斑目标检测插件 (YOLOv8n-det ONNX · 弱监督原型)" if args.bootstrap_from else "叶部病斑目标检测插件 (YOLOv8n-det ONNX)",
        crop=args.crop,
        weights_file=onnx_dest.name,
        imgsz=args.imgsz,
        runtime="onnx_runtime",
        metrics={"sha256": sha, "imgsz": args.imgsz, "epochs": args.epochs, "weakly_supervised": bool(args.bootstrap_from)},
    )
    print(f"Registered detection plugin at {plugin_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
