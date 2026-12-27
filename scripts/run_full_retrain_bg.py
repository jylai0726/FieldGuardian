"""Detached background orchestrator for full imgsz=224 2-stage retraining + ONNX + calibration + YOLOv8n-det plugin.

Writes live progress to training/logs/retrain_bg.log and final status to training/logs/retrain_bg.done.json.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TZ = timezone(timedelta(hours=8))
LOG_FILE = ROOT / "training" / "logs" / "retrain_bg.log"
DONE_FILE = ROOT / "training" / "logs" / "retrain_bg.done.json"
SOURCE_DIR = Path(r"D:\deepseek harness D盘工作区\农田卫士\data")


def log(msg: str) -> None:
    stamp = datetime.now(TZ).strftime("%H:%M:%S")
    line = f"[{stamp}] {msg}"
    print(line, flush=True)
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    with LOG_FILE.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def run_step(title: str, cmd: list[str]) -> float:
    log(f"=== START: {title} ===")
    log("CMD: " + " ".join(cmd))
    t0 = time.perf_counter()
    env = dict(os.environ)
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["YOLO_AUTOINSTALL"] = "false"
    proc = subprocess.Popen(
        cmd,
        cwd=str(ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    assert proc.stdout is not None
    for line in proc.stdout:
        txt = line.rstrip()
        if txt:
            log(f"  | {txt}")
    rc = proc.wait()
    elapsed = round(time.perf_counter() - t0, 1)
    if rc != 0:
        raise RuntimeError(f"Step '{title}' failed with exit code {rc} after {elapsed}s")
    log(f"=== DONE: {title} ({elapsed}s) ===")
    return elapsed


def main() -> int:
    if DONE_FILE.exists():
        DONE_FILE.unlink()
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    LOG_FILE.write_text("", encoding="utf-8")
    started = datetime.now(TZ).isoformat(timespec="seconds")
    timings: dict[str, float] = {}

    try:
        py = sys.executable

        # 0. Backup existing v1 release weights for safe comparison & rollback
        backup_dir = ROOT / "training" / "release_v1_backup"
        if not backup_dir.exists():
            shutil.copytree(ROOT / "models" / "release", backup_dir)
            log(f"Backed up v1 release weights to {backup_dir}")

        # 1. Parallel extract expanded pHash-deduplicated dataset (up to 300/class -> ~5,700 images)
        timings["prepare_dataset"] = run_step(
            "Prepare deduplicated 300-per-class dataset",
            [
                py, str(ROOT / "scripts" / "prepare_training.py"),
                "--source", str(SOURCE_DIR),
                "--catalog", str(ROOT / "datasets" / "metadata" / "catalog.sqlite3"),
                "--per-class", "300",
            ],
        )

        # 2. Two-stage imgsz=224 unfreezing training for all 4 classifiers (router, wheat, corn, soybean)
        timings["train_cls_224"] = run_step(
            "Train 4 YOLOv8n-cls models (imgsz=224, Stage1 freeze=9 x4 + Stage2 freeze=0 x14)",
            [
                py, str(ROOT / "scripts" / "train_models.py"),
                "--imgsz", "224",
                "--stage1-epochs", "4",
                "--stage2-epochs", "14",
                "--batch", "32",
                "--device", "cpu",
                "--force",
            ],
        )

        # 3. Export upgraded 224x224 ONNX models
        timings["export_onnx_initial"] = run_step(
            "Export 224x224 ONNX weights",
            [py, str(ROOT / "scripts" / "export_models_onnx.py"), "--bench-runs", "20"],
        )

        # 4. Run full held-out cascade evaluation (pipeline.json) on ~850 test images
        timings["evaluate_pipeline"] = run_step(
            "Evaluate upgraded 224x224 router+specialist cascade on held-out test set",
            [py, str(ROOT / "scripts" / "evaluate_pipeline.py")],
        )

        # 5. Re-fit Temperature Scaling calibration & regenerate thesis charts
        timings["calibration_charts"] = run_step(
            "Re-fit Temperature Scaling & regenerate reliability + per-class F1 charts",
            [py, str(ROOT / "scripts" / "evaluate_calibration_and_thesis_charts.py")],
        )

        # 6. Write newly fitted calibration temperature into manifest.json & re-sync manifest.onnx.json
        cal = json.loads((ROOT / "docs" / "benchmarks" / "calibration_report.json").read_text(encoding="utf-8"))
        mp = ROOT / "models" / "release" / "manifest.json"
        m = json.loads(mp.read_text(encoding="utf-8"))
        m["calibration"] = {
            "method": "temperature_scaling",
            "temperature": cal["temperature"],
            "ece_before": cal["ece_before"],
            "ece_after": cal["ece_after"],
            "brier_before": cal["brier_before"],
            "brier_after": cal["brier_after"],
            "samples": cal["samples"],
        }
        mp.write_text(json.dumps(m, ensure_ascii=False, indent=2), encoding="utf-8")
        log(f"Updated manifest.json calibration: T={cal['temperature']} ECE {cal['ece_before']}->{cal['ece_after']}")

        timings["export_onnx_final"] = run_step(
            "Re-sync ONNX manifest with new temperature",
            [py, str(ROOT / "scripts" / "export_models_onnx.py"), "--bench-runs", "20"],
        )

        # 7. Run vision runtime + OOD + multi-backbone benchmark
        timings["vision_runtime_bench"] = run_step(
            "Benchmark 224x224 ONNX vs PyTorch runtime & OOD rejection",
            [py, str(ROOT / "scripts" / "benchmark_vision_runtime.py")],
        )

        # 8. Train real weakly-supervised YOLOv8n-det lesion detection plugin & export ONNX into models/registry/
        # Build a balanced 180-image diseased wheat subset (excluding healthy class c08) for fast, clean lesion detection
        det_src = ROOT / "training" / "lesion_det_src"
        if det_src.exists():
            shutil.rmtree(det_src)
        det_src.mkdir(parents=True, exist_ok=True)
        wheat_train = ROOT / "training" / "datasets" / "wheat" / "train"
        picked = 0
        for cls_dir in sorted(wheat_train.iterdir()):
            if not cls_dir.is_dir() or cls_dir.name == "c08":  # skip healthy
                continue
            for img in sorted(cls_dir.glob("*.jpg"))[:22]:
                shutil.copy2(img, det_src / f"{cls_dir.name}_{img.name}")
                picked += 1
        log(f"Prepared {picked} diseased wheat images for YOLOv8n-det lesion plugin training")

        base_det = ROOT / "models" / "pretrained" / "yolov8n.pt"
        timings["train_lesion_det"] = run_step(
            "Train & register YOLOv8n-det ONNX lesion plugin (wheat_lesion_det_v1)",
            [
                py, str(ROOT / "scripts" / "train_lesion_detector.py"),
                "--bootstrap-from", str(det_src),
                "--plugin-id", "wheat_lesion_det_v1",
                "--crop", "wheat",
                "--epochs", "12",
                "--imgsz", "320",
                "--base-weights", str(base_det),
            ],
        )

        # Cleanup temporary lesion training scratch dirs
        for tmp_d in (det_src, ROOT / "training" / "lesion_det_pseudo"):
            if tmp_d.exists():
                shutil.rmtree(tmp_d, ignore_errors=True)

        summary = {
            "ok": True,
            "started_at": started,
            "finished_at": datetime.now(TZ).isoformat(timespec="seconds"),
            "timings": timings,
            "pipeline_top1": cal.get("top1"),
            "pipeline_macro_f1": cal.get("macro_f1"),
            "crop_accuracy": cal.get("crop_accuracy"),
            "samples": cal.get("samples"),
            "temperature": cal.get("temperature"),
            "ece_before": cal.get("ece_before"),
            "ece_after": cal.get("ece_after"),
            "det_plugin_exists": (ROOT / "models" / "registry" / "wheat_lesion_det_v1" / "wheat_lesion_det_v1.onnx").is_file(),
        }
        DONE_FILE.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        log("ALL RETRAINING & PLUGIN TASKS COMPLETED SUCCESSFULLY!")
        return 0
    except Exception as exc:
        tb = traceback.format_exc()
        log(f"ERROR: {exc}\n{tb}")
        DONE_FILE.write_text(
            json.dumps({"ok": False, "error": str(exc), "traceback": tb}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
