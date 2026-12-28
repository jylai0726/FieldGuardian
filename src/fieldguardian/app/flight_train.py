"""Flight suitability ensemble training pipeline (v3.0: HGB + MLP Soft-Voting Ensemble).

Migrated into ``fieldguardian.app`` so training, evaluation, and CLI orchestration
share the ODPlatform ``start_run`` / ``perf.timer`` / ``write_json`` contract.
"""

from __future__ import annotations

import hashlib
import json
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import sklearn
from sklearn.ensemble import HistGradientBoostingClassifier, VotingClassifier
from sklearn.inspection import permutation_importance
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score
from sklearn.model_selection import StratifiedKFold, cross_val_score, train_test_split
from sklearn.neural_network import MLPClassifier
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from fieldguardian.common.fileio import atomic_write_via, write_json
from fieldguardian.common.perf import timer
from fieldguardian.common.run import current_run

FEATURE_NAMES = [
    "air_temp_c",
    "air_humidity_pct",
    "wind_speed_ms",
    "wind_gust_ms",
    "illuminance_lux",
    "soil_moisture_pct",
    "leaf_wetness_pct",
    "rainfall_mm",
    "next2h_max_wind",
    "next2h_max_gust",
    "next2h_total_rain",
    "visibility_m",
    "is_day",
    "mission_is_spray",
]

GRADES = ["A", "B", "C", "D"]
MODEL_VERSION = "flight-hgb-mlp-v3.0"


def _ground_truth_score(row, rng):
    (
        temp,
        hum,
        wind,
        gust,
        lux,
        _soil,
        leaf_wet,
        rain,
        n2_wind,
        n2_gust,
        n2_rain,
        vis,
        is_day,
        is_spray,
    ) = row

    if is_spray >= 0.5:
        hard_fail = (
            rain > 0.05
            or n2_rain > 0.1
            or wind > 4.8
            or gust > 6.8
            or temp > 33.0
            or temp < 8.0
            or leaf_wet > 86.0
            or vis < 2000.0
        )
    else:
        hard_fail = (
            rain > 0.15
            or n2_rain > 0.3
            or wind > 7.2
            or gust > 10.2
            or is_day < 0.5
            or lux < 800.0
            or vis < 1500.0
        )

    wind_ref = 3.5 if is_spray >= 0.5 else 5.5
    gust_ref = 5.2 if is_spray >= 0.5 else 8.0
    score = 100.0
    score -= max(0.0, (wind - 1.2) / wind_ref) * 28.0
    score -= max(0.0, (gust - 2.0) / gust_ref) * 18.0
    score -= max(0.0, (n2_wind - 1.8) / wind_ref) * 12.0
    score -= max(0.0, (n2_gust - 3.0) / gust_ref) * 8.0
    score -= max(0.0, abs(temp - 22.0) - 6.0) * 1.6
    score -= max(0.0, hum - 75.0) * 0.45
    score -= leaf_wet * 0.25 if is_spray >= 0.5 else max(0.0, leaf_wet - 55.0) * 0.15
    score -= rain * 25.0 + n2_rain * 18.0
    if is_spray < 0.5:
        if lux < 8000:
            score -= (8000 - lux) / 8000 * 22.0
        elif lux > 95000:
            score -= (lux - 95000) / 80000 * 8.0
    if vis < 5000:
        score -= (5000 - vis) / 5000 * 14.0
    if is_day < 0.5:
        score -= 35.0

    score = float(np.clip(score + rng.normal(0.0, 2.2), 0.0, 100.0))
    if hard_fail or score < 50.0:
        return "D"
    if score >= 82.0:
        return "A"
    if score >= 67.0:
        return "B"
    return "C"


