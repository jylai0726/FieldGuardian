"""Train and save the lightweight scikit-learn flight suitability classifier (A/B/C/D)."""
import json
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score
from sklearn.model_selection import StratifiedKFold, cross_val_score, train_test_split

FEATURE_NAMES = [
    'air_temp_c',
    'air_humidity_pct',
    'wind_speed_ms',
    'wind_gust_ms',
    'illuminance_lux',
    'soil_moisture_pct',
    'leaf_wetness_pct',
    'rainfall_mm',
    'next2h_max_wind',
    'next2h_max_gust',
    'next2h_total_rain',
    'visibility_m',
    'is_day',
    'mission_is_spray',
]

GRADES = ['A', 'B', 'C', 'D']


def _ground_truth_score(row, rng):
    (temp, hum, wind, gust, lux, soil, leaf_wet, rain,
     n2_wind, n2_gust, n2_rain, vis, is_day, is_spray) = row

    # Hard operational limits for flight vs spray
    if is_spray >= 0.5:
        hard_fail = (
            rain > 0.05 or n2_rain > 0.1 or wind > 4.8 or gust > 6.8
            or temp > 33.0 or temp < 8.0 or leaf_wet > 86.0 or vis < 2000.0
        )
    else:
        hard_fail = (
            rain > 0.15 or n2_rain > 0.3 or wind > 7.2 or gust > 10.2
            or is_day < 0.5 or lux < 800.0 or vis < 1500.0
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
    score -= (leaf_wet * 0.25 if is_spray >= 0.5 else max(0.0, leaf_wet - 55.0) * 0.15)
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

    # Add small realistic micro-turbulence/sensor noise
    score = float(np.clip(score + rng.normal(0.0, 2.2), 0.0, 100.0))
    if hard_fail or score < 50.0:
        return 'D'
    if score >= 82.0:
        return 'A'
    if score >= 67.0:
        return 'B'
    return 'C'


def generate_dataset(n_samples=6000, seed=20261208):
    rng = np.random.default_rng(seed)
    X = np.zeros((n_samples, len(FEATURE_NAMES)), dtype=np.float32)

    # Sample balanced regimes so A/B/C/D all have rich boundary coverage
    regimes = rng.choice(['calm', 'moderate', 'windy', 'rainy', 'night'], size=n_samples, p=[0.30, 0.28, 0.20, 0.14, 0.08])
    for i, reg in enumerate(regimes):
        is_spray = float(rng.choice([0, 1], p=[0.65, 0.35]))
        temp = rng.normal(22.0, 7.5)
        hum = np.clip(rng.normal(62.0, 18.0), 15, 100)
        soil = np.clip(rng.normal(38.0, 16.0), 5, 95)
        is_day = 0.0 if reg == 'night' else 1.0
        if reg == 'calm':
            wind = rng.uniform(0.3, 2.6)
            gust = wind + rng.uniform(0.4, 1.6)
            rain = 0.0
            n2_rain = 0.0
            lux = rng.uniform(20000, 75000)
            vis = rng.uniform(10000, 24000)
            leaf_wet = np.clip(rng.normal(22.0, 12.0), 0, 70)
        elif reg == 'moderate':
            wind = rng.uniform(2.0, 4.8)
            gust = wind + rng.uniform(0.8, 2.5)
            rain = 0.0
            n2_rain = float(rng.choice([0.0, rng.uniform(0.0, 0.25)], p=[0.8, 0.2]))
            lux = rng.uniform(9000, 45000)
            vis = rng.uniform(5000, 16000)
            leaf_wet = np.clip(rng.normal(42.0, 18.0), 5, 85)
        elif reg == 'windy':
            wind = rng.uniform(4.2, 9.5)
            gust = wind + rng.uniform(1.5, 4.5)
            rain = float(rng.choice([0.0, rng.uniform(0.0, 0.4)], p=[0.75, 0.25]))
            n2_rain = float(rng.choice([0.0, rng.uniform(0.0, 0.8)], p=[0.65, 0.35]))
            lux = rng.uniform(6000, 35000)
            vis = rng.uniform(3000, 12000)
            leaf_wet = np.clip(rng.normal(48.0, 20.0), 5, 90)
        elif reg == 'rainy':
            wind = rng.uniform(2.5, 10.5)
            gust = wind + rng.uniform(1.5, 5.0)
            rain = rng.uniform(0.2, 12.0)
            n2_rain = rain * rng.uniform(0.8, 2.2)
            hum = np.clip(rng.normal(90.0, 7.0), 72, 100)
            lux = rng.uniform(1000, 11000)
            vis = rng.uniform(500, 5000)
            leaf_wet = rng.uniform(75, 100)
        else:  # night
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
            np.clip(temp, -20, 48), hum, wind, gust, lux, soil, leaf_wet, rain,
            n2_wind, n2_gust, n2_rain, vis, is_day, is_spray,
        ]

    y = np.array([_ground_truth_score(row, rng) for row in X])
    return X, y


def train_and_save(output_dir):
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    X, y = generate_dataset()
    X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, stratify=y, random_state=42)

    clf = RandomForestClassifier(
        n_estimators=120,
        max_depth=14,
        min_samples_leaf=3,
        class_weight='balanced',
        random_state=42,
        n_jobs=-1,
    )
    cv = StratifiedKFold(n_splits=5, shuffle=True, random_state=42)
    cv_scores = cross_val_score(clf, X_train, y_train, cv=cv, scoring='f1_macro')

    clf.fit(X_train, y_train)
    preds = clf.predict(X_test)
    acc = float(accuracy_score(y_test, preds))
    macro_f1 = float(f1_score(y_test, preds, average='macro'))
    cm = confusion_matrix(y_test, preds, labels=GRADES).tolist()
    importances = {
        name: round(float(val), 4)
        for name, val in sorted(zip(FEATURE_NAMES, clf.feature_importances_), key=lambda kv: kv[1], reverse=True)
    }

    version = 'flight-rf-v2.0'
    artifact = {
        'model': clf,
        'feature_names': FEATURE_NAMES,
        'grades': list(clf.classes_),
        'version': version,
    }
    model_path = out / 'flight_suitability.joblib'
    joblib.dump(artifact, model_path, compress=3)

    report = {
        'status': 'trained',
        'model_version': version,
        'algorithm': 'RandomForestClassifier (120 trees, balanced)',
        'trained_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'dataset_samples': int(len(X)),
        'train_samples': int(len(X_train)),
        'test_samples': int(len(X_test)),
        'class_distribution': {g: int(np.sum(y == g)) for g in GRADES},
        'cv_5fold_macro_f1_mean': round(float(np.mean(cv_scores)), 4),
        'cv_5fold_macro_f1_std': round(float(np.std(cv_scores)), 4),
        'test_accuracy': round(acc, 4),
        'test_macro_f1': round(macro_f1, 4),
        'labels': GRADES,
        'confusion_matrix': cm,
        'feature_importances': importances,
        'note': '物理安全护栏与农田微气候边界联合生成的四级适飞分类模型，推理阶段始终由第一层硬安全护栏兜底。',
    }
    report_path = out / 'report.json'
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    return model_path, report


if __name__ == '__main__':
    root = Path(__file__).resolve().parent.parent
    path, rep = train_and_save(root / 'models' / 'flight')
    print(f"Saved {path} | test_acc={rep['test_accuracy']} | test_macro_f1={rep['test_macro_f1']}")
