"""Flask application factory for FieldGuardian.

Submodules:
- ``web_core``: request validation helpers, error handling, scope filters, and prediction pipeline
- ``web_tasks_routes``: crops, fields, tasks, photos, reviews, notifications, summary, and calendar routes
- ``web_phone_routes``: phone pairing QR generation and mobile upload routes
"""

import ipaddress
import os
from pathlib import Path
from urllib.parse import urlsplit

from flask import Flask, g, jsonify, redirect, render_template, request, send_file, url_for
from werkzeug.exceptions import HTTPException

from fieldguardian.app.audit import record_audit, setup_audit
from fieldguardian.app.auth import (
    DEFAULT_PASSWORD_HASH,
    DEMO_ACCOUNTS,
    SESSION_DURATION,
    csrf_token,
    load_user,
    persistent_secret,
    register_auth,
    valid_csrf,
)
from fieldguardian.app.backup_service import setup_system_governance
from fieldguardian.app.catalog import CROPS
from fieldguardian.app.db import SCHEMA, close_db, get_db
from fieldguardian.app.explainability import setup_explainability
from fieldguardian.app.migrations import run_migrations
from fieldguardian.app.pdf_report import setup_pdf_reports
from fieldguardian.app.phone_gateway import public_origin
from fieldguardian.app.rbac import check_rbac_access, role_label, role_permissions
from fieldguardian.app.web_core import (
    ALLOWED,
    MAX_FILE,
    PHONE_PAIRING_LIFETIME,
    SHANGHAI,
    UPLOAD_SELECT,
    _MappedHTTPException,
    analysis_for,
    body,
    bool_value,
    crop_value,
    date_value,
    event,
    fail,
    now,
    photo_or_404,
    run_prediction,
    scope_conditions,
    task_or_404,
    text_value,
)
from fieldguardian.app.web_phone_routes import local_lan_addresses, register_phone_routes
from fieldguardian.app.web_tasks_routes import register_task_photo_routes

__all__ = [
    "ALLOWED",
    "MAX_FILE",
    "PHONE_PAIRING_LIFETIME",
    "SHANGHAI",
    "UPLOAD_SELECT",
    "_MappedHTTPException",
    "analysis_for",
    "body",
    "bool_value",
    "create_app",
    "crop_value",
    "date_value",
    "event",
    "fail",
    "now",
    "photo_or_404",
    "run_prediction",
    "scope_conditions",
    "task_or_404",
    "text_value",
]


