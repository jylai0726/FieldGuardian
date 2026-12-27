"""FieldGuardian AI Agent REST Blueprint (sessions, multimodal chat, HITL approval, LLM settings)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from flask import Blueprint, g, jsonify, request

from .agent_engine import QUICK_PROMPTS, run_agent_turn
from .agent_tools import TOOL_SPECS, execute_confirmed_action
from .audit import record_audit
from .db import get_db
from .llm_router import load_llm_config, save_llm_config, test_llm_connection

TZ = timezone(timedelta(hours=8))


def _now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def _safe_json(raw, default):
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(raw) if raw else default
    except Exception:
        return default


def _runtime_dir(app) -> Path:
    return Path(app.config.get("RUNTIME_DIR") or (Path(__file__).resolve().parents[1] / "runtime"))


def _serialize_action(row) -> dict:
    return {
        "action_id": row["id"],
        "session_id": row["session_id"],
        "tool_name": row["tool_name"],
        "title": row["title"],
        "summary": row["summary"],
        "args": _safe_json(row["args_json"], {}),
        "preview": _safe_json(row["preview_json"], {}),
        "safety_notes": _safe_json(row["safety_notes_json"], []),
        "blocked_by_safety": bool(row["blocked_by_safety"]),
        "status": row["status"],
        "created_by": row["created_by"],
        "decided_by": row["decided_by"],
        "result": _safe_json(row["result_json"], None),
        "created_at": row["created_at"],
        "decided_at": row["decided_at"],
    }


def _ensure_session(db, session_id: str | None, username: str, title: str, context: dict) -> str:
    if session_id:
        row = db.execute("SELECT id, username FROM agent_sessions WHERE id=?", (session_id,)).fetchone()
        if row and (row["username"] == username or g.user["role"] == "admin"):
            db.execute(
                "UPDATE agent_sessions SET updated_at=?, context_json=? WHERE id=?",
                (_now_iso(), json.dumps(context, ensure_ascii=False), session_id),
            )
            return session_id
    sid = f"ag_{uuid4().hex[:12]}"
    now = _now_iso()
    db.execute(
        "INSERT INTO agent_sessions(id, username, title, context_json, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
        (sid, username, (title or "农艺巡诊对话")[:48], json.dumps(context, ensure_ascii=False), now, now),
    )
    return sid


def setup_agent(app) -> None:
    bp = Blueprint("agent", __name__)

    @bp.get("/api/agent/status")
    def agent_status():
        db = get_db()
        cfg = load_llm_config(_runtime_dir(app), include_secret=False)
        session_count = db.execute(
            "SELECT COUNT(*) c FROM agent_sessions WHERE username=?", (g.user["username"],)
        ).fetchone()["c"]
        pending_actions = db.execute(
            "SELECT COUNT(*) c FROM agent_pending_actions WHERE status='pending'"
        ).fetchone()["c"]
        return jsonify({
            "ready": True,
            "engine_mode": "llm_function_calling" if cfg["configured"] else "deterministic_offline",
            "llm": {
                "configured": cfg["configured"],
                "model": cfg["model"] if cfg["configured"] else None,
                "source": cfg["source"],
            },
            "tools": [
                {"name": t["name"], "title": t["title"], "access": t["access"], "description": t["description"]}
                for t in TOOL_SPECS
            ],
            "quick_prompts": QUICK_PROMPTS,
            "session_count": session_count,
            "pending_actions": pending_actions,
        })

    @bp.get("/api/agent/sessions")
    def list_sessions():
        db = get_db()
        rows = db.execute(
            """SELECT s.id, s.title, s.created_at, s.updated_at,
                      (SELECT COUNT(*) FROM agent_messages m WHERE m.session_id=s.id) msg_count
               FROM agent_sessions s
               WHERE s.username=?
               ORDER BY s.updated_at DESC LIMIT 30""",
            (g.user["username"],),
        ).fetchall()
        return jsonify([dict(r) for r in rows])

    @bp.post("/api/agent/sessions")
    def create_session():
        data = request.get_json(silent=True) or {}
        db = get_db()
        sid = _ensure_session(db, None, g.user["username"], str(data.get("title") or "新农艺巡诊"), data.get("context") or {})
        db.commit()
        row = db.execute("SELECT id, title, created_at, updated_at FROM agent_sessions WHERE id=?", (sid,)).fetchone()
        return jsonify(dict(row)), 201

    @bp.delete("/api/agent/sessions/<sid>")
    def delete_session(sid):
        db = get_db()
        row = db.execute("SELECT id, username FROM agent_sessions WHERE id=?", (sid,)).fetchone()
        if not row:
            return jsonify({"error": "会话不存在"}), 404
        if row["username"] != g.user["username"] and g.user["role"] != "admin":
            return jsonify({"error": "无权删除他人会话"}), 403
        db.execute("DELETE FROM agent_sessions WHERE id=?", (sid,))
        db.commit()
        return jsonify({"deleted": sid})

    @bp.get("/api/agent/sessions/<sid>/messages")
    def list_session_messages(sid):
        db = get_db()
        sess = db.execute("SELECT * FROM agent_sessions WHERE id=?", (sid,)).fetchone()
        if not sess:
            return jsonify({"error": "会话不存在"}), 404
        if sess["username"] != g.user["username"] and g.user["role"] != "admin":
            return jsonify({"error": "无权访问他人会话"}), 403
        msgs = db.execute("SELECT * FROM agent_messages WHERE session_id=? ORDER BY id ASC", (sid,)).fetchall()
        act_rows = db.execute("SELECT * FROM agent_pending_actions WHERE session_id=?", (sid,)).fetchall()
        act_map = {r["id"]: _serialize_action(r) for r in act_rows}
        items = []
        for m in msgs:
            aids = _safe_json(m["action_ids_json"], [])
            items.append({
                "id": m["id"],
                "role": m["role"],
                "content": m["content"],
                "engine_mode": m["engine_mode"],
                "trace": _safe_json(m["trace_json"], []),
                "actions": [act_map[aid] for aid in aids if aid in act_map],
                "attachment_name": m["attachment_name"],
                "latency_ms": m["latency_ms"],
                "created_at": m["created_at"],
            })
        return jsonify({"session": dict(sess), "messages": items})

    @bp.post("/api/agent/chat")
    def agent_chat():
        db = get_db()
        tmp_path: Path | None = None
        attachment_name: str | None = None

        if request.content_type and "multipart/form-data" in request.content_type:
            user_text = (request.form.get("message") or "").strip()
            session_id = (request.form.get("session_id") or "").strip() or None
            ui_context = _safe_json(request.form.get("context"), {})
            upload = request.files.get("file")
            if upload and upload.filename:
                attachment_name = Path(upload.filename).name[:120]
                ext = Path(attachment_name).suffix.lower()
                if ext not in (".jpg", ".jpeg", ".png", ".webp", ".bmp"):
                    return jsonify({"error": "仅支持 JPG / PNG / WebP / BMP 农田影像文件"}), 400
                tmp_dir = Path(app.config["UPLOAD_DIR"]) / ".agent_tmp"
                tmp_dir.mkdir(parents=True, exist_ok=True)
                tmp_path = tmp_dir / f"{uuid4().hex}{ext}"
                raw = upload.stream.read(20 * 1024 * 1024)
                if not raw:
                    return jsonify({"error": "上传的图片内容为空"}), 400
                tmp_path.write_bytes(raw)
                if not user_text:
                    user_text = f"请帮我诊断这张叶片图片（{attachment_name}），给出病害判断、严重度分级与防治建议。"
        else:
            data = request.get_json(silent=True) or {}
            user_text = str(data.get("message") or "").strip()
            session_id = str(data.get("session_id") or "").strip() or None
            ui_context = data.get("context") if isinstance(data.get("context"), dict) else {}

        if not user_text:
            return jsonify({"error": "请输入问题或拖入一张农田叶片图片"}), 400
        if len(user_text) > 2000:
            return jsonify({"error": "单条消息请控制在 2000 字以内"}), 400

        sid = _ensure_session(db, session_id, g.user["username"], user_text[:36], ui_context)
        prior_rows = db.execute(
            "SELECT role, content FROM agent_messages WHERE session_id=? ORDER BY id ASC LIMIT 20", (sid,)
        ).fetchall()
        history = [{"role": r["role"], "content": r["content"]} for r in prior_rows]

        now = _now_iso()
        db.execute(
            """INSERT INTO agent_messages(session_id, role, content, engine_mode, attachment_name, created_at)
               VALUES (?, 'user', ?, 'user', ?, ?)""",
            (sid, user_text, attachment_name, now),
        )
        try:
            turn = run_agent_turn(
                db, app,
                session_id=sid,
                username=g.user["username"],
                user_text=user_text,
                history=history,
                ui_context=ui_context,
                image_path=tmp_path,
            )
        finally:
            if tmp_path is not None:
                tmp_path.unlink(missing_ok=True)

        action_ids = [a["action_id"] for a in turn["actions"] if a.get("action_id")]
        cur = db.execute(
            """INSERT INTO agent_messages(
                 session_id, role, content, engine_mode, trace_json, action_ids_json, latency_ms, created_at
               ) VALUES (?, 'assistant', ?, ?, ?, ?, ?, ?)""",
            (
                sid,
                turn["reply"],
                turn["engine_mode"],
                json.dumps(turn["trace"], ensure_ascii=False),
                json.dumps(action_ids, ensure_ascii=False),
                turn["latency_ms"],
                _now_iso(),
            ),
        )
        db.execute("UPDATE agent_sessions SET updated_at=? WHERE id=?", (_now_iso(), sid))
        db.commit()

        return jsonify({
            "session_id": sid,
            "message_id": cur.lastrowid,
            "reply": turn["reply"],
            "engine_mode": turn["engine_mode"],
            "trace": turn["trace"],
            "actions": turn["actions"],
            "image_diagnosis": turn["image_diagnosis"],
            "attachment_name": attachment_name,
            "latency_ms": turn["latency_ms"],
        })

    @bp.post("/api/agent/actions/<aid>/confirm")
    def confirm_action(aid):
        db = get_db()
        row = db.execute("SELECT * FROM agent_pending_actions WHERE id=?", (aid,)).fetchone()
        if not row:
            return jsonify({"error": "审批动作不存在"}), 404
        try:
            res = execute_confirmed_action(
                db, app, row, username=g.user["username"], user_role=g.user["role"]
            )
            db.commit()
            return jsonify(res)
        except PermissionError as exc:
            db.rollback()
            return jsonify({"error": str(exc)}), 403
        except ValueError as exc:
            db.rollback()
            return jsonify({"error": str(exc)}), 400

    @bp.post("/api/agent/actions/<aid>/reject")
    def reject_action(aid):
        db = get_db()
        row = db.execute("SELECT * FROM agent_pending_actions WHERE id=?", (aid,)).fetchone()
        if not row:
            return jsonify({"error": "审批动作不存在"}), 404
        if row["status"] != "pending":
            return jsonify({"error": f"当前状态为 {row['status']}，无需重复取消"}), 400
        now = _now_iso()
        db.execute(
            "UPDATE agent_pending_actions SET status='rejected', decided_by=?, decided_at=? WHERE id=?",
            (g.user["username"], now, aid),
        )
        record_audit("agent.action.rejected", "agent_action", aid, status="ok", detail=row["tool_name"])
        db.commit()
        return jsonify({"action_id": aid, "status": "rejected", "decided_by": g.user["username"], "decided_at": now})

    @bp.get("/api/agent/llm-config")
    def get_llm_config():
        return jsonify(load_llm_config(_runtime_dir(app), include_secret=False))

    @bp.put("/api/agent/llm-config")
    def put_llm_config():
        data = request.get_json(silent=True) or {}
        try:
            saved = save_llm_config(_runtime_dir(app), data)
            record_audit("agent.llm_config.updated", "llm_config", saved["model"] or "offline", status="ok")
            get_db().commit()
            return jsonify(saved)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

    @bp.post("/api/agent/llm-config/test")
    def ping_llm_config():
        data = request.get_json(silent=True) or None
        return jsonify(test_llm_connection(_runtime_dir(app), override=data))

    app.register_blueprint(bp)
