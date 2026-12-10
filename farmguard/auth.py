"""本机单账号登录；密码散列保存，登录会话可撤销。"""
import hashlib
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from flask import g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash

from .db import get_db

DEFAULT_USERNAME = "404"
DEFAULT_PASSWORD_HASH = "scrypt:32768:8:1$szr8rTU9T5Kq4Ys0$be52f2fe97d7baf8c94909ff03840ea12d52da72fc1d897fb2c4f2f6393a1cd117884033ce7fa0221c47fc751ee732b5741d7a1103e21d792aabaa0c22a6f5a9"
SESSION_DURATION = timedelta(hours=12)


def utc_now():
    return datetime.now(timezone.utc)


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
        g.user = get_db().execute("SELECT username FROM auth_sessions WHERE token_hash=? AND expires_at>?",
                                  (token_hash(token), utc_now().isoformat())).fetchone()
        if not g.user:
            session.clear()
    return g.user


def safe_next(value):
    # 本工作台只有一个页面；仅允许返回根页面及其片段，避免外部跳转。
    if isinstance(value, str) and (value == "/" or (value.startswith("/#") and value[2:].isascii() and value[2:].isalnum())):
        return value
    return "/"


def register_auth(app):
    attempts = {}
    lock = threading.Lock()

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
            with lock:
                previous = [t for t in attempts.get(address, []) if time.monotonic() - t < 60]
                attempts[address] = previous
            if not valid_csrf(request.form.get("csrf_token")):
                error, status = "页面已过期，请重新提交登录。", 400
            elif request.headers.get("Origin") and request.headers["Origin"] != request.host_url.rstrip("/"):
                error, status = "无法接受跨站登录，请从本机页面重试。", 403
            elif len(previous) >= 5:
                error, status = "尝试次数过多，请一分钟后再试。", 429
            else:
                user = get_db().execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
                matched = len(password) <= 256 and check_password_hash(user["password_hash"] if user else DEFAULT_PASSWORD_HASH, password)
                if user and matched:
                    # 清除已有匿名状态，旋转登录凭证和写入凭证。
                    session.clear()
                    token = secrets.token_urlsafe(32)
                    session["auth_token"] = token
                    session.permanent = True
                    csrf_token()
                    db = get_db()
                    db.execute("DELETE FROM auth_sessions WHERE expires_at<=?", (utc_now().isoformat(),))
                    db.execute("INSERT INTO auth_sessions(token_hash,username,expires_at) VALUES(?,?,?)",
                               (token_hash(token), username, (utc_now() + SESSION_DURATION).isoformat()))
                    db.commit()
                    with lock:
                        attempts.pop(address, None)
                    return redirect(destination, code=303)
                with lock:
                    attempts[address].append(time.monotonic())
                error, status = "账号或密码错误，请重新输入。", 401
        return render_template("login.html", csrf_token=csrf_token(), username=username,
                               next_path=destination, error=error), status

    @app.post("/api/auth/logout")
    def logout():
        db = get_db()
        db.execute("DELETE FROM auth_sessions WHERE token_hash=?", (token_hash(session["auth_token"]),))
        db.commit()
        session.clear()
        return {"ok": True}
