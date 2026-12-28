"""SQLite Online Hot Backup & Migration Status Blueprint (Enterprise Data Governance)."""

from __future__ import annotations

import hashlib
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from flask import Blueprint, abort, current_app, g, jsonify, send_file

from fieldguardian.app.audit import record_audit
from fieldguardian.app.db import get_db
from fieldguardian.app.migrations import list_migrations

TZ = timezone(timedelta(hours=8))
DEFAULT_KEEP_BACKUPS = 10


def _now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def backup_directory(app=None) -> Path:
    cfg = (app or current_app).config
    explicit = cfg.get("BACKUP_DIR")
    base = Path(explicit) if explicit else (Path(cfg["DATABASE"]).resolve().parent / "backups")
    base.mkdir(parents=True, exist_ok=True)
    return base


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def create_hot_backup(
    db,
    db_path: Path,
    backup_dir: Path,
    *,
    created_by: str,
    trigger_mode: str = "manual",
    keep_latest: int = DEFAULT_KEEP_BACKUPS,
) -> dict:
    """Create a consistent SQLite snapshot using the Online Backup API without locking out readers."""
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(TZ).strftime("%Y%m%d_%H%M%S_%f")[:18]
    filename = f"farmguard_backup_{stamp}.sqlite3"
    dest = (backup_dir / filename).resolve()

    src_conn = sqlite3.connect(str(db_path), timeout=20)
    dst_conn = sqlite3.connect(str(dest))
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()

    size_bytes = dest.stat().st_size
    digest = _sha256(dest)
    now_str = _now_iso()
    cur = db.execute(
        """INSERT INTO backup_records(filename, size_bytes, sha256, trigger_mode, created_by, created_at)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (filename, size_bytes, digest, trigger_mode, created_by, now_str),
    )

    # Retention pruning: keep the newest N backups on disk and in catalog
    if keep_latest > 0:
        stale_rows = db.execute(
            "SELECT id, filename FROM backup_records ORDER BY id DESC LIMIT -1 OFFSET ?",
            (keep_latest,),
        ).fetchall()
        for row in stale_rows:
            stale_file = (backup_dir / Path(row["filename"]).name).resolve()
            if stale_file.parent == backup_dir.resolve() and stale_file.is_file():
                stale_file.unlink(missing_ok=True)
            db.execute("DELETE FROM backup_records WHERE id=?", (row["id"],))

    db.commit()
    return {
        "id": cur.lastrowid,
        "filename": filename,
        "size_bytes": size_bytes,
        "sha256": digest,
        "trigger_mode": trigger_mode,
        "created_by": created_by,
        "created_at": now_str,
    }


def setup_system_governance(app) -> None:
    bp = Blueprint("system_governance", __name__)

    @bp.get("/api/system/migrations")
    def get_migrations():
        """Return applied database schema migration history and storage metrics."""
        db = get_db()
        db_path = Path(current_app.config["DATABASE"])
        return jsonify(
            current_version=max((m["version"] for m in list_migrations(db)), default=0),
            database_size_bytes=db_path.stat().st_size if db_path.is_file() else 0,
            migrations=list_migrations(db),
        )

    @bp.get("/api/system/backups")
    def get_backups():
        """List all recorded SQLite hot backup snapshots."""
        db = get_db()
        bdir = backup_directory()
        rows = db.execute("SELECT * FROM backup_records ORDER BY id DESC").fetchall()
        items = []
        for r in rows:
            d = dict(r)
            d["exists"] = (bdir / Path(d["filename"]).name).is_file()
            items.append(d)
        return jsonify(backups=items, backup_dir=str(bdir))

    @bp.post("/api/system/backups")
    def trigger_backup():
        """Create an online consistent SQLite hot backup snapshot (Admin only)."""
        db = get_db()
        actor = g.user["username"] if g.user else "system"
        rec = create_hot_backup(
            db,
            Path(current_app.config["DATABASE"]),
            backup_directory(),
            created_by=actor,
            trigger_mode="manual",
        )
        record_audit(
            "backup.create", "database", rec["filename"], detail={"size_bytes": rec["size_bytes"]}
        )
        db.commit()
        return jsonify(rec), 201

    @bp.get("/api/system/backups/<filename>/download")
    def download_backup(filename: str):
        """Download a recorded SQLite backup file safely (Admin only)."""
        safe_name = Path(filename).name
        if safe_name != filename or not safe_name.endswith(".sqlite3"):
            abort(400, description="非法的备份文件名")
        bdir = backup_directory().resolve()
        target = (bdir / safe_name).resolve()
        if target.parent != bdir or not target.is_file():
            abort(404, description="备份文件不存在")
        record_audit("backup.download", "database", safe_name)
        get_db().commit()
        return send_file(
            target, as_attachment=True, download_name=safe_name, mimetype="application/x-sqlite3"
        )

    app.register_blueprint(bp)
