"""FieldGuardian 局域网手机扫码补拍上传网关（Waitress WSGI）。"""

from __future__ import annotations

import atexit
import contextlib
import logging
import os
import signal
import sys

from fieldguardian.app.lifecycle import shutdown_app
from fieldguardian.app.phone_gateway import PhoneGateway
from fieldguardian.app.web import create_app
from fieldguardian.app.wsgi import ManagedWSGIServer

logger = logging.getLogger(__name__)


def run_phone_gateway(*, host: str = "0.0.0.0", port: int | None = None, threads: int = 8) -> int:
    """启动局域网手机扫码上传专用网关服务。"""
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    os.environ.setdefault("FARMGUARD_RUN_MODE", "phone_gateway")
    app = create_app(
        {
            "PHONE_MODE": True,
            "PHONE_GATEWAY_ONLY": True,
            "MODEL_AUTOLOAD": True,
            "ANALYSIS_BACKGROUND": True,
        }
    )
    atexit.register(shutdown_app, app)
    resolved_port = (
        port if port is not None else int(os.environ.get("FARMGUARD_PHONE_PORT", "5001"))
    )
    server = ManagedWSGIServer(
        PhoneGateway(app), host, resolved_port, threads=threads, name="fg-phone-waitress"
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

    logger.info("FieldGuardian 手机补拍网关已监听 http://%s:%d", host, resolved_port)
    try:
        server.serve_forever()
    finally:
        shutdown_app(app)
        server.shutdown()
    return 0
