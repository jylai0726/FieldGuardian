"""Persistent desktop client settings and one-click diagnostic bundle exporter."""

from __future__ import annotations

import json
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fieldguardian.common.fileio import write_json

TZ = timezone(timedelta(hours=8))

DEFAULT_SETTINGS: dict[str, Any] = {
    "preferred_port": 0,
    "enable_phone_gateway": True,
    "minimize_to_tray": False,
    "start_maximized": False,
    "notify_on_alerts": True,
    "camera_default_backend": "dshow",
    "window_width": 1440,
    "window_height": 900,
    "window_x": None,
    "window_y": None,
}


def settings_path(root: Path) -> Path:
    """Primary persistent desktop settings file under non-cleanable user_config/."""
    path = Path(root) / "user_config" / "desktop_settings.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def legacy_settings_path(root: Path) -> Path:
    """Legacy read-only compatibility location from versions prior to user_config/ isolation."""
    return Path(root) / "runtime" / "desktop_settings.json"


def _read_settings_file(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return _validate_settings(raw)
    except Exception:
        pass
    return {}


def load_desktop_settings(root: Path) -> dict[str, Any]:
    """Load desktop settings: prefer user_config/desktop_settings.json; fall back to legacy runtime/ path without overwriting new settings."""
    result = dict(DEFAULT_SETTINGS)
    primary = Path(root) / "user_config" / "desktop_settings.json"
    if primary.is_file():
        result.update(_read_settings_file(primary))
        return result
    legacy = legacy_settings_path(root)
    if legacy.is_file():
        result.update(_read_settings_file(legacy))
    return result


def _validate_settings(raw: dict[str, Any]) -> dict[str, Any]:
    clean: dict[str, Any] = {}
    if "preferred_port" in raw:
        port = int(raw["preferred_port"])
        if not (0 <= port <= 65535):
            raise ValueError("端口必须在 0 至 65535 之间")
        clean["preferred_port"] = port
    for flag in ("enable_phone_gateway", "minimize_to_tray", "start_maximized", "notify_on_alerts"):
        if flag in raw:
            clean[flag] = bool(raw[flag])
    if "window_width" in raw and raw["window_width"] is not None:
        clean["window_width"] = max(1024, min(3840, int(raw["window_width"])))
    if "window_height" in raw and raw["window_height"] is not None:
        clean["window_height"] = max(660, min(2160, int(raw["window_height"])))
    for coord in ("window_x", "window_y"):
        if coord in raw:
            val = raw[coord]
            clean[coord] = None if val is None else max(-100, min(3840, int(val)))
    if "camera_default_backend" in raw:
        be = str(raw["camera_default_backend"]).strip().lower()
        if be not in ("dshow", "msmf", "auto"):
            raise ValueError("采集后端必须为 dshow / msmf / auto")
        clean["camera_default_backend"] = be
    return clean


def save_desktop_settings(root: Path, updates: dict[str, Any]) -> dict[str, Any]:
    """Validate and atomically persist desktop settings to user_config/desktop_settings.json."""
    current = load_desktop_settings(root)
    current.update(_validate_settings(updates or {}))
    write_json(settings_path(root), current)
    return current


def export_diagnostic_bundle(root: Path, desktop_info: dict[str, Any]) -> dict[str, Any]:
    """Bundle logs, settings, and runtime info into a shareable zip under runtime/diagnostics/."""
    diag_dir = Path(root) / "runtime" / "diagnostics"
    diag_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(TZ).strftime("%Y%m%d_%H%M%S")
    filename = f"fieldguardian-diag-{stamp}.zip"
    zip_path = diag_dir / filename

    snapshot = {
        "exported_at": datetime.now(TZ).isoformat(timespec="seconds"),
        "desktop_info": desktop_info,
        "desktop_settings": load_desktop_settings(root),
    }

    settings_src = Path(root) / "user_config" / "desktop_settings.json"
    if not settings_src.is_file():
        settings_src = legacy_settings_path(root)

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("runtime_snapshot.json", json.dumps(snapshot, ensure_ascii=False, indent=2))
        for src in (
            Path(root) / "runtime" / "farmguard.log",
            Path(root) / "runtime" / "desktop_app.log",
            settings_src,
        ):
            if src.is_file():
                zf.write(src, arcname=src.name)

    return {
        "ok": True,
        "filename": filename,
        "path": str(zip_path),
        "dir": str(diag_dir),
        "size_bytes": zip_path.stat().st_size,
    }
