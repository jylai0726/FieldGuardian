"""FieldGuardian Desktop Runtime: threaded local WSGI lifecycle, LAN phone gateway, and pywebview JS bridge.

Designed for Scheme A (pywebview Edge WebView2 + frame_source dual-thread camera):
- Allocates a free local port automatically so it never conflicts with port 5000 web instances.
- Starts Flask with Werkzeug's threaded WSGI server so persistent MJPEG camera streams never block API requests.
- Optionally starts the local LAN phone gateway (port 5001) when available so mobile QR upload still works.
- Guarantees clean hardware release (USB camera, background workers, sockets) when the desktop window closes.
"""

from __future__ import annotations

import atexit
import contextlib
import hashlib
import importlib.util
import json
import logging
import os
import platform
import shutil
import socket
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path
from typing import Any

from fieldguardian.app.desktop_config import (
    export_diagnostic_bundle,
    load_desktop_settings,
    save_desktop_settings,
)
from fieldguardian.app.lifecycle import shutdown_app
from fieldguardian.app.observability import APP_VERSION
from fieldguardian.app.wsgi import ManagedWSGIServer
from fieldguardian.common.paths import (
    resolve_app_workspace,
    resolve_data_dir,
    resolve_resource_root,
)

logger = logging.getLogger("fieldguardian.app.desktop")
APP_TITLE = "基于YOLO的农田卫士影像自动分析系统的设计与实现"


def project_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return resolve_resource_root()


def bundle_root() -> Path:
    """Read-only bundled resources root (PyInstaller _MEIPASS when frozen, else source root)."""
    return resolve_resource_root()


def writable_base_dir() -> Path:
    """Resolve user-writable workspace root via unified common.paths.resolve_app_workspace().

    Priority: FG_HOME > FARMGUARD_DATA_DIR > frozen exe_dir/%LOCALAPPDATA% > source workspace.
    """
    return resolve_app_workspace()


def ensure_seeded_data(data_dir: Path, assets_dir: Path) -> None:
    """On first frozen launch, copy bundled seed demo database and uploads into writable data_dir."""
    data_dir.mkdir(parents=True, exist_ok=True)
    db_file = data_dir / "farmguard.sqlite3"
    seed_root = assets_dir / "seed_data"
    if not db_file.is_file() and (seed_root / "farmguard.sqlite3").is_file():
        shutil.copy2(seed_root / "farmguard.sqlite3", db_file)
    uploads_dir = data_dir / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)
    seed_uploads = seed_root / "uploads"
    if seed_uploads.is_dir() and not any(uploads_dir.iterdir()):
        for item in seed_uploads.rglob("*"):
            if item.is_file():
                rel = item.relative_to(seed_uploads)
                dst = uploads_dir / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(item, dst)


def is_port_available(host: str, port: int) -> bool:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        # On Windows, SO_REUSEADDR allows dual-binding an already-listening port;
        # use SO_EXCLUSIVEADDRUSE (or plain bind) so occupied ports are detected strictly.
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        sock.bind((host, port))
        return True
    except OSError:
        return False
    finally:
        sock.close()


def find_free_port(host: str = "127.0.0.1", preferred_start: int = 15000, span: int = 100) -> int:
    """Pick an unused local TCP port, preferring 15000..15099 to stay clear of web port 5000."""
    for candidate in range(preferred_start, preferred_start + span):
        if is_port_available(host, candidate):
            return candidate
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        return int(sock.getsockname()[1])


