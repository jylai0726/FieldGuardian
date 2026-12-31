"""FieldGuardian 原生桌面端业务入口（pywebview Edge WebView2 + frame_source）。"""

from __future__ import annotations

import contextlib
import html
import logging
import os
import signal
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fieldguardian.app.desktop_config import load_desktop_settings, save_desktop_settings
from fieldguardian.app.desktop_runtime import (
    APP_TITLE,
    APP_VERSION,
    DesktopBridge,
    DesktopServerManager,
    detect_webview2_runtime,
    preflight_check,
    writable_base_dir,
)
from fieldguardian.app.desktop_single_instance import SingleInstanceGuard
from fieldguardian.app.desktop_tray import DesktopTrayController
from fieldguardian.common.logs import setup_logging

logger = logging.getLogger(__name__)

SPLASH_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<title>基于YOLO的农田卫士影像自动分析系统的设计与实现 · 启动中</title>
<style>
  *{box-sizing:border-box}
  html,body{margin:0;height:100%;background:#0c0b2b;color:#f8fafc;
    font-family:"Microsoft YaHei UI","Segoe UI",system-ui,sans-serif;overflow:hidden}
  body{display:grid;place-items:center;
    background:radial-gradient(circle at 25% 20%,rgba(56,189,248,.22),transparent 48%),
               radial-gradient(circle at 80% 80%,rgba(129,140,248,.22),transparent 52%),
               #0c0b2b}
  .card{width:min(480px,88vw);padding:34px 32px;border-radius:18px;text-align:center;
    background:rgba(20,19,58,.78);border:1px solid rgba(165,180,252,.24);
    box-shadow:0 24px 70px rgba(0,0,0,.45);backdrop-filter:blur(16px)}
  .badge{display:inline-flex;align-items:center;gap:8px;padding:5px 12px;border-radius:999px;
    background:rgba(56,189,248,.14);border:1px solid rgba(56,189,248,.34);
    color:#7dd3fc;font-size:12px;letter-spacing:.08em}
  h1{margin:16px 0 8px;font-size:24px;font-weight:700;letter-spacing:.02em}
  p{margin:0;color:#cbd5e1;font-size:13.5px;line-height:1.7}
  .bar{margin:24px auto 12px;height:4px;width:100%;border-radius:999px;
    background:rgba(255,255,255,.1);overflow:hidden;position:relative}
  .bar::after{content:"";position:absolute;inset:0;width:42%;border-radius:999px;
    background:linear-gradient(90deg,#38bdf8,#818cf8,#34d399);
    animation:slide 1.25s ease-in-out infinite}
  @keyframes slide{0%{transform:translateX(-110%)}100%{transform:translateX(260%)}}
  .meta{font-size:12px;color:#94a3b8;margin-top:8px}
</style>
</head>
<body>
  <div class="card">
    <span class="badge">FIELDGUARDIAN DESKTOP · v__VERSION__</span>
    <h1>基于YOLO的农田卫士影像自动分析系统</h1>
    <p id="status-msg">正在启动本地工作台引擎、加载 AI 病害模型与外接摄像头图传服务…</p>
    <div class="bar"></div>
    <div class="meta">关闭窗口时将自动释放摄像头硬件与本地端口</div>
  </div>
</body>
</html>""".replace("__VERSION__", APP_VERSION)


@dataclass(frozen=True)
class DesktopLaunchOptions:
    """桌面端启动参数。"""

    check: bool = False
    check_mode: str = "delivery"
    port: int = 0
    no_phone_gateway: bool = False
    width: int = 1440
    height: int = 900
    maximized: bool = False
    debug: bool = False
    allow_multi: bool = False
    no_tray: bool = False
    browser_fallback: bool = False
    smoke_test: bool = False


def _error_html(message: str) -> str:
    """生成桌面端异常提示页 HTML。"""
    safe = html.escape(message)
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="UTF-8"><title>启动失败</title>
<style>
  html,body{{margin:0;height:100%;background:#0c0b2b;color:#f8fafc;display:grid;place-items:center;
    font-family:"Microsoft YaHei UI","Segoe UI",sans-serif}}
  .box{{max-width:560px;padding:28px;border-radius:16px;background:rgba(30,27,75,.9);
    border:1px solid rgba(248,113,113,.45)}}
  h2{{margin:0 0 12px;color:#fca5a5}} pre{{white-space:pre-wrap;color:#e2e8f0;font-size:13px;line-height:1.6}}
</style></head>
<body><div class="box"><h2>桌面端启动失败</h2><pre>{safe}</pre></div></body></html>"""


def _configure_stdio_and_logging(work_root: Path) -> Path:
    """避免 pythonw.exe 无标准流时写日志崩溃。"""
    log_path = work_root / "runtime" / "desktop_app.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    if sys.stdout is None or sys.stderr is None:
        stream = log_path.open("a", encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = stream
        if sys.stderr is None:
            sys.stderr = stream
        setup_logging(0)
    return log_path


def run_desktop(options: DesktopLaunchOptions) -> tuple[int, dict[str, Any] | None]:
    """执行桌面端自检、冒烟验证或原生窗口启动。

    Returns:
        (退出码, 可选结构化报告字典，供 CLI 输出)。
    """
    work_root = writable_base_dir()
    _configure_stdio_and_logging(work_root)

    if options.check:
        report = preflight_check(work_root, mode=options.check_mode)
        return (0 if report["passed"] else 1), report

    import webview

    instance_guard = None
    if not options.smoke_test and not options.allow_multi:
        instance_guard = SingleInstanceGuard()
        if not instance_guard.acquire():
            SingleInstanceGuard.focus_existing_window(APP_TITLE)
            return 0, None

    user_cfg = load_desktop_settings(work_root)
    resolved_port = options.port if options.port > 0 else int(user_cfg.get("preferred_port") or 0)
    enable_phone_gw = (not options.no_phone_gateway) and bool(
        user_cfg.get("enable_phone_gateway", True)
    )
    start_maximized = bool(options.maximized or user_cfg.get("start_maximized", False))
    init_width = (
        options.width if options.width != 1440 else int(user_cfg.get("window_width") or 1440)
    )
    init_height = (
        options.height if options.height != 900 else int(user_cfg.get("window_height") or 900)
    )
    init_x = user_cfg.get("window_x")
    init_y = user_cfg.get("window_y")

    if os.name == "nt" and not options.smoke_test:
        wv2 = detect_webview2_runtime()
        if not wv2.get("available"):
            should_fallback = bool(options.browser_fallback)
            if not should_fallback:
                try:
                    import ctypes

                    ans = ctypes.windll.user32.MessageBoxW(
                        0,
                        "当前系统未检测到 Microsoft Edge WebView2 运行时。\n\n"
                        "点击「是」将自动使用本机默认浏览器启动农田卫士本地工作台；\n"
                        "点击「否」取消启动（您可先安装 Edge WebView2 Runtime 后重试）。",
                        APP_TITLE,
                        0x00000004 | 0x00000030,
                    )
                    should_fallback = ans == 6
                except Exception:
                    should_fallback = True
            if not should_fallback:
                if instance_guard is not None:
                    instance_guard.release()
                return 2, None
            import webbrowser

            server_fb = DesktopServerManager(
                host="127.0.0.1", port=resolved_port, enable_phone_gateway=enable_phone_gw
            )
            url_fb = server_fb.start()
            if server_fb.wait_until_ready(timeout=25.0):
                webbrowser.open(url_fb)
                logger.warning("WebView2 不可用，已降级到系统浏览器打开：%s", url_fb)
                try:
                    while True:
                        time.sleep(1.0)
                except KeyboardInterrupt:
                    pass
            server_fb.shutdown()
            if instance_guard is not None:
                instance_guard.release()
            return 0, None

    os.environ.setdefault("OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS", "0")
    webview.settings["ALLOW_DOWNLOADS"] = True

    server = DesktopServerManager(
        host="127.0.0.1",
        port=resolved_port,
        enable_phone_gateway=enable_phone_gw,
    )
    bridge = DesktopBridge(server, root=work_root)
    force_quit = {"flag": False}
    tray: DesktopTrayController | None = None

    def _full_shutdown():
        force_quit["flag"] = True
        if tray is not None:
            tray.stop()
        server.shutdown()
        if instance_guard is not None:
            instance_guard.release()

    def _signal_handler(_signum, _frame):
        _full_shutdown()
        sys.exit(0)

    for sig_name in ("SIGINT", "SIGTERM"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            with contextlib.suppress(OSError, ValueError):
                signal.signal(sig, _signal_handler)

    win_kwargs: dict[str, Any] = {
        "title": APP_TITLE,
        "html": SPLASH_HTML,
        "js_api": bridge,
        "width": max(1100, init_width),
        "height": max(700, init_height),
        "min_size": (1024, 660),
        "resizable": True,
        "maximized": start_maximized,
        "background_color": "#0c0b2b",
        "text_select": True,
        "zoomable": True,
    }
    if init_x is not None and init_y is not None and not start_maximized:
        win_kwargs["x"] = int(init_x)
        win_kwargs["y"] = int(init_y)
    window = webview.create_window(**win_kwargs)
    bridge.attach_window(window)

    def _show_window():
        try:
            window.show()
            window.restore()
        except Exception:
            pass

    def _quit_from_tray():
        force_quit["flag"] = True
        server.shutdown()
        with contextlib.suppress(Exception):
            window.destroy()

    if not options.smoke_test and not options.no_tray:
        tray = DesktopTrayController(
            title=APP_TITLE,
            on_show=_show_window,
            on_open_data=bridge.open_data_folder,
            on_open_docs=lambda: bridge.open_in_browser("/api/docs"),
            on_stop_camera=bridge.stop_camera,
            on_quit=_quit_from_tray,
        )
        tray.start()
        bridge.attach_notifier(tray.notify)

    def _persist_window_geometry():
        if options.smoke_test:
            return
        try:
            w_val = int(getattr(window, "width", 0) or 0)
            h_val = int(getattr(window, "height", 0) or 0)
            x_val = getattr(window, "x", None)
            y_val = getattr(window, "y", None)
            if w_val >= 1024 and h_val >= 660:
                save_desktop_settings(
                    work_root,
                    {
                        "window_width": w_val,
                        "window_height": h_val,
                        "window_x": int(x_val) if x_val is not None else None,
                        "window_y": int(y_val) if y_val is not None else None,
                    },
                )
        except Exception:
            pass

    def _on_closing():
        _persist_window_geometry()
        live_cfg = load_desktop_settings(work_root)
        if (
            (not force_quit["flag"])
            and (not options.smoke_test)
            and tray is not None
            and live_cfg.get("minimize_to_tray")
        ):
            try:
                window.hide()
                if live_cfg.get("notify_on_alerts", True):
                    tray.notify(
                        "农田卫士已最小化到托盘", "后台仍在运行，右键托盘图标可恢复窗口或退出。"
                    )
                return False
            except Exception:
                pass
        server.stop_camera()
        return True

    def _on_closed():
        _full_shutdown()

    window.events.closing += _on_closing
    window.events.closed += _on_closed

    smoke_result: dict[str, Any] = {"ok": False, "error": None, "url": None, "info": None}

    def _bootstrap(win):
        try:
            url = server.start()
            if tray is not None:

                def _alert_hook(title: str, msg: str):
                    if load_desktop_settings(work_root).get("notify_on_alerts", True):
                        tray.notify(title, msg)

                server.bind_alert_notifier(_alert_hook)
            if not server.wait_until_ready(timeout=25.0):
                raise RuntimeError("本地 Flask 服务启动超时，请检查依赖与端口权限")
            win.load_url(url)
            if options.smoke_test:
                time.sleep(2.5)
                current = win.get_current_url()
                title = win.evaluate_js("document.title")
                info = bridge.get_desktop_info()
                smoke_result.update(
                    ok=bool(current and url in current), url=current, title=title, info=info
                )
                server.shutdown()
                win.destroy()
        except Exception as exc:
            smoke_result["error"] = str(exc)
            with contextlib.suppress(Exception):
                win.load_html(_error_html(str(exc)))
            if options.smoke_test:
                server.shutdown()
                with contextlib.suppress(Exception):
                    win.destroy()

    storage_dir = work_root / "runtime" / "webview2_profile"
    storage_dir.mkdir(parents=True, exist_ok=True)
    gui_backend = "edgechromium" if os.name == "nt" else None

    try:
        webview.start(
            _bootstrap,
            args=(window,),
            gui=gui_backend,
            debug=options.debug,
            private_mode=False,
            storage_path=str(storage_dir),
        )
    finally:
        _full_shutdown()

    if options.smoke_test:
        return (0 if smoke_result["ok"] else 1), smoke_result
    return 0, None
