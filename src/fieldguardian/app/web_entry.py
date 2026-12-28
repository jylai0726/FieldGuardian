"""FieldGuardian Web 服务启动模块（生产级 Waitress WSGI，支持自动打开浏览器与伴随手机网关）。"""

from __future__ import annotations

import atexit
import contextlib
import logging
import os
import signal
import sys
import threading
import time
import webbrowser
from collections.abc import Callable
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener

from fieldguardian.app.desktop_runtime import is_port_available
from fieldguardian.app.lifecycle import shutdown_app
from fieldguardian.app.phone_gateway import PhoneGateway
from fieldguardian.app.web import create_app
from fieldguardian.app.wsgi import ManagedWSGIServer

logger = logging.getLogger(__name__)


def is_web_ready(url: str) -> bool:
    """检查本地 Web 工作台就绪状态（绕过系统 HTTP 代理）。"""
    health_url = url.rstrip("/") + "/api/health/ready"
    try:
        with build_opener(ProxyHandler({})).open(health_url, timeout=1.5) as resp:
            return resp.status == 200
    except (OSError, URLError, ValueError):
        return False


def open_browser_when_ready(
    url: str,
    stop: threading.Event,
    *,
    opener: Callable[[str], bool] = webbrowser.open,
    probe: Callable[[str], bool] = is_web_ready,
    timeout: float = 30.0,
) -> bool:
    """轮询等待本地 Web 服务就绪后自动打开默认浏览器一次。"""
    deadline = time.monotonic() + timeout
    while not stop.is_set() and time.monotonic() < deadline:
        if probe(url):
            try:
                opened = bool(opener(url))
            except Exception:
                opened = False
            logger.info("浏览器已打开：%s" if opened else "请手动在浏览器打开：%s", url)
            return opened
        stop.wait(0.25)
    return False


def run_web_server(
    *,
    host: str | None = None,
    port: int | None = None,
    threads: int | None = None,
    open_browser: bool = False,
    with_phone_gateway: bool = False,
    phone_port: int | None = None,
) -> int:
    """启动生产级 Waitress Web 工作台，可选同时拉起手机补拍网关并自动打开浏览器。"""
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    os.environ.setdefault("FARMGUARD_RUN_MODE", "web")
    if with_phone_gateway:
        os.environ.setdefault("FARMGUARD_PHONE_MODE", "1")
    resolved_host = host or os.environ.get("FARMGUARD_HOST", "127.0.0.1")
    resolved_port = port if port is not None else int(os.environ.get("FARMGUARD_PORT", "5000"))
    resolved_threads = (
        threads if threads is not None else int(os.environ.get("FARMGUARD_THREADS", "12"))
    )

    app = create_app()
    atexit.register(shutdown_app, app)
    server = ManagedWSGIServer(
        app, resolved_host, resolved_port, threads=resolved_threads, name="fg-web-waitress"
    )

    phone_server: ManagedWSGIServer | None = None
    if with_phone_gateway:
        p_port = (
            phone_port
            if phone_port is not None
            else int(os.environ.get("FARMGUARD_PHONE_PORT", "5001"))
        )
        if is_port_available("0.0.0.0", p_port):
            phone_server = ManagedWSGIServer(
                PhoneGateway(app), "0.0.0.0", p_port, threads=8, name="fg-phone-waitress"
            )
            phone_server.start_in_thread()
            logger.info("局域网手机扫码补拍网关已同步监听端口 %d", p_port)
        else:
            logger.warning("手机网关端口 %d 已被占用，跳过重复启动", p_port)

    stop_event = threading.Event()
    browser_thread: threading.Thread | None = None
    browse_host = "127.0.0.1" if resolved_host in ("0.0.0.0", "::") else resolved_host
    url = f"http://{browse_host}:{resolved_port}/"

    def _cleanup() -> None:
        stop_event.set()
        if phone_server is not None:
            phone_server.shutdown()
        shutdown_app(app)
        server.shutdown()

    def _handle_stop(_signum, _frame):
        _cleanup()
        sys.exit(0)

    for sig_name in ("SIGINT", "SIGTERM"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            with contextlib.suppress(OSError, ValueError):
                signal.signal(sig, _handle_stop)

    if open_browser:
        browser_thread = threading.Thread(
            target=open_browser_when_ready,
            args=(url, stop_event),
            daemon=True,
            name="fg-open-browser",
        )
        browser_thread.start()

    logger.info("FieldGuardian Web (Waitress) 已监听 %s", url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        logger.info("收到中断信号，正在停止本地服务……")
    finally:
        _cleanup()
        if browser_thread is not None:
            browser_thread.join(timeout=1.5)
    return 0
