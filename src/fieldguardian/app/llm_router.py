"""Pluggable OpenAI-compatible / Ollama LLM Adapter with persistent config & deterministic fallback."""

from __future__ import annotations

import json
import logging
import os
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from fieldguardian.common.fileio import write_json
from fieldguardian.common.paths import resolve_app_workspace

logger = logging.getLogger("fieldguardian.app.llm_router")

LLM_PROVIDER_PRESETS: list[dict[str, str]] = [
    {
        "id": "ollama",
        "label": "本地 Ollama（离线局域网推荐）",
        "base_url": "http://127.0.0.1:11434/v1",
        "model": "qwen2.5:7b",
    },
    {
        "id": "deepseek",
        "label": "DeepSeek API",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
    },
    {
        "id": "qwen",
        "label": "通义千问 DashScope（兼容模式）",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "qwen-plus",
    },
    {
        "id": "siliconflow",
        "label": "硅基流动 SiliconFlow",
        "base_url": "https://api.siliconflow.cn/v1",
        "model": "Qwen/Qwen2.5-72B-Instruct",
    },
    {
        "id": "openai",
        "label": "OpenAI 兼容接口",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
    },
]


def _resolve_llm_paths(runtime_dir: str | Path | None = None) -> tuple[Path, Path | None]:
    """Resolve (primary_path, legacy_path) for persistent LLM configuration.

    Primary location lives under non-cleanable ``user_config/llm_config.json``;
    legacy ``runtime/llm_config.json`` is honored for read-only fallback when primary does not exist yet.
    """
    if runtime_dir is None:
        ws = resolve_app_workspace()
        return ws / "user_config" / "llm_config.json", ws / "runtime" / "llm_config.json"
    p = Path(runtime_dir)
    if p.name == "runtime":
        return p.parent / "user_config" / "llm_config.json", p / "llm_config.json"
    if p.name == "user_config":
        return p / "llm_config.json", p.parent / "runtime" / "llm_config.json"
    return p / "llm_config.json", None


def llm_config_path(runtime_dir: str | Path | None = None) -> Path:
    primary, _ = _resolve_llm_paths(runtime_dir)
    primary.parent.mkdir(parents=True, exist_ok=True)
    return primary


def legacy_llm_config_path(runtime_dir: str | Path | None = None) -> Path | None:
    _, legacy = _resolve_llm_paths(runtime_dir)
    return legacy


def _mask_key(key: str) -> str:
    if not key:
        return ""
    if len(key) <= 8:
        return "****"
    return f"{key[:4]}****{key[-4:]}"


