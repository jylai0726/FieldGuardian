"""FieldGuardian Web 服务启动模块（生产级 Waitress WSGI）。"""

from __future__ import annotations

import atexit
import contextlib
import logging
import os
import signal
import sys

from fieldguardian.app.lifecycle import shutdown_app
from fieldguardian.app.web import create_app
from fieldguardian.app.wsgi import ManagedWSGIServer

logger = logging.getLogger(__name__)


def run_web_server(
    *,
    host: str | None = None,
    port: int | None = None,
    threads: int | None = None,
) -> int:
    """启动生产级 Waitress Web 工作台，并处理优雅停机。"""
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    os.environ.setdefault("FARMGUARD_RUN_MODE", "web")
    resolved_host = host or os.environ.get("FARMGUARD_HOST", "127.0.0.1")
    resolved_port = port if port is not None else int(os.environ.get("FARMGUARD_PORT", "5000"))
    resolved_threads = (
        threads if threads is not None else int(os.environ.get("FARMGUARD_THREADS", "12"))
    )

    app = create_app()
    atexit.register(shutdown_app, app)
    server = ManagedWSGIServer(
        app, resolved_host, resolved_port, threads=resolved_threads, name="fg-web-waitress"
    )

    def _handle_stop(_signum, _frame):
        shutdown_app(app)
        server.shutdown()
        sys.exit(0)

    for sig_name in ("SIGINT", "SIGTERM"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            with contextlib.suppress(OSError, ValueError):
                signal.signal(sig, _handle_stop)

    logger.info("FieldGuardian Web (Waitress) 已监听 http://%s:%d", resolved_host, resolved_port)
    try:
        server.serve_forever()
    finally:
        shutdown_app(app)
        server.shutdown()
    return 0