def fetch_or_load_henan_weather_archive(
    cache_dir: Path | None = None, *, allow_network: bool = True
) -> list[dict[str, Any]] | None:
    """Load cached real Henan hourly meteorological archive (or optionally fetch from Open-Meteo)."""
    cache_path = (cache_dir / "henan_weather_archive.json") if cache_dir else None
    if cache_path and cache_path.is_file():
        try:
            data = json.loads(cache_path.read_text(encoding="utf-8"))
            if isinstance(data, list) and len(data) >= 200:
                return data
        except Exception:
            pass

    if not allow_network:
        return None

    url = (
        "https://archive-api.open-meteo.com/v1/archive"
        "?latitude=34.75&longitude=113.65&start_date=2025-03-01&end_date=2025-10-31"
        "&hourly=temperature_2m,relative_humidity_2m,precipitation,wind_speed_10m,wind_gusts_10m,"
        "shortwave_radiation,soil_moisture_0_to_7cm"
        "&wind_speed_unit=ms&timezone=Asia%2FShanghai"
    )
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "FieldGuardian-Research/3.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
        hourly = raw.get("hourly") or {}
        temps = hourly.get("temperature_2m") or []
        hums = hourly.get("relative_humidity_2m") or []
        rains = hourly.get("precipitation") or []
        winds = hourly.get("wind_speed_10m") or []
        gusts = hourly.get("wind_gusts_10m") or []
        rads = hourly.get("shortwave_radiation") or []
        soils = hourly.get("soil_moisture_0_to_7cm") or []
        times = hourly.get("time") or []
        rows: list[dict[str, Any]] = []
        n = min(
            len(temps),
            len(hums),
            len(rains),
            len(winds),
            len(gusts),
            len(rads),
            len(soils),
            len(times),
        )
        for i in range(n - 2):
            if any(v is None for v in (temps[i], hums[i], rains[i], winds[i], gusts[i], rads[i])):
                continue
            rad = float(rads[i])
            lux = max(0.0, rad * 115.0)
            hour = int(str(times[i])[11:13]) if len(str(times[i])) >= 13 else 12
            is_day = 1.0 if (6 <= hour <= 19 and rad > 10.0) else 0.0
            n2_w = max(float(winds[i]), float(winds[i + 1] or 0.0), float(winds[i + 2] or 0.0))
            n2_g = max(float(gusts[i]), float(gusts[i + 1] or 0.0), float(gusts[i + 2] or 0.0))
            n2_r = float(rains[i + 1] or 0.0) + float(rains[i + 2] or 0.0)
            hum = float(hums[i])
            rain = float(rains[i])
            soil_pct = float(soils[i] * 100.0) if soils[i] is not None else 35.0
            leaf_wet = min(100.0, max(0.0, (hum - 45.0) * 1.15 + rain * 18.0))
            vis = 18000.0 if rain <= 0.05 and hum < 85 else (3500.0 if rain > 1.5 else 8500.0)
            rows.append(
                {
                    "temp": float(temps[i]),
                    "hum": hum,
                    "wind": float(winds[i]),
                    "gust": max(float(winds[i]), float(gusts[i])),
                    "lux": lux,
                    "soil": soil_pct,
                    "leaf_wet": leaf_wet,
                    "rain": rain,
                    "n2_wind": n2_w,
                    "n2_gust": max(n2_w, n2_g),
                    "n2_rain": n2_r,
                    "vis": vis,
                    "is_day": is_day,
                }
            )
        if cache_path and len(rows) >= 200:
            write_json(cache_path, rows)
        return rows if len(rows) >= 200 else None
    except Exception:
        return None