def detect_webview2_runtime() -> dict[str, Any]:
    """Detect whether Microsoft Edge WebView2 Runtime is installed on Windows."""
    if os.name != "nt":
        return {"available": True, "version": "non-windows"}
    try:
        import winreg

        guid = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
        candidates = [
            (
                winreg.HKEY_LOCAL_MACHINE,
                rf"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{guid}",
            ),
            (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{guid}"),
            (winreg.HKEY_CURRENT_USER, rf"Software\Microsoft\EdgeUpdate\Clients\{guid}"),
        ]
        for hive, subkey in candidates:
            try:
                with winreg.OpenKey(hive, subkey) as key:
                    ver, _ = winreg.QueryValueEx(key, "pv")
                    if ver and str(ver).strip() not in ("", "0.0.0.0"):
                        return {"available": True, "version": str(ver).strip()}
            except OSError:
                continue
    except Exception as exc:
        logger.debug("WebView2 registry detection error: %s", exc)
    return {"available": False, "version": None}


def preflight_check(
    root: Path | None = None,
    *,
    mode: str = "delivery",
    assets_root: Path | None = None,
) -> dict[str, Any]:
    """Non-mutating preflight check for runtime dependencies, web assets, models, and (in delivery mode) demo data.

    Args:
        root: Writable workspace root (defaults to unified writable_base_dir()).
        mode: ``"source"`` validates source checkout & core models (CI/PR friendly, zero private DB required);
              ``"delivery"`` additionally enforces demo database, uploads, and dataset catalog.
        assets_root: Optional explicit read-only assets root (defaults to bundle_root()).
    """
    if mode not in ("source", "delivery"):
        raise ValueError(f"不支持的自检模式 {mode!r}，可选值：source / delivery")
    base = Path(root) if root is not None else writable_base_dir()
    assets = Path(assets_root) if assets_root is not None else bundle_root()
    vendor_ml = assets / ".vendor" / "ml"
    for p in (str(assets), str(base), str(vendor_ml)):
        if p not in sys.path and Path(p).exists():
            sys.path.insert(0, p)

    checks: list[dict[str, Any]] = []
    py_ok = sys.version_info >= (3, 10)
    checks.append(
        {
            "item": "python >= 3.10",
            "ok": py_ok,
            "detail": platform.python_version(),
        }
    )

    for mod in (
        "webview",
        "waitress",
        "pystray",
        "reportlab",
        "cv2",
        "flask",
        "PIL",
        "onnxruntime",
        "sklearn",
        "scipy",
        "joblib",
    ):
        checks.append(
            {
                "item": f"dependency {mod}",
                "ok": importlib.util.find_spec(mod) is not None,
            }
        )

    wv2 = detect_webview2_runtime()
    checks.append(
        {
            "item": "edge webview2 runtime",
            "ok": wv2["available"],
            "detail": wv2.get("version"),
        }
    )

    checks.append(
        {
            "item": "frame_source package",
            "ok": (
                assets / "src" / "fieldguardian" / "app" / "frame_source" / "__init__.py"
            ).is_file()
            or importlib.util.find_spec("fieldguardian.app.frame_source") is not None,
        }
    )

    web_assets_ok = (assets / "templates" / "login.html").is_file() and (
        assets / "static" / "app.js"
    ).is_file()
    checks.append(
        {
            "item": "web templates and static assets",
            "ok": web_assets_ok,
            "detail": str(assets) if web_assets_ok else "missing templates/ or static/",
        }
    )

    try:
        manifest_path = assets / "models" / "release" / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        onnx_dir = assets / "models" / "onnx"
        onnx_manifest_path = onnx_dir / "manifest.onnx.json"
        onnx_models = (
            json.loads(onnx_manifest_path.read_text(encoding="utf-8")).get("models", {})
            if onnx_manifest_path.is_file()
            else {}
        )
        for key, spec in manifest["models"].items():
            pt_path = assets / "models" / "release" / spec["weights"]
            pt_ok = (
                pt_path.is_file()
                and hashlib.sha256(pt_path.read_bytes()).hexdigest() == spec["sha256"]
            )
            ospec = onnx_models.get(key) or {}
            onnx_path = onnx_dir / ospec.get("file", f"{key}.onnx")
            onnx_ok = onnx_path.is_file() and (
                not ospec.get("sha256")
                or hashlib.sha256(onnx_path.read_bytes()).hexdigest() == ospec["sha256"]
            )
            checks.append(
                {
                    "item": f"weights {key}",
                    "ok": pt_ok or onnx_ok,
                    "backend": "onnx" if onnx_ok else ("pt" if pt_ok else "missing"),
                }
            )
    except Exception as exc:
        checks.append({"item": "model release manifest", "ok": False, "error": str(exc)})

    checks.append(
        {
            "item": "onnx runtime manifest",
            "ok": (assets / "models" / "onnx" / "manifest.onnx.json").is_file(),
        }
    )
    checks.append(
        {
            "item": "flight ml model",
            "ok": (assets / "models" / "flight" / "flight_suitability.joblib").is_file(),
        }
    )

    if mode == "delivery":
        has_live_data = (base / "data" / "farmguard.sqlite3").is_file() and (
            base / "data" / "uploads"
        ).is_dir()
        allow_seed_fallback = getattr(sys, "frozen", False) or base.resolve() == assets.resolve()
        has_seed_data = (
            allow_seed_fallback
            and (assets / "seed_data" / "farmguard.sqlite3").is_file()
            and (assets / "seed_data" / "uploads").is_dir()
        )
        checks.append(
            {
                "item": "demo database and uploads",
                "ok": has_live_data or has_seed_data,
            }
        )

        catalog_path = assets / "datasets" / "metadata" / "catalog.sqlite3"
        if catalog_path.is_file():
            try:
                with sqlite3.connect(catalog_path.as_uri() + "?mode=ro", uri=True) as db:
                    count = db.execute("SELECT COUNT(*) FROM samples").fetchone()[0]
                checks.append({"item": "dataset catalog", "ok": count > 0, "count": count})
            except Exception as exc:
                checks.append({"item": "dataset catalog", "ok": False, "error": str(exc)})
        else:
            checks.append({"item": "dataset catalog", "ok": False})

    return {
        "passed": all(c["ok"] for c in checks),
        "mode": mode,
        "root": str(base),
        "assets_root": str(assets),
        "version": APP_VERSION,
        "checks": checks,
    }


class DesktopServerManager:
    """Manages embedded threaded Flask + optional LAN PhoneGateway servers with clean hardware shutdown."""

    def __init__(
        self,
        *,
        host: str = "127.0.0.1",
        port: int = 0,
        enable_phone_gateway: bool = True,
        phone_port: int = 5001,
        app_config: dict[str, Any] | None = None,
    ):
        self.host = host
        self.requested_port = int(port)
        self.enable_phone_gateway = bool(enable_phone_gateway)
        self.phone_port = int(phone_port)
        self.app_config = dict(app_config or {})

        self.port: int = 0
        self.app = None
        self.phone_app = None
        self._main_server: ManagedWSGIServer | None = None
        self._phone_server: ManagedWSGIServer | None = None
        self.phone_gateway_running: bool = False
        self._lock = threading.RLock()
        self._stopped = False

        atexit.register(self.shutdown)

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def start(self) -> str:
        with self._lock:
            if self._main_server is not None:
                return self.url

            logging.getLogger("werkzeug").setLevel(logging.ERROR)
            os.environ.setdefault("OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS", "0")
            os.environ["FARMGUARD_RUN_MODE"] = "desktop"

            from fieldguardian.app.flight_ml import resolve_flight_model_dir
            from fieldguardian.app.web import create_app

            cfg = dict(self.app_config)
            work_dir = (
                Path(cfg["WORKSPACE_ROOT"]).resolve()
                if cfg.get("WORKSPACE_ROOT")
                else writable_base_dir()
            )
            assets_dir = bundle_root()
            data_dir = resolve_data_dir(work_dir)
            if getattr(sys, "frozen", False):
                ensure_seeded_data(data_dir, assets_dir)
                cfg.setdefault("REGISTRY_DIR", str(work_dir / "models" / "registry"))
                cfg.setdefault("MODEL_REGISTRY_DIR", str(work_dir / "models" / "registry"))
            cfg.setdefault("WORKSPACE_ROOT", str(work_dir))
            cfg.setdefault("DATABASE", str(data_dir / "farmguard.sqlite3"))
            cfg.setdefault("UPLOAD_DIR", str(data_dir / "uploads"))
            cfg.setdefault("DRONE_RETURN_DIR", str(data_dir / "drone_return"))
            cfg.setdefault("BACKUP_DIR", str(data_dir / "backups"))
            cfg.setdefault("RUNTIME_DIR", str(work_dir / "runtime"))
            cfg.setdefault("USER_CONFIG_DIR", str(work_dir / "user_config"))
            cfg.setdefault("MODEL_RELEASE_DIR", str(assets_dir / "models" / "release"))
            cfg.setdefault("MODEL_ONNX_DIR", str(assets_dir / "models" / "onnx"))
            cfg.setdefault("FLIGHT_MODEL_DIR", str(resolve_flight_model_dir(work_dir, assets_dir)))
            cfg.setdefault("DATASET_SOURCE", str(assets_dir / "datasets" / "original"))
            cfg.setdefault(
                "DATASET_CATALOG", str(assets_dir / "datasets" / "metadata" / "catalog.sqlite3")
            )
            cfg.setdefault("PHONE_PUBLIC_STATE", str(work_dir / "runtime" / "public-phone.json"))
            cfg.setdefault("MODEL_AUTOLOAD", True)
            cfg.setdefault("ANALYSIS_BACKGROUND", True)
            self.app = create_app(cfg)

            self.port = (
                self.requested_port if self.requested_port > 0 else find_free_port(self.host)
            )
            self._main_server = ManagedWSGIServer(
                self.app,
                self.host,
                self.port,
                threads=12,
                name="fg-desktop-waitress",
            )
            self._main_server.start()

            if self.enable_phone_gateway and is_port_available("0.0.0.0", self.phone_port):
                try:
                    from fieldguardian.app.phone_gateway import PhoneGateway

                    phone_cfg = {
                        "PHONE_MODE": True,
                        "PHONE_GATEWAY_ONLY": True,
                        "MODEL_AUTOLOAD": False,
                        "ANALYSIS_BACKGROUND": False,
                    }
                    if "DATABASE" in cfg:
                        phone_cfg["DATABASE"] = cfg["DATABASE"]
                    if "UPLOAD_DIR" in cfg:
                        phone_cfg["UPLOAD_DIR"] = cfg["UPLOAD_DIR"]
                    self.phone_app = create_app(phone_cfg)
                    self._phone_server = ManagedWSGIServer(
                        PhoneGateway(self.phone_app),
                        "0.0.0.0",
                        self.phone_port,
                        threads=8,
                        name="fg-desktop-phone-gw",
                    )
                    self._phone_server.start()
                    self.phone_gateway_running = True
                except OSError as exc:
                    logger.warning("Phone gateway port %s unavailable: %s", self.phone_port, exc)
                    self.phone_gateway_running = False

            self._stopped = False
            self._start_background_warmup()
            return self.url

    def _start_background_warmup(self) -> None:
        """Asynchronously warm up ONNX/PyTorch vision models so first-frame latency stays <30ms."""
        app = self.app
        if app is None or not app.config.get("MODEL_AUTOLOAD", False):
            return
        app.extensions["model_warmup_status"] = {"done": False, "running": True}

        def _worker():
            try:
                from fieldguardian.app.db import get_db
                from fieldguardian.app.registry import warmup_registry_models

                with app.app_context():
                    info = warmup_registry_models(get_db(), adapter=app.config.get("MODEL_ADAPTER"))
                app.extensions["model_warmup_status"] = info
                logger.info(
                    "Background model warmup finished in %.1f ms (%s)",
                    info.get("elapsed_ms", 0.0),
                    info.get("models"),
                )
            except Exception as exc:
                app.extensions["model_warmup_status"] = {"done": False, "error": str(exc)}
                logger.warning("Background model warmup skipped: %s", exc)

        threading.Thread(target=_worker, name="fg-model-warmup", daemon=True).start()

    def wait_until_ready(self, timeout: float = 20.0) -> bool:
        deadline = time.monotonic() + timeout
        probe_url = f"{self.url}/api/health/ready"
        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen(probe_url, timeout=1.5) as resp:
                    if resp.status == 200:
                        return True
            except (urllib.error.URLError, TimeoutError, OSError):
                time.sleep(0.12)
        return False

    def bind_alert_notifier(self, callback) -> None:
        """Bind a desktop toast notification callback to high-severity camera auto-captures."""
        app = self.app
        if app is None:
            return
        mgr = app.extensions.get("camera_manager")
        if mgr is not None and hasattr(mgr, "set_alert_callback"):
            mgr.set_alert_callback(callback)

    def stop_camera(self) -> bool:
        app = self.app
        if app is None:
            return False
        manager = app.extensions.get("camera_manager")
        if manager is None:
            return False
        try:
            manager.stop()
            return True
        except Exception as exc:
            logger.warning("Stopping camera failed: %s", exc)
            return False

    def shutdown(self) -> None:
        with self._lock:
            if self._stopped:
                return
            self._stopped = True

        # 1. Stop camera, flight_scheduler, analysis_queue, drone_receiver cleanly
        shutdown_app(self.app)

        # 2. Shut down Waitress HTTP servers cleanly so zero port residue remains
        for srv in (self._phone_server, self._main_server):
            if srv is not None:
                srv.shutdown(timeout=3.0)

        with self._lock:
            self._phone_server = None
            self._main_server = None
            self.phone_gateway_running = False


class DesktopBridge:
    """Safe Python <-> JS API exposed to the frontend exclusively inside the pywebview window."""

    def __init__(self, server: DesktopServerManager, root: Path | None = None):
        self._server = server
        self._root = Path(root) if root is not None else project_root()
        self._window = None
        self._notifier = None
        self._fullscreen = False

    def attach_window(self, window) -> None:
        self._window = window

    def attach_notifier(self, notifier) -> None:
        self._notifier = notifier

    def notify_desktop(self, title: str, message: str) -> dict[str, Any]:
        cfg = load_desktop_settings(self._root)
        if not cfg.get("notify_on_alerts", True):
            return {"ok": False, "skipped": "disabled_by_user"}
        if callable(self._notifier):
            sent = bool(self._notifier(str(title), str(message)))
            return {"ok": sent}
        return {"ok": False, "skipped": "no_tray"}

    def get_desktop_info(self) -> dict[str, Any]:
        cam_running = False
        if self._server.app is not None:
            mgr = self._server.app.extensions.get("camera_manager")
            if mgr is not None:
                cam_running = bool(getattr(mgr, "running", False))
        data_dir = (
            Path(self._server.app.config["DATABASE"]).parent
            if self._server.app is not None and "DATABASE" in self._server.app.config
            else self._root / "data"
        )
        return {
            "mode": "desktop",
            "version": APP_VERSION,
            "title": APP_TITLE,
            "port": self._server.port,
            "url": self._server.url,
            "phone_gateway_running": self._server.phone_gateway_running,
            "phone_gateway_port": self._server.phone_port
            if self._server.phone_gateway_running
            else None,
            "data_dir": str(data_dir),
            "camera_running": cam_running,
            "fullscreen": self._fullscreen,
            "platform": platform.platform(),
        }

    def toggle_fullscreen(self) -> dict[str, Any]:
        if self._window is None:
            return {"ok": False, "fullscreen": self._fullscreen}
        try:
            self._window.toggle_fullscreen()
            self._fullscreen = not self._fullscreen
            return {"ok": True, "fullscreen": self._fullscreen}
        except Exception as exc:
            return {"ok": False, "fullscreen": self._fullscreen, "error": str(exc)}

    def open_data_folder(self) -> dict[str, Any]:
        target = (
            Path(self._server.app.config["DATABASE"]).parent
            if self._server.app is not None and "DATABASE" in self._server.app.config
            else self._root / "data"
        )
        target.mkdir(parents=True, exist_ok=True)
        try:
            if os.name == "nt":
                os.startfile(str(target))  # type: ignore[attr-defined]
            else:
                webbrowser.open(target.as_uri())
            return {"ok": True, "path": str(target)}
        except Exception as exc:
            return {"ok": False, "path": str(target), "error": str(exc)}

    def open_in_browser(self, path: str = "/") -> dict[str, Any]:
        safe_path = path if isinstance(path, str) and path.startswith("/") else "/"
        target_url = f"{self._server.url}{safe_path}"
        try:
            webbrowser.open(target_url)
            return {"ok": True, "url": target_url}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def pick_media_source(self, kind: str = "video") -> dict[str, Any]:
        """Open native Windows file/folder dialog to pick a local video or image folder for frame_source."""
        if self._window is None:
            return {"ok": False, "path": None, "error": "窗口尚未就绪"}
        try:
            import webview

            if kind == "folder":
                selected = self._window.create_file_dialog(webview.FileDialog.FOLDER)
            else:
                file_types = (
                    "航拍视频或图像 (*.mp4;*.avi;*.mkv;*.mov;*.jpg;*.jpeg;*.png;*.bmp)",
                    "所有文件 (*.*)",
                )
                selected = self._window.create_file_dialog(
                    webview.FileDialog.OPEN,
                    allow_multiple=False,
                    file_types=file_types,
                )
            if selected and len(selected) > 0:
                return {"ok": True, "path": str(selected[0])}
            return {"ok": False, "path": None, "cancelled": True}
        except Exception as exc:
            return {"ok": False, "path": None, "error": str(exc)}

    def stop_camera(self) -> dict[str, Any]:
        stopped = self._server.stop_camera()
        return {"ok": True, "stopped": stopped}

    def get_desktop_settings(self) -> dict[str, Any]:
        return load_desktop_settings(self._root)

    def save_desktop_settings(self, updates: dict[str, Any]) -> dict[str, Any]:
        try:
            saved = save_desktop_settings(self._root, updates or {})
            return {"ok": True, "settings": saved}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def export_diagnostic_bundle(self) -> dict[str, Any]:
        try:
            res = export_diagnostic_bundle(self._root, self.get_desktop_info())
            if os.name == "nt" and res.get("dir"):
                with contextlib.suppress(Exception):
                    os.startfile(res["dir"])  # type: ignore[attr-defined]
            return res
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def quit_app(self) -> dict[str, Any]:
        self._server.shutdown()
        if self._window is not None:
            with contextlib.suppress(Exception):
                self._window.destroy()
        return {"ok": True}
