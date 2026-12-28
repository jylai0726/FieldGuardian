"""Enterprise observability: rotating structured logs, X-Request-ID tracing, and liveness/readiness probes."""

from __future__ import annotations

import json
import logging
import os
import time
from datetime import datetime, timedelta, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from uuid import uuid4

from flask import Blueprint, g, jsonify, request

from fieldguardian import __version__ as APP_VERSION
from fieldguardian.app.db import get_db

TZ = timezone(timedelta(hours=8))


class _JsonLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.now(TZ).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        if hasattr(record, "request_id"):
            payload["request_id"] = record.request_id
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def configure_logging(
    root_dir: Path, *, testing: bool = False, runtime_dir: Path | None = None
) -> Path | None:
    """Attach rotating JSON log file under runtime/farmguard.log (idempotent across calls)."""
    if testing:
        return None
    log_dir = Path(runtime_dir) if runtime_dir else (root_dir / "runtime")
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "farmguard.log"

    fg_logger = logging.getLogger("fieldguardian.app")
    fg_logger.setLevel(logging.INFO)
    already = any(
        isinstance(h, RotatingFileHandler)
        and Path(getattr(h, "baseFilename", "")) == log_path.resolve()
        for h in fg_logger.handlers
    )
    if not already:
        handler = RotatingFileHandler(
            str(log_path),
            maxBytes=5 * 1024 * 1024,
            backupCount=5,
            encoding="utf-8",
        )
        handler.setFormatter(_JsonLogFormatter())
        fg_logger.addHandler(handler)
    return log_path


def setup_observability(app, root_dir: Path) -> None:
    started_monotonic = time.monotonic()
    app.extensions["started_monotonic"] = started_monotonic
    rt_dir = Path(app.config["RUNTIME_DIR"]) if app.config.get("RUNTIME_DIR") else None
    configure_logging(root_dir, testing=bool(app.testing), runtime_dir=rt_dir)
    access_logger = logging.getLogger("fieldguardian.app.access")

    @app.before_request
    def _attach_request_context():
        g.req_start = time.perf_counter()
        incoming = (request.headers.get("X-Request-ID") or "").strip()
        g.request_id = incoming[:64] if incoming and incoming.isascii() else uuid4().hex[:12]

    @app.after_request
    def _finalize_request_context(response):
        req_id = getattr(g, "request_id", None)
        if req_id:
            response.headers["X-Request-ID"] = req_id
        start_t = getattr(g, "req_start", None)
        duration_ms = (
            round((time.perf_counter() - start_t) * 1000.0, 2) if start_t is not None else 0.0
        )
        response.headers["X-Response-Time-Ms"] = str(duration_ms)
        if request.path.startswith("/api/") and request.path != "/api/camera/stream":
            access_logger.info(
                "%s %s -> %s (%.2fms)",
                request.method,
                request.path,
                response.status_code,
                duration_ms,
                extra={"request_id": req_id or "-"},
            )
        return response

    bp = Blueprint("observability", __name__)

    @bp.get("/api/health/live")
    def health_live():
        """Liveness probe (no authentication required)."""
        return jsonify(
            status="ok",
            version=APP_VERSION,
            mode=os.environ.get("FARMGUARD_RUN_MODE", "web"),
            uptime_s=round(time.monotonic() - started_monotonic, 2),
            request_id=getattr(g, "request_id", None),
        )

    @bp.get("/api/health/ready")
    def health_ready():
        """Readiness probe checking SQLite connectivity, upload directory writability, and runtime state."""
        checks = {}
        try:
            get_db().execute("SELECT 1").fetchone()
            checks["database"] = {"ok": True}
        except Exception as exc:
            checks["database"] = {"ok": False, "error": str(exc)}

        upload_dir = Path(app.config["UPLOAD_DIR"])
        checks["upload_dir"] = {"ok": upload_dir.is_dir() and os.access(upload_dir, os.W_OK)}

        cam = app.extensions.get("camera_manager")
        checks["camera"] = {
            "ok": True,
            "running": bool(getattr(cam, "running", False)) if cam else False,
            "active_streams": int(getattr(cam, "_active_streams", 0)) if cam else 0,
            "max_streams": int(getattr(cam, "max_streams", 0)) if cam else 0,
        }
        checks["model_adapter"] = {
            "ok": True,
            "loaded": app.config.get("MODEL_ADAPTER") is not None,
        }

        ready = checks["database"]["ok"] and checks["upload_dir"]["ok"]
        return (
            jsonify(
                status="ready" if ready else "degraded",
                version=APP_VERSION,
                uptime_s=round(time.monotonic() - started_monotonic, 2),
                checks=checks,
                request_id=getattr(g, "request_id", None),
            ),
            200 if ready else 503,
        )

    app.register_blueprint(bp)
