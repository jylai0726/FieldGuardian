import contextlib
import hashlib
import io
import ipaddress
import json
import os
import secrets
import socket
import warnings
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from uuid import uuid4

from flask import (
    Flask,
    Response,
    abort,
    current_app,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)
from PIL import Image, UnidentifiedImageError
from werkzeug.exceptions import HTTPException

from fieldguardian.app.audit import record_audit, setup_audit
from fieldguardian.app.auth import (
    DEFAULT_PASSWORD_HASH,
    DEFAULT_USERNAME,
    SESSION_DURATION,
    csrf_token,
    load_user,
    persistent_secret,
    register_auth,
    valid_csrf,
)
from fieldguardian.app.backup_service import setup_system_governance
from fieldguardian.app.catalog import CROPS, calendar_records
from fieldguardian.app.db import SCHEMA, close_db, get_db
from fieldguardian.app.explainability import setup_explainability
from fieldguardian.app.migrations import run_migrations
from fieldguardian.app.models import validate_prediction
from fieldguardian.app.pdf_report import setup_pdf_reports
from fieldguardian.app.phone_gateway import public_origin
from fieldguardian.app.qr import qr_svg
from fieldguardian.app.rbac import check_rbac_access, role_label, role_permissions
from fieldguardian.app.weather import coordinates

SHANGHAI = timezone(timedelta(hours=8))
PHONE_PAIRING_LIFETIME = timedelta(minutes=30)
MAX_FILE = 20 * 1024 * 1024
ALLOWED = {".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG", ".webp": "WEBP"}
UPLOAD_SELECT = """SELECT p.*, t.name task_name, t.field_id, t.zone_id,
 COALESCE(z.name, f.name) field_name, COALESCE(z.region, f.region) region,
 t.crop registered_crop, t.source, t.channel, t.import_type, t.is_demo,
 t.captured_at, t.created_at uploaded_at FROM photos p JOIN tasks t ON t.id=p.task_id
 LEFT JOIN sensor_zones z ON z.id=t.zone_id LEFT JOIN fields f ON f.id=t.field_id"""


def now():
    return datetime.now(SHANGHAI).isoformat(timespec="seconds")


class _MappedHTTPException(HTTPException):
    """Fallback HTTPException for valid HTTP codes not mapped in Werkzeug (e.g. 507)."""

    def __init__(self, code: int, description: str):
        self.code = code
        super().__init__(description=description)


def fail(message, status=400):
    try:
        abort(status, description=message)
    except LookupError:
        raise _MappedHTTPException(status, message) from None


def body():
    value = request.get_json(silent=True)
    if not isinstance(value, dict):
        fail("请提交 JSON 对象")
    return value


def text_value(data, key, required=False, limit=500):
    value = data.get(key)
    if value is None:
        value = ""
    if not isinstance(value, str) or len(value) > limit:
        fail(f"{key} 必须为不超过 {limit} 字的文本")
    value = value.strip()
    if required and not value:
        fail(f"请填写 {key}")
    return value or None


def bool_value(data, key, default=False):
    value = data.get(key, default)
    if not isinstance(value, bool):
        fail(f"{key} 必须为布尔值")
    return value


def date_value(data, key, date_only=False):
    value = text_value(data, key, limit=40)
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
        if not date_only and parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=SHANGHAI)
        if parsed.date() > datetime.now(SHANGHAI).date() or (
            not date_only and parsed > datetime.now(SHANGHAI)
        ):
            fail("拍摄或播种时间不能晚于当前时间")
        return parsed.date().isoformat() if date_only else parsed.isoformat(timespec="seconds")
    except ValueError:
        fail(f"{key} 日期格式错误")


def crop_value(data):
    crop = text_value(data, "crop", limit=100)
    if crop and not get_db().execute("SELECT id FROM crops WHERE id=?", (crop,)).fetchone():
        fail("作物不存在")
    return crop


def event(kind, detail, photo_id=None, task_id=None):
    get_db().execute(
        "INSERT INTO events(photo_id,task_id,kind,detail,created_at) VALUES(?,?,?,?,?)",
        (photo_id, task_id, kind, detail, now()),
    )


def task_or_404(task_id):
    row = get_db().execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
    if not row:
        fail("任务不存在", 404)
    return row


def photo_or_404(photo_id):
    row = (
        get_db()
        .execute(UPLOAD_SELECT + " WHERE p.id=? AND p.deleted_at IS NULL", (photo_id,))
        .fetchone()
    )
    if not row:
        fail("照片不存在", 404)
    return row


def analysis_for(photo_id):
    photo = photo_or_404(photo_id)
    if photo["upload_status"] != "success":
        fail("照片尚未保存，请重选文件后重试上传")
    db = get_db()
    task = db.execute("SELECT * FROM tasks WHERE id=?", (photo["task_id"],)).fetchone()
    # Trigger v2 simulated Agent batch routing whenever a zone is bound (or default zone_1 if registry is active)
    if task and task["zone_id"]:
        from fieldguardian.app.router import route_batch

        task_photos = db.execute(
            "SELECT * FROM photos WHERE task_id=? AND upload_status='success' AND deleted_at IS NULL ORDER BY id",
            (task["id"],),
        ).fetchall()
        decision = route_batch(
            db,
            task,
            task_photos,
            adapter=current_app.config.get("MODEL_ADAPTER"),
            upload_dir=current_app.config["UPLOAD_DIR"],
        )
        db.commit()
        if decision["approval_status"] == "pending":
            db.execute(
                "UPDATE photos SET analysis_status='pending_route_approval',error=NULL WHERE id=?",
                (photo_id,),
            )
            db.commit()
            return
    queue = current_app.extensions.get("analysis_queue")
    if queue and (
        not photo["registered_crop"] or photo["registered_crop"] in CROPS or photo["zone_id"]
    ):
        queue.enqueue(photo_id)
        return
    return run_prediction(photo_id)


