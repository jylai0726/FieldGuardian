"""A route allowlist in front of Flask; public tunnels never reach admin routes."""

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

ASSETS = {"/static/phone.css", "/static/phone.js", "/static/favicon.svg"}
PHONE_PATH = re.compile(r"^/phone/[A-Za-z0-9_-]{32,128}$")
PHONE_API = re.compile(r"^/api/phone/[A-Za-z0-9_-]{32,128}/(photos|status)$")


def public_origin(app):
    value = app.config.get("PHONE_PUBLIC_ORIGIN")
    if not value:
        try:
            state = json.loads(
                Path(app.config["PHONE_PUBLIC_STATE"]).read_text(encoding="utf-8-sig")
            )
            if datetime.fromisoformat(state["expires_at"]) <= datetime.now(UTC):
                return None
            value = state["url"]
        except (OSError, ValueError, KeyError, TypeError):
            return None
    try:
        parsed = urlsplit(value)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or not parsed.hostname.endswith(".trycloudflare.com")
            or parsed.port
            or parsed.username
            or parsed.password
            or parsed.path not in ("", "/")
            or parsed.query
            or parsed.fragment
        ):
            return None
        return f"https://{parsed.hostname}"
    except (ValueError, AttributeError):
        return None


class PhoneGateway:
    def __init__(self, app):
        self.app = app

    def __call__(self, environ, start_response):
        path = environ.get("PATH_INFO", "")
        method = environ.get("REQUEST_METHOD", "GET")
        allowed = (
            (path in ASSETS and method in ("GET", "HEAD"))
            or (PHONE_PATH.fullmatch(path) and method in ("GET", "HEAD"))
            or (
                PHONE_API.fullmatch(path)
                and (
                    (path.endswith("/photos") and method == "POST")
                    or (path.endswith("/status") and method == "GET")
                )
            )
        )
        if not allowed:
            data = b'{"error":"phone gateway only"}'
            start_response(
                "404 Not Found",
                [
                    ("Content-Type", "application/json"),
                    ("Cache-Control", "no-store"),
                    ("Content-Length", str(len(data))),
                ],
            )
            return [data]
        environ["farmguard.phone_gateway"] = True
        return self.app(environ, start_response)
