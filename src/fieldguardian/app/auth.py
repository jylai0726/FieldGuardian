"""Multi-role RBAC authentication, persistent brute-force lockout, and user lifecycle management."""

from __future__ import annotations

import hashlib
import secrets
import time
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

from flask import abort, g, jsonify, redirect, render_template, request, session
from werkzeug.security import check_password_hash, generate_password_hash

from fieldguardian.app.audit import record_audit
from fieldguardian.app.db import get_db
from fieldguardian.app.rbac import ROLES, SELF_REGISTER_ROLES, role_label, role_permissions

DEFAULT_USERNAME = "404"
DEFAULT_PASSWORD_HASH = "scrypt:32768:8:1$szr8rTU9T5Kq4Ys0$be52f2fe97d7baf8c94909ff03840ea12d52da72fc1d897fb2c4f2f6393a1cd117884033ce7fa0221c47fc751ee732b5741d7a1103e21d792aabaa0c22a6f5a9"
DEMO_ACCOUNTS: tuple[dict[str, str], ...] = (
    {
        "username": DEFAULT_USERNAME,
        "role": "admin",
        "display_name": "系统管理员 (404)",
        "hint": "全系统管理 · 账号治理 · 模型发布",
    },
    {
        "username": "tech",
        "role": "agronomist",
        "display_name": "张技术师",
        "hint": "病害复核 · 处方签发 · 审计分析",
    },
    {
        "username": "pilot",
        "role": "operator",
        "display_name": "王飞手",
        "hint": "适飞派发 · 90FPS采图 · 喷洒执行",
    },
    {
        "username": "viewer",
        "role": "viewer",
        "display_name": "观摩访客",
        "hint": "数据大屏 · 病害图鉴 · 只读导出",
    },
)
SESSION_DURATION = timedelta(hours=12)
LOCKOUT_WINDOW_SECONDS = 60.0
LOCKOUT_MAX_ATTEMPTS = 5
SHANGHAI = timezone(timedelta(hours=8))


def utc_now():
    return datetime.now(UTC)


def _now_iso():
    return datetime.now(SHANGHAI).isoformat(timespec="seconds")


def token_hash(value):
    return hashlib.sha256(value.encode()).hexdigest()


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def valid_csrf(value):
    expected = session.get("csrf_token")
    return bool(expected and isinstance(value, str) and secrets.compare_digest(expected, value))


def persistent_secret(database):
    path = Path(database).with_suffix(".session-key")
    try:
        with path.open("x", encoding="ascii") as file:
            file.write(secrets.token_hex(32))
    except FileExistsError:
        pass
    return path.read_text(encoding="ascii").strip()


def load_user():
    g.user = None
    token = session.get("auth_token")
    if isinstance(token, str):
        g.user = (
            get_db()
            .execute(
                """SELECT u.username, COALESCE(u.role, 'admin') AS role,
                      COALESCE(u.display_name, u.username) AS display_name,
                      COALESCE(u.enabled, 1) AS enabled,
                      COALESCE(u.must_change_password, 0) AS must_change_password
               FROM auth_sessions s
               JOIN users u ON u.username = s.username
               WHERE s.token_hash=? AND s.expires_at>? AND COALESCE(u.enabled, 1)=1""",
                (token_hash(token), utc_now().isoformat()),
            )
            .fetchone()
        )
        if not g.user:
            session.clear()
    return g.user


def safe_next(value):
    # 本工作台只有一个页面；仅允许返回根页面及其片段，避免外部跳转。
    if isinstance(value, str) and (
        value == "/" or (value.startswith("/#") and value[2:].isascii() and value[2:].isalnum())
    ):
        return value
    return "/"


