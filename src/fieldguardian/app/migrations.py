"""Versioned, idempotent SQLite schema migration runner for FieldGuardian."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

TZ = timezone(timedelta(hours=8))

MIGRATIONS_TABLE_DDL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
  version INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  checksum TEXT NOT NULL,
  applied_at TEXT NOT NULL
);
"""


def _now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def _table_columns(db, table: str) -> set[str]:
    return {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}


def _m001_legacy_core_columns(db) -> None:
    photo_cols = _table_columns(db, "photos")
    for col in ("deleted_at", "deleted_by"):
        if col not in photo_cols:
            db.execute(f"ALTER TABLE photos ADD COLUMN {col} TEXT")

    field_cols = _table_columns(db, "fields")
    for col in ("latitude", "longitude"):
        if col not in field_cols:
            db.execute(f"ALTER TABLE fields ADD COLUMN {col} REAL")


def _m002_v2_closed_loop_columns(db) -> None:
    task_cols = _table_columns(db, "tasks")
    for col, ddl in (
        ("zone_id", "TEXT REFERENCES sensor_zones(id)"),
        ("mission_type", "TEXT NOT NULL DEFAULT 'scout'"),
        ("dispatch_id", "INTEGER"),
        ("linked_spray_id", "INTEGER"),
    ):
        if col not in task_cols:
            db.execute(f"ALTER TABLE tasks ADD COLUMN {col} {ddl}")

    pred_cols = _table_columns(db, "predictions")
    for col, ddl in (
        ("model_id", "TEXT"),
        ("task_type", "TEXT"),
        ("severity_level", "INTEGER"),
        ("lesion_area_ratio", "REAL"),
    ):
        if col not in pred_cols:
            db.execute(f"ALTER TABLE predictions ADD COLUMN {col} {ddl}")

    zone_cols = _table_columns(db, "sensor_zones")
    had_soil_type = "soil_type" in zone_cols
    for col, ddl in (
        ("region", "TEXT DEFAULT ''"),
        ("soil_type", "TEXT NOT NULL DEFAULT '潮土'"),
        ("soil_ph", "REAL NOT NULL DEFAULT 7.1"),
        ("soil_n_mgkg", "REAL NOT NULL DEFAULT 92.0"),
        ("soil_zn_mgkg", "REAL NOT NULL DEFAULT 1.35"),
        ("soil_b_mgkg", "REAL NOT NULL DEFAULT 0.65"),
        ("soil_fe_mgkg", "REAL NOT NULL DEFAULT 14.5"),
    ):
        if col not in zone_cols:
            db.execute(f"ALTER TABLE sensor_zones ADD COLUMN {col} {ddl}")
    if not had_soil_type:
        db.execute(
            "UPDATE sensor_zones SET soil_type='潮土', soil_ph=7.6, soil_n_mgkg=96.0, "
            "soil_zn_mgkg=0.85, soil_b_mgkg=0.62, soil_fe_mgkg=12.4 WHERE id='zone_1'"
        )
        db.execute(
            "UPDATE sensor_zones SET soil_type='砂壤土', soil_ph=6.9, soil_n_mgkg=88.0, "
            "soil_zn_mgkg=1.45, soil_b_mgkg=0.72, soil_fe_mgkg=15.8 WHERE id='zone_2'"
        )

    pest_cols = _table_columns(db, "pesticide_catalog")
    if "measured_efficacy_score" not in pest_cols:
        db.execute("ALTER TABLE pesticide_catalog ADD COLUMN measured_efficacy_score REAL")
    if "efficacy_samples" not in pest_cols:
        db.execute(
            "ALTER TABLE pesticide_catalog ADD COLUMN efficacy_samples INTEGER NOT NULL DEFAULT 0"
        )


def _m003_rbac_users_and_lockout(db) -> None:
    user_cols = _table_columns(db, "users")
    for col, ddl in (
        ("role", "TEXT NOT NULL DEFAULT 'admin'"),
        ("display_name", "TEXT"),
        ("enabled", "INTEGER NOT NULL DEFAULT 1"),
        ("must_change_password", "INTEGER NOT NULL DEFAULT 0"),
        ("updated_at", "TEXT"),
    ):
        if col not in user_cols:
            db.execute(f"ALTER TABLE users ADD COLUMN {col} {ddl}")

    db.execute(
        """CREATE TABLE IF NOT EXISTS login_attempts (
             id INTEGER PRIMARY KEY AUTOINCREMENT,
             username TEXT NOT NULL,
             remote_addr TEXT NOT NULL,
             attempted_at REAL NOT NULL
           )"""
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_login_attempts_addr ON login_attempts(remote_addr, attempted_at)"
    )


