"""fg serve：启动本地 Web 工作台或手机扫码补拍上传网关（Waitress WSGI）。"""

import click

from fieldguardian.app.phone_entry import run_phone_gateway
from fieldguardian.app.web_entry import run_web_server


@click.command("serve")
@click.option("--host", default=None, help="监听主机（默认 127.0.0.1；手机网关为 0.0.0.0）。")
@click.option("--port", type=int, default=None, help="监听端口（默认 5000；手机网关为 5001）。")
@click.option("--threads", type=int, default=None, help="Waitress 工作线程数（默认 12）。")
@click.option("--open-browser", is_flag=True, help="服务就绪后自动在默认浏览器打开工作台。")
@click.option(
    "--with-phone-gateway", is_flag=True, help="同时启动局域网手机扫码补拍网关（5001 端口）。"
)
@click.option("--phone-gateway", is_flag=True, help="仅启动局域网手机扫码补拍上传网关。")
def serve_cmd(
    host: str | None,
    port: int | None,
    threads: int | None,
    open_browser: bool,
    with_phone_gateway: bool,
    phone_gateway: bool,
) -> int:
    """启动 FieldGuardian 本地 Web 工作台或局域网手机网关。"""
    if phone_gateway:
        click.echo(f"启动局域网手机扫码补拍网关（端口 {port or 5001}）……")
        return run_phone_gateway(host=host or "0.0.0.0", port=port, threads=threads or 8)
    resolved_host = host or "127.0.0.1"
    resolved_port = port or 5000
    click.echo(f"FieldGuardian Web 工作台启动中：http://{resolved_host}:{resolved_port}")
    click.echo("请保留此窗口，按 Ctrl+C 可安全停止服务。")
    return run_web_server(
        host=resolved_host,
        port=resolved_port,
        threads=threads,
        open_browser=open_browser,
        with_phone_gateway=with_phone_gateway,
    )
