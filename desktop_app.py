"""FieldGuardian Native Desktop Application (Scheme A: pywebview Edge WebView2 + frame_source).

Usage:
    python desktop_app.py                     # Launch native desktop window (auto free port)
    python desktop_app.py --check             # Preflight check dependencies, weights, and frame_source
    python desktop_app.py --port 15000        # Bind explicit local port
    python desktop_app.py --no-phone-gateway  # Disable optional LAN phone gateway on port 5001
    python desktop_app.py --debug             # Open Edge WebView2 DevTools
    python desktop_app.py --smoke-test        # Verify real WebView2 launch + JS bridge + clean shutdown
"""
from __future__ import annotations

import argparse
import html
import json
import os
import signal
import sys
import time
from pathlib import Path

ROOT = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
VENDOR_ML = ROOT / ".vendor" / "ml"
if VENDOR_ML.is_dir() and str(VENDOR_ML) not in sys.path:
    sys.path.insert(0, str(VENDOR_ML))

from farmguard.desktop_config import load_desktop_settings, save_desktop_settings  # noqa: E402
from farmguard.desktop_runtime import (  # noqa: E402
    APP_TITLE,
    APP_VERSION,
    DesktopBridge,
    DesktopServerManager,
    detect_webview2_runtime,
    preflight_check,
    writable_base_dir,
)
from farmguard.desktop_single_instance import SingleInstanceGuard  # noqa: E402
from farmguard.desktop_tray import DesktopTrayController  # noqa: E402

WORK_ROOT = writable_base_dir()

SPLASH_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<title>农田卫士 · 启动中</title>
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
    <h1>农田卫士 · 智慧植保桌面端</h1>
    <p id="status-msg">正在启动本地工作台引擎、加载 AI 病害模型与外接摄像头图传服务…</p>
    <div class="bar"></div>
    <div class="meta">关闭窗口时将自动释放摄像头硬件与本地端口</div>
  </div>
