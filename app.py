"""FieldGuardian Web Server Entry Point (Production Waitress WSGI)."""
import atexit
import logging
import os
import signal
import sys

from farmguard.lifecycle import shutdown_app
from farmguard.web import create_app
from farmguard.wsgi import ManagedWSGIServer

logging.getLogger("werkzeug").setLevel(logging.ERROR)
os.environ.setdefault("FARMGUARD_RUN_MODE", "web")

app = create_app()
atexit.register(shutdown_app, app)


def main() -> int:
    host = os.environ.get("FARMGUARD_HOST", "127.0.0.1")
    port = int(os.environ.get("FARMGUARD_PORT", "5000"))
    threads = int(os.environ.get("FARMGUARD_THREADS", "12"))
    server = ManagedWSGIServer(app, host, port, threads=threads, name="fg-web-waitress")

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

    print(f"FieldGuardian Web (Waitress) listening on http://{host}:{port}", flush=True)
    try:
        server.serve_forever()
    finally:
        shutdown_app(app)
        server.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
