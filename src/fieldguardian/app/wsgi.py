"""Production-grade Waitress WSGI server wrapper shared by Web, Phone Gateway, and Desktop."""

from __future__ import annotations

import logging
import threading
from typing import Any

from waitress import create_server

logger = logging.getLogger("fieldguardian.app.wsgi")


class ManagedWSGIServer:
    """Thread-managed Waitress server supporting clean non-blocking start and guaranteed port release."""

    def __init__(
        self,
        wsgi_app: Any,
        host: str,
        port: int,
        *,
        threads: int = 12,
        channel_timeout: int = 120,
        name: str = "fg-waitress",
    ):
        self.host = host
        self.port = int(port)
        self.name = name
        self._server = create_server(
            wsgi_app,
            host=self.host,
            port=self.port,
            threads=max(4, int(threads)),
            channel_timeout=channel_timeout,
            ident="FieldGuardian",
            clear_untrusted_proxy_headers=True,
        )
        # Resolve actual bound port if port=0 was passed
        if self.port == 0 and getattr(self._server, "effective_port", None):
            self.port = int(self._server.effective_port)
        self._thread: threading.Thread | None = None
        self._closed = False
        self._lock = threading.Lock()

    def start(self) -> None:
        with self._lock:
            if self._thread is not None:
                return
            self._thread = threading.Thread(
                target=self._run,
                name=self.name,
                daemon=True,
            )
            self._thread.start()

    def _run(self) -> None:
        try:
            self._server.run()
        except OSError as exc:
            # Expected when close() closes the listening socket during shutdown
            if not self._closed:
                logger.warning("WSGI server %s stopped with OSError: %s", self.name, exc)
        except Exception as exc:
            if not self._closed:
                logger.exception("WSGI server %s crashed unexpectedly: %s", self.name, exc)

    def serve_forever(self) -> None:
        """Blocking foreground runner for standalone CLI entry points (app.py / phone_gateway.py)."""
        self._run()

    def shutdown(self, timeout: float = 3.0) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            srv = self._server
            thr = self._thread
        try:
            srv.close()
        except Exception as exc:
            logger.debug("Waitress close() notice for %s: %s", self.name, exc)
        try:
            if hasattr(srv, "task_dispatcher") and srv.task_dispatcher is not None:
                srv.task_dispatcher.shutdown(cancel_pending=True, timeout=1.5)
        except Exception as exc:
            logger.debug("Waitress task_dispatcher shutdown notice for %s: %s", self.name, exc)
        if thr is not None and thr.is_alive() and thr is not threading.current_thread():
            thr.join(timeout=timeout)
