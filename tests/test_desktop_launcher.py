import importlib.util
import json
import os
import threading
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "desktop_launcher", ROOT / "scripts/desktop_launcher.py"
)
launcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launcher)


def test_preflight_lists_missing_weights_and_dependencies(tmp_path):
    with patch.object(launcher.importlib.util, "find_spec", return_value=None):
        result = launcher.preflight(tmp_path)
    assert not result["passed"]
    assert set(result["missing_dependencies"]) == {
        "flask",
        "PIL",
        "torch",
        "torchvision",
        "ultralytics",
    }
    assert "models/release/router.pt" in result["missing_files"]


def test_preflight_accepts_complete_release(tmp_path):
    release = tmp_path / "models/release"
    release.mkdir(parents=True)
    for name in ["manifest.json", "router.pt", "wheat.pt", "corn.pt", "soybean.pt"]:
        (release / name).write_bytes(b"check")
    with patch.object(launcher.importlib.util, "find_spec", return_value=object()):
        assert launcher.preflight(tmp_path)["passed"]


def test_ownership_requires_current_process_and_project(tmp_path):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    record = runtime / "processes.json"
    record.write_text(json.dumps({"supervisor": os.getpid() + 1, "root": str(tmp_path)}))
    assert not launcher.owned_supervisor(tmp_path)
    record.write_text(json.dumps({"supervisor": os.getpid(), "root": str(tmp_path / "other")}))
    assert not launcher.owned_supervisor(tmp_path)
    record.write_text(json.dumps({"supervisor": os.getpid(), "root": str(tmp_path)}))
    assert launcher.owned_supervisor(tmp_path)


def test_invalid_or_missing_ownership_is_not_reused(tmp_path):
    assert not launcher.owned_supervisor(tmp_path)
    (tmp_path / "runtime").mkdir()
    (tmp_path / "runtime/processes.json").write_text("invalid")
    assert not launcher.owned_supervisor(tmp_path)


def test_browser_opens_once_for_ready_owned_service():
    opened = []
    with (
        patch.object(launcher, "owned_supervisor", return_value=True),
        patch.object(launcher, "service_ready", return_value=True),
    ):
        launcher.open_when_ready(threading.Event(), opener=lambda url: opened.append(url) or True)
    assert opened == ["http://127.0.0.1:5000/"]


def test_browser_does_not_open_for_another_service():
    opened = []
    with patch.object(launcher, "owned_supervisor", return_value=False):
        launcher.open_when_ready(
            threading.Event(), opener=lambda url: opened.append(url), timeout=0.01
        )
    assert opened == []


def test_cancelled_start_does_not_open_browser():
    stop = threading.Event()
    stop.set()
    opened = []
    launcher.open_when_ready(stop, opener=lambda url: opened.append(url))
    assert opened == []