def _m004_audit_logs(db) -> None:
    db.execute(
        """CREATE TABLE IF NOT EXISTS audit_logs (
             id INTEGER PRIMARY KEY AUTOINCREMENT,
             actor TEXT NOT NULL,
             actor_role TEXT NOT NULL,
             action TEXT NOT NULL,
             resource_type TEXT NOT NULL,
             resource_id TEXT NOT NULL DEFAULT '',
             status TEXT NOT NULL DEFAULT 'ok',
             detail_json TEXT NOT NULL DEFAULT '{}',
             ip_address TEXT NOT NULL DEFAULT '',
             request_id TEXT NOT NULL DEFAULT '',
             created_at TEXT NOT NULL
           )"""
    )
    db.execute("CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_logs(created_at DESC)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_audit_actor_action ON audit_logs(actor, action)")


def _m005_backup_records(db) -> None:
    db.execute(
        """CREATE TABLE IF NOT EXISTS backup_records (
             id INTEGER PRIMARY KEY AUTOINCREMENT,
             filename TEXT NOT NULL UNIQUE,
             size_bytes INTEGER NOT NULL,
             sha256 TEXT NOT NULL,
             trigger_mode TEXT NOT NULL DEFAULT 'manual',
             created_by TEXT NOT NULL,
             created_at TEXT NOT NULL
           )"""
    )
    db.execute("CREATE INDEX IF NOT EXISTS idx_backups_created ON backup_records(created_at DESC)")


def _m006_agent_sessions_and_actions(db) -> None:
    db.execute(
        """CREATE TABLE IF NOT EXISTS agent_sessions (
             id TEXT PRIMARY KEY,
             username TEXT NOT NULL,
             title TEXT NOT NULL,
             context_json TEXT NOT NULL DEFAULT '{}',
             created_at TEXT NOT NULL,
             updated_at TEXT NOT NULL
           )"""
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_sessions_user ON agent_sessions(username, updated_at DESC)"
    )
    db.execute(
        """CREATE TABLE IF NOT EXISTS agent_messages (
             id INTEGER PRIMARY KEY AUTOINCREMENT,
             session_id TEXT NOT NULL REFERENCES agent_sessions(id) ON DELETE CASCADE,
             role TEXT NOT NULL,
             content TEXT NOT NULL,
             engine_mode TEXT NOT NULL DEFAULT 'deterministic_offline',
             trace_json TEXT NOT NULL DEFAULT '[]',
             action_ids_json TEXT NOT NULL DEFAULT '[]',
             attachment_name TEXT,
             latency_ms REAL NOT NULL DEFAULT 0.0,
             created_at TEXT NOT NULL
           )"""
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_messages_session ON agent_messages(session_id, id ASC)"
    )
    db.execute(
        """CREATE TABLE IF NOT EXISTS agent_pending_actions (
             id TEXT PRIMARY KEY,
             session_id TEXT NOT NULL REFERENCES agent_sessions(id) ON DELETE CASCADE,
             tool_name TEXT NOT NULL,
             title TEXT NOT NULL,
             summary TEXT NOT NULL,
             args_json TEXT NOT NULL DEFAULT '{}',
             preview_json TEXT NOT NULL DEFAULT '{}',
             safety_notes_json TEXT NOT NULL DEFAULT '[]',
             blocked_by_safety INTEGER NOT NULL DEFAULT 0,
             status TEXT NOT NULL DEFAULT 'pending',
             created_by TEXT NOT NULL,
             decided_by TEXT,
             result_json TEXT,
             created_at TEXT NOT NULL,
             decided_at TEXT
           )"""
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_actions_session ON agent_pending_actions(session_id, created_at DESC)"
    )


MIGRATIONS: list[tuple[int, str, Callable]] = [
    (1, "V001_legacy_core_columns", _m001_legacy_core_columns),
    (2, "V002_v2_closed_loop_columns", _m002_v2_closed_loop_columns),
    (3, "V003_rbac_users_and_lockout", _m003_rbac_users_and_lockout),
    (4, "V004_immutable_audit_logs", _m004_audit_logs),
    (5, "V005_sqlite_backup_records", _m005_backup_records),
    (6, "V006_agent_sessions_and_actions", _m006_agent_sessions_and_actions),
]


def _checksum(version: int, name: str) -> str:
    return hashlib.sha256(f"{version}:{name}".encode()).hexdigest()[:16]


def run_migrations(db) -> list[int]:
    """Apply all pending migrations inside an IMMEDIATE transaction (safe across concurrent startups)."""
    db.execute(MIGRATIONS_TABLE_DDL)
    db.execute("BEGIN IMMEDIATE")
    applied = {row["version"] for row in db.execute("SELECT version FROM schema_migrations")}
    newly_applied: list[int] = []
    stamp = _now_iso()
    for version, name, fn in MIGRATIONS:
        if version in applied:
            continue
        fn(db)
        db.execute(
            "INSERT INTO schema_migrations(version, name, checksum, applied_at) VALUES (?, ?, ?, ?)",
            (version, name, _checksum(version, name), stamp),
        )
        newly_applied.append(version)
    db.commit()
    return newly_applied


def list_migrations(db) -> list[dict]:
    rows = db.execute(
        "SELECT version, name, checksum, applied_at FROM schema_migrations ORDER BY version ASC"
    ).fetchall()
    return [dict(r) for r in rows]
