"""Generate post-hoc Temperature Scaling calibration report & thesis charts from released 460-sample evaluation."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fieldguardian.app.explainability import compute_pipeline_calibration  # noqa: E402


def main() -> int:
    pipeline_path = ROOT / "models" / "release" / "pipeline.json"
    out_dir = ROOT / "docs" / "benchmarks"
    out_dir.mkdir(parents=True, exist_ok=True)

    cal = compute_pipeline_calibration(pipeline_path)
    if not cal.get("available"):
        raise SystemExit(f"Calibration unavailable: {cal}")

    (out_dir / "calibration_report.json").write_text(json.dumps(cal, ensure_ascii=False, indent=2), encoding="utf-8")

    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False

    # 1. Reliability Diagram (Before vs After Temperature Scaling)
    bins = [b for b in cal["bins"] if b["count"] > 0]
    raw_c = [b["raw_conf"] for b in bins]
    cal_c = [b["cal_conf"] for b in bins]
    accs = [b["accuracy"] for b in bins]

    fig, ax = plt.subplots(figsize=(6.4, 5.2), dpi=160)
    ax.plot([0, 1], [0, 1], "--", color="#94a3b8", label="Perfect Calibration")
    ax.plot(raw_c, accs, "o-", color="#f472b6", linewidth=2, label=f"Raw Scores (ECE={cal['ece_before']:.4f})")
    ax.plot(cal_c, accs, "s-", color="#22d3ee", linewidth=2, label=f"Temp-Scaled T={cal['temperature']} (ECE={cal['ece_after']:.4f})")
    ax.set_xlim(0, 1.02)
    ax.set_ylim(0, 1.02)
    ax.set_xlabel("Predicted Confidence")
    ax.set_ylabel("Empirical Accuracy")
    ax.set_title(f"YOLOv8 Cascade Reliability Diagram (N={cal['samples']})")
    ax.grid(alpha=0.25)
    ax.legend(loc="lower right", fontsize=9)
    fig.tight_layout()
    fig.savefig(out_dir / "reliability_diagram.png", dpi=160)
    plt.close(fig)

    # 2. Per-Class F1 Horizontal Bar Chart
    raw_pipe = json.loads(pipeline_path.read_text(encoding="utf-8"))
    per_class = sorted(raw_pipe.get("per_class") or [], key=lambda x: x["f1"])
    if per_class:
        labels = [item["label"] for item in per_class]
        f1s = [item["f1"] * 100 for item in per_class]
        fig2, ax2 = plt.subplots(figsize=(8.8, 6.8), dpi=160)
        colors_bar = ["#34d399" if v >= 80 else "#38bdf8" if v >= 70 else "#fbbf24" for v in f1s]
        bars = ax2.barh(labels, f1s, color=colors_bar)
        ax2.set_xlim(0, 108)
        ax2.set_xlabel("F1 Score (%)")
        ax2.set_title(f"Per-Class Disease Recognition F1 (Macro-F1={cal['macro_f1']*100:.2f}%, Top-1={cal['top1']*100:.2f}%)")
        ax2.grid(axis="x", alpha=0.25)
        for b, v in zip(bars, f1s):
            ax2.text(v + 1.0, b.get_y() + b.get_height() / 2, f"{v:.1f}%", va="center", fontsize=8)
        fig2.tight_layout()
        fig2.savefig(out_dir / "per_class_f1.png", dpi=160)
        plt.close(fig2)

    print(json.dumps({k: cal[k] for k in ("samples", "top1", "macro_f1", "temperature", "ece_before", "ece_after", "brier_before", "brier_after")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
