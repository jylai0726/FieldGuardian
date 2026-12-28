"""Thin CLI forwarder for flight suitability training (`uv run fg train flight`)."""

from __future__ import annotations

import sys

from fieldguardian.app.flight_train import (
    FEATURE_NAMES,
    GRADES,
    build_production_estimator,
    fetch_or_load_henan_weather_archive,
    generate_dataset,
    train_and_save,
)
from fieldguardian.cli.app import cli

__all__ = [
    "FEATURE_NAMES",
    "GRADES",
    "build_production_estimator",
    "fetch_or_load_henan_weather_archive",
    "generate_dataset",
    "train_and_save",
]

if __name__ == "__main__":
    cli.main(["train", "flight", *sys.argv[1:]])