def generate_dataset(
    n_samples: int = 8000,
    seed: int = 20261208,
    weather_archive: list[dict[str, Any]] | None = None,
):
    rng = np.random.default_rng(seed)
    X = np.zeros((n_samples, len(FEATURE_NAMES)), dtype=np.float32)

    real_quota = int(n_samples * 0.45) if weather_archive else 0
    for i in range(real_quota):
        rec = weather_archive[int(rng.integers(0, len(weather_archive)))]
        is_spray = float(rng.choice([0, 1], p=[0.65, 0.35]))
        X[i] = [
            np.clip(rec["temp"] + rng.normal(0, 0.4), -20, 48),
            np.clip(rec["hum"] + rng.normal(0, 1.5), 10, 100),
            max(0.0, rec["wind"] + rng.normal(0, 0.15)),
            max(0.0, rec["gust"] + rng.normal(0, 0.25)),
            max(0.0, rec["lux"] * rng.uniform(0.92, 1.08)),
            np.clip(rec["soil"], 5, 95),
            np.clip(rec["leaf_wet"] + rng.normal(0, 3.0), 0, 100),
            max(0.0, rec["rain"]),
            max(0.0, rec["n2_wind"]),
            max(0.0, rec["n2_gust"]),
            max(0.0, rec["n2_rain"]),
            np.clip(rec["vis"] * rng.uniform(0.85, 1.15), 400, 25000),
            rec["is_day"],
            is_spray,
        ]

    rem = n_samples - real_quota
    regimes = rng.choice(
        ["calm", "moderate", "windy", "rainy", "night"],
        size=rem,
        p=[0.30, 0.28, 0.20, 0.14, 0.08],
    )
    for offset, reg in enumerate(regimes):
        i = real_quota + offset
        is_spray = float(rng.choice([0, 1], p=[0.65, 0.35]))
        temp = rng.normal(22.0, 7.5)
        hum = np.clip(rng.normal(62.0, 18.0), 15, 100)
        soil = np.clip(rng.normal(38.0, 16.0), 5, 95)
        is_day = 0.0 if reg == "night" else 1.0
        if reg == "calm":
            wind = rng.uniform(0.3, 2.6)
            gust = wind + rng.uniform(0.4, 1.6)
            rain = 0.0
            n2_rain = 0.0
            lux = rng.uniform(20000, 75000)
            vis = rng.uniform(10000, 24000)
            leaf_wet = np.clip(rng.normal(22.0, 12.0), 0, 70)
        elif reg == "moderate":
            wind = rng.uniform(2.0, 4.8)
            gust = wind + rng.uniform(0.8, 2.5)
            rain = 0.0
            n2_rain = float(rng.choice([0.0, rng.uniform(0.0, 0.25)], p=[0.8, 0.2]))
            lux = rng.uniform(9000, 45000)
            vis = rng.uniform(5000, 16000)
            leaf_wet = np.clip(rng.normal(42.0, 18.0), 5, 85)
        elif reg == "windy":
            wind = rng.uniform(4.2, 9.5)
            gust = wind + rng.uniform(1.5, 4.5)
            rain = float(rng.choice([0.0, rng.uniform(0.0, 0.4)], p=[0.75, 0.25]))
            n2_rain = float(rng.choice([0.0, rng.uniform(0.0, 0.8)], p=[0.65, 0.35]))
            lux = rng.uniform(6000, 35000)
            vis = rng.uniform(3000, 12000)
            leaf_wet = np.clip(rng.normal(48.0, 20.0), 5, 90)
        elif reg == "rainy":
            wind = rng.uniform(2.5, 10.5)
            gust = wind + rng.uniform(1.5, 5.0)
            rain = rng.uniform(0.2, 12.0)
            n2_rain = rain * rng.uniform(0.8, 2.2)
            hum = np.clip(rng.normal(90.0, 7.0), 72, 100)
            lux = rng.uniform(1000, 11000)
            vis = rng.uniform(500, 5000)
            leaf_wet = rng.uniform(75, 100)
        else:
            wind = rng.uniform(0.5, 4.0)
            gust = wind + rng.uniform(0.5, 2.0)
            rain = 0.0
            n2_rain = 0.0
            lux = rng.uniform(0, 300)
            vis = rng.uniform(2000, 10000)
            leaf_wet = rng.uniform(35, 85)

        n2_wind = max(0.0, wind + rng.normal(0.2, 0.6))
        n2_gust = max(n2_wind, gust + rng.normal(0.3, 0.9))
        X[i] = [
            np.clip(temp, -20, 48),
            hum,
            wind,
            gust,
            lux,
            soil,
            leaf_wet,
            rain,
            n2_wind,
            n2_gust,
            n2_rain,
            vis,
            is_day,
            is_spray,
        ]

    y = np.array([_ground_truth_score(row, rng) for row in X])
    return X, y


