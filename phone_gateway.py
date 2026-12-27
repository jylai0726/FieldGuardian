"""FieldGuardian LAN Phone Upload Gateway (Production Waitress WSGI)."""
import atexit
import logging
import os
import signal
import sys

from farmguard.lifecycle import shutdown_app
from farmguard.phone_gateway import PhoneGateway
from farmguard.web import create_app
from farmguard.wsgi import ManagedWSGIServer


def main() -> int:
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    os.environ.setdefault("FARMGUARD_RUN_MODE", "phone_gateway")
    app = create_app({
        "PHONE_MODE": True,
        "PHONE_GATEWAY_ONLY": True,
        "MODEL_AUTOLOAD": True,
        "ANALYSIS_BACKGROUND": True,
    })
    atexit.register(shutdown_app, app)
    port = int(os.environ.get("FARMGUARD_PHONE_PORT", "5001"))
    server = ManagedWSGIServer(PhoneGateway(app), "0.0.0.0", port, threads=8, name="fg-phone-waitress")

    def _handle_stop(_signum, _frame):
        shutdown_app(app)
        server.shutdown()
        sys.exit(0)

    for sig_name in ("SIGINT", "SIGTERM"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            try:
                signal.signal(sig, _handle_stop)
            except (OSError, ValueError):
                pass

    try:
        server.serve_forever()
    finally:
        shutdown_app(app)
        server.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
