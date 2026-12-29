"""FieldGuardian AI Agent REST Blueprint (sessions, multimodal chat, HITL approval, LLM settings)."""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from flask import Blueprint, Response, g, jsonify, request, stream_with_context

from fieldguardian.app.agent_alerts import scan_proactive_alerts
from fieldguardian.app.agent_engine import QUICK_PROMPTS, iter_agent_turn, run_agent_turn
from fieldguardian.app.agent_extensions import validate_dispatch_on_site_execution
from fieldguardian.app.agent_reinspection import (
    analyze_reinspection_needs,
    get_field_reinspection_timeline,
    update_reinspection_todo,
)
from fieldguardian.app.agent_tools import (
    TOOL_SPECS,
    ActionConflictError,
    execute_confirmed_action,
    reject_pending_action,
)
from fieldguardian.app.audit import record_audit
from fieldguardian.app.db import get_db
from fieldguardian.app.llm_router import load_llm_config, save_llm_config, test_llm_connection
from fieldguardian.common.paths import user_config_dir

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
    if app.config.get("USER_CONFIG_DIR"):
        return Path(app.config["USER_CONFIG_DIR"])
    if app.config.get("RUNTIME_DIR"):
        return Path(app.config["RUNTIME_DIR"])
    return user_config_dir()


def _row_val(row, key: str, default=None):
    try:
        v = row[key]
        return default if v is None else v
    except (KeyError, IndexError, TypeError):
        return default


def _serialize_action(row) -> dict:
    return {
        "action_id": row["id"],
        "session_id": row["session_id"],
        "turn_id": _row_val(row, "turn_id"),
        "tool_name": row["tool_name"],
        "title": row["title"],
        "summary": row["summary"],
        "args": _safe_json(row["args_json"], {}),
        "preview": _safe_json(row["preview_json"], {}),
        "safety_notes": _safe_json(row["safety_notes_json"], []),
        "blocked_by_safety": bool(row["blocked_by_safety"]),
        "status": row["status"],
        "plan_id": _row_val(row, "plan_id"),
        "plan_version": _row_val(row, "plan_version", 1),
        "expires_at": _row_val(row, "expires_at"),
        "revalidation_diff": _safe_json(_row_val(row, "revalidation_diff_json"), None),
        "execution_status": _row_val(row, "execution_status", "idle"),
        "created_by": row["created_by"],
        "decided_by": row["decided_by"],
        "result": _safe_json(row["result_json"], None),
        "created_at": row["created_at"],
        "decided_at": row["decided_at"],
    }