def run_prediction(photo_id):
    db = get_db()
    photo = photo_or_404(photo_id)
    if photo["upload_status"] != "success":
        fail("照片尚未保存，请重选文件后重试上传")
    adapter = current_app.config.get("MODEL_ADAPTER")
    task = db.execute("SELECT * FROM tasks WHERE id=?", (photo["task_id"],)).fetchone()
    # Look up approved photo-level or batch-level route decision
    decision = db.execute(
        """SELECT selected_model_id FROM route_decisions
        WHERE task_id=? AND (photo_id=? OR photo_id IS NULL)
          AND approval_status IN ('approved','overridden','auto_approved')
        ORDER BY photo_id IS NULL, id DESC LIMIT 1""",
        (photo["task_id"], photo_id),
    ).fetchone()
    model_id = decision["selected_model_id"] if decision else None

    if not model_id and (
        not adapter or (photo["registered_crop"] and photo["registered_crop"] not in CROPS)
    ):
        db.execute(
            "UPDATE photos SET analysis_status='waiting_model',error=NULL WHERE id=?", (photo_id,)
        )
        event("waiting_model", "等待已发布模型；未生成预测", photo_id, photo["task_id"])
        db.commit()
        return
    db.execute("UPDATE photos SET analysis_status='analyzing',error=NULL WHERE id=?", (photo_id,))
    db.commit()
    try:
        image_path = Path(current_app.config["UPLOAD_DIR"]) / photo["storage_key"]
        if model_id:
            from fieldguardian.app.registry import predict_with_registered_model

            result = predict_with_registered_model(
                db,
                model_id,
                image_path,
                crop_hint=photo["registered_crop"],
                fallback_adapter=adapter,
            )
            threshold = float(getattr(adapter, "review_threshold", 0.65))
        else:
            result = adapter.predict(image_path, photo["registered_crop"])
            threshold = adapter.review_threshold
            # Compute lesion severity fallback even on direct legacy adapter calls
            from fieldguardian.app.severity import analyze_lesions_from_image

            top_c = max(
                result.get("disease_candidates", []),
                key=lambda c: c["confidence"],
                default={"label": "健康", "confidence": 0.5},
            )
            result.update(
                analyze_lesions_from_image(image_path, top_c["label"], top_c["confidence"])
            )
            result.setdefault("primary_label", top_c["label"])

        is_custom_plugin = bool(
            model_id
            and not db.execute(
                "SELECT is_builtin FROM registered_models WHERE model_id=? AND is_builtin=1",
                (model_id,),
            ).fetchone()
        )
        reason = (
            ""
            if is_custom_plugin
            else validate_prediction(result, threshold, photo["registered_crop"])
        )
        details = result.get("review_reasons", [])
        if isinstance(details, list):
            reason = "；".join(filter(None, [reason, *[v for v in details if isinstance(v, str)]]))
        db.execute(
            """INSERT INTO predictions
            (photo_id,crop,confidence,model_version,payload,status,created_at,model_id,task_type,severity_level,lesion_area_ratio)
            VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (
                photo_id,
                result["crop"],
                result["confidence"],
                result["model_version"],
                json.dumps(result, ensure_ascii=False, allow_nan=False),
                "needs_review" if reason else "completed",
                now(),
                result.get("model_id") or model_id,
                result.get("task_type", "classify"),
                result.get("severity_level"),
                result.get("lesion_area_ratio"),
            ),
        )
        # Persist photo-level and batch-level DI severity report
        if task and result.get("severity_level") is not None:
            from fieldguardian.app.severity import upsert_photo_severity

            upsert_photo_severity(
                db,
                task,
                photo_id,
                result.get("model_id") or model_id,
                result.get("primary_label")
                or (result.get("disease_candidates") or [{}])[0].get("label", "未知"),
                result,
            )
        db.execute(
            "UPDATE photos SET analysis_status='completed',analyzed_at=?,review_status='unreviewed',review_reason=?,error=NULL WHERE id=?",
            (now(), reason or "模型结果等待人工确认", photo_id),
        )
        event(
            "analyzed",
            f"模型 {result['model_version']} · 严重度 {result.get('grade_label', '-')}；{reason or '等待人工确认'}",
            photo_id,
            photo["task_id"],
        )
        db.commit()
    except Exception as exc:
        db.rollback()
        current_app.logger.warning("Photo %s analysis failed: %s", photo_id, exc)
        db.execute(
            "UPDATE photos SET analysis_status='failed',error=? WHERE id=?",
            ("模型调用或输出校验失败，请检查本机服务日志后重试", photo_id),
        )
        event(
            "analysis_failed", "模型调用或输出校验失败，未保存无效预测", photo_id, photo["task_id"]
        )
        db.commit()


def create_app(test_config=None):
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
        FLIGHT_MODEL_DIR=str(assets_root / "models" / "flight"),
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
        # Keep unit tests passing only RUNTIME_DIR isolated from repo user_config/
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
        db.execute(
            "INSERT OR IGNORE INTO users(username,password_hash,role,display_name,enabled,created_at) VALUES(?,?,'admin','系统管理员 (404)',1,?)",
            (DEFAULT_USERNAME, DEFAULT_PASSWORD_HASH, now()),
        )
        for crop, definition in CROPS.items():
            db.execute(
                "INSERT OR IGNORE INTO crops(id,name,supported,created_at) VALUES(?,?,1,?)",
                (crop, definition["name"], now()),
            )
        # 上次进程中断时正在运行的分析可手动重试；不影响已完成结果。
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
        if request.endpoint not in ("login", "static") and not g.user:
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
            or request.path in ("/", "/login")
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

    def local_lan_addresses():
        addresses = set()
        with contextlib.suppress(OSError):
            addresses.update(
                item[4][0]
                for item in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
            )
        try:
            probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                probe.connect(("192.0.2.1", 9))
                addresses.add(probe.getsockname()[0])
            finally:
                probe.close()
        except (OSError, ValueError):
            pass
        benchmark = ipaddress.ip_network("198.18.0.0/15")
        return sorted(
            (
                address
                for address in addresses
                if (ip := ipaddress.ip_address(address)).is_private
                and not ip.is_loopback
                and not ip.is_link_local
                and ip not in benchmark
            ),
            key=lambda address: (not address.startswith("192.168."), address),
        )

    def local_lan_ip():
        addresses = local_lan_addresses()
        return addresses[0] if addresses else None

    def pairing_for_token(token):
        if not isinstance(token, str) or len(token) < 32 or len(token) > 128:
            fail("手机连接链接无效或已过期", 404)
        row = (
            get_db()
            .execute(
                """SELECT pp.*,t.name task_name,t.crop,t.drone_id,t.batch,t.is_demo
          FROM phone_pairings pp JOIN tasks t ON t.id=pp.task_id
          WHERE pp.token_hash=? AND pp.revoked_at IS NULL""",
                (hashlib.sha256(token.encode()).hexdigest(),),
            )
            .fetchone()
        )
        if not row:
            fail("手机连接链接无效或已撤销", 404)
        if row["expires_at"] <= datetime.now(UTC).isoformat():
            fail("手机连接已过期，请在电脑端重新生成", 410)
        return row

    @app.post("/api/phone-pairings")
    def create_phone_pairing():
        data = body()
        if data.get("connection_mode") not in (None, "auto", "public", "lan"):
            fail("连接方式无效")
        if data.get("connection_mode") == "public" and not public_origin(app):
            fail("临时公网入口未启动，请运行 start-public-phone.ps1", 409)
        db = get_db()
        token = secrets.token_urlsafe(24)
        created = datetime.now(UTC)
        expires = created + PHONE_PAIRING_LIFETIME
        name = (
            text_value(data, "name", limit=100)
            or f"手机航拍导入 {datetime.now(SHANGHAI):%m-%d %H:%M}"
        )
        crop = crop_value(data)
        field_id = data.get("field_id") or None
        field = None
        if field_id is not None and (
            type(field_id) is not int
            or not (field := db.execute("SELECT * FROM fields WHERE id=?", (field_id,)).fetchone())
        ):
            fail("田块不存在")
        zone_id = text_value(data, "zone_id", limit=80)
        zone = None
        if zone_id:
            zone = db.execute(
                "SELECT * FROM sensor_zones WHERE id=? AND enabled=1", (zone_id,)
            ).fetchone()
            if not zone:
                fail("监测区域不存在")
        crop = crop or (zone["crop"] if zone else field["crop"] if field else None)
        cursor = db.execute(
            """INSERT INTO tasks(name,channel,source,import_type,field_id,zone_id,crop,captured_at,drone_id,batch,is_demo,auto_analyze,created_at)
          VALUES(?,'phone_sim','drone','drone_import',?,?,?,?,?,?,?,1,?)""",
            (
                name,
                field_id,
                zone_id,
                crop,
                date_value(data, "captured_at"),
                text_value(data, "drone_id", limit=100) or "PHONE-SIM",
                text_value(data, "batch", limit=100) or f"PHONE-{created:%Y%m%d%H%M%S}",
                int(bool_value(data, "is_demo")),
                now(),
            ),
        )
        task_id = cursor.lastrowid
        event("created", "建立手机模拟连接航拍任务；照片将由手机浏览器上传", task_id=task_id)
        pairing = db.execute(
            "INSERT INTO phone_pairings(token_hash,task_id,created_by,created_at,expires_at) VALUES(?,?,?,?,?)",
            (
                hashlib.sha256(token.encode()).hexdigest(),
                task_id,
                g.user["username"],
                created.isoformat(),
                expires.isoformat(),
            ),
        )
        db.commit()
        addresses = local_lan_addresses()
        requested_ip = text_value(data, "host_ip", limit=45)
        try:
            parsed_host = ipaddress.ip_address(requested_ip) if requested_ip else None
            usable_host = bool(
                parsed_host
                and parsed_host.version == 4
                and parsed_host.is_private
                and not parsed_host.is_loopback
                and not parsed_host.is_link_local
                and parsed_host not in ipaddress.ip_network("198.18.0.0/15")
            )
        except ValueError:
            usable_host = False
        ip = requested_ip if usable_host else local_lan_ip()
        path = f"/phone/{token}"
        if not ip:
            # Keep a usable result for loopback-only development and clearly signal why a phone cannot reach it.
            phone_url = f"http://127.0.0.1:{request.environ.get('SERVER_PORT', '5000')}{path}"
        else:
            port = urlsplit(request.host_url).port or 5000
            phone_url = f"http://{ip}:{port}{path}"
        public = public_origin(app)
        use_public = data.get("connection_mode", "auto") != "lan" and bool(public)
        if use_public:
            phone_url = public + path
        elif data.get("connection_mode") == "public":
            fail("临时公网入口未启动，请运行 start-public-phone.ps1", 409)
        elif not app.testing:
            phone_url = f"http://{ip or '127.0.0.1'}:5001{path}"
        qr_query = urlencode(
            {"token": token, "host": ip or "127.0.0.1", "mode": "public" if use_public else "lan"}
        )
        return jsonify(
            id=pairing.lastrowid,
            task_id=task_id,
            path=path,
            url=phone_url,
            qr_url=f"/api/phone-pairings/{pairing.lastrowid}/qr?{qr_query}",
            expires_at=expires.isoformat(),
            reachable=bool(ip or use_public),
            connection_mode="public" if use_public else "lan",
            host_ip=ip,
            addresses=addresses,
            message="可使用手机流量或任意 Wi-Fi，链接30分钟有效。"
            if use_public
            else "局域网入口需手机电脑连接同一 Wi-Fi。",
        ), 201

    @app.get("/api/phone-pairings/<int:pairing_id>")
    def phone_pairing_status(pairing_id):
        row = (
            get_db()
            .execute(
                """SELECT pp.id,pp.task_id,pp.expires_at,pp.revoked_at,
          COALESCE(SUM(p.upload_status='success'),0) uploaded,COALESCE(SUM(p.upload_status='failed'),0) failed
          FROM phone_pairings pp LEFT JOIN photos p ON p.task_id=pp.task_id AND p.deleted_at IS NULL
          WHERE pp.id=? GROUP BY pp.id""",
                (pairing_id,),
            )
            .fetchone()
        )
        if not row:
            fail("手机连接不存在", 404)
        return jsonify(
            dict(
                row,
                active=not row["revoked_at"] and row["expires_at"] > datetime.now(UTC).isoformat(),
            )
        )

    @app.delete("/api/phone-pairings/<int:pairing_id>")
    def revoke_phone_pairing(pairing_id):
        db = get_db()
        cursor = db.execute(
            "UPDATE phone_pairings SET revoked_at=? WHERE id=? AND revoked_at IS NULL",
            (datetime.now(UTC).isoformat(), pairing_id),
        )
        if not cursor.rowcount:
            fail("手机连接不存在或已断开", 404)
        db.commit()
        return jsonify(ok=True)

    @app.get("/api/phone-pairings/<int:pairing_id>/qr")
    def phone_pairing_qr(pairing_id):
        row = (
            get_db()
            .execute(
                "SELECT token_hash,expires_at,revoked_at FROM phone_pairings WHERE id=?",
                (pairing_id,),
            )
            .fetchone()
        )
        if not row:
            fail("手机连接不存在", 404)
        if row["revoked_at"] or row["expires_at"] <= datetime.now(UTC).isoformat():
            fail("手机连接已过期或已断开", 410)
        # Resolve the raw token only at creation time would require storing it; the QR endpoint
        # instead uses a short-lived signed URL generated by the desktop session below.
        token = request.args.get("token")
        if not token or hashlib.sha256(token.encode()).hexdigest() != row["token_hash"]:
            fail("二维码凭证无效，请从当前连接窗口重新生成", 403)
        requested_ip = request.args.get("host", "")
        try:
            parsed_host = ipaddress.ip_address(requested_ip) if requested_ip else None
            usable_host = bool(
                parsed_host
                and parsed_host.version == 4
                and parsed_host.is_private
                and not parsed_host.is_loopback
                and not parsed_host.is_link_local
                and parsed_host not in ipaddress.ip_network("198.18.0.0/15")
            )
        except ValueError:
            usable_host = False
        ip = (
            requested_ip
            if usable_host
            else local_lan_ip() or urlsplit(request.host_url).hostname or "127.0.0.1"
        )
        port = urlsplit(request.host_url).port or 5000
        if not app.testing:
            port = 5001
        origin = (
            public_origin(app) if request.args.get("mode") == "public" else f"http://{ip}:{port}"
        )
        if not origin:
            fail("公网入口已关闭，请重新生成连接", 410)
        return Response(qr_svg(f"{origin}/phone/{token}"), mimetype="image/svg+xml")

    @app.get("/phone/<token>")
    def phone_page(token):
        pairing = pairing_for_token(token)
        return render_template(
            "phone_upload.html",
            pairing_id=pairing["id"],
            token=token,
            task_name=pairing["task_name"],
            crop_name=CROPS.get(pairing["crop"], {}).get("name", pairing["crop"]) or "未指定作物",
            expires_at=pairing["expires_at"],
        )

    @app.get("/api/phone/<token>/status")
    def phone_status(token):
        pairing = pairing_for_token(token)
        return jsonify(
            active=True,
            expires_at=pairing["expires_at"],
            uploaded=get_db()
            .execute(
                "SELECT COUNT(*) FROM photos WHERE task_id=? AND upload_status='success' AND deleted_at IS NULL",
                (pairing["task_id"],),
            )
            .fetchone()[0],
        )

    @app.post("/api/phone/<token>/photos")
    def phone_upload(token):
        pairing = pairing_for_token(token)
        if request.form.get("retry_id"):
            fail("手机上传重试请重新提交该照片")
        if (
            get_db()
            .execute(
                "SELECT COUNT(*) FROM photos WHERE task_id=? AND deleted_at IS NULL",
                (pairing["task_id"],),
            )
            .fetchone()[0]
            >= 50
        ):
            fail("该手机任务最多接收50张照片", 413)
        return upload(pairing["task_id"])

    @app.post("/api/crops")
    def add_crop():
        name = text_value(body(), "name", required=True, limit=40)
        db = get_db()
        if db.execute("SELECT 1 FROM crops WHERE name=?", (name,)).fetchone():
            fail("该作物已存在")
        crop_id = "draft-" + uuid4().hex[:12]
        db.execute("INSERT INTO crops(id,name,created_at) VALUES(?,?,?)", (crop_id, name, now()))
        db.commit()
        return jsonify(id=crop_id), 201

    @app.route("/api/fields", methods=["GET", "POST"])
    def fields():
        db = get_db()
        if request.method == "GET":
            return jsonify(
                [dict(row) for row in db.execute("SELECT * FROM fields ORDER BY id DESC")]
            )
        data = body()
        name = text_value(data, "name", True, 100)
        try:
            latitude, longitude = coordinates(data)
        except ValueError as exc:
            fail(str(exc))
        cursor = db.execute(
            "INSERT INTO fields(name,region,crop,season,growth_stage,sown_at,note,created_at,latitude,longitude) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                name,
                text_value(data, "region", limit=100),
                crop_value(data),
                text_value(data, "season", limit=100),
                text_value(data, "growth_stage", limit=100),
                date_value(data, "sown_at", True),
                text_value(data, "note"),
                now(),
                latitude,
                longitude,
            ),
        )
        db.commit()
        return jsonify(id=cursor.lastrowid), 201

    @app.patch("/api/fields/<int:field_id>")
    def update_field(field_id):
        data = body()
        db = get_db()
        if not db.execute("SELECT id FROM fields WHERE id=?", (field_id,)).fetchone():
            fail("田块不存在", 404)
        prior = dict(
            db.execute("SELECT latitude,longitude FROM fields WHERE id=?", (field_id,)).fetchone()
        )
        try:
            latitude, longitude = coordinates({**prior, **data})
        except ValueError as exc:
            fail(str(exc))
        db.execute(
            "UPDATE fields SET name=?,region=?,crop=?,season=?,growth_stage=?,sown_at=?,note=?,latitude=?,longitude=? WHERE id=?",
            (
                text_value(data, "name", True, 100),
                text_value(data, "region", limit=100),
                crop_value(data),
                text_value(data, "season", limit=100),
                text_value(data, "growth_stage", limit=100),
                date_value(data, "sown_at", True),
                text_value(data, "note"),
                latitude,
                longitude,
                field_id,
            ),
        )
        db.commit()
        return jsonify(ok=True)

    @app.get("/api/tasks")
    def tasks():
        db = get_db()
        conditions, params = scope_conditions("t")
        source = request.args.get("source")
        if source:
            conditions.append("t.source=?")
            params.append(source)
        rows = db.execute(
            """SELECT t.*, COALESCE(z.name, f.name) field_name, COALESCE(z.region, f.region) region,
          COUNT(p.id) total, COALESCE(SUM(p.upload_status='success'),0) saved,
          COALESCE(SUM(p.upload_status='failed'),0) upload_failed,
          COALESCE(SUM(p.upload_status='success' AND p.analysis_status='waiting_model'),0) waiting,
          COALESCE(SUM(p.analysis_status='failed'),0) analysis_failed,
          COALESCE(SUM(p.analysis_status='completed'),0) completed
          FROM tasks t LEFT JOIN sensor_zones z ON t.zone_id=z.id LEFT JOIN fields f ON t.field_id=f.id LEFT JOIN photos p ON p.task_id=t.id AND p.deleted_at IS NULL """
            + (" WHERE " + " AND ".join(conditions) if conditions else "")
            + " GROUP BY t.id ORDER BY t.id DESC",
            params,
        )
        return jsonify([dict(row) for row in rows])

    @app.post("/api/tasks")
    def new_task(data=None):
        data = body() if data is None else data
        db = get_db()
        source = text_value(data, "source") or "unknown"
        import_type = text_value(data, "import_type") or "local"
        if source not in ("drone", "manual", "unknown") or import_type not in (
            "local",
            "drone_import",
        ):
            fail("来源或导入方式不正确")
        field_id = data.get("field_id") or None
        field = None
        if field_id is not None:
            if type(field_id) is not int:
                fail("田块编号不正确")
            field = db.execute("SELECT * FROM fields WHERE id=?", (field_id,)).fetchone()
            if not field:
                fail("田块不存在")
        zone_id = text_value(data, "zone_id", limit=80)
        zone = None
        if zone_id:
            zone = db.execute(
                "SELECT * FROM sensor_zones WHERE id=? AND enabled=1", (zone_id,)
            ).fetchone()
            if not zone:
                fail("监测区域不存在")
        crop = crop_value(data) or (zone["crop"] if zone else field["crop"] if field else None)
        cursor = db.execute(
            """INSERT INTO tasks(name,source,import_type,field_id,zone_id,crop,captured_at,drone_id,batch,is_demo,auto_analyze,created_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                text_value(data, "name", limit=100)
                or f"照片导入 {datetime.now(SHANGHAI):%m-%d %H:%M}",
                source,
                import_type,
                field_id,
                zone_id,
                crop,
                date_value(data, "captured_at"),
                text_value(data, "drone_id", limit=100),
                text_value(data, "batch", limit=100),
                bool_value(data, "is_demo"),
                bool_value(data, "auto_analyze", True),
                now(),
            ),
        )
        task_id = cursor.lastrowid
        event(
            "created",
            "建立本地航拍导入任务；设备未接入"
            if import_type == "drone_import"
            else "建立本地上传任务",
            task_id=task_id,
        )
        db.commit()
        return jsonify(id=task_id), 201

    @app.get("/api/tasks/<int:task_id>")
    def task_detail(task_id):
        task = dict(task_or_404(task_id))
        db = get_db()
        task["photos"] = [
            dict(row)
            for row in db.execute(
                UPLOAD_SELECT + " WHERE p.task_id=? AND p.deleted_at IS NULL ORDER BY p.id",
                (task_id,),
            )
        ]
        task["events"] = [
            dict(row)
            for row in db.execute(
                "SELECT * FROM events WHERE task_id=? ORDER BY id DESC", (task_id,)
            )
        ]
        return jsonify(task)

    def save_photo(task_id, file, retry_id=None):
        task = task_or_404(task_id)
        db = get_db()
        old = photo_or_404(retry_id) if retry_id else None
        if old and (old["task_id"] != task_id or old["upload_status"] != "failed"):
            fail("只能在原任务中重试失败的上传")
        if (
            not old
            and db.execute(
                "SELECT COUNT(*) FROM photos WHERE task_id=? AND deleted_at IS NULL", (task_id,)
            ).fetchone()[0]
            >= 50
        ):
            fail("单个任务最多50张图片")
        filename = file.filename.replace("\\", "/").rsplit("/", 1)[-1][:240] or "未命名图片"
        error, blob, image_format, width, height = None, None, None, None, None
        try:
            ext = Path(filename).suffix.lower()
            if ext not in ALLOWED:
                raise ValueError("只支持 JPG、JPEG、PNG、WebP 图片")
            blob = file.stream.read(MAX_FILE + 1)
            if len(blob) > MAX_FILE:
                raise ValueError("单张图片不得超过20MB")
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(io.BytesIO(blob)) as image:
                    width, height = image.size
                    image_format = image.format
                    if image_format != ALLOWED[ext]:
                        raise ValueError("文件扩展名与真实图片格式不一致")
                    image.verify()
                with Image.open(io.BytesIO(blob)) as image:
                    image.load()
        except (
            ValueError,
            UnidentifiedImageError,
            OSError,
            SyntaxError,
            Image.DecompressionBombError,
            Image.DecompressionBombWarning,
        ):
            error = "图片无法解码、格式不符或超过20MB，请重选 JPG / PNG / WebP 图片"
        if error:
            if old:
                photo_id = old["id"]
                db.execute(
                    "UPDATE photos SET filename=?,error=? WHERE id=?", (filename, error, photo_id)
                )
            else:
                cursor = db.execute(
                    "INSERT INTO photos(task_id,filename,upload_status,error,created_at) VALUES(?,?,'failed',?,?)",
                    (task_id, filename, error, now()),
                )
                photo_id = cursor.lastrowid
            event("upload_failed", error, photo_id, task_id)
            db.commit()
            return dict(id=photo_id, error=error, upload_status="failed"), 422
        digest = hashlib.sha256(blob).hexdigest()
        duplicate = db.execute(
            "SELECT id FROM photos WHERE task_id=? AND sha256=? AND upload_status='success' AND deleted_at IS NULL",
            (task_id, digest),
        ).fetchone()
        if duplicate:
            # 删除的仅是尚未保存文件的失败占位行；事件仍归属于该任务。
            if old:
                db.execute(
                    "UPDATE events SET photo_id=? WHERE photo_id=?", (duplicate["id"], old["id"])
                )
                db.execute("DELETE FROM photos WHERE id=?", (old["id"],))
            event("duplicate", "同一任务的重复图片已合并", duplicate["id"], task_id)
            db.commit()
            return dict(id=duplicate["id"], duplicate=True, upload_status="success"), 200
        suffix = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}[image_format]
        storage_key = digest + suffix
        target = Path(app.config["UPLOAD_DIR"]) / storage_key
        try:
            if not target.exists():
                temporary = target.with_suffix(".tmp-" + uuid4().hex)
                try:
                    temporary.write_bytes(blob)
                    temporary.replace(target)
                finally:
                    temporary.unlink(missing_ok=True)
        except OSError:
            fail("图片目录写入失败，请检查磁盘空间与目录权限", 507)
        if old:
            photo_id = old["id"]
            db.execute(
                "UPDATE photos SET filename=?,storage_key=?,sha256=?,size=?,width=?,height=?,upload_status='success',error=NULL WHERE id=?",
                (filename, storage_key, digest, len(blob), width, height, photo_id),
            )
        else:
            cursor = db.execute(
                "INSERT INTO photos(task_id,filename,storage_key,sha256,size,width,height,upload_status,created_at) VALUES(?,?,?,?,?,?,?,'success',?)",
                (task_id, filename, storage_key, digest, len(blob), width, height, now()),
            )
            photo_id = cursor.lastrowid
        event(
            "uploaded",
            "原图已保存；上传渠道："
            + ("基地自动回传（模拟）" if task["channel"] == "base_return_sim" else "本地"),
            photo_id,
            task_id,
        )
        db.commit()
        if task["auto_analyze"]:
            analysis_for(photo_id)
        return dict(id=photo_id, upload_status="success", duplicate=False), 201

    @app.post("/api/tasks/<int:task_id>/photos")
    def upload(task_id):
        files = request.files.getlist("file")
        if len(files) != 1 or not files[0].filename:
            fail("每个请求请选择一张图片，界面会逐张上传")
        result, status = save_photo(task_id, files[0], request.form.get("retry_id", type=int))
        return jsonify(result), status

    from fieldguardian.app.drone_return import setup as setup_drone_returns

    setup_drone_returns(app, save_photo, new_task)
    from fieldguardian.app.camera_service import setup_camera

    setup_camera(app, save_photo, new_task)

    @app.post("/api/tasks/<int:task_id>/retry")
    def retry_task(task_id):
        task_or_404(task_id)
        rows = (
            get_db()
            .execute(
                "SELECT id FROM photos WHERE task_id=? AND deleted_at IS NULL AND upload_status='success' AND analysis_status IN ('waiting_model','failed')",
                (task_id,),
            )
            .fetchall()
        )
        for row in rows:
            analysis_for(row["id"])
        failed = (
            get_db()
            .execute(
                "SELECT COUNT(*) FROM photos WHERE task_id=? AND deleted_at IS NULL AND upload_status='failed'",
                (task_id,),
            )
            .fetchone()[0]
        )
        return jsonify(
            retried=len(rows),
            upload_failed=failed,
            message="分析已重新提交；缺少模型的照片继续等待。上传失败项请进入照片详情重选文件。",
        )

    @app.get("/api/photos")
    def photos():
        conditions, params = scope_conditions("t")
        conditions.append("p.deleted_at IS NULL")
        for arg, col in (
            ("crop", "t.crop"),
            ("source", "t.source"),
            ("analysis_status", "p.analysis_status"),
            ("review_status", "p.review_status"),
            ("region", "COALESCE(z.region, f.region)"),
            ("field_id", "t.field_id"),
            ("zone_id", "t.zone_id"),
        ):
            value = request.args.get(arg)
            if value:
                conditions.append(col + "=?")
                params.append(value)
        for arg, col, op in (
            ("captured_from", "t.captured_at", ">="),
            ("captured_to", "t.captured_at", "<="),
            ("uploaded_from", "t.created_at", ">="),
            ("uploaded_to", "t.created_at", "<="),
        ):
            value = request.args.get(arg)
            if value:
                try:
                    datetime.strptime(value, "%Y-%m-%d")
                except ValueError:
                    fail("筛选日期格式不正确")
                conditions.append(f"substr({col},1,10){op}?")
                params.append(value)
        if request.args.get("label"):
            conditions.append(
                "EXISTS(SELECT 1 FROM reviews r WHERE r.photo_id=p.id AND r.label=? AND r.id=(SELECT MAX(r2.id) FROM reviews r2 WHERE r2.photo_id=p.id))"
            )
            params.append(request.args["label"])
        query = request.args.get("q", "").strip()
        if query:
            conditions.append("(p.filename LIKE ? OR t.name LIKE ? OR CAST(p.id AS TEXT)=?)")
            params.extend([f"%{query}%", f"%{query}%", query])
        sql = UPLOAD_SELECT + (" WHERE " + " AND ".join(conditions) if conditions else "")
        page = max(1, request.args.get("page", 1, type=int) or 1)
        db = get_db()
        total = db.execute("SELECT COUNT(*) FROM (" + sql + ")", params).fetchone()[0]
        rows = db.execute(sql + " ORDER BY p.id DESC LIMIT 48 OFFSET ?", [*params, (page - 1) * 48])
        return jsonify(
            items=[dict(row) for row in rows],
            total=total,
            page=page,
            pages=max(1, (total + 47) // 48),
        )

    @app.get("/api/photos/<int:photo_id>")
    def photo_detail(photo_id):
        photo = dict(photo_or_404(photo_id))
        db = get_db()
        photo["predictions"] = []
        for row in db.execute(
            "SELECT * FROM predictions WHERE photo_id=? ORDER BY id DESC", (photo_id,)
        ):
            entry = dict(row)
            entry["payload"] = json.loads(entry["payload"])
            photo["predictions"].append(entry)
        photo["reviews"] = [
            dict(row)
            for row in db.execute(
                "SELECT * FROM reviews WHERE photo_id=? ORDER BY id DESC", (photo_id,)
            )
        ]
        photo["events"] = [
            dict(row)
            for row in db.execute(
                "SELECT * FROM events WHERE photo_id=? ORDER BY id DESC", (photo_id,)
            )
        ]
        sev = db.execute(
            "SELECT * FROM severity_reports WHERE photo_id=? ORDER BY id DESC LIMIT 1", (photo_id,)
        ).fetchone()
        if sev:
            sev_d = dict(sev)
            if sev_d.get("overlay_json"):
                with contextlib.suppress(TypeError, ValueError):
                    sev_d["overlay_json"] = json.loads(sev_d["overlay_json"])
            photo["severity"] = sev_d
        else:
            photo["severity"] = None
        return jsonify(photo)

    def delete_photo_records(ids):
        db = get_db()
        # 单个事务中校验和删除，批量请求中有无效编号时不产生部分删除。
        db.execute("BEGIN IMMEDIATE")
        rows = [photo_or_404(photo_id) for photo_id in ids]
        for photo in rows:
            db.execute(
                "UPDATE photos SET deleted_at=?,deleted_by=? WHERE id=?",
                (now(), g.user["username"], photo["id"]),
            )
            event(
                "photo_deleted",
                f"账号 {g.user['username']} 删除照片 #{photo['id']}；原图与历史记录保留，已移出业务列表",
                photo["id"],
                photo["task_id"],
            )
            record_audit(
                "photo.delete",
                "photo",
                photo["id"],
                detail={"task_id": photo["task_id"], "filename": photo["filename"]},
            )
        db.commit()
        return jsonify(deleted=len(rows))

    @app.delete("/api/photos/<int:photo_id>")
    def delete_photo(photo_id):
        return delete_photo_records([photo_id])

    @app.post("/api/photos/delete")
    def delete_photos():
        ids = body().get("ids")
        if (
            not isinstance(ids, list)
            or not 1 <= len(ids) <= 50
            or any(type(i) is not int or i <= 0 for i in ids)
        ):
            fail("请选择1至50张有效照片")
        return delete_photo_records(list(dict.fromkeys(ids)))

    @app.get("/api/photos/<int:photo_id>/image")
    def photo_image(photo_id):
        photo = photo_or_404(photo_id)
        if not photo["storage_key"] or photo["upload_status"] != "success":
            fail("原图尚未保存", 404)
        path = Path(app.config["UPLOAD_DIR"]) / photo["storage_key"]
        if not path.is_file():
            fail("原图文件缺失，请从备份恢复", 404)
        return send_file(
            path, download_name=photo["filename"], as_attachment=request.args.get("download") == "1"
        )

    @app.post("/api/photos/<int:photo_id>/analyze")
    def analyze(photo_id):
        analysis_for(photo_id)
        return jsonify(dict(photo_or_404(photo_id)))

    @app.post("/api/photos/<int:photo_id>/reviews")
    def review(photo_id):
        photo = photo_or_404(photo_id)
        if photo["upload_status"] != "success":
            fail("请先保存图片再复核")
        data = body()
        action = text_value(data, "action", True)
        if action not in ("confirmed", "corrected", "uncertain", "reshoot"):
            fail("不支持的复核操作")
        crop = crop_value(data)
        label = text_value(data, "label", limit=100)
        reviewer = text_value(data, "reviewer", True, 80)
        db = get_db()
        prediction = db.execute(
            "SELECT * FROM predictions WHERE photo_id=? ORDER BY id DESC LIMIT 1", (photo_id,)
        ).fetchone()
        if action in ("confirmed", "corrected"):
            if crop not in CROPS or label not in CROPS[crop]["labels"]:
                fail("请选择已支持的作物及其原始病害类别")
            if action == "confirmed":
                if not prediction:
                    fail("没有模型预测可确认，请使用人工登记/修正")
                candidates = json.loads(prediction["payload"])["disease_candidates"]
                top = max(candidates, key=lambda candidate: candidate["confidence"], default={})
                if prediction["crop"] != crop or top.get("label") != label:
                    fail("确认结果应与模型首选一致，修改类别请使用人工修正")
        else:
            crop, label = None, None
        cursor = db.execute(
            "INSERT INTO reviews(photo_id,prediction_id,action,crop,label,reviewer,note,created_at) VALUES(?,?,?,?,?,?,?,?)",
            (
                photo_id,
                prediction["id"] if prediction else None,
                action,
                crop,
                label,
                reviewer,
                text_value(data, "note", limit=2000),
                now(),
            ),
        )
        db.execute("UPDATE photos SET review_status=? WHERE id=?", (action, photo_id))
        event(
            "reviewed",
            f"{reviewer}：{action} / {label or '待补拍或咨询'}；复核记录 #{cursor.lastrowid}",
            photo_id,
            photo["task_id"],
        )
        db.commit()
        return jsonify(id=cursor.lastrowid), 201

    @app.post("/api/photos/<int:photo_id>/notifications")
    def create_notification(photo_id):
        photo = photo_or_404(photo_id)
        db = get_db()
        review = db.execute(
            "SELECT * FROM reviews WHERE photo_id=? ORDER BY id DESC LIMIT 1", (photo_id,)
        ).fetchone()
        prediction = db.execute(
            "SELECT id FROM predictions WHERE photo_id=? ORDER BY id DESC LIMIT 1", (photo_id,)
        ).fetchone()
        if (
            not review
            or review["action"] not in ("confirmed", "corrected")
            or not review["label"]
            or review["label"] == "健康"
        ):
            fail("仅可为最新人工复核确认的病害创建通知；健康、未知或要求补拍不生成配药任务")
        if prediction and review["prediction_id"] != prediction["id"]:
            fail("模型已产生新结果，请重新人工复核后创建通知")
        existing = db.execute(
            "SELECT id FROM notifications WHERE review_id=?", (review["id"],)
        ).fetchone()
        if existing:
            return jsonify(id=existing["id"], duplicate=True)
        cursor = db.execute(
            "INSERT INTO notifications(photo_id,review_id,created_at,updated_at) VALUES(?,?,?,?)",
            (photo_id, review["id"], now(), now()),
        )
        event(
            "notification",
            f"生成站内处理任务 #{cursor.lastrowid}；药物及配比待人工确认",
            photo_id,
            photo["task_id"],
        )
        db.commit()
        return jsonify(id=cursor.lastrowid), 201

    @app.get("/api/notifications")
    def notifications():
        conditions, params = scope_conditions("t")
        conditions.append("p.deleted_at IS NULL")
        if request.args.get("status"):
            conditions.append("n.status=?")
            params.append(request.args["status"])
        rows = get_db().execute(
            """SELECT n.*, r.crop, r.label, r.reviewer, r.note review_note, p.filename,
          t.name task_name, t.is_demo, f.name field_name,
          r.id=(SELECT MAX(r2.id) FROM reviews r2 WHERE r2.photo_id=p.id)
          AND COALESCE(r.prediction_id,0)=COALESCE((SELECT MAX(pr.id) FROM predictions pr WHERE pr.photo_id=p.id),0) AS review_current
          FROM notifications n JOIN reviews r ON r.id=n.review_id JOIN photos p ON p.id=n.photo_id
          JOIN tasks t ON t.id=p.task_id LEFT JOIN fields f ON f.id=t.field_id"""
            + (" WHERE " + " AND ".join(conditions) if conditions else "")
            + " ORDER BY n.id DESC",
            params,
        )
        return jsonify([dict(row) for row in rows])

    @app.patch("/api/notifications/<int:notification_id>")
    def update_notification(notification_id):
        data = body()
        status = text_value(data, "status", True)
        if status not in ("pending", "viewed", "processing", "completed"):
            fail("无效的通知状态")
        db = get_db()
        row = db.execute(
            "SELECT n.*,p.task_id FROM notifications n JOIN photos p ON p.id=n.photo_id WHERE n.id=? AND p.deleted_at IS NULL",
            (notification_id,),
        ).fetchone()
        if not row:
            fail("通知不存在", 404)
        db.execute(
            "UPDATE notifications SET status=?,assignee=?,note=?,updated_at=? WHERE id=?",
            (
                status,
                text_value(data, "assignee", limit=80),
                text_value(data, "note", limit=2000),
                now(),
                notification_id,
            ),
        )
        event(
            "notification_updated",
            f"站内任务 #{notification_id} → {status}；{text_value(data, 'note', limit=2000) or '未填写备注'}",
            row["photo_id"],
            row["task_id"],
        )
        db.commit()
        return jsonify(ok=True)

    @app.get("/api/summary")
    def summary():
        conditions, params = scope_conditions("t")
        conditions.append("p.deleted_at IS NULL")
        where = " WHERE " + " AND ".join(conditions) if conditions else ""
        db = get_db()
        base = " FROM photos p JOIN tasks t ON t.id=p.task_id" + where
        stats = dict(
            db.execute(
                """SELECT COUNT(p.id) total,
          COALESCE(SUM(p.upload_status='success'),0) saved,
          COALESCE(SUM(p.analysis_status='completed'),0) completed,
          COALESCE(SUM(p.upload_status='success' AND p.review_status='unreviewed'),0) pending_review,
          COALESCE(SUM(p.upload_status='success' AND p.analysis_status='waiting_model'),0) waiting,
          COALESCE(SUM(p.upload_status='failed' OR p.analysis_status='failed'),0) failed"""
                + base,
                params,
            ).fetchone()
        )
        stats["notifications"] = db.execute(
            "SELECT COUNT(*) FROM notifications n JOIN photos p ON p.id=n.photo_id JOIN tasks t ON t.id=p.task_id"
            + where
            + (" AND " if where else " WHERE ")
            + "n.status!='completed'",
            params,
        ).fetchone()[0]
        stats["trend"] = [
            dict(row)
            for row in db.execute(
                "SELECT substr(p.created_at,1,10) day,COUNT(*) count"
                + base
                + (" AND " if where else " WHERE ")
                + "p.upload_status='success' GROUP BY day ORDER BY day DESC LIMIT 14",
                params,
            )
        ]
        return jsonify(stats)

    @app.get("/api/calendar")
    def calendar():
        return jsonify(calendar_records())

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


def scope_conditions(alias):
    scope = request.args.get("scope", "real")
    if scope not in ("real", "demo", "all"):
        fail("无效的数据视图")
    return ([], []) if scope == "all" else ([f"{alias}.is_demo=?"], [int(scope == "demo")])
