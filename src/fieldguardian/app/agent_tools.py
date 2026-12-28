"""FieldGuardian Domain Agent Tool Facade (10 Read-Only + 6 HITL Write-Approved Tools).

Delegates tool schemas, read-only query handlers, and HITL proposal/execution workflows to
focused submodules while keeping the public surface and test monkeypatch seams intact.
"""

from __future__ import annotations

import time
from typing import Any

from fieldguardian.app.agent_hitl_actions import create_hitl_action, execute_confirmed_action
from fieldguardian.app.agent_read_tools import (
    READ_HANDLERS,
    tool_diagnose_uploaded_image,
)
from fieldguardian.app.agent_tool_schemas import (
    TOOL_MAP,
    TOOL_SPECS,
    openai_tool_definitions,
    summarize_tool_output,
)
from fieldguardian.app.registry import predict_with_registered_model

__all__ = [
    "READ_HANDLERS",
    "TOOL_MAP",
    "TOOL_SPECS",
    "create_hitl_action",
    "execute_confirmed_action",
    "openai_tool_definitions",
    "predict_with_registered_model",
    "run_tool",
]


def run_tool(
    db,
    app,
    *,
    tool_name: str,
    args: dict[str, Any],
    session_id: str,
    username: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Execute a read tool or propose a HITL write card, returning (tool_output, trace_entry)."""
    spec = TOOL_MAP.get(tool_name)
    t0 = time.perf_counter()
    if not spec:
        out = {"error": f"未注册工具：{tool_name}"}
        return out, {
            "tool": tool_name,
            "title": tool_name,
            "access": "unknown",
            "status": "error",
            "elapsed_ms": 0.0,
            "summary": out["error"],
        }

    try:
        if spec["access"] == "read":
            if tool_name == "diagnose_uploaded_image":
                out = tool_diagnose_uploaded_image(
                    db, app, args or {}, predictor=predict_with_registered_model
                )
            else:
                out = READ_HANDLERS[tool_name](db, app, args or {})
            status = "error" if isinstance(out, dict) and out.get("error") else "ok"
        else:
            out = create_hitl_action(
                db,
                app,
                session_id=session_id,
                username=username,
                tool_name=tool_name,
                args=args or {},
            )
            if out.get("error"):
                status = "error"
            elif out.get("blocked_by_safety"):
                status = "blocked"
            else:
                status = "pending_approval"
    except Exception as exc:
        out = {"error": str(exc)}
        status = "error"

    elapsed = round((time.perf_counter() - t0) * 1000.0, 1)
    summary = summarize_tool_output(tool_name, out)
    trace = {
        "tool": tool_name,
        "title": spec["title"],
        "access": spec["access"],
        "status": status,
        "elapsed_ms": elapsed,
        "args": {k: v for k, v in (args or {}).items() if k != "image_path"},
        "summary": summary,
    }
    return out, trace
