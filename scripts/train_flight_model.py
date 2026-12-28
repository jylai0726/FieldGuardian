"""Thin CLI forwarding script for flight suitability model training.

The canonical implementation lives in ``fieldguardian.app.flight_train``
and is exposed via ``uv run fg train flight``.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from fieldguardian.app.flight_train import (  # noqa: E402
    FEATURE_NAMES,
    GRADES,
    build_production_estimator,
    fetch_or_load_henan_weather_archive,
    generate_dataset,
    train_and_save,
)

__all__ = [
    "FEATURE_NAMES",
    "GRADES",
    "build_production_estimator",
    "fetch_or_load_henan_weather_archive",
    "generate_dataset",
    "train_and_save",
]

if __name__ == "__main__":
    path, rep = train_and_save(ROOT / "models" / "flight")
    print(
        f"Saved {path} | sklearn={rep['sklearn_version']} | real_weather={rep['real_weather_records']} "
        f"| test_acc={rep['test_accuracy']} | test_macro_f1={rep['test_macro_f1']}"
    )
