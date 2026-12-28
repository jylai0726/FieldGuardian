"""Thin wrapper: delegates to fieldguardian.app.agent_benchmark (prefer `uv run fg agent eval`)."""

from __future__ import annotations

import json
from pathlib import Path

from fieldguardian.app.agent_benchmark import run_benchmark

ROOT = Path(__file__).resolve().parents[1]

if __name__ == "__main__":
    rep = run_benchmark(ROOT / "docs" / "benchmarks")
    print(json.dumps({k: v for k, v in rep.items() if k != "cases"}, ensure_ascii=False, indent=2))
    raise SystemExit(0 if rep["passed_cases"] == rep["total_cases"] else 1)
