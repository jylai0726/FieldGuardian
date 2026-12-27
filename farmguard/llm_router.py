"""Pluggable OpenAI-compatible / Ollama LLM Router Adapter with deterministic fallback."""
from __future__ import annotations

import json
import logging
import os
import urllib.error
import urllib.request
from typing import Any

logger = logging.getLogger("farmguard.llm_router")


def llm_router_status() -> dict[str, Any]:
    base_url = (os.environ.get("FARMGUARD_LLM_BASE_URL") or "").strip().rstrip("/")
    model = (os.environ.get("FARMGUARD_LLM_MODEL") or "qwen2.5:7b").strip()
    return {
        "configured": bool(base_url),
        "base_url": base_url or None,
        "model": model if base_url else None,
    }


def query_llm_model_selection(
    *,
    context_summary: dict[str, Any],
    candidates: list[dict[str, Any]],
    timeout: float = 8.0,
) -> dict[str, Any] | None:
    """Ask an OpenAI-compatible / Ollama endpoint to rank/confirm a registered model ID.

    Returns None gracefully if unconfigured, unreachable, or invalid so deterministic routing takes over.
    """
    base_url = (os.environ.get("FARMGUARD_LLM_BASE_URL") or "").strip().rstrip("/")
    if not base_url:
        return None
    api_key = (os.environ.get("FARMGUARD_LLM_API_KEY") or "ollama").strip()
    model_name = (os.environ.get("FARMGUARD_LLM_MODEL") or "qwen2.5:7b").strip()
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

    endpoint = base_url if base_url.endswith("/chat/completions") else f"{base_url}/chat/completions"
    req = urllib.request.Request(
        endpoint,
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
            logger.warning("LLM router returned invalid model_id %r; falling back to local baseline", chosen)
            return None
        conf = max(0.0, min(1.0, float(parsed.get("confidence", 0.75))))
        return {
            "model_id": chosen,
            "confidence": round(conf, 4),
            "rationale": str(parsed.get("rationale") or "LLM 综合语义推理推荐")[:240],
            "llm_model": model_name,
        }
    except (urllib.error.URLError, TimeoutError, KeyError, ValueError, OSError) as exc:
        logger.warning("LLM router unavailable (%s); falling back to local deterministic Agent", exc)
        return None
