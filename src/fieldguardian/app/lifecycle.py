"""Unified graceful shutdown lifecycle shared by Web and Desktop entry points."""

from __future__ import annotations

import logging
import threading

logger = logging.getLogger("fieldguardian.app.lifecycle")


def shutdown_app(app) -> None:
    """Stop all background hardware, schedulers, and workers attached to a Flask app cleanly."""
    if app is None:
        return
    lock = app.extensions.setdefault("_shutdown_lock", threading.Lock())
    with lock:
        if app.extensions.get("_shutdown_done"):
            return
        app.extensions["_shutdown_done"] = True

    # 1. Release camera hardware first so active streams & USB handles close immediately
    cam = app.extensions.get("camera_manager")
    if cam is not None:
        try:
            cam.stop()
        except Exception as exc:
            logger.warning("Failed to stop camera_manager cleanly: %s", exc)

    # 2. Stop 24h followup scheduler thread
    scheduler = app.extensions.get("flight_scheduler")
    if scheduler is not None and hasattr(scheduler, "stop_event"):
        try:
            scheduler.stop_event.set()
            thr = getattr(scheduler, "thread", None)
            if thr is not None and thr.is_alive() and thr is not threading.current_thread():
                thr.join(timeout=2.0)
        except Exception as exc:
            logger.warning("Failed to stop flight_scheduler cleanly: %s", exc)

    # 3. Stop background AI inference queue
    queue_worker = app.extensions.get("analysis_queue")
    if queue_worker is not None:
        try:
            queue_worker.stop()
        except Exception as exc:
            logger.warning("Failed to stop analysis_queue cleanly: %s", exc)

    # 4. Stop drone base-return folder watcher
    receiver = app.extensions.get("drone_receiver")
    if receiver is not None and hasattr(receiver, "stop_event"):
        try:
            receiver.stop_event.set()
        except Exception as exc:
            logger.warning("Failed to stop drone_receiver cleanly: %s", exc)