</body>
</html>""".replace("__VERSION__", APP_VERSION)


def _error_html(message: str) -> str:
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


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="农田卫士桌面端（pywebview + frame_source）")
    parser.add_argument("--check", action="store_true", help="仅执行桌面端依赖、模型与环境自检")
    parser.add_argument("--port", type=int, default=0, help="指定本地服务端口（默认自动分配空闲端口）")
    parser.add_argument("--no-phone-gateway", action="store_true", help="禁用局域网手机扫码上传网关（5001端口）")
    parser.add_argument("--width", type=int, default=1440, help="初始窗口宽度")
    parser.add_argument("--height", type=int, default=900, help="初始窗口高度")
    parser.add_argument("--maximized", action="store_true", help="启动时最大化窗口")
    parser.add_argument("--debug", action="store_true", help="启用 WebView2 开发者工具")
    parser.add_argument("--allow-multi", action="store_true", help="允许启动多个桌面端实例（跳过单实例互斥锁）")
    parser.add_argument("--no-tray", action="store_true", help="禁用系统托盘图标")
    parser.add_argument("--browser-fallback", action="store_true", help="缺失 WebView2 时自动降级用系统浏览器打开")
    parser.add_argument("--smoke-test", action="store_true", help="自动启动窗口、校验页面与桥接后安全退出")
    return parser.parse_args(argv)


def _configure_stdio_and_logging() -> Path:
    """Ensure pythonw.exe (where stdout/stderr are None) never crashes on writes and logs cleanly."""
    log_path = WORK_ROOT / "runtime" / "desktop_app.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    if sys.stdout is None or sys.stderr is None:
        stream = open(log_path, "a", encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = stream
        if sys.stderr is None:
            sys.stderr = stream
    return log_path


def main(argv: list[str] | None = None) -> int:
    _configure_stdio_and_logging()
    args = parse_args(argv)
    if args.check:
        report = preflight_check(None if getattr(sys, "frozen", False) else ROOT)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["passed"] else 1

    import webview

    # Single-instance mutex guard: focus existing window instead of spawning duplicate processes
    instance_guard = None
    if not args.smoke_test and not args.allow_multi:
        instance_guard = SingleInstanceGuard()
        if not instance_guard.acquire():
            SingleInstanceGuard.focus_existing_window(APP_TITLE)
            return 0

    user_cfg = load_desktop_settings(WORK_ROOT)
    resolved_port = args.port if args.port > 0 else int(user_cfg.get("preferred_port") or 0)
    enable_phone_gw = (not args.no_phone_gateway) and bool(user_cfg.get("enable_phone_gateway", True))
    start_maximized = bool(args.maximized or user_cfg.get("start_maximized", False))
    init_width = args.width if args.width != 1440 else int(user_cfg.get("window_width") or 1440)
    init_height = args.height if args.height != 900 else int(user_cfg.get("window_height") or 900)
    init_x = user_cfg.get("window_x")
    init_y = user_cfg.get("window_y")

    # WebView2 runtime precheck on Windows with graceful system-browser fallback
    if os.name == "nt" and not args.smoke_test:
        wv2 = detect_webview2_runtime()
        if not wv2.get("available"):
            should_fallback = bool(args.browser_fallback)
            if not should_fallback:
                try:
                    import ctypes

                    ans = ctypes.windll.user32.MessageBoxW(
                        0,
                        "当前系统未检测到 Microsoft Edge WebView2 运行时。\n\n"
                        "点击「是」将自动使用本机默认浏览器启动农田卫士本地工作台；\n"
                        "点击「否」取消启动（您可先安装 Edge WebView2 Runtime 后重试）。",
                        APP_TITLE,
                        0x00000004 | 0x00000030,  # MB_YESNO | MB_ICONWARNING
                    )
                    should_fallback = (ans == 6)  # IDYES
                except Exception:
                    should_fallback = True
            if not should_fallback:
                if instance_guard is not None:
                    instance_guard.release()
                return 2
            import webbrowser

            server_fb = DesktopServerManager(host="127.0.0.1", port=resolved_port, enable_phone_gateway=enable_phone_gw)
            url_fb = server_fb.start()
            if server_fb.wait_until_ready(timeout=25.0):
                webbrowser.open(url_fb)
                print(f"WebView2 不可用，已降级到浏览器打开：{url_fb}（按 Ctrl+C 退出）", flush=True)
                try:
                    while True:
                        time.sleep(1.0)
                except KeyboardInterrupt:
                    pass
            server_fb.shutdown()
            if instance_guard is not None:
                instance_guard.release()
            return 0

    os.environ.setdefault("OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS", "0")
    webview.settings["ALLOW_DOWNLOADS"] = True

    server = DesktopServerManager(
        host="127.0.0.1",
        port=resolved_port,
        enable_phone_gateway=enable_phone_gw,
    )
    bridge = DesktopBridge(server, root=WORK_ROOT)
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
            try:
                signal.signal(sig, _signal_handler)
            except (OSError, ValueError):
                pass

    win_kwargs: dict = dict(
        title=APP_TITLE,
        html=SPLASH_HTML,
        js_api=bridge,
        width=max(1100, init_width),
        height=max(700, init_height),
        min_size=(1024, 660),
        resizable=True,
        maximized=start_maximized,
        background_color="#0c0b2b",
        text_select=True,
        zoomable=True,
    )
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
        try:
            window.destroy()
        except Exception:
            pass

    if not args.smoke_test and not args.no_tray:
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
        if args.smoke_test:
            return
        try:
            w_val = int(getattr(window, "width", 0) or 0)
            h_val = int(getattr(window, "height", 0) or 0)
            x_val = getattr(window, "x", None)
            y_val = getattr(window, "y", None)
            if w_val >= 1024 and h_val >= 660:
                save_desktop_settings(WORK_ROOT, {
                    "window_width": w_val,
                    "window_height": h_val,
                    "window_x": int(x_val) if x_val is not None else None,
                    "window_y": int(y_val) if y_val is not None else None,
                })
        except Exception:
            pass

    def _on_closing():
        _persist_window_geometry()
        live_cfg = load_desktop_settings(WORK_ROOT)
        if (not force_quit["flag"]) and (not args.smoke_test) and tray is not None and live_cfg.get("minimize_to_tray"):
            try:
                window.hide()
                if live_cfg.get("notify_on_alerts", True):
                    tray.notify("农田卫士已最小化到托盘", "后台仍在运行，右键托盘图标可恢复窗口或退出。")
                return False
            except Exception:
                pass
        server.stop_camera()
        return True

    def _on_closed():
        _full_shutdown()

    window.events.closing += _on_closing
    window.events.closed += _on_closed

    smoke_result = {"ok": False, "error": None, "url": None, "info": None}

    def _bootstrap(win):
        try:
            url = server.start()
            if tray is not None:
                def _alert_hook(title: str, msg: str):
                    if load_desktop_settings(WORK_ROOT).get("notify_on_alerts", True):
                        tray.notify(title, msg)
                server.bind_alert_notifier(_alert_hook)
            if not server.wait_until_ready(timeout=25.0):
                raise RuntimeError("本地 Flask 服务启动超时，请检查依赖与端口权限")
            win.load_url(url)
            if args.smoke_test:
                # Wait briefly for WebView2 DOM + pywebview JS bridge to finish loading
                time.sleep(2.5)
                current = win.get_current_url()
                title = win.evaluate_js("document.title")
                info = bridge.get_desktop_info()
                smoke_result.update(ok=bool(current and url in current), url=current, title=title, info=info)
                server.shutdown()
                win.destroy()
        except Exception as exc:
            smoke_result["error"] = str(exc)
            try:
                win.load_html(_error_html(str(exc)))
            except Exception:
                pass
            if args.smoke_test:
                server.shutdown()
                try:
                    win.destroy()
                except Exception:
                    pass

    storage_dir = WORK_ROOT / "runtime" / "webview2_profile"
    storage_dir.mkdir(parents=True, exist_ok=True)
    gui_backend = "edgechromium" if os.name == "nt" else None

    try:
        webview.start(
            _bootstrap,
            args=(window,),
            gui=gui_backend,
            debug=args.debug,
            private_mode=False,
            storage_path=str(storage_dir),
        )
    finally:
        _full_shutdown()

    if args.smoke_test:
        print(json.dumps(smoke_result, ensure_ascii=False, indent=2))
        return 0 if smoke_result["ok"] else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
