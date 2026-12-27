"""Reproducible 5-Algorithm Comparison & Feature-Group Ablation for Flight Suitability ML."""
from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, f1_score
from sklearn.model_selection import StratifiedKFold, cross_val_score, train_test_split
from sklearn.neural_network import MLPClassifier
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.tree import DecisionTreeClassifier

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.train_flight_model import (  # noqa: E402
    FEATURE_NAMES,
    GRADES,
    build_production_estimator,
    fetch_or_load_henan_weather_archive,
    generate_dataset,
)


def _eval_model(name: str, estimator, X_train, y_train, X_test, y_test, cv) -> dict:
    t0 = time.perf_counter()
    cv_scores = cross_val_score(estimator, X_train, y_train, cv=cv, scoring="f1_macro", n_jobs=1)
    estimator.fit(X_train, y_train)
    train_s = round(time.perf_counter() - t0, 3)

    # Measure single-sample inference latency over 200 samples
    sample = X_test[:1]
    t1 = time.perf_counter()
    for _ in range(200):
        estimator.predict_proba(sample)
    infer_ms = round(((time.perf_counter() - t1) / 200.0) * 1000.0, 3)

    preds = estimator.predict(X_test)
    return {
        "model": name,
        "cv_macro_f1_mean": round(float(cv_scores.mean()), 4),
        "cv_macro_f1_std": round(float(cv_scores.std()), 4),
        "test_accuracy": round(float(accuracy_score(y_test, preds)), 4),
        "test_macro_f1": round(float(f1_score(y_test, preds, average="macro")), 4),
        "train_seconds": train_s,
        "single_infer_ms": infer_ms,
    }


