"""fg desktop：启动原生 Edge WebView2 桌面端或执行桌面端自检/冒烟测试。"""

import json

import click

from fieldguardian.app.desktop_entry import DesktopLaunchOptions, run_desktop


@click.command("desktop")
@click.option("--check", is_flag=True, help="仅执行桌面端依赖、模型与环境自检。")
@click.option(
    "--mode",
    "check_mode",
    type=click.Choice(["source", "delivery"]),
    default="delivery",
    show_default=True,
    help="配合 --check 使用的自检模式（source 仅检代码与内置模型，delivery 额外校验演示库）。",
)
@click.option("--port", type=int, default=0, help="指定本地服务端口（0 为自动分配空闲端口）。")
@click.option("--no-phone-gateway", is_flag=True, help="禁用局域网手机扫码上传网关。")
@click.option("--width", type=int, default=1440, help="初始窗口宽度。")
@click.option("--height", type=int, default=900, help="初始窗口高度。")
@click.option("--maximized", is_flag=True, help="启动时最大化窗口。")
@click.option("--debug", is_flag=True, help="启用 Edge WebView2 开发者工具。")
@click.option("--allow-multi", is_flag=True, help="允许启动多个桌面端实例。")
@click.option("--no-tray", is_flag=True, help="禁用系统托盘图标。")
@click.option("--browser-fallback", is_flag=True, help="缺失 WebView2 时降级用浏览器打开。")
@click.option("--smoke-test", is_flag=True, help="启动窗口、验证页面与桥接后自动退出。")
def desktop_cmd(
    check: bool,
    check_mode: str,
    port: int,
    no_phone_gateway: bool,
    width: int,
    height: int,
    maximized: bool,
    debug: bool,
    allow_multi: bool,
    no_tray: bool,
    browser_fallback: bool,
    smoke_test: bool,
) -> int:
    """启动农田卫士原生桌面端（pywebview Edge WebView2 + frame_source）。"""
    options = DesktopLaunchOptions(
        check=check,
        check_mode=check_mode,
        port=port,
        no_phone_gateway=no_phone_gateway,
        width=width,
        height=height,
        maximized=maximized,
        debug=debug,
        allow_multi=allow_multi,
        no_tray=no_tray,
        browser_fallback=browser_fallback,
        smoke_test=smoke_test,
    )
    code, report = run_desktop(options)
    if report is not None:
        click.echo(json.dumps(report, ensure_ascii=False, indent=2))
    return code