def _serialize_user_row(row) -> dict:
    role = row["role"] or "admin"
    return {
        "username": row["username"],
        "role": role,
        "role_label": role_label(role),
        "display_name": row["display_name"] or row["username"],
        "enabled": bool(row["enabled"]),
        "must_change_password": bool(row["must_change_password"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "permissions": role_permissions(role),
    }


def _login_template_context(
    *,
    username: str = "",
    destination: str = "/",
    error: str | None = None,
    active_tab: str = "login",
    reg_error: str | None = None,
    reg_form: dict | None = None,
) -> dict:
    return {
        "csrf_token": csrf_token(),
        "username": username,
        "next_path": destination,
        "error": error,
        "active_tab": active_tab,
        "reg_error": reg_error,
        "reg_form": reg_form or {},
        "demo_accounts": [{**acc, "role_label": role_label(acc["role"])} for acc in DEMO_ACCOUNTS],
        "register_roles": [
            {"id": r, "label": role_label(r), "description": ROLES[r]["description"]}
            for r in SELF_REGISTER_ROLES
        ],
    }


def _issue_session_for_user(db, username: str) -> None:
    session.clear()
    token = secrets.token_urlsafe(32)
    session["auth_token"] = token
    session.permanent = True
    csrf_token()
    db.execute("DELETE FROM auth_sessions WHERE expires_at<=?", (utc_now().isoformat(),))
    db.execute(
        "INSERT INTO auth_sessions(token_hash,username,expires_at) VALUES(?,?,?)",
        (token_hash(token), username, (utc_now() + SESSION_DURATION).isoformat()),
    )


def _validate_registration_payload(
    uname: str,
    display_name: str,
    role: str,
    password: str,
    confirm_password: str | None = None,
) -> tuple[str | None, int]:
    if (
        not uname
        or len(uname) < 3
        or len(uname) > 64
        or not all(ch.isalnum() or ch in "._-" for ch in uname)
    ):
        return "用户名需为 3 至 64 位字母、数字、点、下划线或连字符。", 400
    if len(password) < 6 or len(password) > 128:
        return "密码长度需在 6 至 128 位之间。", 400
    if confirm_password is not None and password != confirm_password:
        return "两次输入的密码不一致，请重新确认。", 400
    if role == "admin":
        return "安全策略禁止自助注册系统管理员，请联系管理员在后台授予。", 403
    if role not in SELF_REGISTER_ROLES:
        return "请选择有效的岗位角色（植保技术师、飞手运维员或只读访客）。", 400
    if display_name and len(display_name) > 80:
        return "显示姓名长度不能超过 80 个字符。", 400
    return None, 200


def register_auth(app):
    @app.route("/login", methods=["GET", "POST"])
    def login():
        destination = safe_next(request.values.get("next"))
        if g.user:
            return redirect(destination, code=303)
        error, status = None, 200
        username = ""
        if request.method == "POST":
            username = request.form.get("username", "").strip()[:100]
            password = request.form.get("password", "")
            address = request.remote_addr or "local"
            db = get_db()
            now_epoch = time.time()
            cutoff = now_epoch - LOCKOUT_WINDOW_SECONDS
            db.execute("DELETE FROM login_attempts WHERE attempted_at < ?", (cutoff,))
            recent_count = db.execute(
                "SELECT COUNT(*) FROM login_attempts WHERE remote_addr=? AND attempted_at >= ?",
                (address, cutoff),
            ).fetchone()[0]

            if not valid_csrf(request.form.get("csrf_token")):
                error, status = "页面已过期，请重新提交登录。", 400
            elif request.headers.get("Origin") and request.headers[
                "Origin"
            ] != request.host_url.rstrip("/"):
                error, status = "无法接受跨站登录，请从本机页面重试。", 403
            elif recent_count >= LOCKOUT_MAX_ATTEMPTS:
                record_audit(
                    "auth.login_rate_limited",
                    "auth",
                    username or "unknown",
                    status="blocked",
                    actor=username or "anonymous",
                )
                db.commit()
                error, status = "尝试次数过多，请一分钟后再试。", 429
            else:
                user = db.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
                is_enabled = (
                    bool(user["enabled"]) if (user and "enabled" in tuple(user.keys())) else True
                )
                matched = len(password) <= 256 and check_password_hash(
                    user["password_hash"] if user else DEFAULT_PASSWORD_HASH, password
                )
                if user and matched and not is_enabled:
                    record_audit(
                        "auth.login_disabled",
                        "auth",
                        username,
                        status="denied",
                        actor=username,
                        actor_role=user["role"],
                    )
                    db.commit()
                    error, status = "该账号已被管理员停用，请联系系统管理员。", 403
                elif user and matched:
                    session.clear()
                    token = secrets.token_urlsafe(32)
                    session["auth_token"] = token
                    session.permanent = True
                    csrf_token()
                    db.execute(
                        "DELETE FROM auth_sessions WHERE expires_at<=?", (utc_now().isoformat(),)
                    )
                    db.execute("DELETE FROM login_attempts WHERE remote_addr=?", (address,))
                    db.execute(
                        "INSERT INTO auth_sessions(token_hash,username,expires_at) VALUES(?,?,?)",
                        (token_hash(token), username, (utc_now() + SESSION_DURATION).isoformat()),
                    )
                    record_audit(
                        "auth.login",
                        "auth",
                        username,
                        actor=username,
                        actor_role=user["role"] or "admin",
                    )
                    db.commit()
                    return redirect(destination, code=303)
                else:
                    db.execute(
                        "INSERT INTO login_attempts(username, remote_addr, attempted_at) VALUES (?, ?, ?)",
                        (username or "unknown", address, now_epoch),
                    )
                    record_audit(
                        "auth.login_failed",
                        "auth",
                        username or "unknown",
                        status="denied",
                        actor=username or "anonymous",
                    )
                    db.commit()
                    error, status = "账号或密码错误，请重新输入。", 401
        return render_template(
            "login.html",
            **_login_template_context(
                username=username,
                destination=destination,
                error=error,
                active_tab="login",
            ),
        ), status

    @app.route("/register", methods=["GET", "POST"])
    def register():
        destination = safe_next(request.values.get("next"))
        if g.user:
            return redirect(destination, code=303)
        if request.method == "GET":
            return render_template(
                "login.html",
                **_login_template_context(destination=destination, active_tab="register"),
            ), 200

        uname = request.form.get("username", "").strip()[:64]
        display_name = request.form.get("display_name", "").strip()[:80]
        role = request.form.get("role", "agronomist").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        reg_form = {"username": uname, "display_name": display_name, "role": role}
        address = request.remote_addr or "local"
        db = get_db()
        now_epoch = time.time()
        cutoff = now_epoch - LOCKOUT_WINDOW_SECONDS
        db.execute("DELETE FROM login_attempts WHERE attempted_at < ?", (cutoff,))
        recent_count = db.execute(
            "SELECT COUNT(*) FROM login_attempts WHERE remote_addr=? AND attempted_at >= ?",
            (address, cutoff),
        ).fetchone()[0]

        reg_error: str | None = None
        status = 200
        if not valid_csrf(request.form.get("csrf_token")):
            reg_error, status = "页面凭证已过期，请重新提交注册。", 400
        elif request.headers.get("Origin") and request.headers["Origin"] != request.host_url.rstrip(
            "/"
        ):
            reg_error, status = "无法接受跨站注册请求，请从本机页面重试。", 403
        elif recent_count >= LOCKOUT_MAX_ATTEMPTS:
            record_audit(
                "auth.register_rate_limited",
                "auth",
                uname or "unknown",
                status="blocked",
                actor=uname or "anonymous",
            )
            db.commit()
            reg_error, status = "操作过于频繁，请一分钟后再试。", 429
        else:
            reg_error, status = _validate_registration_payload(
                uname, display_name, role, password, confirm_password
            )
            if not reg_error:
                if db.execute("SELECT 1 FROM users WHERE username=?", (uname,)).fetchone():
                    reg_error, status = f"账号「{uname}」已被注册，请更换用户名或直接登录。", 409
                else:
                    stamp = _now_iso()
                    final_display = display_name or uname
                    db.execute(
                        """INSERT INTO users(username, password_hash, role, display_name, enabled, must_change_password, created_at, updated_at)
                           VALUES (?, ?, ?, ?, 1, 0, ?, ?)""",
                        (
                            uname,
                            generate_password_hash(password, method="scrypt"),
                            role,
                            final_display,
                            stamp,
                            stamp,
                        ),
                    )
                    _issue_session_for_user(db, uname)
                    record_audit(
                        "auth.register",
                        "user",
                        uname,
                        actor=uname,
                        actor_role=role,
                        detail={"role": role, "display_name": final_display, "self_service": True},
                    )
                    db.commit()
                    return redirect(destination, code=303)
            if reg_error:
                db.execute(
                    "INSERT INTO login_attempts(username, remote_addr, attempted_at) VALUES (?, ?, ?)",
                    (uname or "register", address, now_epoch),
                )
                db.commit()

        return render_template(
            "login.html",
            **_login_template_context(
                destination=destination,
                active_tab="register",
                reg_error=reg_error,
                reg_form=reg_form,
            ),
        ), status

    @app.post("/api/auth/register")
    def api_register():
        """Self-service JSON registration endpoint (non-admin roles only, activates immediately)."""
        data = request.get_json(silent=True) or {}
        uname = str(data.get("username") or "").strip()[:64]
        display_name = str(data.get("display_name") or "").strip()[:80]
        role = str(data.get("role") or "agronomist").strip()
        password = str(data.get("password") or "")
        confirm_password = (
            str(data.get("confirm_password")) if data.get("confirm_password") is not None else None
        )
        address = request.remote_addr or "local"
        db = get_db()
        now_epoch = time.time()
        cutoff = now_epoch - LOCKOUT_WINDOW_SECONDS
        db.execute("DELETE FROM login_attempts WHERE attempted_at < ?", (cutoff,))
        recent_count = db.execute(
            "SELECT COUNT(*) FROM login_attempts WHERE remote_addr=? AND attempted_at >= ?",
            (address, cutoff),
        ).fetchone()[0]
        if recent_count >= LOCKOUT_MAX_ATTEMPTS:
            abort(429, description="操作过于频繁，请一分钟后再试")

        err, code = _validate_registration_payload(
            uname, display_name, role, password, confirm_password
        )
        if err:
            abort(code, description=err)
        if db.execute("SELECT 1 FROM users WHERE username=?", (uname,)).fetchone():
            abort(409, description=f"账号 {uname} 已存在")

        stamp = _now_iso()
        final_display = display_name or uname
        db.execute(
            """INSERT INTO users(username, password_hash, role, display_name, enabled, must_change_password, created_at, updated_at)
               VALUES (?, ?, ?, ?, 1, 0, ?, ?)""",
            (
                uname,
                generate_password_hash(password, method="scrypt"),
                role,
                final_display,
                stamp,
                stamp,
            ),
        )
        if data.get("auto_login", True):
            _issue_session_for_user(db, uname)
        record_audit(
            "auth.register",
            "user",
            uname,
            actor=uname,
            actor_role=role,
            detail={"role": role, "display_name": final_display, "self_service": True},
        )
        db.commit()
        row = db.execute("SELECT * FROM users WHERE username=?", (uname,)).fetchone()
        return jsonify(_serialize_user_row(row)), 201

    @app.get("/api/auth/me")
    def auth_me():
        """Return current authenticated user's profile, role, and RBAC permissions."""
        db = get_db()
        row = db.execute("SELECT * FROM users WHERE username=?", (g.user["username"],)).fetchone()
        return jsonify(_serialize_user_row(row))

    @app.post("/api/auth/password")
    def change_password():
        """Change the current user's password and rotate active auth session."""
        data = request.get_json(silent=True) or {}
        current_pw = str(data.get("current_password") or "")
        new_pw = str(data.get("new_password") or "")
        if len(new_pw) < 6 or len(new_pw) > 128:
            abort(400, description="新密码长度需在 6 至 128 位之间")
        if new_pw == current_pw:
            abort(400, description="新密码不能与当前密码相同")
        db = get_db()
        row = db.execute("SELECT * FROM users WHERE username=?", (g.user["username"],)).fetchone()
        if not row or not check_password_hash(row["password_hash"], current_pw):
            abort(400, description="当前密码校验失败")
        new_hash = generate_password_hash(new_pw, method="scrypt")
        db.execute(
            "UPDATE users SET password_hash=?, must_change_password=0, updated_at=? WHERE username=?",
            (new_hash, _now_iso(), g.user["username"]),
        )
        # Rotate session token on password change
        old_token = session.get("auth_token")
        if old_token:
            db.execute("DELETE FROM auth_sessions WHERE token_hash=?", (token_hash(old_token),))
        new_token = secrets.token_urlsafe(32)
        session["auth_token"] = new_token
        db.execute(
            "INSERT INTO auth_sessions(token_hash, username, expires_at) VALUES (?, ?, ?)",
            (token_hash(new_token), g.user["username"], (utc_now() + SESSION_DURATION).isoformat()),
        )
        record_audit("auth.password_change", "user", g.user["username"])
        db.commit()
        return jsonify(ok=True, message="密码已更新并刷新当前会话")

    @app.post("/api/auth/logout")
    def logout():
        """Revoke current session token and sign out."""
        db = get_db()
        actor = g.user["username"] if g.user else "anonymous"
        role = g.user["role"] if g.user else "anonymous"
        if session.get("auth_token"):
            db.execute(
                "DELETE FROM auth_sessions WHERE token_hash=?", (token_hash(session["auth_token"]),)
            )
        record_audit("auth.logout", "auth", actor, actor=actor, actor_role=role)
        db.commit()
        session.clear()
        return {"ok": True}

    @app.get("/api/users")
    def list_users():
        """List all RBAC users and available role definitions (Admin only)."""
        rows = (
            get_db().execute("SELECT * FROM users ORDER BY created_at ASC, username ASC").fetchall()
        )
        return jsonify(
            users=[_serialize_user_row(r) for r in rows],
            roles=[{"id": k, **v, "permissions": role_permissions(k)} for k, v in ROLES.items()],
        )

    @app.post("/api/users")
    def create_user():
        """Create a new RBAC user account (Admin only)."""
        data = request.get_json(silent=True) or {}
        uname = str(data.get("username") or "").strip()
        pw = str(data.get("password") or "")
        role = str(data.get("role") or "operator").strip()
        display_name = str(data.get("display_name") or uname).strip()[:80]
        if not uname or len(uname) > 64 or not all(ch.isalnum() or ch in "._-" for ch in uname):
            abort(400, description="用户名仅允许字母、数字、点、下划线或连字符（最长64位）")
        if len(pw) < 6 or len(pw) > 128:
            abort(400, description="初始密码长度需在 6 至 128 位之间")
        if role not in ROLES:
            abort(400, description=f"无效角色，允许值：{', '.join(ROLES)}")
        db = get_db()
        if db.execute("SELECT 1 FROM users WHERE username=?", (uname,)).fetchone():
            abort(409, description=f"账号 {uname} 已存在")
        stamp = _now_iso()
        db.execute(
            """INSERT INTO users(username, password_hash, role, display_name, enabled, must_change_password, created_at, updated_at)
               VALUES (?, ?, ?, ?, 1, ?, ?, ?)""",
            (
                uname,
                generate_password_hash(pw, method="scrypt"),
                role,
                display_name,
                int(bool(data.get("must_change_password", False))),
                stamp,
                stamp,
            ),
        )
        record_audit(
            "user.create", "user", uname, detail={"role": role, "display_name": display_name}
        )
        db.commit()
        row = db.execute("SELECT * FROM users WHERE username=?", (uname,)).fetchone()
        return jsonify(_serialize_user_row(row)), 201

    @app.patch("/api/users/<username>")
    def update_user(username: str):
        """Update user role, display name, enabled state, or reset password (Admin only)."""
        data = request.get_json(silent=True) or {}
        db = get_db()
        row = db.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if not row:
            abort(404, description="用户不存在")

        new_role = str(data.get("role", row["role"])).strip()
        if new_role not in ROLES:
            abort(400, description=f"无效角色，允许值：{', '.join(ROLES)}")
        new_enabled = int(bool(data.get("enabled", bool(row["enabled"]))))
        new_display = (
            str(data.get("display_name", row["display_name"] or username)).strip()[:80] or username
        )

        # Guard: never allow disabling or demoting the last active administrator
        if row["role"] == "admin" and (new_role != "admin" or new_enabled == 0):
            other_admins = db.execute(
                "SELECT COUNT(*) FROM users WHERE role='admin' AND COALESCE(enabled,1)=1 AND username!=?",
                (username,),
            ).fetchone()[0]
            if other_admins == 0:
                abort(409, description="系统至少需要保留一名启用状态的管理员账号")

        changes = {}
        if new_role != row["role"]:
            changes["role"] = new_role
        if new_enabled != int(bool(row["enabled"])):
            changes["enabled"] = bool(new_enabled)
        if new_display != (row["display_name"] or username):
            changes["display_name"] = new_display

        pw_sql = ""
        params: list = [new_role, new_display, new_enabled, _now_iso()]
        if data.get("password"):
            new_pw = str(data["password"])
            if len(new_pw) < 6 or len(new_pw) > 128:
                abort(400, description="重置密码长度需在 6 至 128 位之间")
            pw_sql = ", password_hash=?"
            params.append(generate_password_hash(new_pw, method="scrypt"))
            changes["password_reset"] = True
        params.append(username)

        db.execute(
            f"UPDATE users SET role=?, display_name=?, enabled=?, updated_at=?{pw_sql} WHERE username=?",
            params,
        )
        if new_enabled == 0:
            db.execute("DELETE FROM auth_sessions WHERE username=?", (username,))
        record_audit("user.update", "user", username, detail=changes)
        db.commit()
        updated = db.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        return jsonify(_serialize_user_row(updated))

    @app.delete("/api/users/<username>")
    def delete_user(username: str):
        """Delete a non-self, non-last-admin user account (Admin only)."""
        db = get_db()
        if g.user and g.user["username"] == username:
            abort(409, description="不能删除当前正在登录的管理员账号")
        row = db.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if not row:
            abort(404, description="用户不存在")
        if row["role"] == "admin":
            other_admins = db.execute(
                "SELECT COUNT(*) FROM users WHERE role='admin' AND COALESCE(enabled,1)=1 AND username!=?",
                (username,),
            ).fetchone()[0]
            if other_admins == 0:
                abort(409, description="系统至少需要保留一名启用状态的管理员账号")
        db.execute("DELETE FROM auth_sessions WHERE username=?", (username,))
        db.execute("DELETE FROM users WHERE username=?", (username,))
        record_audit("user.delete", "user", username, detail={"role": row["role"]})
        db.commit()
        return jsonify(ok=True, username=username)