def main() -> int:
    out_dir = ROOT / "docs" / "benchmarks"
    out_dir.mkdir(parents=True, exist_ok=True)

    archive = fetch_or_load_henan_weather_archive(ROOT / "models" / "flight")
    X, y = generate_dataset(n_samples=8000, seed=20261208, weather_archive=archive)
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.20, random_state=42, stratify=y
    )
    cv = StratifiedKFold(n_splits=5, shuffle=True, random_state=42)

    candidates = [
        ("LogisticRegression (Linear)", make_pipeline(StandardScaler(), LogisticRegression(max_iter=600, random_state=42))),
        ("DecisionTree (Depth=12)", DecisionTreeClassifier(max_depth=12, min_samples_leaf=4, class_weight="balanced", random_state=42)),
        ("RandomForest (v2.0 120T)", RandomForestClassifier(n_estimators=120, max_depth=14, min_samples_leaf=2, class_weight="balanced", random_state=42, n_jobs=1)),
        ("HistGradientBoosting (GBDT)", HistGradientBoostingClassifier(max_depth=8, learning_rate=0.07, max_iter=220, l2_regularization=0.1, random_state=42)),
        ("MLPClassifier (96-48 Neural)", make_pipeline(StandardScaler(), MLPClassifier(hidden_layer_sizes=(96, 48), max_iter=260, early_stopping=True, random_state=42))),
        ("HGB+MLP Ensemble (v3.0 Prod)", build_production_estimator()),
    ]
    model_results = [_eval_model(name, est, X_train, y_train, X_test, y_test, cv) for name, est in candidates]

    # Feature-group ablation on the production HistGradientBoosting backbone
    idx = {f: i for i, f in enumerate(FEATURE_NAMES)}
    ablation_groups = [
        ("Full 14 Features (Sensors + Forecast + Mission)", list(range(len(FEATURE_NAMES)))),
        ("w/o 2h Forecast (11 Features)", [idx[f] for f in FEATURE_NAMES if not f.startswith("next2h_")]),
        ("w/o Canopy Microclimate (11 Features)", [idx[f] for f in FEATURE_NAMES if f not in ("illuminance_lux", "soil_moisture_pct", "leaf_wetness_pct")]),
        ("Wind & Rain Only Baseline (6 Features)", [idx[f] for f in ("wind_speed_ms", "wind_gust_ms", "rainfall_mm", "next2h_max_wind", "next2h_total_rain", "mission_is_spray")]),
    ]
    ablation_results = []
    for label, cols in ablation_groups:
        est = HistGradientBoostingClassifier(max_depth=8, learning_rate=0.07, max_iter=220, l2_regularization=0.1, random_state=42)
        res = _eval_model(label, est, X_train[:, cols], y_train, X_test[:, cols], y_test, cv)
        res["feature_count"] = len(cols)
        ablation_results.append(res)

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "dataset_samples": int(len(y)),
        "train_samples": int(len(y_train)),
        "test_samples": int(len(y_test)),
        "grades": GRADES,
        "model_comparison": model_results,
        "feature_ablation": ablation_results,
    }
    (out_dir / "flight_ablation_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    # Write Markdown table ready for thesis Chapter 4/5
    lines = [
        "# 适飞评估模型六算法横向对比与特征消融实验报告",
        "",
        f"- 样本总量：`{len(y)}`（训练 `{len(y_train)}` / 独立测试 `{len(y_test)}`，5 折分层交叉验证）",
        "",
        "## 1. 六算法性能对比",
        "",
        "| 算法模型 | 5折 CV Macro-F1 | 测试集准确率 | 测试集 Macro-F1 | 单次推理耗时 (ms) | 训练耗时 (s) |",
        "| :--- | :---: | :---: | :---: | :---: | :---: |",
    ]
    for r in model_results:
        lines.append(
            f"| {r['model']} | {r['cv_macro_f1_mean']:.4f} ± {r['cv_macro_f1_std']:.4f} | "
            f"{r['test_accuracy']*100:.2f}% | {r['test_macro_f1']:.4f} | {r['single_infer_ms']:.3f} | {r['train_seconds']:.2f} |"
        )
    lines += [
        "",
        "## 2. 特征组消融实验（HistGradientBoosting 基线）",
        "",
        "| 特征配置 | 特征数 | 5折 CV Macro-F1 | 测试集准确率 | 测试集 Macro-F1 |",
        "| :--- | :---: | :---: | :---: | :---: |",
    ]
    for r in ablation_results:
        lines.append(
            f"| {r['model']} | {r['feature_count']} | {r['cv_macro_f1_mean']:.4f} ± {r['cv_macro_f1_std']:.4f} | "
            f"{r['test_accuracy']*100:.2f}% | {r['test_macro_f1']:.4f} |"
        )
    (out_dir / "flight_ablation_table.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    # Render clean publication-grade comparison figure
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    fig, axes = plt.subplots(1, 2, figsize=(12.5, 4.8), dpi=160)

    names = [r["model"].split(" (")[0] for r in model_results]
    accs = [r["test_accuracy"] * 100 for r in model_results]
    f1s = [r["test_macro_f1"] * 100 for r in model_results]
    x = np.arange(len(names))
    w = 0.35
    axes[0].bar(x - w / 2, accs, w, label="Test Accuracy (%)", color="#38bdf8")
    axes[0].bar(x + w / 2, f1s, w, label="Test Macro-F1 (%)", color="#818cf8")
    axes[0].set_xticks(x)
    axes[0].set_xticklabels(names, rotation=20, ha="right", fontsize=9)
    axes[0].set_ylim(60, 100)
    axes[0].set_ylabel("Score (%)")
    axes[0].set_title("6-Model Flight Suitability Comparison")
    axes[0].grid(axis="y", alpha=0.25)
    axes[0].legend(fontsize=8.5)

    ab_names = ["Full (14)", "w/o 2h Forecast", "w/o Microclimate", "Wind+Rain (6)"]
    ab_f1 = [r["test_macro_f1"] * 100 for r in ablation_results]
    bars = axes[1].barh(ab_names, ab_f1, color=["#34d399", "#38bdf8", "#fbbf24", "#f472b6"])
    axes[1].invert_yaxis()
    axes[1].set_xlim(60, 100)
    axes[1].set_xlabel("Test Macro-F1 (%)")
    axes[1].set_title("Feature-Group Ablation Study (HistGradientBoosting)")
    axes[1].grid(axis="x", alpha=0.25)
    for b, val in zip(bars, ab_f1):
        axes[1].text(val + 0.5, b.get_y() + b.get_height() / 2, f"{val:.2f}%", va="center", fontsize=8.5)

    fig.tight_layout()
    fig.savefig(out_dir / "flight_model_comparison.png", dpi=160)
    plt.close(fig)

    print(json.dumps({"saved": str(out_dir / "flight_ablation_report.json"), "models": len(model_results), "ablations": len(ablation_results)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
