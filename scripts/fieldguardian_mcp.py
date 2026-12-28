"""FieldGuardian Zero-Dependency Model Context Protocol (MCP) Stdio Server.

Exposes all 12 grounded FieldGuardian agronomy tools + proactive field alerts via standard
JSON-RPC 2.0 over stdio for external AI clients (Claude Desktop, Antigravity, Cursor, etc.).

Safety contract:
- Read tools execute directly against the local FieldGuardian SQLite + ONNX/ML runtime.
- Write tools (`propose_*`) NEVER bypass HITL or physical flight/spray redlines: they only
  create pending HITL approval cards in `agent_pending_actions` for human confirmation inside
  the FieldGuardian desktop/web workbench.

Usage:
    python scripts/fieldguardian_mcp.py
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from farmguard.agent_alerts import scan_proactive_alerts
from farmguard.agent_tools import TOOL_SPECS, run_tool
from farmguard.db import get_db
from farmguard.web import create_app

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "fieldguardian-mcp", "version": "4.3.0"}

_EXTRA_TOOL_SPECS = [
    {
        "name": "get_proactive_field_alerts",
        "description": "主动扫描全部监测区的气象适飞红线、重度病害未处置风险、实时摄像头告警与24小时内到期复检提醒。",
        "inputSchema": {"type": "object", "properties": {}, "required": []},
    }
]


def list_mcp_tools() -> list[dict[str, Any]]:
    tools = [
        {
            "name": spec["name"],
            "description": f"[{spec['access']}] {spec['title']} — {spec['description']}",
            "inputSchema": spec["parameters"],
        }
        for spec in TOOL_SPECS
    ]
    tools.extend(_EXTRA_TOOL_SPECS)
    return tools


def handle_mcp_request(app, req: dict[str, Any], *, username: str = "mcp_client") -> dict[str, Any] | None:
    """Process one JSON-RPC 2.0 MCP request and return the JSON-RPC response dict (or None for notifications)."""
    req_id = req.get("id")
    method = str(req.get("method") or "")
    params = req.get("params") or {}

    if method == "notifications/initialized":
        return None

    def _ok(result: dict[str, Any]) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    def _err(code: int, message: str) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}

    if method == "initialize":
        return _ok({
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": SERVER_INFO,
        })

    if method == "ping":
        return _ok({})

    if method == "tools/list":
        return _ok({"tools": list_mcp_tools()})

    if method == "tools/call":
        tool_name = str(params.get("name") or "").strip()
        arguments = params.get("arguments") or {}
        if not isinstance(arguments, dict):
            return _err(-32602, "Tool arguments must be a JSON object")

        with app.app_context():
            db = get_db()
            if tool_name == "get_proactive_field_alerts":
                out = scan_proactive_alerts(db, app)
                return _ok({
                    "content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False, indent=2)}],
                    "isError": False,
                })

            sid = f"mcp-{uuid4().hex[:10]}"
            from datetime import datetime, timedelta, timezone
            now_iso = datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")
            db.execute(
                """INSERT OR IGNORE INTO agent_sessions(id, username, title, context_json, created_at, updated_at)
                   VALUES (?, ?, ?, '{}', ?, ?)""",
                (sid, username, f"MCP 调用：{tool_name}", now_iso, now_iso),
            )
            out, trace = run_tool(
                db, app,
                tool_name=tool_name,
                args=arguments,
                session_id=sid,
                username=username,
            )
            if out.get("action_id"):
                db.commit()
            else:
                db.rollback()
            payload = {"tool": tool_name, "trace": trace, "output": out}
            return _ok({
                "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2)}],
                "isError": trace.get("status") == "error",
            })

    if req_id is None:
        return None
    return _err(-32601, f"Method not found: {method}")


def serve_stdio() -> None:
    app = create_app({
        "MODEL_AUTOLOAD": os.environ.get("FARMGUARD_MCP_AUTOLOAD", "0") == "1",
        "ANALYSIS_BACKGROUND": False,
    })
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError as exc:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}}
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
            continue
        resp = handle_mcp_request(app, req)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    serve_stdio()
