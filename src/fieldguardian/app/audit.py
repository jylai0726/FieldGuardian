"""Immutable Audit Trail service & CSV export API for enterprise compliance."""

from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timedelta, timezone

from flask import Blueprint, Response, g, jsonify, request

from fieldguardian.app.db import get_db

TZ = timezone(timedelta(hours=8))


def _now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def record_audit(
    action: str,
    resource_type: str,
    resource_id: str | int = "",
    *,
    status: str = "ok",
    detail: dict | str | None = None,
    actor: str | None = None,
    actor_role: str | None = None,
) -> None:
    """Append an immutable audit log record inside the current request's SQLite transaction."""
    user = getattr(g, "user", None)
    resolved_actor = actor or (user["username"] if user else "anonymous")
    resolved_role = actor_role or (
        user["role"] if user and "role" in tuple(user.keys()) else "anonymous"
    )
    payload = (
        json.dumps(detail, ensure_ascii=False)
        if isinstance(detail, dict)
        else json.dumps({"message": str(detail)}, ensure_ascii=False)
        if detail
        else "{}"
    )
    ip_addr = ""
    try:
        ip_addr = request.remote_addr or ""
    except RuntimeError:
        ip_addr = "local"
    req_id = getattr(g, "request_id", "") or ""
    try:
        db = get_db()
        db.execute(
            """INSERT INTO audit_logs
               (actor, actor_role, action, resource_type, resource_id, status, detail_json, ip_address, request_id, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                str(resolved_actor)[:100],
                str(resolved_role)[:40],
                str(action)[:80],
                str(resource_type)[:60],
                str(resource_id)[:120],
                str(status)[:30],
                payload[:4000],
                str(ip_addr)[:64],
                str(req_id)[:64],
                _now_iso(),
            ),
        )
    except Exception:
        # Audit helper must never crash an error response path if table is unavailable
        pass


def _query_audit_logs(
    db, *, actor: str = "", action: str = "", resource_type: str = "", limit: int = 100
):
    conds, params = [], []
    if actor:
        conds.append("actor=?")
        params.append(actor)
    if action:
        conds.append("action LIKE ?")
        params.append(f"%{action}%")
    if resource_type:
        conds.append("resource_type=?")
        params.append(resource_type)
    where = (" WHERE " + " AND ".join(conds)) if conds else ""
    safe_limit = max(1, min(500, int(limit)))
    rows = db.execute(
        f"SELECT * FROM audit_logs{where} ORDER BY id DESC LIMIT ?",
        [*params, safe_limit],
    ).fetchall()
    items = []
    for r in rows:
        d = dict(r)
        try:
            d["detail"] = json.loads(d.pop("detail_json") or "{}")
        except Exception:
            d["detail"] = {}
        items.append(d)
    return items


def setup_audit(app) -> None:
    bp = Blueprint("audit", __name__)

    @bp.get("/api/audit-logs")
    def list_audit_logs():
        """Query immutable operation audit trail (Admin / Agronomist)."""
        items = _query_audit_logs(
            get_db(),
            actor=(request.args.get("actor") or "").strip(),
            action=(request.args.get("action") or "").strip(),
            resource_type=(request.args.get("resource_type") or "").strip(),
            limit=request.args.get("limit", default=100, type=int),
        )
        return jsonify(logs=items, count=len(items))

    @bp.get("/api/audit-logs/export")
    def export_audit_logs():
        """Export operation audit trail as UTF-8 BOM CSV for Excel and thesis archival."""
        items = _query_audit_logs(
            get_db(),
            actor=(request.args.get("actor") or "").strip(),
            action=(request.args.get("action") or "").strip(),
            resource_type=(request.args.get("resource_type") or "").strip(),
            limit=500,
        )
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(
            [
                "ID",
                "时间",
                "操作人",
                "角色",
                "动作",
                "资源类型",
                "资源标识",
                "状态",
                "来源IP",
                "请求ID",
                "详情",
            ]
        )
        for it in items:
            writer.writerow(
                [
                    it["id"],
                    it["created_at"],
                    it["actor"],
                    it["actor_role"],
                    it["action"],
                    it["resource_type"],
                    it["resource_id"],
                    it["status"],
                    it["ip_address"],
                    it["request_id"],
                    json.dumps(it["detail"], ensure_ascii=False),
                ]
            )
        csv_bytes = ("\ufeff" + buf.getvalue()).encode("utf-8")
        return Response(
            csv_bytes,
            mimetype="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="farmguard-audit-logs.csv"'},
        )

    app.register_blueprint(bp)
