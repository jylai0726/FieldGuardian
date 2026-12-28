"""FieldGuardian Domain Agent Tool Facade (11 Read-Only + 6 HITL Write-Approved Tools).

Delegates tool schemas, unified parameter validation, read-only query handlers, and HITL
proposal/execution workflows to focused submodules while keeping the public surface and
test monkeypatch seams intact.
"""

from __future__ import annotations

import time
from typing import Any

from fieldguardian.app.agent_hitl_actions import (
    ActionConflictError,
    create_hitl_action,
    execute_confirmed_action,
    reject_pending_action,
)
from fieldguardian.app.agent_read_tools import (
    READ_HANDLERS,
    tool_diagnose_uploaded_image,
)
from fieldguardian.app.agent_tool_schemas import (
    TOOL_MAP,
    TOOL_SPECS,
    openai_tool_definitions,
    summarize_tool_output,
    validate_tool_args,
)
from fieldguardian.app.registry import predict_with_registered_model

__all__ = [
    "READ_HANDLERS",
    "TOOL_MAP",
    "TOOL_SPECS",
    "ActionConflictError",
    "create_hitl_action",
    "execute_confirmed_action",
    "openai_tool_definitions",
    "predict_with_registered_model",
    "reject_pending_action",
    "run_tool",
    "validate_tool_args",
]


def run_tool(
    db,
    app,
    *,
    tool_name: str,
    args: dict[str, Any],
    session_id: str,
    username: str,
    turn_id: str | None = None,
    source: str = "deterministic_offline",
    ui_context: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Validate args, execute a read tool or propose a deduplicated HITL card, returning (output, trace)."""
    spec = TOOL_MAP.get(tool_name)
    t0 = time.perf_counter()
    if not spec:
        out = {"error": f"未注册工具：{tool_name}"}
        return out, {
            "turn_id": turn_id,
            "source": source,
            "tool": tool_name,
            "title": tool_name,
            "access": "unknown",
            "status": "error",
            "elapsed_ms": 0.0,
            "summary": out["error"],
        }

    clean_args, validation_err = validate_tool_args(
        db, tool_name, args or {}, ui_context=ui_context
    )
    if validation_err is not None:
        elapsed = round((time.perf_counter() - t0) * 1000.0, 1)
        return validation_err, {
            "turn_id": turn_id,
            "source": source,
            "tool": tool_name,
            "title": spec["title"],
            "access": spec["access"],
            "status": "needs_clarification"
            if validation_err.get("needs_clarification")
            else "error",
            "elapsed_ms": elapsed,
            "args": {k: v for k, v in (args or {}).items() if k != "image_path"},
            "summary": summarize_tool_output(tool_name, validation_err),
        }

    try:
        if spec["access"] == "read":
            if tool_name == "diagnose_uploaded_image":
                out = tool_diagnose_uploaded_image(
                    db, app, clean_args, predictor=predict_with_registered_model
                )
            else:
                out = READ_HANDLERS[tool_name](db, app, clean_args)
            status = "error" if isinstance(out, dict) and out.get("error") else "ok"
        else:
            out = create_hitl_action(
                db,
                app,
                session_id=session_id,
                username=username,
                tool_name=tool_name,
                args=clean_args,
                turn_id=turn_id,
            )
            if out.get("error"):
                status = "error"
            elif out.get("blocked_by_safety"):
                status = "blocked"
            elif out.get("reused"):
                status = "reused"
            else:
                status = "pending_approval"
    except Exception as exc:
        out = {"error": str(exc)}
        status = "error"

    elapsed = round((time.perf_counter() - t0) * 1000.0, 1)
    summary = summarize_tool_output(tool_name, out)
    trace = {
        "turn_id": turn_id,
        "source": source,
        "tool": tool_name,
        "title": spec["title"],
        "access": spec["access"],
        "status": status,
        "elapsed_ms": elapsed,
        "action_id": out.get("action_id") if isinstance(out, dict) else None,
        "reused": bool(out.get("reused")) if isinstance(out, dict) else False,
        "args": {
            k: v for k, v in clean_args.items() if k not in ("image_path", "schedule_snapshot")
        },
        "summary": summary,
    }
    return out, trace
