"""Generate a sanitized, distributable demo snapshot under ``seed_data/`` without touching live ``data/``.

Usage:
    uv run python scripts/prepare_seed_data.py
    uv run python scripts/prepare_seed_data.py --json
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import shutil
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from fieldguardian.app.auth import DEFAULT_PASSWORD_HASH, DEFAULT_USERNAME
from fieldguardian.common.fileio import atomic_write_via, write_json

DEMO_SEED_ACCOUNT = {
    "username": DEFAULT_USERNAME,
    "password_hash": DEFAULT_PASSWORD_HASH,
    "role": "admin",
    "display_name": "演示管理员 (404)",
    "enabled": 1,
    "must_change_password": 0,
}

EPHEMERAL_TABLES = (
    "auth_sessions",
    "phone_pairings",
    "login_attempts",
    "audit_logs",
    "agent_sessions",
    "agent_messages",
    "agent_pending_actions",
    "backup_records",
    "drone_return_files",
    "drone_returns",
)


def _table_exists(db: sqlite3.Connection, table: str) -> bool:
    return (
        db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).fetchone()
        is not None
    )


def prepare_seed_data(
    source_db: Path,
    source_uploads: Path,
    output_dir: Path,
    *,
    include_non_demo: bool = False,
) -> dict:
    """Create sanitized ``<output_dir>/farmguard.sqlite3``, ``uploads/``, and ``manifest.json``."""
    src_db = source_db.expanduser().resolve()
    src_uploads = source_uploads.expanduser().resolve()
    out_dir = output_dir.expanduser().resolve()

    if not src_db.is_file():
        raise FileNotFoundError(f"未找到源数据库：{src_db}")
    if out_dir == src_db.parent or (out_dir / "uploads") == src_uploads:
        raise ValueError("seed_data 输出目录不能与实时业务 data/ 目录相同")

    out_dir.mkdir(parents=True, exist_ok=True)
    tmp_db = out_dir / f".seed-staging-{uuid4().hex}.sqlite3"
    try:
        # 1. Read-only snapshot backup (never writes to or locks live source DB)
        with (
            contextlib.closing(sqlite3.connect(src_db.as_uri() + "?mode=ro", uri=True)) as src_conn,
            contextlib.closing(sqlite3.connect(tmp_db)) as dst_conn,
        ):
            src_conn.backup(dst_conn)

        # 2. Sanitize personal traces, sessions, ad-hoc test tasks, and soft-deleted rows
        with contextlib.closing(sqlite3.connect(tmp_db)) as db:
            db.execute("PRAGMA foreign_keys = OFF")
            for table in EPHEMERAL_TABLES:
                if _table_exists(db, table):
                    db.execute(f"DELETE FROM {table}")

            if _table_exists(db, "users"):
                # Rebuild factory demo account cleanly from independent DEMO_SEED_ACCOUNT definition
                # instead of inheriting potentially modified personal password hashes or extra users.
                db.execute("DELETE FROM users")
                user_cols = {r[1] for r in db.execute("PRAGMA table_info(users)")}
                stamp = datetime.now(UTC).isoformat(timespec="seconds")
                if {"role", "display_name", "enabled", "must_change_password", "updated_at"}.issubset(
                    user_cols
                ):
                    db.execute(
                        """INSERT INTO users(
                             username, password_hash, role, display_name,
                             enabled, must_change_password, created_at, updated_at
                           ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            DEMO_SEED_ACCOUNT["username"],
                            DEMO_SEED_ACCOUNT["password_hash"],
                            DEMO_SEED_ACCOUNT["role"],
                            DEMO_SEED_ACCOUNT["display_name"],
                            DEMO_SEED_ACCOUNT["enabled"],
                            DEMO_SEED_ACCOUNT["must_change_password"],
                            stamp,
                            stamp,
                        ),
                    )
                else:
                    db.execute(
                        "INSERT INTO users(username, password_hash, created_at) VALUES (?, ?, ?)",
                        (
                            DEMO_SEED_ACCOUNT["username"],
                            DEMO_SEED_ACCOUNT["password_hash"],
                            stamp,
                        ),
                    )

            if not include_non_demo and _table_exists(db, "tasks"):
                db.execute("DELETE FROM tasks WHERE is_demo = 0")

            if _table_exists(db, "photos"):
                db.execute("DELETE FROM photos WHERE deleted_at IS NOT NULL")
                if _table_exists(db, "tasks"):
                    db.execute("DELETE FROM photos WHERE task_id NOT IN (SELECT id FROM tasks)")

            # Clean orphaned child records referencing removed tasks/photos
            for tbl in ("predictions", "reviews", "notifications", "events", "severity_reports", "route_decisions"):
                if not _table_exists(db, tbl):
                    continue
                cols = {r[1] for r in db.execute(f"PRAGMA table_info({tbl})")}
                if "photo_id" in cols and _table_exists(db, "photos"):
                    db.execute(
                        f"DELETE FROM {tbl} WHERE photo_id IS NOT NULL AND photo_id NOT IN (SELECT id FROM photos)"
                    )
                if "task_id" in cols and _table_exists(db, "tasks"):
                    db.execute(
                        f"DELETE FROM {tbl} WHERE task_id IS NOT NULL AND task_id NOT IN (SELECT id FROM tasks)"
                    )

            if _table_exists(db, "notifications") and _table_exists(db, "reviews"):
                db.execute(
                    "DELETE FROM notifications WHERE review_id NOT IN (SELECT id FROM reviews)"
                )
            if _table_exists(db, "flight_dispatches") and _table_exists(db, "tasks"):
                db.execute(
                    "DELETE FROM flight_dispatches WHERE task_id IS NOT NULL AND task_id NOT IN (SELECT id FROM tasks)"
                )
            if _table_exists(db, "prescriptions") and _table_exists(db, "severity_reports"):
                db.execute(
                    "DELETE FROM prescriptions WHERE severity_report_id NOT IN (SELECT id FROM severity_reports)"
                )
            if _table_exists(db, "dispense_orders") and _table_exists(db, "prescriptions"):
                db.execute(
                    "DELETE FROM dispense_orders WHERE prescription_id NOT IN (SELECT id FROM prescriptions)"
                )
            if _table_exists(db, "spray_missions") and _table_exists(db, "prescriptions"):
                db.execute(
                    "DELETE FROM spray_missions WHERE prescription_id NOT IN (SELECT id FROM prescriptions)"
                )
            if _table_exists(db, "followup_schedules") and _table_exists(db, "spray_missions"):
                db.execute(
                    "DELETE FROM followup_schedules WHERE spray_mission_id NOT IN (SELECT id FROM spray_missions)"
                )
            if _table_exists(db, "efficacy_evaluations") and _table_exists(db, "spray_missions"):
                db.execute(
                    "DELETE FROM efficacy_evaluations WHERE spray_mission_id NOT IN (SELECT id FROM spray_missions)"
                )

            db.commit()
            db.execute("VACUUM")
            integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
            if integrity != "ok":
                raise RuntimeError(f"SQLite integrity_check 失败：{integrity}")
            db.execute("PRAGMA foreign_keys = ON")
            fk_issues = db.execute("PRAGMA foreign_key_check").fetchall()
            if fk_issues:
                raise RuntimeError(
                    f"SQLite foreign_key_check 失败（{len(fk_issues)} 条外键异常）：{fk_issues[:5]}"
                )

            referenced_keys = [
                r[0]
                for r in db.execute(
                    "SELECT DISTINCT storage_key FROM photos WHERE storage_key IS NOT NULL AND storage_key != ''"
                ).fetchall()
            ]
            tables = [
                r[0]
                for r in db.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
                )
            ]
            counts = {
                t: db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables
            }

        # 3. Atomically write sanitized DB to seed_data/farmguard.sqlite3
        dst_db = out_dir / "farmguard.sqlite3"
        atomic_write_via(dst_db, lambda target: shutil.copy2(tmp_db, target))

        # 4. Copy ONLY referenced demo uploads into seed_data/uploads/
        dst_uploads = out_dir / "uploads"
        staging_uploads = out_dir / f".uploads-staging-{uuid4().hex}"
        staging_uploads.mkdir(parents=True, exist_ok=True)
        copied = 0
        missing_files: list[str] = []
        try:
            for key in referenced_keys:
                rel = Path(key)
                if rel.is_absolute() or ".." in rel.parts:
                    continue
                src_file = src_uploads / rel
                if src_file.is_file():
                    target_file = staging_uploads / rel
                    target_file.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src_file, target_file)
                    copied += 1
                else:
                    missing_files.append(key)

            backup_old = None
            if dst_uploads.exists():
                backup_old = out_dir / f".uploads-old-{uuid4().hex}"
                dst_uploads.rename(backup_old)
            staging_uploads.rename(dst_uploads)
            if backup_old is not None:
                shutil.rmtree(backup_old, ignore_errors=True)
        finally:
            if staging_uploads.exists():
                shutil.rmtree(staging_uploads, ignore_errors=True)

        db_sha256 = hashlib.sha256(dst_db.read_bytes()).hexdigest()
        manifest = {
            "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "source_db": str(src_db.name),
            "include_non_demo": include_non_demo,
            "demo_account": DEMO_SEED_ACCOUNT["username"],
            "demo_account_rebuilt": True,
            "foreign_key_violations": 0,
            "db_sha256": db_sha256,
            "db_size_bytes": dst_db.stat().st_size,
            "upload_files_copied": copied,
            "upload_files_missing": missing_files,
            "table_counts": counts,
            "manual_review_notice": "只读校验无法代替对演示图片内容与分发授权的人工确认，对外发布前请人工复核 seed_data/uploads/。",
        }
        write_json(out_dir / "manifest.json", manifest)
        return manifest
    finally:
        tmp_db.unlink(missing_ok=True)


