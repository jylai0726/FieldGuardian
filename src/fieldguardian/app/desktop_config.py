"""Persistent desktop client settings and one-click diagnostic bundle exporter."""

from __future__ import annotations

import json
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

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
    path = Path(root) / "runtime" / "desktop_settings.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def load_desktop_settings(root: Path) -> dict[str, Any]:
    path = settings_path(root)
    result = dict(DEFAULT_SETTINGS)
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                result.update(_validate_settings(raw))
        except Exception:
            pass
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
    current = load_desktop_settings(root)
    current.update(_validate_settings(updates or {}))
    path = settings_path(root)
    path.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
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

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("runtime_snapshot.json", json.dumps(snapshot, ensure_ascii=False, indent=2))
        for rel in (
            "runtime/farmguard.log",
            "runtime/desktop_app.log",
            "runtime/desktop_settings.json",
        ):
            src = Path(root) / rel
            if src.is_file():
                zf.write(src, arcname=src.name)

    return {
        "ok": True,
        "filename": filename,
        "path": str(zip_path),
        "dir": str(diag_dir),
        "size_bytes": zip_path.stat().st_size,
    }
