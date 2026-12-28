"""Non-mutating checks before a local demonstration."""
from pathlib import Path
import hashlib
import importlib.util
import json
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
checks = []
for module in [
    "click",
    "yaml",
    "flask",
    "waitress",
    "reportlab",
    "pystray",
    "PIL",
    "onnxruntime",
    "sklearn",
    "scipy",
    "joblib",
    "cv2",
    "webview",
]:
    checks.append({"item": "dependency " + module, "ok": importlib.util.find_spec(module) is not None})
checks.append(
    {
        "item": "workspace marker and fieldguardian package",
        "ok": (ROOT / "fg-workspace.yaml").is_file()
        and (ROOT / "src/fieldguardian/app/desktop_entry.py").is_file()
        and (ROOT / "src/fieldguardian/app/frame_source/__init__.py").is_file(),
    }
)
checks.append({"item": "onnx runtime manifest", "ok": (ROOT / "models/onnx/manifest.onnx.json").is_file()})
try:
    manifest = json.loads((ROOT / "models/release/manifest.json").read_text(encoding="utf-8"))
    for key, spec in manifest["models"].items():
        p = ROOT / "models/release" / spec["weights"]
        checks.append(
            {
                "item": "weights " + key,
                "ok": p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest() == spec["sha256"],
            }
        )
    with sqlite3.connect((ROOT / "datasets/metadata/catalog.sqlite3").as_uri() + "?mode=ro", uri=True) as db:
        containers = [r[0] for r in db.execute("SELECT DISTINCT container FROM samples")]
        count = db.execute("SELECT COUNT(*) FROM samples").fetchone()[0]
    checks.append(
        {
            "item": "original dataset containers",
            "ok": all((ROOT / "datasets/original" / p).is_file() for p in containers),
            "count": count,
        }
    )
    checks.append(
        {
            "item": "demo database and uploads",
            "ok": (ROOT / "data/farmguard.sqlite3").is_file() and (ROOT / "data/uploads").is_dir(),
        }
    )
    checks.append(
        {"item": "flight ml model", "ok": (ROOT / "models/flight/flight_suitability.joblib").is_file()}
    )
except Exception as exc:
    checks.append({"item": "release files", "ok": False, "error": str(exc)})
passed = all(x["ok"] for x in checks)
print(json.dumps({"passed": passed, "checks": checks}, ensure_ascii=False, indent=2))
sys.exit(0 if passed else 1)