def main() -> int:
    repo = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Prepare sanitized seed_data/ for desktop packaging.")
    parser.add_argument(
        "--source-db",
        type=Path,
        default=repo / "data" / "farmguard.sqlite3",
        help="Live workspace SQLite path (read-only).",
    )
    parser.add_argument(
        "--source-uploads",
        type=Path,
        default=repo / "data" / "uploads",
        help="Live workspace uploads directory (read-only).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=repo / "seed_data",
        help="Target curated seed_data directory.",
    )
    parser.add_argument(
        "--include-non-demo",
        action="store_true",
        help="Keep is_demo=0 tasks (default strips ad-hoc non-demo tasks).",
    )
    parser.add_argument("--json", action="store_true", help="Print manifest JSON only.")
    args = parser.parse_args()

    manifest = prepare_seed_data(
        args.source_db,
        args.source_uploads,
        args.output,
        include_non_demo=args.include_non_demo,
    )
    if args.json:
        print(json.dumps(manifest, ensure_ascii=False, indent=2))
    else:
        c = manifest["table_counts"]
        print(
            f"[OK] Prepared sanitized seed_data at {args.output}: "
            f"tasks={c.get('tasks', 0)}, photos={c.get('photos', 0)}, uploads={manifest['upload_files_copied']}, "
            f"users={c.get('users', 0)}, auth_sessions={c.get('auth_sessions', 0)}, "
            f"agent_messages={c.get('agent_messages', 0)}, audit_logs={c.get('audit_logs', 0)}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