def load_llm_config(
    runtime_dir: str | Path | None = None, *, include_secret: bool = False
) -> dict[str, Any]:
    """Load effective LLM configuration: prefer user_config/llm_config.json, fallback to legacy runtime/ path, overridden by explicit env vars."""
    file_cfg: dict[str, Any] = {}
    primary, legacy = _resolve_llm_paths(runtime_dir)
    read_target = (
        primary if primary.is_file() else (legacy if legacy and legacy.is_file() else None)
    )
    if read_target is not None:
        try:
            raw = json.loads(read_target.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                file_cfg = raw
        except Exception:
            file_cfg = {}

    env_base = (os.environ.get("FARMGUARD_LLM_BASE_URL") or "").strip().rstrip("/")
    env_key = (os.environ.get("FARMGUARD_LLM_API_KEY") or "").strip()
    env_model = (os.environ.get("FARMGUARD_LLM_MODEL") or "").strip()

    enabled = bool(file_cfg.get("enabled", True))
    if env_base:
        base_url = env_base
        api_key = env_key or str(file_cfg.get("api_key") or "ollama")
        model = env_model or str(file_cfg.get("model") or "qwen2.5:7b")
        source = "env"
        enabled = True
    else:
        base_url = str(file_cfg.get("base_url") or "").strip().rstrip("/")
        api_key = str(file_cfg.get("api_key") or "").strip()
        model = str(file_cfg.get("model") or "qwen2.5:7b").strip()
        source = "file" if base_url else "offline"

    timeout_sec = max(3.0, min(60.0, float(file_cfg.get("timeout_sec", 20.0) or 20.0)))
    temperature = max(0.0, min(1.0, float(file_cfg.get("temperature", 0.2) or 0.2)))
    configured = bool(enabled and base_url)

    out: dict[str, Any] = {
        "enabled": enabled,
        "configured": configured,
        "source": source,
        "base_url": base_url,
        "model": model if configured else (model or "qwen2.5:7b"),
        "timeout_sec": timeout_sec,
        "temperature": temperature,
        "has_api_key": bool(api_key),
        "api_key_masked": _mask_key(api_key),
        "presets": LLM_PROVIDER_PRESETS,
    }
    if include_secret:
        out["api_key"] = api_key or "ollama"
    return out


def save_llm_config(runtime_dir: str | Path | None, payload: dict[str, Any]) -> dict[str, Any]:
    """Validate and save LLM configuration to runtime/llm_config.json."""
    existing = load_llm_config(runtime_dir, include_secret=True)
    base_url = str(payload.get("base_url", existing.get("base_url") or "")).strip().rstrip("/")
    if base_url:
        parsed = urlparse(base_url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("LLM Base URL 必须为合法的 http:// 或 https:// 地址")

    model = str(payload.get("model", existing.get("model") or "qwen2.5:7b")).strip()
    if not model:
        model = "qwen2.5:7b"
    if len(model) > 120:
        raise ValueError("模型名称长度不能超过 120 字符")

    enabled = bool(payload.get("enabled", True))
    timeout_sec = max(
        3.0, min(60.0, float(payload.get("timeout_sec", existing.get("timeout_sec", 20.0))))
    )
    temperature = max(
        0.0, min(1.0, float(payload.get("temperature", existing.get("temperature", 0.2))))
    )

    raw_key = payload.get("api_key")
    if raw_key is None:
        api_key = existing.get("api_key", "")
    else:
        key_str = str(raw_key).strip()
        api_key = existing["api_key"] if "****" in key_str and existing.get("api_key") else key_str

    saved = {
        "enabled": enabled,
        "base_url": base_url,
        "model": model,
        "api_key": api_key,
        "timeout_sec": timeout_sec,
        "temperature": temperature,
    }
    path = llm_config_path(runtime_dir)
    write_json(path, saved)
    return load_llm_config(runtime_dir, include_secret=False)


def llm_router_status(runtime_dir: str | Path | None = None) -> dict[str, Any]:
    cfg = load_llm_config(runtime_dir, include_secret=False)
    return {
        "configured": bool(cfg["configured"]),
        "base_url": cfg["base_url"] or None,
        "model": cfg["model"] if cfg["configured"] else None,
        "source": cfg["source"],
    }


def _chat_endpoint(base_url: str) -> str:
    b = base_url.rstrip("/")
    return b if b.endswith("/chat/completions") else f"{b}/chat/completions"


def call_openai_tool_chat(
    *,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    runtime_dir: str | Path | None = None,
    timeout: float | None = None,
    temperature: float | None = None,
) -> dict[str, Any] | None:
    """Invoke OpenAI-compatible /chat/completions with optional Function Calling tools.

    Returns the parsed assistant message dict (`content`, `tool_calls`, `model`) or None on failure.
    """
    cfg = load_llm_config(runtime_dir, include_secret=True)
    if not cfg["configured"]:
        return None
    req_body: dict[str, Any] = {
        "model": cfg["model"],
        "temperature": cfg["temperature"] if temperature is None else temperature,
        "messages": messages,
    }
    if tools:
        req_body["tools"] = tools
        req_body["tool_choice"] = "auto"

    data = json.dumps(req_body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        _chat_endpoint(cfg["base_url"]),
        data=data,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {cfg['api_key']}",
        },
        method="POST",
    )
    eff_timeout = float(timeout or cfg["timeout_sec"])
    try:
        with urllib.request.urlopen(req, timeout=eff_timeout) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
        choice = (raw.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        return {
            "content": msg.get("content") or "",
            "tool_calls": msg.get("tool_calls") or [],
            "model": raw.get("model") or cfg["model"],
            "usage": raw.get("usage") or {},
        }
    except (urllib.error.URLError, TimeoutError, KeyError, ValueError, OSError) as exc:
        logger.warning(
            "OpenAI-compatible chat call failed (%s); falling back to offline deterministic Agent",
            exc,
        )
        return None


def stream_openai_chat(
    *,
    messages: list[dict[str, Any]],
    runtime_dir: str | Path | None = None,
    timeout: float | None = None,
    temperature: float | None = None,
):
    """Stream text deltas from an OpenAI-compatible /chat/completions endpoint (`stream: true`).

    Yields non-empty string deltas. Returns silently if unconfigured or fails before yielding.
    """
    cfg = load_llm_config(runtime_dir, include_secret=True)
    if not cfg["configured"]:
        return
    req_body: dict[str, Any] = {
        "model": cfg["model"],
        "temperature": cfg["temperature"] if temperature is None else temperature,
        "messages": messages,
        "stream": True,
    }
    data = json.dumps(req_body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        _chat_endpoint(cfg["base_url"]),
        data=data,
        headers={
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
            "Authorization": f"Bearer {cfg['api_key']}",
        },
        method="POST",
    )
    eff_timeout = float(timeout or cfg["timeout_sec"])
    try:
        with urllib.request.urlopen(req, timeout=eff_timeout) as resp:
            for raw_line in resp:
                line = raw_line.decode("utf-8", errors="ignore").strip()
                if not line or not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if payload == "[DONE]":
                    break
                try:
                    chunk = json.loads(payload)
                except ValueError:
                    continue
                delta = ((chunk.get("choices") or [{}])[0].get("delta") or {}).get("content")
                if delta:
                    yield str(delta)
    except (urllib.error.URLError, TimeoutError, KeyError, ValueError, OSError) as exc:
        logger.warning("OpenAI-compatible stream call failed (%s); falling back", exc)
        return


def test_llm_connection(
    runtime_dir: str | Path | None = None, override: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Quickly test LLM connectivity with a tiny ping prompt."""
    cfg = load_llm_config(runtime_dir, include_secret=True)
    if override:
        base_url = str(override.get("base_url") or cfg.get("base_url") or "").strip().rstrip("/")
        model = str(override.get("model") or cfg.get("model") or "qwen2.5:7b").strip()
        raw_key = override.get("api_key")
        api_key = (
            cfg.get("api_key", "ollama")
            if (raw_key is None or "****" in str(raw_key))
            else str(raw_key).strip()
        )
    else:
        base_url = cfg.get("base_url", "")
        model = cfg.get("model", "qwen2.5:7b")
        api_key = cfg.get("api_key", "ollama")

    if not base_url:
        return {"ok": False, "error": "尚未填写 LLM Base URL（当前使用零依赖离线确定性引擎）"}

    start = time.perf_counter()
    body = json.dumps(
        {
            "model": model,
            "temperature": 0.0,
            "max_tokens": 16,
            "messages": [{"role": "user", "content": "请回复 OK"}],
        },
        ensure_ascii=False,
    ).encode("utf-8")
    req = urllib.request.Request(
        _chat_endpoint(base_url),
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key or 'ollama'}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10.0) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
        reply = ((raw.get("choices") or [{}])[0].get("message") or {}).get("content", "")
        return {
            "ok": True,
            "model": raw.get("model") or model,
            "latency_ms": round((time.perf_counter() - start) * 1000.0, 1),
            "reply_preview": str(reply).strip()[:60],
        }
    except Exception as exc:
        return {
            "ok": False,
            "latency_ms": round((time.perf_counter() - start) * 1000.0, 1),
            "error": f"连接失败：{exc}",
        }


def query_llm_model_selection(
    *,
    context_summary: dict[str, Any],
    candidates: list[dict[str, Any]],
    timeout: float = 8.0,
    runtime_dir: str | Path | None = None,
) -> dict[str, Any] | None:
    """Ask an OpenAI-compatible / Ollama endpoint to rank/confirm a registered model ID.

    Returns None gracefully if unconfigured, unreachable, or invalid so deterministic routing takes over.
    """
    cfg = load_llm_config(runtime_dir, include_secret=True)
    if not cfg["configured"]:
        return None
    base_url = cfg["base_url"]
    api_key = cfg["api_key"] or "ollama"
    model_name = cfg["model"]
    valid_ids = {c["model_id"] for c in candidates}

    system_prompt = (
        "你是农田卫士智慧植保系统的模型路由专家。根据农田区域作物、月份气候、土壤和视觉初判，"
        "从给定的候选注册模型中选择最合适的一个 model_id。"
        '严格返回 JSON 对象：{"model_id": "<候选之一>", "confidence": 0.0~1.0, "rationale": "一句中文依据"}。'
    )
    user_payload = {
        "context": context_summary,
        "candidates": [
            {
                "model_id": c["model_id"],
                "name": c["name"],
                "task_type": c["task_type"],
                "target_type": c["target_type"],
                "applicable_crops": c["applicable_crops"],
                "local_score": c["score"],
                "local_reason": c["reason"],
            }
            for c in candidates
        ],
    }

    body = json.dumps(
        {
            "model": model_name,
            "temperature": 0.1,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
            ],
        },
        ensure_ascii=False,
    ).encode("utf-8")

    req = urllib.request.Request(
        _chat_endpoint(base_url),
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
        content = raw["choices"][0]["message"]["content"]
        parsed = json.loads(content)
        chosen = str(parsed.get("model_id") or "").strip()
        if chosen not in valid_ids:
            logger.warning(
                "LLM router returned invalid model_id %r; falling back to local baseline", chosen
            )
            return None
        conf = max(0.0, min(1.0, float(parsed.get("confidence", 0.75))))
        return {
            "model_id": chosen,
            "confidence": round(conf, 4),
            "rationale": str(parsed.get("rationale") or "LLM 综合语义推理推荐")[:240],
            "llm_model": model_name,
        }
    except (urllib.error.URLError, TimeoutError, KeyError, ValueError, OSError) as exc:
        logger.warning(
            "LLM router unavailable (%s); falling back to local deterministic Agent", exc
        )
        return None