def build_production_estimator() -> VotingClassifier:
    hgb = HistGradientBoostingClassifier(
        max_depth=8,
        learning_rate=0.07,
        max_iter=220,
        l2_regularization=0.1,
        random_state=42,
    )
    mlp = make_pipeline(
        StandardScaler(),
        MLPClassifier(
            hidden_layer_sizes=(96, 48), max_iter=260, early_stopping=True, random_state=42
        ),
    )
    return VotingClassifier(
        estimators=[("hgb", hgb), ("mlp", mlp)],
        voting="soft",
        weights=[0.55, 0.45],
    )


MIN_SAMPLES = 200
MAX_SAMPLES = 200_000
MAX_SEED = 2**32 - 1
MIN_CV_FOLDS = 2
MAX_CV_FOLDS = 10
MIN_PERM_REPEATS = 1
MAX_PERM_REPEATS = 20


def validate_train_params(
    *,
    n_samples: int,
    seed: int,
    cv_folds: int = 5,
    perm_repeats: int = 5,
) -> None:
    """Validate training hyperparameters with user-friendly Chinese ConfigError messages."""
    from fieldguardian.common.errors import ConfigError

    if (
        isinstance(n_samples, bool)
        or not isinstance(n_samples, int)
        or not (MIN_SAMPLES <= n_samples <= MAX_SAMPLES)
    ):
        raise ConfigError(
            f"训练样本数 --samples={n_samples} 超出有效范围（需为 {MIN_SAMPLES} 至 {MAX_SAMPLES} 之间的整数）",
            hint=f"四分类分层交叉验证至少需要 {MIN_SAMPLES} 条样本（生产推荐 8000 条，快速冒烟推荐 300~1000 条）。",
        )
    if isinstance(seed, bool) or not isinstance(seed, int) or not (0 <= seed <= MAX_SEED):
        raise ConfigError(
            f"随机种子 --seed={seed} 超出有效范围（需为 0 至 {MAX_SEED} 之间的非负整数）",
            hint="请传入非负整数，例如默认种子 20261208。",
        )
    if (
        isinstance(cv_folds, bool)
        or not isinstance(cv_folds, int)
        or not (MIN_CV_FOLDS <= cv_folds <= MAX_CV_FOLDS)
    ):
        raise ConfigError(
            f"交叉验证折数 cv_folds={cv_folds} 超出有效范围（需为 {MIN_CV_FOLDS} 至 {MAX_CV_FOLDS} 之间的整数）",
            hint="常用折数为 5 折交叉验证。",
        )
    if (
        isinstance(perm_repeats, bool)
        or not isinstance(perm_repeats, int)
        or not (MIN_PERM_REPEATS <= perm_repeats <= MAX_PERM_REPEATS)
    ):
        raise ConfigError(
            f"特征重要度置换次数 perm_repeats={perm_repeats} 超出有效范围（需为 {MIN_PERM_REPEATS} 至 {MAX_PERM_REPEATS} 之间的整数）",
            hint="默认值为 5 次，数值过大将明显延长评估耗时。",
        )