def create_app(test_config=None):
    from fieldguardian.app.flight_ml import resolve_flight_model_dir
    from fieldguardian.common.errors import ConfigError
    from fieldguardian.common.paths import (
        resolve_app_workspace,
        resolve_data_dir,
        resolve_resource_root,
    )

    if test_config and test_config.get("ASSETS_ROOT"):
        assets_root = Path(test_config["ASSETS_ROOT"]).expanduser().resolve()
    else:
        assets_root = resolve_resource_root()

    template_dir = assets_root / "templates"
    static_dir = assets_root / "static"
    if not (template_dir / "login.html").is_file() or not (static_dir / "app.js").is_file():
        raise ConfigError(
            f"未找到前端模板与静态资源目录（期望位于 {template_dir} 与 {static_dir}）",
            hint="FieldGuardian 的标准交付方式为「源码工作区（uv sync）」或「Windows 独立桌面安装包」；"
            "纯 Python wheel 仅包含 Python 包代码，不含顶层 templates/static 与大型模型权重。"
            "请在完整源码工作区中启动，或使用发布版桌面安装包。",
        )

    if test_config and test_config.get("WORKSPACE_ROOT"):
        work_root = Path(test_config["WORKSPACE_ROOT"]).expanduser().resolve()
    else:
        work_root = resolve_app_workspace(resource_root=assets_root)
    data_dir = resolve_data_dir(work_root)

    app = Flask(
        __name__,
        template_folder=str(template_dir),
        static_folder=str(static_dir),
    )
    app.config.update(
        PROJECT_ROOT=str(assets_root),
        WORKSPACE_ROOT=str(work_root),
        DATABASE=str(data_dir / "farmguard.sqlite3"),
        UPLOAD_DIR=str(data_dir / "uploads"),
        DRONE_RETURN_DIR=str(data_dir / "drone_return"),
        BACKUP_DIR=str(data_dir / "backups"),
        RUNTIME_DIR=str(work_root / "runtime"),
        USER_CONFIG_DIR=str(work_root / "user_config"),
        REGISTRY_DIR=str(work_root / "models" / "registry"),
        MODEL_REGISTRY_DIR=str(work_root / "models" / "registry"),
        BUILTIN_REGISTRY_DIR=str(assets_root / "models" / "registry"),
        FLIGHT_MODEL_DIR=str(resolve_flight_model_dir(work_root, assets_root)),
        MAX_CONTENT_LENGTH=105 * 1024 * 1024,
        MODEL_ADAPTER=None,
        ALLOW_UNTRUSTED_PT_UPLOAD=False,
        MAX_MJPEG_CLIENTS=6,
        JSON_AS_ASCII=False,
        PERMANENT_SESSION_LIFETIME=SESSION_DURATION,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_NAME="farmguard_session",
        SESSION_REFRESH_EACH_REQUEST=False,
        DATASET_SOURCE=str(assets_root / "datasets" / "original"),
        DATASET_CATALOG=str(assets_root / "datasets" / "metadata" / "catalog.sqlite3"),
        PHONE_PUBLIC_STATE=str(work_root / "runtime" / "public-phone.json"),
        PHONE_GATEWAY_ONLY=False,
        TRUSTED_HOSTS=None,
        PHONE_MODE=os.environ.get("FARMGUARD_PHONE_MODE") == "1",
    )
    app.config.update(
        MODEL_RELEASE_DIR=str(assets_root / "models/release"),
        MODEL_AUTOLOAD=not bool(test_config),
        ANALYSIS_BACKGROUND=not bool(test_config),
    )
    if test_config:
        app.config.update(test_config)
        if "RUNTIME_DIR" in test_config and "USER_CONFIG_DIR" not in test_config:
            rt_p = Path(test_config["RUNTIME_DIR"])
            app.config["USER_CONFIG_DIR"] = str(rt_p.parent / "user_config")
        if "DATABASE" in test_config and "DRONE_RETURN_DIR" not in test_config:
            app.config["DRONE_RETURN_DIR"] = str(
                Path(test_config["DATABASE"]).parent / "drone_return"
            )
        if "DATABASE" in test_config and "BACKUP_DIR" not in test_config:
            app.config["BACKUP_DIR"] = str(Path(test_config["DATABASE"]).parent / "backups")
        if "MODEL_REGISTRY_DIR" in test_config and "REGISTRY_DIR" not in test_config:
            app.config["REGISTRY_DIR"] = test_config["MODEL_REGISTRY_DIR"]
        if "REGISTRY_DIR" in test_config and "MODEL_REGISTRY_DIR" not in test_config:
            app.config["MODEL_REGISTRY_DIR"] = test_config["REGISTRY_DIR"]
    if app.config.get("MODEL_AUTOLOAD") and app.config.get("MODEL_ADAPTER") is None:
        try:
            from fieldguardian.app.yolo_adapter import YoloCropAdapter, load_report

            if load_report(app.config["MODEL_RELEASE_DIR"]):
                app.config["MODEL_ADAPTER"] = YoloCropAdapter(app.config["MODEL_RELEASE_DIR"])
        except (ValueError, OSError) as exc:
            app.logger.error("模型发布不可用，保持等待模型: %s", exc)
    Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
    Path(app.config["UPLOAD_DIR"]).mkdir(parents=True, exist_ok=True)
    if not app.config.get("SECRET_KEY"):
        app.config["SECRET_KEY"] = persistent_secret(app.config["DATABASE"])
    app.teardown_appcontext(close_db)
    with app.app_context():
        db = get_db()
        db.executescript(SCHEMA)
        run_migrations(db)
        db.execute("BEGIN IMMEDIATE")
        for demo_user in DEMO_ACCOUNTS:
            db.execute(
                "INSERT OR IGNORE INTO users(username,password_hash,role,display_name,enabled,created_at) VALUES(?,?,?,?,1,?)",
                (
                    demo_user["username"],
                    DEFAULT_PASSWORD_HASH,
                    demo_user["role"],
                    demo_user["display_name"],
                    now(),
                ),
            )
        for crop, definition in CROPS.items():
            db.execute(
                "INSERT OR IGNORE INTO crops(id,name,supported,created_at) VALUES(?,?,1,?)",
                (crop, definition["name"], now()),
            )
        if not app.config.get("PHONE_GATEWAY_ONLY"):
            db.execute(
                "UPDATE photos SET analysis_status='failed',error='上次分析中断，请重试' WHERE analysis_status='analyzing'"
            )
        db.commit()

    from fieldguardian.app.observability import setup_observability

    setup_observability(app, work_root)
    from fieldguardian.app.insights import setup

    setup(app)
    from fieldguardian.app.v2 import setup_v2

    setup_v2(app)
    from fieldguardian.app.disease_api import setup_disease_atlas

    setup_disease_atlas(app)
    from fieldguardian.app.agent_api import setup_agent

    setup_agent(app)

    @app.before_request
    def protect_writes():
        host = urlsplit(request.host_url).hostname
        phone_route = request.endpoint in ("phone_page", "phone_upload", "phone_status")
        gateway = request.environ.get("farmguard.phone_gateway") is True
        phone_asset = request.endpoint == "static" and request.path in (
            "/static/phone.css",
            "/static/phone.js",
            "/static/favicon.svg",
        )
        if app.config.get("PHONE_GATEWAY_ONLY") and not gateway:
            fail("请使用专用手机网关", 403)
        if not gateway:
            try:
                peer = ipaddress.ip_address(request.remote_addr or "127.0.0.1")
                local_host = host in ("127.0.0.1", "localhost", "::1")
                if not (local_host and peer.is_loopback) and (
                    not app.config["PHONE_MODE"]
                    or not (phone_route or phone_asset)
                    or not peer.is_private
                    or not ipaddress.ip_address(host).is_private
                ):
                    fail(
                        "管理工作台仅接受本机访问，请使用手机专用入口",
                        400 if not local_host else 403,
                    )
            except ValueError:
                fail("无法验证入口地址", 400)
        load_user()
        if (
            phone_route
            or phone_asset
            or request.endpoint
            in ("observability.health_live", "observability.health_ready", "favicon_ico")
        ):
            return
        if request.endpoint not in ("login", "register", "api_register", "static") and not g.user:
            if request.path.startswith("/api/"):
                fail("请先登录后再访问工作台", 401)
            return redirect(url_for("login"), code=303)
        if request.path.startswith("/api/") and request.method not in ("GET", "HEAD", "OPTIONS"):
            if not valid_csrf(request.headers.get("X-CSRF-Token")):
                fail("页面凭证已失效，请刷新页面后重试", 403)
            origin = request.headers.get("Origin")
            if origin and origin != request.host_url.rstrip("/"):
                fail("不接受跨站写入", 403)
        if request.path.startswith("/api/") and g.user:
            allowed, deny_reason = check_rbac_access(g.user["role"], request.method, request.path)
            if not allowed:
                record_audit(
                    "rbac.denied",
                    "api",
                    f"{request.method} {request.path}",
                    status="denied",
                    detail=deny_reason,
                )
                get_db().commit()
                fail(deny_reason, 403)

    @app.after_request
    def response_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = (
            "no-referrer" if request.path.startswith(("/phone/", "/api/phone/")) else "same-origin"
        )
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' blob:; style-src 'self'; script-src 'self'; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
        )
        if request.endpoint in ("workflow_scene", "workflow_scene_legacy"):
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; img-src 'self' blob: data:; style-src 'self'; script-src 'self'; connect-src 'self'; object-src 'none'; frame-ancestors 'self'; base-uri 'self'; form-action 'self'"
            )
        if (
            request.path.startswith("/api/")
            or request.path.startswith("/phone/")
            or request.path in ("/", "/login", "/register")
        ):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(HTTPException)
    def http_error(exc):
        if request.path.startswith("/phone/"):
            return render_template("phone_error.html", message=exc.description), exc.code
        msg = (
            "请求体超过系统允许上限（单张图片 ≤20MB，模型权重 ≤100MB）"
            if exc.code == 413
            else exc.description
        )
        payload = {"error": msg, "code": exc.code}
        if getattr(g, "request_id", None):
            payload["request_id"] = g.request_id
        return jsonify(payload), exc.code

    @app.errorhandler(500)
    def server_error(exc):
        app.logger.exception(
            "Unhandled 500 error [request_id=%s]: %s", getattr(g, "request_id", "-"), exc
        )
        get_db().rollback()
        payload = {"error": "本地服务处理失败，请查看日志并重试", "code": 500}
        if getattr(g, "request_id", None):
            payload["request_id"] = g.request_id
        return jsonify(payload), 500

    @app.get("/favicon.ico")
    def favicon_ico():
        return send_file(assets_root / "static" / "favicon.svg", mimetype="image/svg+xml")

    @app.get("/")
    def index():
        return render_template(
            "index.html",
            csrf_token=csrf_token(),
            username=g.user["username"],
            display_name=g.user["display_name"] or g.user["username"],
            role=g.user["role"],
            role_label=role_label(g.user["role"]),
        )

    @app.get("/workflow-scene")
    def workflow_scene():
        return render_template("workflow.html")

    @app.get("/workflow-scene/legacy")
    def workflow_scene_legacy():
        return render_template("workflow_legacy.html")

    register_auth(app)

    @app.get("/api/config")
    def config():
        crops = [
            dict(row, labels=CROPS.get(row["id"], {}).get("labels", []))
            for row in get_db().execute("SELECT * FROM crops ORDER BY rowid")
        ]
        role = g.user["role"] if g.user else "viewer"
        return jsonify(
            crops=crops,
            model_connected=app.config["MODEL_ADAPTER"] is not None,
            max_files=50,
            max_file_mb=20,
            device_connected=False,
            timezone="Asia/Shanghai",
            user={
                "username": g.user["username"],
                "display_name": g.user["display_name"] or g.user["username"],
                "role": role,
                "role_label": role_label(role),
                "permissions": role_permissions(role),
            }
            if g.user
            else None,
            phone_addresses=local_lan_addresses() if app.config["PHONE_MODE"] else [],
            phone_public_origin=public_origin(app),
            phone_gateway_port=5001,
        )

    save_photo, new_task, upload = register_task_photo_routes(app)
    register_phone_routes(app, upload)

    from fieldguardian.app.drone_return import setup as setup_drone_returns

    setup_drone_returns(app, save_photo, new_task)
    from fieldguardian.app.camera_service import setup_camera

    setup_camera(app, save_photo, new_task)

    from fieldguardian.app.ml_insights import setup as setup_ml_insights

    setup_ml_insights(app)
    from fieldguardian.app.analysis_queue import setup as setup_analysis_queue

    setup_analysis_queue(app, run_prediction)
    setup_audit(app)
    setup_system_governance(app)
    setup_pdf_reports(app)
    setup_explainability(app)
    from fieldguardian.app.active_learning import setup_active_learning

    setup_active_learning(app)
    from fieldguardian.app.openapi import setup_openapi

    setup_openapi(app)
    return app
