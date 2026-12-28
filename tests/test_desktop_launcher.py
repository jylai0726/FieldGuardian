"""Web 端一键启动与浏览器就绪打开逻辑单元测试（替代旧 desktop_launcher 测试）。"""

from __future__ import annotations

import threading
from pathlib import Path

from click.testing import CliRunner

from fieldguardian.app.web_entry import open_browser_when_ready
from fieldguardian.cli.app import cli

ROOT = Path(__file__).resolve().parents[1]


def test_open_browser_when_ready_opens_once_on_ready():
    opened: list[str] = []
    ok = open_browser_when_ready(
        "http://127.0.0.1:5000/",
        threading.Event(),
        opener=lambda url: opened.append(url) or True,
        probe=lambda _url: True,
        timeout=1.0,
    )
    assert ok is True
    assert opened == ["http://127.0.0.1:5000/"]


def test_open_browser_skips_when_cancelled_or_not_ready():
    stop = threading.Event()
    stop.set()
    opened: list[str] = []
    assert (
        open_browser_when_ready(
            "http://127.0.0.1:5000/",
            stop,
            opener=lambda url: opened.append(url) or True,
            probe=lambda _url: True,
        )
        is False
    )
    assert opened == []

    assert (
        open_browser_when_ready(
            "http://127.0.0.1:5000/",
            threading.Event(),
            opener=lambda url: opened.append(url) or True,
            probe=lambda _url: False,
            timeout=0.05,
        )
        is False
    )
    assert opened == []


def test_serve_cli_options_and_root_launchers_exist():
    runner = CliRunner()
    res = runner.invoke(cli, ["serve", "--help"])
    assert res.exit_code == 0
    assert "--open-browser" in res.output
    assert "--with-phone-gateway" in res.output
    assert (ROOT / "一键启动桌面端.bat").is_file()
    assert (ROOT / "一键启动网页端.bat").is_file()
