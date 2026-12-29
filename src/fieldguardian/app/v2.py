"""FieldGuardian v2 full closed-loop blueprint coordinator.

Sub-route modules:
- ``v2_cockpit_routes``: cockpit overview, zones/sensors, weather sync, flight assessment & dispatch
- ``v2_registry_routes``: pluggable vision model registry & simulated-agent batch routing
- ``v2_closedloop_routes``: severity grading, prescriptions, dispensing, spraying, 24h followups & efficacy
"""

import contextlib
import json
import threading
from datetime import timedelta, timezone

from flask import Blueprint, abort, request

from fieldguardian.app.closed_loop import trigger_followup_recheck
from fieldguardian.app.db import get_db
from fieldguardian.app.flight_ml import load_flight_model, resolve_flight_model_dir
from fieldguardian.app.migrations import run_migrations
from fieldguardian.app.model_archives import sync_model_archives
from fieldguardian.app.prescription import seed_pesticide_catalog
from fieldguardian.app.registry import registry_root, sync_registry
from fieldguardian.app.sensors import now_iso, seed_default_zones
from fieldguardian.app.weather import OpenMeteo

TZ = timezone(timedelta(hours=8))

JSON_COLUMNS = (
    "microclimate_offset_json",
    "weather_api_json",
    "hard_gate_reasons",
    "feature_contributions",
    "applicable_crops",
    "applicable_months",
    "climate_profile",
    "labels_json",
    "metrics_json",
    "context_snapshot",
    "agent_trace",
    "candidates_json",
    "overlay_json",
    "decision_basis",
    "command_payload",
    "target_crops",
    "target_labels",
    "dosage_by_level",
)


def _reject(message, status=400):
    abort(status, description=message)


def _body():
    val = request.get_json(silent=True)
    if not isinstance(val, dict):
        _reject("请提交有效的 JSON 对象")
    return val


def _decode(row):
    if row is None:
        return None
    d = dict(row)
    for k in JSON_COLUMNS:
        if k in d and isinstance(d[k], str) and d[k]:
            with contextlib.suppress(TypeError, ValueError):
                d[k] = json.loads(d[k])
    return d


def _migrate_v2(db):
    run_migrations(db)
    db.execute("BEGIN IMMEDIATE")
    seed_default_zones(db)
    seed_pesticide_catalog(db)
    db.commit()


class _AutoScheduler:
    """Lightweight background scheduler checking due 24h followups when enabled."""

    def __init__(self, app):
        self.app = app
        self.stop_event = threading.Event()
        self.thread = None

    def run(self):
        while not self.stop_event.wait(60):
            try:
                with self.app.app_context():
                    db = get_db()
                    now_str = now_iso()
                    due_rows = db.execute(
                        "SELECT id FROM followup_schedules WHERE status IN ('scheduled','waiting_weather') AND due_at<=?",
                        (now_str,),
                    ).fetchall()
                    for r in due_rows:
                        try:
                            trigger_followup_recheck(
                                db,
                                r["id"],
                                operator="scheduler",
                                model_dir=self.app.config.get("FLIGHT_MODEL_DIR"),
                            )
                            db.commit()
                        except Exception as exc:
                            self.app.logger.warning(
                                "Followup #%s auto-recheck skipped: %s", r["id"], exc
                            )
                            db.rollback()
            except Exception as exc:
                self.app.logger.warning("AutoScheduler tick failed: %s", exc)


def setup_v2(app):
    from fieldguardian.app.v2_closedloop_routes import register_v2_closedloop_routes
    from fieldguardian.app.v2_cockpit_routes import register_v2_cockpit_routes
    from fieldguardian.app.v2_registry_routes import register_v2_registry_routes
    from fieldguardian.common.paths import resolve_resource_root

    weather = (
        app.extensions.get("weather_provider") or app.config.get("WEATHER_ADAPTER") or OpenMeteo()
    )
    app.extensions["weather_provider"] = weather
    assets_root = resolve_resource_root()
    app.config.setdefault(
        "FLIGHT_MODEL_DIR",
        str(resolve_flight_model_dir(app.config.get("WORKSPACE_ROOT"), assets_root)),
    )
    app.config.setdefault("REGISTRY_DIR", str(registry_root(app.config.get("WORKSPACE_ROOT"))))
    app.config.setdefault("BUILTIN_REGISTRY_DIR", str(assets_root / "models" / "registry"))

    with app.app_context():
        db = get_db()
        _migrate_v2(db)
        sync_registry(
            db,
            app.config["MODEL_RELEASE_DIR"],
            app.config["REGISTRY_DIR"],
            builtin_reg_dir=app.config.get("BUILTIN_REGISTRY_DIR"),
        )
        sync_model_archives(db, app.config["MODEL_RELEASE_DIR"])
        if not app.testing:
            try:
                load_flight_model(app.config["FLIGHT_MODEL_DIR"])
            except Exception as exc:
                app.logger.warning("Flight ML model warmup skipped: %s", exc)

    if (
        not app.testing
        and not app.config.get("PHONE_GATEWAY_ONLY")
        and app.config.get("AUTO_SCHEDULER_WORKER", True)
    ):
        sched = _AutoScheduler(app)
        app.extensions["flight_scheduler"] = sched
        sched.thread = threading.Thread(
            target=sched.run, daemon=True, name="farmguard-flight-scheduler"
        )
        sched.thread.start()

    bp = Blueprint("v2", __name__)
    register_v2_cockpit_routes(bp, app, weather)
    register_v2_registry_routes(bp, app)
    register_v2_closedloop_routes(bp, app)
    app.register_blueprint(bp)
