"""Native Windows System Tray controller for background residence and quick controls."""

from __future__ import annotations

import contextlib
import logging
import threading
from collections.abc import Callable

from PIL import Image, ImageDraw

logger = logging.getLogger("fieldguardian.app.tray")


def build_brand_tray_icon(size: int = 64) -> Image.Image:
    """Render a crisp FieldGuardian shield-leaf icon in memory for the OS system tray."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    # Dark indigo shield backdrop
    shield = [
        (size * 0.50, size * 0.06),
        (size * 0.88, size * 0.22),
        (size * 0.84, size * 0.62),
        (size * 0.50, size * 0.94),
        (size * 0.16, size * 0.62),
        (size * 0.12, size * 0.22),
    ]
    draw.polygon(shield, fill=(15, 23, 66, 255), outline=(34, 211, 238, 255), width=3)
    # Emerald-cyan leaf accent inside shield
    draw.ellipse(
        (size * 0.34, size * 0.30, size * 0.68, size * 0.68),
        fill=(52, 211, 153, 255),
    )
    draw.line(
        [(size * 0.50, size * 0.72), (size * 0.56, size * 0.36)],
        fill=(15, 23, 66, 255),
        width=3,
    )
    return img


class DesktopTrayController:
    """Optional pystray controller running detached alongside pywebview."""

    def __init__(
        self,
        *,
        title: str,
        on_show: Callable[[], None],
        on_open_data: Callable[[], None],
        on_open_docs: Callable[[], None],
        on_stop_camera: Callable[[], None],
        on_quit: Callable[[], None],
    ):
        self.title = title
        self._on_show = on_show
        self._on_open_data = on_open_data
        self._on_open_docs = on_open_docs
        self._on_stop_camera = on_stop_camera
        self._on_quit = on_quit
        self._icon = None
        self._lock = threading.Lock()

    def start(self) -> bool:
        try:
            import pystray

            menu = pystray.Menu(
                pystray.MenuItem("显示主窗口", lambda _icon, _item: self._on_show(), default=True),
                pystray.MenuItem("打开本地数据目录", lambda _icon, _item: self._on_open_data()),
                pystray.MenuItem(
                    "打开 OpenAPI 接口文档", lambda _icon, _item: self._on_open_docs()
                ),
                pystray.MenuItem("立即停止外接摄像头", lambda _icon, _item: self._on_stop_camera()),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("完全退出农田卫士", lambda _icon, _item: self._on_quit()),
            )
            icon = pystray.Icon("fieldguardian_desktop", build_brand_tray_icon(), self.title, menu)
            with self._lock:
                self._icon = icon
            icon.run_detached()
            return True
        except Exception as exc:
            logger.warning("System tray initialization skipped: %s", exc)
            return False

    def notify(self, title: str, message: str) -> bool:
        """Send a native OS desktop notification through the active system tray icon."""
        with self._lock:
            icon = self._icon
        if icon is None:
            return False
        try:
            icon.notify(str(message)[:240], str(title)[:80])
            return True
        except Exception as exc:
            logger.debug("Tray notification skipped: %s", exc)
            return False

    def stop(self) -> None:
        with self._lock:
            icon = self._icon
            self._icon = None
        if icon is not None:
            with contextlib.suppress(Exception):
                icon.stop()