def train_and_save(
    output_dir: str | Path,
    *,
    use_real_weather: bool = True,
    allow_network: bool = True,
    n_samples: int = 8000,
    seed: int = 20261208,
    cv_folds: int = 5,
    perm_repeats: int = 5,
) -> tuple[Path, dict[str, Any]]:
    """Train, cross-validate, evaluate, and export the flight suitability ensemble with full run traceability."""
    validate_train_params(
        n_samples=n_samples,
        seed=seed,
        cv_folds=cv_folds,
        perm_repeats=perm_repeats,
    )
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    run = current_run()

    with timer("load_weather_and_generate_dataset"):
        archive = (
            fetch_or_load_henan_weather_archive(out, allow_network=allow_network)
            if use_real_weather
            else None
        )
        X, y = generate_dataset(n_samples=n_samples, seed=seed, weather_archive=archive)
        X_train, X_test, y_train, y_test = train_test_split(
            X, y, test_size=0.2, stratify=y, random_state=42
        )

    if run is not None:
        run.add_input("sklearn", sklearn.__version__)
        run.add_input("weather_archive_rows", str(len(archive) if archive else 0))

    clf = build_production_estimator()
    with timer("cross_validation"):
        cv = StratifiedKFold(n_splits=cv_folds, shuffle=True, random_state=42)
        cv_scores = cross_val_score(clf, X_train, y_train, cv=cv, scoring="f1_macro", n_jobs=1)

    with timer("fit_and_evaluate"):
        clf.fit(X_train, y_train)
        preds = clf.predict(X_test)
        acc = float(accuracy_score(y_test, preds))
        macro_f1 = float(f1_score(y_test, preds, average="macro"))
        cm = confusion_matrix(y_test, preds, labels=GRADES).tolist()

    with timer("permutation_importance"):
        perm = permutation_importance(
            clf,
            X_test,
            y_test,
            n_repeats=perm_repeats,
            random_state=42,
            scoring="f1_macro",
            n_jobs=1,
        )
        raw_imp = np.maximum(perm.importances_mean, 0.0)
        imp_sum = float(np.sum(raw_imp)) or 1.0
        importances = {
            name: round(float(val / imp_sum), 4)
            for name, val in sorted(
                zip(FEATURE_NAMES, raw_imp, strict=False), key=lambda kv: kv[1], reverse=True
            )
        }

    with timer("export_artifact"):
        artifact = {
            "model": clf,
            "feature_names": FEATURE_NAMES,
            "grades": list(clf.classes_),
            "version": MODEL_VERSION,
            "sklearn_version": sklearn.__version__,
        }
        model_path = out / "flight_suitability.joblib"
        atomic_write_via(model_path, lambda tmp: joblib.dump(artifact, tmp, compress=3))
        weights_sha256 = hashlib.sha256(model_path.read_bytes()).hexdigest()

        source_note = (
            f"融合 Open-Meteo 河南主产区实测逐小时气象记录（{len(archive)} 条，占比 45%）与极端边界场景样本（占比 55%）"
            if archive
            else "农田四季微气候与极端气象边界分层采样（离线模式）"
        )
        report: dict[str, Any] = {
            "status": "trained",
            "model_version": MODEL_VERSION,
            "sklearn_version": sklearn.__version__,
            "weights_sha256": weights_sha256,
            "algorithm": "Soft-Voting Ensemble (HistGradientBoosting + MLP 96-48)",
            "trained_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "dataset_samples": len(X),
            "train_samples": len(X_train),
            "test_samples": len(X_test),
            "real_weather_records": len(archive) if archive else 0,
            "class_distribution": {g: int(np.sum(y == g)) for g in GRADES},
            "cv_5fold_macro_f1_mean": round(float(np.mean(cv_scores)), 4),
            "cv_5fold_macro_f1_std": round(float(np.std(cv_scores)), 4),
            "test_accuracy": round(acc, 4),
            "test_macro_f1": round(macro_f1, 4),
            "labels": GRADES,
            "confusion_matrix": cm,
            "feature_importances": importances,
            "note": f"{source_note}；推理阶段始终由第一层硬安全护栏兜底。",
        }
        write_json(out / "report.json", report)

    if run is not None:
        run.summary.update(
            model_version=MODEL_VERSION,
            sklearn_version=sklearn.__version__,
            weights_sha256=weights_sha256[:16],
            test_accuracy=report["test_accuracy"],
            test_macro_f1=report["test_macro_f1"],
            cv_macro_f1=report["cv_5fold_macro_f1_mean"],
            real_weather_records=report["real_weather_records"],
            output_dir=str(out),
        )
        write_json(run.path("flight_report.json"), report)

    return model_path, report