def _ensure_session(db, session_id: str | None, username: str, title: str, context: dict) -> str:
    if session_id:
        row = db.execute(
            "SELECT id, username FROM agent_sessions WHERE id=?", (session_id,)
        ).fetchone()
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
        (
            sid,
            username,
            (title or "农艺巡诊对话")[:48],
            json.dumps(context, ensure_ascii=False),
            now,
            now,
        ),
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
        alerts_info = scan_proactive_alerts(db, app)
        return jsonify(
            {
                "ready": True,
                "sse_stream": True,
                "multi_photo_consultation": True,
                "fleet_scheduler": True,
                "engine_mode": "llm_function_calling"
                if cfg["configured"]
                else "deterministic_offline",
                "llm": {
                    "configured": cfg["configured"],
                    "model": cfg["model"] if cfg["configured"] else None,
                    "source": cfg["source"],
                },
                "tools": [
                    {
                        "name": t["name"],
                        "title": t["title"],
                        "access": t["access"],
                        "description": t["description"],
                    }
                    for t in TOOL_SPECS
                ],
                "quick_prompts": QUICK_PROMPTS,
                "session_count": session_count,
                "pending_actions": pending_actions,
                "alerts_summary": {
                    "total": alerts_info["total"],
                    "critical_count": alerts_info["critical_count"],
                    "high_count": alerts_info["high_count"],
                },
            }
        )

    @bp.get("/api/agent/alerts")
    def agent_alerts():
        page = request.args.get("page", 1, type=int) or 1
        page_size = request.args.get("page_size", 20, type=int) or 20
        include_all = str(request.args.get("include_all", "")).lower() in ("1", "true", "yes")
        db = get_db()
        res = scan_proactive_alerts(
            db, app, page=page, page_size=page_size, include_all=include_all
        )
        db.commit()
        return jsonify(res)

    @bp.get("/api/agent/reinspection")
    def agent_reinspection():
        db = get_db()
        zone_id = (request.args.get("zone_id") or "").strip() or None
        window_hours = request.args.get("window_hours", 72, type=int) or 72
        page = request.args.get("page", 1, type=int) or 1
        page_size = request.args.get("page_size", 20, type=int) or 20
        include_completed = str(request.args.get("include_completed", "")).lower() in (
            "1",
            "true",
            "yes",
        )
        res = analyze_reinspection_needs(
            db,
            app,
            zone_id=zone_id,
            window_hours=window_hours,
            sync_todos=True,
            page=page,
            page_size=page_size,
            include_completed=include_completed,
        )
        db.commit()
        return jsonify(res)

    @bp.get("/api/agent/reinspection/timeline")
    def agent_reinspection_timeline():
        zone_id = (request.args.get("zone_id") or "").strip() or None
        field_id = request.args.get("field_id", type=int)
        scope = (request.args.get("scope") or "real").strip()
        if scope not in ("real", "demo", "all"):
            scope = "real"
        limit = request.args.get("limit", 40, type=int) or 40
        return jsonify(
            get_field_reinspection_timeline(
                get_db(),
                zone_id=zone_id,
                field_id=field_id,
                scope=scope,
                limit=limit,
            )
        )

    @bp.post("/api/agent/reinspection/todos/<tid>/<action>")
    def agent_reinspection_todo_action(tid, action):
        db = get_db()
        data = request.get_json(silent=True) or {}
        try:
            res = update_reinspection_todo(
                db,
                tid,
                action,
                username=g.user["username"],
                snooze_hours=int(data.get("snooze_hours") or 4),
            )
            db.commit()
            return jsonify(res)
        except ValueError as exc:
            db.rollback()
            return jsonify({"error": str(exc)}), 400

    @bp.get("/api/agent/plans/<pid>")
    def get_agent_plan(pid):
        row = get_db().execute("SELECT * FROM agent_flight_plans WHERE id=?", (pid,)).fetchone()
        if not row:
            return jsonify({"error": "排班计划不存在"}), 404
        return jsonify(
            {
                "plan_id": row["id"],
                "version": row["version"],
                "session_id": row["session_id"],
                "mission_type": row["mission_type"],
                "horizon_hours": row["horizon_hours"],
                "drone_count": row["drone_count"],
                "is_draft_only": bool(row["is_draft_only"]),
                "missing_evidence": _safe_json(row["missing_evidence_json"], []),
                "plan": _safe_json(row["plan_json"], {}),
                "status": row["status"],
                "created_by": row["created_by"],
                "created_at": row["created_at"],
                "expires_at": row["expires_at"],
            }
        )

    @bp.post("/api/agent/dispatches/<int:did>/execute")
    def execute_scheduled_dispatch(did):
        db = get_db()
        data = request.get_json(silent=True) or {}
        try:
            res = validate_dispatch_on_site_execution(
                db,
                app,
                did,
                operator=g.user["username"],
                force_override=bool(data.get("force_override", False)),
            )
            db.commit()
            status_code = 200 if res.get("can_execute", True) else 409
            return jsonify(res), status_code
        except ValueError as exc:
            db.rollback()
            return jsonify({"error": str(exc)}), 400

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
        sid = _ensure_session(
            db,
            None,
            g.user["username"],
            str(data.get("title") or "新农艺巡诊"),
            data.get("context") or {},
        )
        db.commit()
        row = db.execute(
            "SELECT id, title, created_at, updated_at FROM agent_sessions WHERE id=?", (sid,)
        ).fetchone()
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
        msgs = db.execute(
            "SELECT * FROM agent_messages WHERE session_id=? ORDER BY id ASC", (sid,)
        ).fetchall()
        act_rows = db.execute(
            "SELECT * FROM agent_pending_actions WHERE session_id=?", (sid,)
        ).fetchall()
        act_map = {r["id"]: _serialize_action(r) for r in act_rows}
        items = []
        for m in msgs:
            aids = _safe_json(m["action_ids_json"], [])
            items.append(
                {
                    "id": m["id"],
                    "role": m["role"],
                    "content": m["content"],
                    "engine_mode": m["engine_mode"],
                    "trace": _safe_json(m["trace_json"], []),
                    "actions": [act_map[aid] for aid in aids if aid in act_map],
                    "attachment_name": m["attachment_name"],
                    "latency_ms": m["latency_ms"],
                    "created_at": m["created_at"],
                }
            )
        return jsonify({"session": dict(sess), "messages": items})

    def _parse_chat_input():
        tmp_paths: list[Path] = []
        attachment_names: list[str] = []

        def _cleanup_tmps():
            for p in tmp_paths:
                p.unlink(missing_ok=True)

        if request.content_type and "multipart/form-data" in request.content_type:
            user_text = (request.form.get("message") or "").strip()
            session_id = (request.form.get("session_id") or "").strip() or None
            ui_context = _safe_json(request.form.get("context"), {})
            uploads = [u for u in request.files.getlist("files") if u and u.filename]
            single_u = request.files.get("file")
            if single_u and single_u.filename and single_u not in uploads:
                uploads.insert(0, single_u)
            if len(uploads) > 5:
                return None, (jsonify({"error": "单次多图田间会诊最多上传 5 张叶片图片"}), 400)
            tmp_dir = Path(app.config["UPLOAD_DIR"]) / ".agent_tmp"
            if uploads:
                tmp_dir.mkdir(parents=True, exist_ok=True)
            for upload in uploads:
                fname = Path(upload.filename).name[:120]
                ext = Path(fname).suffix.lower()
                if ext not in (".jpg", ".jpeg", ".png", ".webp", ".bmp"):
                    _cleanup_tmps()
                    return None, (
                        jsonify({"error": "仅支持 JPG / PNG / WebP / BMP 农田影像文件"}),
                        400,
                    )
                raw = upload.stream.read(20 * 1024 * 1024)
                if not raw:
                    _cleanup_tmps()
                    return None, (jsonify({"error": f"上传的图片「{fname}」内容为空"}), 400)
                safe_stem = (
                    re.sub(r"[^0-9A-Za-z_\-\u4e00-\u9fff]+", "_", Path(fname).stem)[:40] or "leaf"
                )
                tpath = tmp_dir / f"{uuid4().hex[:8]}_{safe_stem}{ext}"
                tpath.write_bytes(raw)
                tmp_paths.append(tpath)
                attachment_names.append(fname)

            if tmp_paths and not user_text:
                if len(tmp_paths) >= 2:
                    user_text = (
                        f"请对这 {len(tmp_paths)} 张叶片照片（{'、'.join(attachment_names)}）执行多图田间会诊，"
                        "汇总地块病情指数并交叉核验土壤微素鉴别是否缺素，起草杀菌剂+叶面微肥联合处方。"
                    )
                else:
                    user_text = f"请帮我诊断这张叶片图片（{attachment_names[0]}），给出病害判断、严重度分级与防治建议。"
        else:
            data = request.get_json(silent=True) or {}
            user_text = str(data.get("message") or "").strip()
            session_id = str(data.get("session_id") or "").strip() or None
            ui_context = data.get("context") if isinstance(data.get("context"), dict) else {}

        if not user_text:
            _cleanup_tmps()
            return None, (jsonify({"error": "请输入问题或拖入 1–5 张农田叶片图片"}), 400)
        if len(user_text) > 2000:
            _cleanup_tmps()
            return None, (jsonify({"error": "单条消息请控制在 2000 字以内"}), 400)

        attachment_name = (
            (
                "、".join(attachment_names)[:180]
                if len(attachment_names) > 1
                else attachment_names[0]
            )
            if attachment_names
            else None
        )
        return (user_text, session_id, ui_context, tmp_paths, attachment_name), None

    def _sse(event_name: str, data: dict) -> str:
        return f"event: {event_name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"

    @bp.post("/api/agent/chat")
    def agent_chat():
        db = get_db()
        parsed, err_resp = _parse_chat_input()
        if err_resp is not None:
            return err_resp
        user_text, session_id, ui_context, tmp_paths, attachment_name = parsed

        sid = _ensure_session(db, session_id, g.user["username"], user_text[:36], ui_context)
        prior_rows = db.execute(
            "SELECT role, content FROM agent_messages WHERE session_id=? ORDER BY id ASC LIMIT 20",
            (sid,),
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
                db,
                app,
                session_id=sid,
                username=g.user["username"],
                user_text=user_text,
                history=history,
                ui_context=ui_context,
                image_paths=tmp_paths,
            )
        finally:
            for p in tmp_paths:
                p.unlink(missing_ok=True)

        action_ids = [a["action_id"] for a in turn["actions"] if a.get("action_id")]
        cur = db.execute(
            """INSERT INTO agent_messages(
                 session_id, role, content, engine_mode, trace_json, action_ids_json, latency_ms, turn_id, created_at
               ) VALUES (?, 'assistant', ?, ?, ?, ?, ?, ?, ?)""",
            (
                sid,
                turn["reply"],
                turn["engine_mode"],
                json.dumps(turn["trace"], ensure_ascii=False),
                json.dumps(action_ids, ensure_ascii=False),
                turn["latency_ms"],
                turn.get("turn_id"),
                _now_iso(),
            ),
        )
        db.execute("UPDATE agent_sessions SET updated_at=? WHERE id=?", (_now_iso(), sid))
        db.commit()

        return jsonify(
            {
                "session_id": sid,
                "turn_id": turn.get("turn_id"),
                "message_id": cur.lastrowid,
                "reply": turn["reply"],
                "engine_mode": turn["engine_mode"],
                "fallback_from": turn.get("fallback_from"),
                "trace": turn["trace"],
                "actions": turn["actions"],
                "image_diagnosis": turn["image_diagnosis"],
                "consultation": turn.get("consultation"),
                "attachment_name": attachment_name,
                "latency_ms": turn["latency_ms"],
            }
        )

    @bp.post("/api/agent/chat/stream")
    def agent_chat_stream():
        """Server-Sent Events streaming endpoint for real-time tool trace, HITL cards & progressive tokens."""
        db = get_db()
        parsed, err_resp = _parse_chat_input()
        if err_resp is not None:
            return err_resp
        user_text, session_id, ui_context, tmp_paths, attachment_name = parsed
        username = g.user["username"]

        sid = _ensure_session(db, session_id, username, user_text[:36], ui_context)
        prior_rows = db.execute(
            "SELECT role, content FROM agent_messages WHERE session_id=? ORDER BY id ASC LIMIT 20",
            (sid,),
        ).fetchall()
        history = [{"role": r["role"], "content": r["content"]} for r in prior_rows]
        db.execute(
            """INSERT INTO agent_messages(session_id, role, content, engine_mode, attachment_name, created_at)
               VALUES (?, 'user', ?, 'user', ?, ?)""",
            (sid, user_text, attachment_name, _now_iso()),
        )
        db.commit()

        @stream_with_context
        def _generate():
            stream_db = get_db()
            turn: dict | None = None
            try:
                yield _sse("session", {"session_id": sid, "attachment_name": attachment_name})
                for ev_name, payload in iter_agent_turn(
                    stream_db,
                    app,
                    session_id=sid,
                    username=username,
                    user_text=user_text,
                    history=history,
                    ui_context=ui_context,
                    image_paths=tmp_paths,
                    stream_tokens=True,
                ):
                    if ev_name == "_result":
                        turn = payload
                    else:
                        yield _sse(ev_name, payload)

                if turn is None:
                    turn = {
                        "reply": "",
                        "engine_mode": "deterministic_offline",
                        "trace": [],
                        "actions": [],
                        "image_diagnosis": None,
                        "consultation": None,
                        "latency_ms": 0.0,
                    }

                action_ids = [a["action_id"] for a in turn["actions"] if a.get("action_id")]
                cur = stream_db.execute(
                    """INSERT INTO agent_messages(
                         session_id, role, content, engine_mode, trace_json, action_ids_json, latency_ms, turn_id, created_at
                       ) VALUES (?, 'assistant', ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        sid,
                        turn["reply"],
                        turn["engine_mode"],
                        json.dumps(turn["trace"], ensure_ascii=False),
                        json.dumps(action_ids, ensure_ascii=False),
                        turn["latency_ms"],
                        turn.get("turn_id"),
                        _now_iso(),
                    ),
                )
                stream_db.execute(
                    "UPDATE agent_sessions SET updated_at=? WHERE id=?", (_now_iso(), sid)
                )
                stream_db.commit()

                yield _sse(
                    "done",
                    {
                        "session_id": sid,
                        "turn_id": turn.get("turn_id"),
                        "message_id": cur.lastrowid,
                        "reply": turn["reply"],
                        "engine_mode": turn["engine_mode"],
                        "fallback_from": turn.get("fallback_from"),
                        "trace": turn["trace"],
                        "actions": turn["actions"],
                        "image_diagnosis": turn["image_diagnosis"],
                        "consultation": turn.get("consultation"),
                        "attachment_name": attachment_name,
                        "latency_ms": turn["latency_ms"],
                    },
                )
            except GeneratorExit:
                stream_db.rollback()
                return
            except Exception as exc:
                stream_db.rollback()
                yield _sse("error", {"error": str(exc)})
            finally:
                for p in tmp_paths:
                    p.unlink(missing_ok=True)

        return Response(
            _generate(),
            mimetype="text/event-stream",
            headers={
                "Cache-Control": "no-cache, no-transform",
                "X-Accel-Buffering": "no",
            },
        )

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
        except ActionConflictError as exc:
            # Note: needs_reapproval state was already persisted cleanly; do not rollback that marker
            if exc.code != "revalidation_failed":
                db.rollback()
            return (
                jsonify(
                    {
                        "error": exc.message,
                        "code": exc.code,
                        "action_id": exc.action_id or aid,
                        "requires_reapproval": exc.code == "revalidation_failed",
                        "diff": exc.diff,
                    }
                ),
                409,
            )
        except PermissionError as exc:
            db.rollback()
            return jsonify({"error": str(exc)}), 403
        except ValueError as exc:
            db.rollback()
            return jsonify({"error": str(exc)}), 400
        except Exception as exc:
            db.rollback()
            app.logger.exception("HITL action %s execution failed and rolled back: %s", aid, exc)
            return jsonify({"error": f"审批执行失败，已原子回滚且未产生部分写入：{exc}"}), 500

    @bp.post("/api/agent/actions/<aid>/reject")
    def reject_action(aid):
        db = get_db()
        try:
            res = reject_pending_action(db, aid, username=g.user["username"])
            db.commit()
            return jsonify(res)
        except ActionConflictError as exc:
            db.rollback()
            return (
                jsonify(
                    {
                        "error": exc.message,
                        "code": exc.code,
                        "action_id": exc.action_id or aid,
                    }
                ),
                409,
            )
        except ValueError as exc:
            db.rollback()
            return jsonify({"error": str(exc)}), 404 if "不存在" in str(exc) else 400

    @bp.get("/api/agent/llm-config")
    def get_llm_config():
        return jsonify(load_llm_config(_runtime_dir(app), include_secret=False))

    @bp.put("/api/agent/llm-config")
    def put_llm_config():
        data = request.get_json(silent=True) or {}
        try:
            saved = save_llm_config(_runtime_dir(app), data)
            record_audit(
                "agent.llm_config.updated", "llm_config", saved["model"] or "offline", status="ok"
            )
            get_db().commit()
            return jsonify(saved)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

    @bp.post("/api/agent/llm-config/test")
    def ping_llm_config():
        data = request.get_json(silent=True) or None
        return jsonify(test_llm_connection(_runtime_dir(app), override=data))

    app.register_blueprint(bp)
