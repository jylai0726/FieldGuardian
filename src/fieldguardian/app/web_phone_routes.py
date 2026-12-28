"""Phone pairing QR code generation and mobile upload routes."""

import contextlib
import hashlib
import ipaddress
import secrets
import socket
from datetime import UTC, datetime
from urllib.parse import urlencode, urlsplit

from flask import Response, g, jsonify, render_template, request

from fieldguardian.app.catalog import CROPS
from fieldguardian.app.db import get_db
from fieldguardian.app.phone_gateway import public_origin
from fieldguardian.app.qr import qr_svg
from fieldguardian.app.web_core import (
    PHONE_PAIRING_LIFETIME,
    SHANGHAI,
    body,
    bool_value,
    crop_value,
    date_value,
    event,
    fail,
    now,
    text_value,
)


def local_lan_addresses():
    addresses = set()
    with contextlib.suppress(OSError):
        addresses.update(
            item[4][0] for item in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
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


def _is_usable_lan_host(requested_ip):
    try:
        parsed_host = ipaddress.ip_address(requested_ip) if requested_ip else None
        return bool(
            parsed_host
            and parsed_host.version == 4
            and parsed_host.is_private
            and not parsed_host.is_loopback
            and not parsed_host.is_link_local
            and parsed_host not in ipaddress.ip_network("198.18.0.0/15")
        )
    except ValueError:
        return False


def register_phone_routes(app, upload_handler):
    """Register phone pairing management and mobile upload routes directly on *app*."""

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
        ip = requested_ip if _is_usable_lan_host(requested_ip) else local_lan_ip()
        path = f"/phone/{token}"
        if not ip:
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
        token = request.args.get("token")
        if not token or hashlib.sha256(token.encode()).hexdigest() != row["token_hash"]:
            fail("二维码凭证无效，请从当前连接窗口重新生成", 403)
        requested_ip = request.args.get("host", "")
        ip = (
            requested_ip
            if _is_usable_lan_host(requested_ip)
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
        return upload_handler(pairing["task_id"])
