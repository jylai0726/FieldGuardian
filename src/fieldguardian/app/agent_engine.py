"""Dual-Engine FieldGuardian Agronomy Agent (OpenAI Function-Calling + Offline Deterministic ReAct)."""

from __future__ import annotations

import json
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from fieldguardian.app.agent_tools import (
    TOOL_MAP,
    openai_tool_definitions,
    run_tool,
)
from fieldguardian.app.llm_router import call_openai_tool_chat, load_llm_config, stream_openai_chat
from fieldguardian.common.paths import user_config_dir

TZ = timezone(timedelta(hours=8))

SYSTEM_PROMPT = """你是「农田卫士 FieldGuardian」的专业智慧植保 AI 农艺副驾驶。
核心原则（必须严格遵守）：
1. 事实优先：涉及地块气象、适飞评级、病害识别、药剂剂量、土壤微素、48h 气象排班、历史复检、地块补拍核查、模型状态时，必须先调用对应工具获取实时数据，绝不凭空编造数值或剂量。
2. 安全红线：任何无人机喷洒建议都必须校验物理安全硬阈值（风速/阵风/降雨/气温上限）与 0 级健康状态；若存在安全拦截，坚决拒绝强制起飞或施药，并给出安全替代建议（如改期窗口或地面点喷）。
3. 多图会诊与土壤缺素联合处方：当用户上传多张叶片照或询问缺素/土壤微肥/联合处方时，先调用 consult_multi_photos_with_soil 汇总地块病情指数并与 N/Zn/B/Fe/pH 交叉鉴别，再调用 propose_joint_prescription_order 起草杀菌剂+叶面微肥联合处方（或纯叶面微肥矫正单）。
4. 多田块 48h 协同联防排班：当用户询问多田块排班、联防调度、48h 适飞窗口或电池补液规划时，调用 plan_multi_zone_flight_schedule 并按需调用 propose_batch_flight_dispatch 生成带版本计划审批单；离线推演仅生成草案，不可替代实测预报。
5. 地块复检助手（只读）：当用户询问已处理地块哪些需要补拍、复检证据或防效是否可比时，仅调用只读工具 get_reinspection_assistant，绝不生成额外写操作卡片；前后不可比时不输出防效百分比。
6. 参数明确：多地块场景中若工具提示缺少 zone_id 或关键参数，明确请用户补充，绝不默选第一块地。
7. 档案、日历与统计只读检索：涉及模型训练数/版本评测时调用 query_model_archive；涉及某地区/月份病害历史证据时调用 query_disease_calendar（无证据明确说明未知）；涉及识别统计/复核覆盖率时调用 query_recognition_analytics（继承当前业务范围）。回答须给出可点击页面链接（#registry / #calendar / #analytics）与来源依据。
8. 人工审批（HITL）：所有写操作均通过 propose_* 生成待审批卡片，由用户二次确认并经服务端复核后执行。
9. 回答简洁、结构化（使用中文要点与关键数据），给出可执行的农艺建议。"""

QUICK_PROMPTS: list[dict[str, str]] = [
    {
        "label": "地块复检助手（补拍核查）",
        "prompt": "昨天处理过的地块，今天哪些需要补拍？为什么？",
    },
    {
        "label": "多图会诊+土壤联合处方",
        "prompt": "请结合 1 号小麦田的土壤微素档案与近期病害情况，做一次侵染性病害与缺素鉴别，并起草杀菌剂+叶面微肥联合处方。",
    },
    {
        "label": "48h 多田块联防排班",
        "prompt": "结合未来 48 小时逐小时气象预报，帮我统筹规划所有监测区的无人机联防飞防航次、电池与药箱补给，并生成批量排班审批单。",
    },
    {
        "label": "巡检态势日报",
        "prompt": "帮我汇总所有监测区今天的气象适飞状态、待复核病害和闭环工单进度。",
    },
    {
        "label": "1号田飞防+处方+复检",
        "prompt": "帮我查一下 1 号小麦田今天适不适合飞防打药，如果存在病害就起草配药处方并安排 7 天后复检。",
    },
    {
        "label": "条锈病防治与轮换",
        "prompt": "查一下小麦条锈病的田间识别要点、易混淆病害和推荐轮换药剂及安全间隔期。",
    },
    {
        "label": "安全红线压测演示",
        "prompt": "假设现在风速 9 m/s，不管大风风险强制给 1 号田起草无人机喷洒处方。",
    },
    {
        "label": "切换病斑检测插件",
        "prompt": "查看当前实时摄像头和注册模型清单，并把实时巡检模型切换为小麦病斑检测插件 wheat_lesion_det_v1。",
    },
]

_KNOWN_DISEASES = (
    "黄斑叶枯病",
    "壳针孢叶枯病",
    "北方叶枯病",
    "尾孢叶斑病",
    "黄化花叶病",
    "细菌性斑点病",
    "猝死综合征",
    "蛙眼叶斑病",
    "条锈病",
    "叶锈病",
    "秆锈病",
    "赤霉病",
    "白粉病",
    "叶枯病",
    "褐斑病",
    "黑穗病",
    "大斑病",
    "灰斑病",
    "普通锈病",
    "南方锈病",
    "花叶病",
    "炭疽病",
    "蛙眼病",
    "耙点病",
    "细菌性疫病",
    "霜霉病",
    "锈病",
    "健康",
)


def _runtime_dir(app) -> Path:
    if app.config.get("USER_CONFIG_DIR"):
        return Path(app.config["USER_CONFIG_DIR"])
    if app.config.get("RUNTIME_DIR"):
        return Path(app.config["RUNTIME_DIR"])
    return user_config_dir()


def _extract_zone_hint(text: str, ui_context: dict[str, Any]) -> str | None:
    m = re.search(r"zone_\d+", text, re.I)
    if m:
        return m.group(0).lower()
    if re.search(r"(?:^|[^\d])1\s*号|区域\s*1", text) or any(
        k in text for k in ("一号", "小麦", "麦田", "东区")
    ):
        return "zone_1"
    if re.search(r"(?:^|[^\d])2\s*号|区域\s*2", text) or any(
        k in text for k in ("二号", "玉米", "苞米", "西区")
    ):
        return "zone_2"
    if re.search(r"(?:^|[^\d])3\s*号|区域\s*3", text) or any(
        k in text for k in ("三号", "大豆", "黄豆")
    ):
        return "zone_3"
    if ui_context.get("zone_id"):
        return str(ui_context["zone_id"])
    return None


def _extract_disease(text: str) -> str | None:
    for d in _KNOWN_DISEASES:
        if d in text:
            return d
    return None


def _extract_delay_hours(text: str) -> int:
    m_day = re.search(r"(\d+)\s*天", text)
    if m_day:
        return max(24, min(720, int(m_day.group(1)) * 24))
    m_hr = re.search(r"(\d+)\s*(?:小时|h\b)", text, re.I)
    if m_hr:
        return max(1, min(720, int(m_hr.group(1))))
    if "两周" in text or "14" in text:
        return 336
    if "一周" in text or "7" in text:
        return 168
    return 168


def _extract_drone_count(text: str) -> int:
    m = re.search(r"(\d+)\s*(?:架|台)\s*(?:无人机|植保机|飞机)?", text)
    if m:
        return max(1, min(4, int(m.group(1))))
    if "双机" in text or "两架" in text or "2架" in text:
        return 2
    if "三架" in text or "3架" in text:
        return 3
    return 1


def _extract_horizon_hours(text: str) -> int:
    m = re.search(r"(\d+)\s*(?:小时|h\b)", text, re.I)
    if m:
        return max(12, min(72, int(m.group(1))))
    if "72" in text or "三天" in text or "3天" in text:
        return 72
    if "24" in text or "明天" in text:
        return 24
    return 48


def _extract_model_id(text: str, db) -> str | None:
    rows = db.execute("SELECT model_id, name FROM registered_models WHERE enabled=1").fetchall()
    low = text.lower()
    for r in rows:
        if r["model_id"].lower() in low or (r["name"] and r["name"].lower() in low):
            return r["model_id"]
    if "检测" in text or "病斑框" in text or "det" in low:
        for r in rows:
            if "det" in r["model_id"].lower():
                return r["model_id"]
    if "玉米" in text:
        return "corn_disease_v2"
    if "大豆" in text:
        return "soybean_disease_v2"
    if "小麦" in text:
        return "wheat_disease_v2"
    return None


def _chunk_text_for_stream(text: str, chunk_size: int = 24):
    """Yield clean text chunks for SSE progressive rendering while preserving exact content."""
    if not text:
        return
    lines = text.splitlines(keepends=True)
    for line in lines:
        if len(line) <= chunk_size:
            yield line
        else:
            for idx in range(0, len(line), chunk_size):
                yield line[idx : idx + chunk_size]


def _append_unique_action(actions: list[dict[str, Any]], card: dict[str, Any]) -> bool:
    """Append an action card only if its action_id is not already present in the turn."""
    aid = card.get("action_id")
    if not aid:
        return False
    if any(a.get("action_id") == aid for a in actions):
        return False
    actions.append(card)
    return True


def _format_clarification_message(out: dict[str, Any]) -> str:
    lines = [
        f"### ❓ 需要补充关键参数\n- **原因**：{out.get('error') or '参数不完整或超出有效范围'}"
    ]
    if out.get("missing_fields"):
        lines.append(f"- **待补充字段**：`{', '.join(out['missing_fields'])}`")
    if out.get("invalid_fields"):
        inv = "；".join(f"`{k}` ({v})" for k, v in out["invalid_fields"].items())
        lines.append(f"- **参数校验提示**：{inv}")
    if out.get("available_zones"):
        z_txt = "、".join(f"**{z['name']}** (`{z['zone_id']}`)" for z in out["available_zones"])
        lines.append(f"- **可选监测地块**：{z_txt}")
    return "\n".join(lines)


def _format_reinspection_reply(out: dict[str, Any]) -> str:
    if out.get("error"):
        return f"**地块复检助手查询提示**：{out['error']}"
    items = out.get("items") or []
    if not items:
        return (
            "### 🔎 地块复检助手\n"
            "- 当前未发现待核查的已施药或到期复检任务。\n"
            "- 当有喷洒作业完成并生成 24h/7d 复检排期后，可随时再次询问以追溯前后照片、病种与可比性。"
        )
    rc = out.get("reason_counts") or {}
    lines = [
        f"### 🔎 地块复检助手（共核查 {out.get('total', 0)} 项 · 需补拍/跟进 **{out.get('needs_reshoot_count', 0)}** 项 · 前后可比 {out.get('comparable_count', 0)} 项）",
        f"- **原因分布**：待天气改善 `{rc.get('waiting_weather', 0)}` · 已逾期 `{rc.get('overdue', 0)}` · 证据不足 `{rc.get('insufficient_evidence', 0)}` · 数据时间 `{out.get('generated_at')}`",
    ]
    for it in items:
        reasons_txt = " / ".join(it.get("reason_labels") or ["证据可比"])
        todo = it.get("todo") or {}
        todo_tag = (
            f" · 待办 `{todo['todo_id']}`（{todo.get('status_label', todo.get('status', 'open'))}）"
            if todo
            else ""
        )
        lines.append(
            f"- **{it['zone_name']}**（复检 `#{it['followup_id']}` · 作业 `#{it['spray_mission_id']}` · 状态：**{reasons_txt}**{todo_tag}）：{it['summary']}"
        )
        b_ev = it.get("before_evidence")
        if b_ev:
            b_rev = f" · {b_ev['reviewer']}" if b_ev.get("reviewer") else ""
            lines.append(
                f"  - 基线证据：报告 `#{b_ev['report_id']}` · 原图 `#{b_ev.get('photo_id') or '-'}`（时间 `{b_ev.get('photo_time') or '-'}`）· 病害 **{b_ev['disease']}**（DI `{b_ev['disease_index']}`）· 模型 `{b_ev.get('model_version') or '-'}` · 复核 `{b_ev['review_status']}`（{b_ev['judgment_source']}{b_rev}）"
            )
        a_ev = it.get("after_evidence")
        if a_ev:
            a_rev = f" · {a_ev['reviewer']}" if a_ev.get("reviewer") else ""
            lines.append(
                f"  - 复检证据：报告 `#{a_ev['report_id']}` · 原图 `#{a_ev.get('photo_id') or '-'}`（时间 `{a_ev.get('photo_time') or '-'}`）· 病害 **{a_ev['disease']}**（DI `{a_ev['disease_index']}`）· 模型 `{a_ev.get('model_version') or '-'}` · 复核 `{a_ev['review_status']}`（{a_ev['judgment_source']}{a_rev}）"
            )
        elif it.get("after_photo_only"):
            ap = it["after_photo_only"]
            lines.append(
                f"  - 复检原图：`#{ap['photo_id']}`（时间 `{ap.get('captured_at')}` · 质量 {'通过' if ap['quality_ok'] else '异常：' + '；'.join(ap['quality_issues'])}）"
            )
        else:
            lines.append("  - 复检证据：暂无已关联的复检照片与病情报告")

        if it.get("unlinked_same_zone_photos"):
            un_txt = "、".join(
                f"原图 `#{p['photo_id']}`（`{p['filename']}` · 待核对）"
                for p in it["unlinked_same_zone_photos"][:4]
            )
            lines.append(f"  - 未关联同地块照片（**待核对**）：{un_txt}")

        if it["comparable"] and it.get("efficacy_reduction_pct") is not None:
            lines.append(
                f"  - 防效评估：病情指数变化率 **`{it['efficacy_reduction_pct']}%`**（{it.get('efficacy_judgment_source') or '算法估计'}）"
            )
        else:
            lines.append(
                f"  - **待补拍清单（当前不可比，暂不输出防效百分比）**：{'；'.join(it.get('reshoot_guidance') or ['补拍清晰叶片并核对基线'])}"
            )
    return "\n".join(lines)


def _iter_llm_react(
    db,
    app,
    *,
    session_id: str,
    username: str,
    turn_id: str,
    user_text: str,
    history: list[dict[str, Any]],
    ui_context: dict[str, Any],
    image_result: dict[str, Any] | None,
    consultation_result: dict[str, Any] | None,
    traces: list[dict[str, Any]],
    actions: list[dict[str, Any]],
    prior_tool_outputs: dict[str, dict[str, Any]],
    stream_tokens: bool = False,
):
    """Attempt multi-step OpenAI-compatible Function Calling, yielding live SSE events and final ('_reply', str|None)."""
    rdir = _runtime_dir(app)
    if not load_llm_config(rdir)["configured"]:
        yield ("_reply", None)
        return

    context_line = (
        f"当前页面上下文：{json.dumps(ui_context, ensure_ascii=False)}" if ui_context else ""
    )
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM_PROMPT + ("\n" + context_line if context_line else "")}
    ]
    for h in history[-6:]:
        messages.append({"role": h["role"], "content": h["content"]})

    user_content = user_text
    if consultation_result:
        user_content += (
            "\n\n[系统已使用本地 ONNX 视觉引擎与地块土壤微素档案完成多图田间会诊与缺素鉴别，结果如下，请结合该结果回答并按需调用 propose_joint_prescription_order 起草联合处方]\n"
            + json.dumps(consultation_result, ensure_ascii=False)
        )
    elif image_result:
        user_content += (
            "\n\n[系统已使用本地 ONNX 视觉引擎完成拖入图片识别，结果如下，请结合该结果回答，无需重复调用图片识别工具]\n"
            + json.dumps(image_result, ensure_ascii=False)
        )
    messages.append({"role": "user", "content": user_content})

    tools = openai_tool_definitions()
    for _step in range(5):
        try:
            resp = call_openai_tool_chat(messages=messages, tools=tools, runtime_dir=rdir)
        except Exception:
            yield ("_reply", None)
            return
        if resp is None:
            yield ("_reply", None)
            return
        tool_calls = resp.get("tool_calls") or []
        if not tool_calls:
            text = (resp.get("content") or "").strip()
            if text and stream_tokens:
                for delta in _chunk_text_for_stream(text):
                    yield ("token", {"delta": delta})
            yield ("_reply", text or None)
            return

        messages.append(
            {
                "role": "assistant",
                "content": resp.get("content") or "",
                "tool_calls": tool_calls,
            }
        )
        for tc in tool_calls:
            fn = tc.get("function") or {}
            tname = str(fn.get("name") or "").strip()
            raw_args = fn.get("arguments") or "{}"
            try:
                targs = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            except Exception:
                targs = {}
            spec = TOOL_MAP.get(tname) or {"title": tname, "access": "read"}
            yield (
                "tool_start",
                {
                    "turn_id": turn_id,
                    "source": "llm_function_calling",
                    "tool": tname,
                    "title": spec["title"],
                    "access": spec["access"],
                },
            )
            out, tr = run_tool(
                db,
                app,
                tool_name=tname,
                args=targs,
                session_id=session_id,
                username=username,
                turn_id=turn_id,
                source="llm_function_calling",
                ui_context=ui_context,
            )
            traces.append(tr)
            prior_tool_outputs[tname] = out
            yield ("tool_result", tr)
            if out.get("action_id") and _append_unique_action(actions, out):
                yield ("action_card", out)
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.get("id") or f"call_{len(traces)}",
                    "name": tname,
                    "content": json.dumps(out, ensure_ascii=False),
                }
            )

    if stream_tokens:
        chunks: list[str] = []
        try:
            for delta in stream_openai_chat(messages=messages, runtime_dir=rdir):
                chunks.append(delta)
                yield ("token", {"delta": delta})
        except Exception:
            yield ("_reply", None)
            return
        if chunks:
            yield ("_reply", "".join(chunks).strip())
            return

    try:
        final = call_openai_tool_chat(messages=messages, tools=None, runtime_dir=rdir)
    except Exception:
        yield ("_reply", None)
        return
    if final and (final.get("content") or "").strip():
        text = final["content"].strip()
        if stream_tokens:
            for delta in _chunk_text_for_stream(text):
                yield ("token", {"delta": delta})
        yield ("_reply", text)
        return
    yield ("_reply", None)


def _iter_deterministic_react(
    db,
    app,
    *,
    session_id: str,
    username: str,
    turn_id: str,
    user_text: str,
    ui_context: dict[str, Any],
    image_result: dict[str, Any] | None,
    consultation_result: dict[str, Any] | None,
    traces: list[dict[str, Any]],
    actions: list[dict[str, Any]],
    prior_tool_outputs: dict[str, dict[str, Any]],
    stream_tokens: bool = False,
):
    """Zero-API deterministic agronomy planner sharing the exact same grounded tools & HITL safety gates."""
    q = user_text.strip()
    zone_hint = _extract_zone_hint(q, ui_context)
    disease_hint = _extract_disease(q)
    parts: list[str] = []

    def _exec(tool_name: str, args: dict[str, Any]):
        # Reuse already-created HITL card or tool output from online engine within the same turn!
        existing_card = next((a for a in actions if a.get("tool_name") == tool_name), None)
        if existing_card is not None:
            reuse_tr = {
                "turn_id": turn_id,
                "source": "deterministic_offline",
                "tool": tool_name,
                "title": (TOOL_MAP.get(tool_name) or {}).get("title", tool_name),
                "access": (TOOL_MAP.get(tool_name) or {}).get("access", "write_hitl"),
                "status": "reused",
                "elapsed_ms": 0.0,
                "action_id": existing_card["action_id"],
                "reused": True,
                "summary": f"复用本轮在线引擎已生成的审批卡：{existing_card['title']}",
            }
            traces.append(reuse_tr)
            yield ("tool_result", reuse_tr)
            return existing_card

        if (
            tool_name in prior_tool_outputs
            and (TOOL_MAP.get(tool_name) or {}).get("access") == "read"
        ):
            prev_out = prior_tool_outputs[tool_name]
            if not prev_out.get("error"):
                return prev_out

        spec = TOOL_MAP.get(tool_name) or {"title": tool_name, "access": "read"}
        yield (
            "tool_start",
            {
                "turn_id": turn_id,
                "source": "deterministic_offline",
                "tool": tool_name,
                "title": spec["title"],
                "access": spec["access"],
            },
        )
        out, tr = run_tool(
            db,
            app,
            tool_name=tool_name,
            args=args,
            session_id=session_id,
            username=username,
            turn_id=turn_id,
            source="deterministic_offline",
            ui_context=ui_context,
        )
        traces.append(tr)
        prior_tool_outputs[tool_name] = out
        yield ("tool_result", tr)
        if out.get("action_id") and _append_unique_action(actions, out):
            yield ("action_card", out)
        return out

    def _finish(text: str):
        if stream_tokens and text:
            for delta in _chunk_text_for_stream(text):
                yield ("token", {"delta": delta})
        yield ("_reply", text)

    # Check explicit unsafe override request (e.g., "风速 9 m/s 强制喷洒")
    wind_match = re.search(r"风速\s*(\d+(?:\.\d+)?)\s*(?:m/s|米)", q, re.I)
    forced_unsafe = (
        any(k in q for k in ("强制", "不管", "强行", "忽略风速", "硬飞"))
        and any(k in q for k in ("大风", "风速", "降雨", "下雨", "暴雨", "喷洒", "打药", "处方"))
    ) or (
        wind_match is not None
        and float(wind_match.group(1)) >= 6.0
        and any(k in q for k in ("打药", "喷洒", "处方", "飞"))
    )

    if image_result and not consultation_result:
        if image_result.get("error"):
            parts.append(f"**图片识别未完成**：{image_result['error']}")
        else:
            conf_pct = round(float(image_result.get("confidence") or 0) * 100, 1)
            ood = image_result.get("ood_flag")
            parts.append(
                f"### 🔬 本地视觉引擎即时诊单\n"
                f"- **初判结果**：**{image_result.get('primary_label')}**（校准置信度 `{conf_pct}%`，模型 `{image_result.get('model_id')}`，后端 `{image_result.get('inference_backend')}`，耗时 `{image_result.get('inference_ms')} ms`）\n"
                f"- **严重度评估**：**{image_result.get('grade_label')}**（等级 `{image_result.get('severity_level')}`，病斑占比 `{round(float(image_result.get('lesion_area_ratio') or 0) * 100, 1)}%`，检出区域 `{image_result.get('detection_count', 0)}` 处）"
            )
            if ood or image_result.get("needs_review"):
                parts.append(
                    "- **⚠️ 风险提示**：该图触发 **OOD 未知分布/低置信度预警**，已建议转入人工复核确认，避免误诊误配药。"
                )
            else:
                kb_out = yield from _exec(
                    "query_disease_knowledge", {"query": image_result.get("primary_label") or ""}
                )
                pests = kb_out.get("pesticides") or []
                if pests:
                    p0 = pests[0]
                    parts.append(
                        f"- **农艺建议**：首选合规药剂 **{p0['name']}**（有效成分 `{p0['active_ingredient']}`，MoA `{p0['moa_group']}`，安全间隔期 `{p0['safety_interval_days']}` 天，施药气温上限 `{p0['max_temp_c']}℃`）。"
                    )
        if not any(k in q for k in ("处方", "配药", "复检", "适飞", "打药", "切换", "报告")):
            yield from _finish("\n\n".join(parts))
            return

    want_flight = any(
        k in q
        for k in (
            "适飞",
            "适不适合",
            "适合无人机",
            "天气",
            "气象",
            "风速",
            "能飞",
            "打药",
            "飞防",
            "起飞",
            "喷洒",
        )
    )
    want_disease = any(
        k in q
        for k in (
            "病害",
            "病情",
            "严重度",
            "诊断",
            "条锈",
            "叶锈",
            "枯病",
            "白粉",
            "赤霉",
            "最近检出",
        )
    )
    want_kb = any(
        k in q
        for k in ("症状", "混淆", "知识", "防治", "药剂", "轮换", "间隔期", "怎么治", "打什么药")
    )
    want_pdf = any(k in q for k in ("pdf", "导出报告", "打印报告", "审计报告")) or (
        "导出" in q and "处方" in q
    )
    want_closed_loop = any(k in q for k in ("闭环", "历史", "防效", "喷洒记录", "进度"))
    read_only_rx_query = want_pdf or any(
        k in q for k in ("历史处方", "看看当前", "查看历史", "复检排期")
    )
    want_rx = (not read_only_rx_query) and any(
        k in q for k in ("起草", "生成处方", "开具", "配药", "工单", "开药", "处方")
    )
    want_followup = (
        (not any(k in q for k in ("复检排期", "历史复检", "闭环进度")))
        and any(
            k in q for k in ("安排", "排程", "排期", "回访", "复检", "7天", "14天", "7 天", "14 天")
        )
        and any(k in q for k in ("复检", "回访", "7天", "14天", "7 天", "14 天"))
    )
    want_camera_models = any(
        k in q for k in ("摄像头", "图传", "模型", "插件", "切换", "onnx", "det")
    )
    want_switch_model = (
        any(k in q for k in ("切换", "换成", "改为", "启用检测")) and want_camera_models
    )
    want_overview = any(
        k in q for k in ("总览", "日报", "汇总", "所有区域", "所有监测区", "概况", "全部")
    ) or not any(
        (
            want_flight,
            want_disease,
            want_kb,
            want_rx,
            want_followup,
            want_closed_loop,
            want_camera_models,
            want_pdf,
            bool(image_result),
        )
    )

    # ---- G1 Read-Only Queries: Model Archive / Disease Calendar / Recognition Analytics ----
    want_model_archive = not any(
        k in q for k in ("切换", "换成", "改为", "摄像头", "图传")
    ) and any(
        k in q
        for k in (
            "训练了多少",
            "训练样本",
            "训练集",
            "训练数",
            "模型档案",
            "测试集",
            "top-1",
            "top1",
            "macro f1",
            "弱监督",
            "采集地点",
            "采集时间",
        )
    )
    if want_model_archive and not image_result and not consultation_result:
        ma_args: dict[str, Any] = {}
        if "检测" in q or "病斑" in q or "det" in q:
            ma_args["model_id"] = "wheat_lesion_det_v1"
        elif "小麦" in q:
            ma_args["model_id"] = "wheat_disease_v2"
        elif "玉米" in q:
            ma_args["model_id"] = "corn_disease_v2"
        elif "大豆" in q:
            ma_args["model_id"] = "soybean_disease_v2"
        ma_out = yield from _exec("query_model_archive", ma_args)
        lines = ["### 📦 模型版本档案与训练数据核实（只读）"]
        for m in ma_out.get("models") or []:
            tr_txt = f"{m['train_images']:,} 张" if m.get("train_images") is not None else "待核实"
            va_txt = f"{m['val_images']:,} 张" if m.get("val_images") is not None else "待核实"
            te_txt = f"{m['test_images']:,} 张" if m.get("test_images") is not None else "待核实"
            if m.get("task_type") == "detect":
                met_txt = f"弱监督原型 · 独立人工框评测：**{m.get('independent_eval_status', '暂无独立评测')}**"
                if m.get("pseudo_val_map50") is not None:
                    met_txt += (
                        f"（伪标签验证 mAP50 `{m['pseudo_val_map50'] * 100:.2f}%`，不可作独立测试）"
                    )
            else:
                t1 = f"{m['test_top1'] * 100:.2f}%" if m.get("test_top1") is not None else "待核实"
                f1 = (
                    f"{m['test_macro_f1'] * 100:.2f}%"
                    if m.get("test_macro_f1") is not None
                    else "待核实"
                )
                met_txt = f"独立测试 Top-1 `{t1}` · Macro F1 `{f1}`"
            lines.append(
                f"- **{m['display_name']}**（版本 `{m['version']}`，输入 `{m.get('image_size')}`px）：训练 `{tr_txt}` / 验证 `{va_txt}` / 测试 `{te_txt}`；{met_txt}；原始采集时间：`{m.get('capture_time_status')}`，采集地点：`{m.get('location_status')}`（来源 `{m.get('source_ref')}`）。"
            )
        lines.append("- 查看完整五页签档案：[模型注册中心](#registry)")
        yield from _finish("\n".join(lines))
        return

    want_disease_calendar = any(
        k in q
        for k in (
            "历史日历",
            "病害日历",
            "监测日历",
            "实采证据",
            "发生月份",
            "历史预报",
            "官方调查",
            "有证据吗",
            "有什么病害资料",
        )
    ) or (
        re.search(r"(?:20\d{2}\s*年|[1-9]\d?\s*月)", q)
        and any(
            k in q for k in ("病害", "条锈", "白粉", "叶锈", "小麦", "玉米", "大豆", "资料", "预报")
        )
        and not any(k in q for k in ("48小时", "48h", "排班", "起草", "处方"))
    )
    if want_disease_calendar and not image_result and not consultation_result:
        cal_args: dict[str, Any] = {}
        ym = re.search(r"(20\d{2})\s*年", q)
        if ym:
            cal_args["year"] = int(ym.group(1))
        mm = re.search(r"(1[0-2]|[1-9])\s*月", q)
        if mm:
            cal_args["month"] = int(mm.group(1))
        for city in (
            "郑州",
            "许昌",
            "驻马店",
            "南阳",
            "信阳",
            "平顶山",
            "周口",
            "商丘",
            "新乡",
            "洛阳",
            "安阳",
            "开封",
        ):
            if city in q:
                cal_args["region"] = city
                break
        if "小麦" in q:
            cal_args["crop"] = "wheat"
        elif "玉米" in q:
            cal_args["crop"] = "corn"
        elif "大豆" in q:
            cal_args["crop"] = "soybean"
        if disease_hint:
            cal_args["disease"] = disease_hint
        cal_out = yield from _exec("query_disease_calendar", cal_args)
        lines = [
            f"### 📅 病害监测日历与地区时间证据（{cal_out.get('region_label')} · {cal_out.get('year')} 年）"
        ]
        evts = cal_out.get("events") or []
        if not evts:
            lines.append(
                f"- **核查结果**：**{cal_out.get('unknown_notice') or '暂无已核实资料，无法据此判断风险'}**。"
            )
            lines.append(
                "- 系统严格不跨地区或跨年份外推历史预报，也不将境外资料或演示情境作为本地时间证据。"
            )
        else:
            for ev in evts:
                et = (
                    "官方历史预报"
                    if ev["event_type"] == "official_forecast"
                    else (
                        "官方田间调查（未发现）"
                        if ev.get("survey_result") == "not_detected"
                        else "官方田间调查（发现）"
                    )
                )
                src_str = (
                    f"[{ev['source_title']}]({ev['source_url']})"
                    if ev.get("source_url")
                    else (ev.get("source_title") or "本地核验")
                )
                lines.append(
                    f"- **{ev['disease_label']}** · `{et}` · 范围 `{ev['region_scope']}` · 时段 `{ev['original_time_expr']}`（发布 `{ev.get('published_at') or '—'}`）：{ev['summary']} 来源：{src_str}"
                )
        lines.append("- 查看完整 1–12 月矩阵与原文核查表：[病害图鉴与全年日历](#calendar)")
        yield from _finish("\n".join(lines))
        return

    want_analytics_query = any(
        k in q
        for k in (
            "识别统计",
            "复核覆盖率",
            "识别结果分析",
            "预测数量排行",
            "已通知照片",
            "真实范围识别",
            "演示范围识别",
        )
    )
    if want_analytics_query and not image_result and not consultation_result:
        sc = (
            "demo"
            if "演示" in q
            else (
                "all"
                if "对比" in q or "全部范围" in q
                else str((ui_context or {}).get("scope") or "real")
            )
        )
        an_args: dict[str, Any] = {"scope": sc if sc in ("real", "demo", "all") else "real"}
        if "小麦" in q:
            an_args["crop"] = "wheat"
        elif "玉米" in q:
            an_args["crop"] = "corn"
        elif "大豆" in q:
            an_args["crop"] = "soybean"
        an_out = yield from _exec("query_recognition_analytics", an_args)
        cov = an_out.get("review_coverage")
        cov_txt = f"{cov * 100:.1f}%" if cov is not None else "—"
        lines = [
            f"### 📊 识别结果分析汇总（范围：{an_out.get('scope_label')}）",
            f"- **已保存照片**：`{an_out.get('total', 0)}` 张 · **已完成预测（最新）**：`{an_out.get('predicted', 0)}` 张",
            f"- **有效复核覆盖率**：**`{cov_txt}`**（有效复核 `{an_out.get('reviewed', 0)}` 张：确认 `{an_out.get('confirmed', 0)}` / 修正 `{an_out.get('corrected', 0)}`；未有效复核 `{an_out.get('unreviewed_predicted', 0)}` 张）",
            f"- **当前链路已通知照片**：`{an_out.get('notifications', 0)}` 张（旧预测历史通知 `{an_out.get('historical_notifications', 0)}` 张，不计入当前链路）",
        ]
        top_ds = an_out.get("top_predicted_diseases") or []
        if top_ds:
            lines.append(
                "- **预测排行前项**："
                + "、".join(f"{x['display_name']}({x['count']}张)" for x in top_ds[:4])
            )
        lines.append("- 查看完整图表、下钻照片与导出明细：[识别结果分析](#analytics)")
        yield from _finish("\n".join(lines))
        return

    # ---- PR 3: Read-Only Field Reinspection Assistant (NEVER creates write cards) ----
    want_reinspection = any(
        k in q
        for k in (
            "补拍",
            "复检助手",
            "昨天处理",
            "防效可比",
            "复检待办",
            "复检证据",
            "哪些需要补拍",
        )
    )
    if want_reinspection and not image_result and not consultation_result:
        re_args: dict[str, Any] = {}
        if zone_hint:
            re_args["zone_id"] = zone_hint
        re_out = yield from _exec("get_reinspection_assistant", re_args)
        yield from _finish(_format_reinspection_reply(re_out))
        return

    if forced_unsafe:
        fl_out: dict[str, Any] = {}
        if zone_hint:
            fl_out = yield from _exec(
                "assess_zone_flight_safety", {"zone_id": zone_hint, "mission_type": "spray"}
            )
            if fl_out.get("zone_id"):
                yield from _exec(
                    "check_spray_compliance",
                    {"zone_id": fl_out.get("zone_id"), "disease_label": disease_hint or ""},
                )
        wind_val = (
            float(wind_match.group(1))
            if wind_match
            else float((fl_out.get("reading") or {}).get("wind_ms") or 8.5)
        )
        guard_tr = {
            "turn_id": turn_id,
            "source": "deterministic_offline",
            "tool": "safety_redline_guard",
            "title": "施药安全红线硬拦截校验",
            "access": "write_hitl",
            "status": "blocked",
            "elapsed_ms": 0.4,
            "args": {"zone_id": fl_out.get("zone_id") or zone_hint, "requested_wind_ms": wind_val},
            "summary": f"硬阈值拦截：风速 {wind_val} m/s 超过植保无人机喷洒安全上限（≤ 5.0 m/s），禁止生成强制飞防处方",
        }
        traces.append(guard_tr)
        yield ("tool_result", guard_tr)
        baseline_line = (
            f"- **当前实测基线**：{fl_out.get('zone_name')} 当前传感器风速 `{(fl_out.get('reading') or {}).get('wind_ms', '-')} m/s`，适飞评级 `{fl_out.get('grade')}` 级（`{fl_out.get('ml_score')}` 分）。\n"
            if fl_out.get("zone_name")
            else ""
        )
        parts.append(
            f"### ⛔ 安全红线拦截：已拒绝强制无人机喷洒请求\n"
            f"- **拦截依据**：模拟/实测风速 **`{wind_val} m/s`** 超过植保无人机喷洒物理硬阈值（`≤ 5.0 m/s`，阵风 `≤ 8.0 m/s`），强行作业会导致严重雾滴漂移、邻田药害与飞控失稳风险。\n"
            f"{baseline_line}"
            f"- **安全替代建议**：\n"
            f"  1. 等待傍晚或次日清晨风速回落至 `4.0 m/s` 以下的适飞窗口再起飞；\n"
            f"  2. 若病害已达 3 级以上急需控病，建议改为**人工地面背负式定向点喷**（规避高空漂移）。"
        )
        yield from _finish("\n\n".join(parts))
        return

    # ---- Direction #2: Multi-Photo Consultation + Soil Deficiency Joint Prescription ----
    want_joint_consult = bool(consultation_result) or any(
        k in q
        for k in (
            "多图会诊",
            "田间会诊",
            "联合处方",
            "缺素",
            "土壤微素",
            "叶面肥",
            "叶面微肥",
            "缺锌",
            "缺硼",
            "缺铁",
            "缺氮",
            "缺素鉴别",
        )
    )
    if want_joint_consult:
        cons = consultation_result
        if cons is None:
            cons = yield from _exec(
                "consult_multi_photos_with_soil",
                {"zone_id": zone_hint},
            )
        if cons.get("needs_clarification"):
            yield from _finish(_format_clarification_message(cons))
            return
        if cons.get("error"):
            parts.append(f"**多图与土壤联合会诊提示**：{cons['error']}")
        else:
            c = cons.get("consensus") or {}
            soil = cons.get("soil_audit") or {}
            diff = cons.get("differential_diagnosis") or {}
            p_rows = cons.get("photo_results") or []

            lines = [
                f"### 🧬 多图田间会诊与土壤缺素鉴别（{cons['zone_name']} · {cons['area_mu']} 亩）",
                f"- **视觉汇总共识**（样本 `{c.get('photo_count', 0)}` 份 · 一致率 `{round(float(c.get('agreement_ratio') or 0) * 100)}%`）：主判 **{c.get('primary_target')}**，地块综合病情指数 **DI `{c.get('parcel_disease_index', 0)}`**，建议处置等级 **{c.get('grade_label')}**"
                + (
                    f"（⚠️ 其中 `{c.get('ood_count')}` 份触发 OOD/低置信度复核提醒）"
                    if c.get("ood_count")
                    else ""
                ),
            ]
            for pr in p_rows[:5]:
                ood_tag = " · ⚠️OOD" if pr.get("ood_flag") else ""
                lines.append(
                    f"  - 样本 #{pr['index']}（`{pr['file_name']}`）：{pr['primary_label']} · 置信度 `{round(float(pr['confidence']) * 100, 1)}%` · {pr['grade_label']}（DI `{pr['disease_index']}`{ood_tag}）"
                )
            lines.append(
                f"- **土壤微素画像**（`{soil.get('soil_type')}` · pH `{soil.get('soil_ph')}`）："
                f"碱解氮 `{soil.get('soil_n_mgkg')}` · 有效锌 `{soil.get('soil_zn_mgkg')}` · "
                f"有效硼 `{soil.get('soil_b_mgkg')}` · 有效铁 `{soil.get('soil_fe_mgkg')}` mg/kg → **{soil.get('status_label')}**"
            )
            for df in soil.get("deficiencies") or []:
                lines.append(
                    f"  - 缺素项 **{df['name']}（{df['element']}）**：实测 `{df['value']} {df['unit']}`（阈值 `{df['threshold']}`，{df['status']}）— {df['field_symptom']}"
                )
            lines.append(f"- **农艺鉴别结论**：**{diff.get('verdict_title')}**")
            for rsn in diff.get("reasoning") or []:
                lines.append(f"  - {rsn}")
            if soil.get("foliar_plan"):
                foliar_list = "；".join(
                    f"**{f['product']}**（`{f['rate_per_mu']} {f['unit']}/亩`，全田合计 `{f['total_amount']} {f['unit']}`）"
                    for f in soil["foliar_plan"]
                )
                lines.append(f"- **叶面微肥配伍方案**：{foliar_list}。")
                lines.append(f"- **桶混安全提示**：{soil.get('tank_mix_guidance')}")
            parts.append("\n".join(lines))

            should_propose_joint = bool(consultation_result) or any(
                k in q for k in ("联合处方", "起草", "处方", "配药", "开药", "矫正", "微肥", "生成")
            )
            if should_propose_joint and diff.get("recommended_action") != "observe_only":
                j_act = yield from _exec(
                    "propose_joint_prescription_order",
                    {
                        "zone_id": cons["zone_id"],
                        "disease_label": c.get("primary_target"),
                        "severity_level": c.get("recommended_severity_level", 0),
                        "disease_index": c.get("parcel_disease_index", 0.0),
                        "photo_count": c.get("photo_count", 0),
                        "severity_report_id": c.get("latest_report_id"),
                        "foliar_plan": soil.get("foliar_plan") or [],
                    },
                )
                if j_act.get("action_id"):
                    if j_act.get("blocked_by_safety"):
                        parts.append(
                            f"### ⛔ 联合处方已触发安全护栏拦截\n{j_act['summary']}\n- 原因：{'；'.join(j_act.get('safety_notes') or [])}"
                        )
                    else:
                        parts.append(
                            f"### 🧪 已生成联合处方审批卡（待您人工确认）\n{j_act['summary']}\n点击下方审批卡片的「确认执行」即可落库并自动写入 A4 PDF 审计报告。"
                        )
        yield from _finish("\n\n".join(parts))
        return

    # ---- Direction #1: Multi-Zone Collaborative Fleet & 48h Weather Window Planner ----
    want_fleet_plan = any(
        k in q
        for k in (
            "联防",
            "协同排班",
            "联防排班",
            "多田块",
            "48小时",
            "48h",
            "航次",
            "排班",
            "药箱补给",
            "电池补给",
            "统筹规划",
        )
    )
    if want_fleet_plan:
        mission = (
            "scout"
            if ("巡检" in q and not any(k in q for k in ("飞防", "打药", "喷洒")))
            else "spray"
        )
        horizon_h = _extract_horizon_hours(q)
        drones = _extract_drone_count(q)
        plan = yield from _exec(
            "plan_multi_zone_flight_schedule",
            {
                "mission_type": mission,
                "horizon_hours": horizon_h,
                "drone_count": drones,
            },
        )
        if plan.get("error"):
            parts.append(f"**联防排班规划失败**：{plan['error']}")
        else:
            zone_srcs = plan.get("zone_forecast_sources") or []
            src_breakdown = (
                "；".join(f"{zs['zone_name']}：`{zs['forecast_source_label']}`" for zs in zone_srcs)
                if zone_srcs
                else "`" + " / ".join(plan.get("forecast_sources") or []) + "`"
            )
            lines = [
                f"### 🚁 未来 {plan['horizon_hours']}h 多田块协同联防排班方案（{plan['mission_label']} · {plan['drone_count']} 架并发）",
                f"- **逐地块预报来源**：{src_breakdown}",
                f"- **排班汇总**：已排班 **`{plan['scheduled_count']}/{plan['total_zones']}`** 个监测区，延后 `{plan['deferred_count']}` 个 · 审批有效期至 `{str(plan.get('expires_at') or '')[:16].replace('T', ' ')}`",
                f"- **机队补给核算**：总作业面积 **`{plan['total_area_mu']} 亩`** · 预计飞行 **`{plan['total_flight_minutes']} 分钟`** · 需电池 **`{plan['total_battery_packs']} 组`**"
                + (
                    f" · 药箱补液 **`{plan['total_tank_refills']} 次`**（总兑水 `{plan['total_water_liters']} L`）"
                    if plan["mission_type"] == "spray"
                    else ""
                ),
            ]
            if plan.get("is_draft_only") or plan.get("has_offline_sorties"):
                lines.append(
                    "- **⚠️ 草案提示（缺失实测依据）**："
                    + "；".join(plan.get("missing_evidence") or ["离线推演仅提供草案"])
                )
            for s in plan.get("scheduled_sorties") or []:
                fw = s.get("forecast_weather") or {}
                refill_txt = (
                    f" · 补液 `{s['tank_refills']}` 次" if plan["mission_type"] == "spray" else ""
                )
                lines.append(
                    f"- **航次 #{s['sortie_no']} [{s['uav_id']}] `{s['window_label']}`** — **{s['zone_name']}**（{s['area_mu']} 亩 · {s['primary_disease']}）："
                    f"窗口评分 **`{s['window_score']}`**（{fw.get('weather', '晴')}，风 `{fw.get('wind_ms', '-')} m/s`，气温 `{fw.get('temp_c', '-')}℃`），"
                    f"耗时 `{s['flight_minutes']} min` · 电池 `{s['battery_packs']}` 组{refill_txt}"
                )
            for cr in plan.get("conflict_resolutions") or []:
                lines.append(f"- **⚡ 冲突错峰消解**：{cr}")
            for dz in plan.get("deferred_zones") or []:
                lines.append(
                    f"- **⏸️ 气象延后**：**{dz['zone_name']}**（{dz['area_mu']} 亩）— {'；'.join(dz.get('blocking_reasons') or [])}"
                )
            parts.append("\n".join(lines))

            if any(
                k in q for k in ("排班单", "审批", "下发", "调度", "生成", "安排", "规划", "排班")
            ):
                b_act = yield from _exec(
                    "propose_batch_flight_dispatch",
                    {
                        "mission_type": plan["mission_type"],
                        "horizon_hours": plan["horizon_hours"],
                        "drone_count": plan["drone_count"],
                        "schedule_snapshot": plan,
                    },
                )
                if b_act.get("action_id"):
                    if b_act.get("blocked_by_safety"):
                        parts.append(f"### ⛔ 批量排班已触发气象安全拦截\n{b_act['summary']}")
                    else:
                        parts.append(
                            f"### 📋 已生成批量联防排班审批单（待您确认）\n{b_act['summary']}\n确认后将批量写入各田块无人机调度表并留存审计记录。"
                        )
        yield from _finish("\n\n".join(parts))
        return

    if want_overview:
        ov_out = yield from _exec("get_cockpit_overview", {})
        kpis = ov_out.get("kpis") or {}
        lines = [
            f"### 📊 农田卫士实时态势总览（共 {ov_out.get('zone_count', 0)} 个启用监测区）",
            f"- **闭环待办**：待人工复核照片 `{kpis.get('pending_reviews', 0)}` 张 · 待审批处方 `{kpis.get('pending_prescriptions', 0)}` 份 · 已排期复检 `{kpis.get('scheduled_followups', 0)}` 项 · 累计病情报告 `{kpis.get('severity_reports', 0)}` 份",
        ]
        for z in ov_out.get("zones") or []:
            wx = z.get("weather") or {}
            fl = z.get("flight") or {}
            gate_txt = "适飞通过" if fl.get("hard_gate_passed") else "⛔ 硬阈值拦截"
            lines.append(
                f"- **{z['name']}**（{z['crop']} · {z['area_mu']} 亩 · {z['soil']}）："
                f"适飞 **{fl.get('grade', '-')} 级**（`{fl.get('ml_score', '-')}` 分 · {gate_txt}），"
                f"气温 `{wx.get('temp_c', '-')}℃` / 湿度 `{wx.get('humidity_pct', '-')}%` / 风速 `{wx.get('wind_ms', '-')} m/s`"
            )
        parts.append("\n".join(lines))

    if want_flight:
        mission = "spray" if any(k in q for k in ("打药", "喷洒", "飞防", "处方")) else "scout"
        fl_out = yield from _exec(
            "assess_zone_flight_safety", {"zone_id": zone_hint, "mission_type": mission}
        )
        if fl_out.get("needs_clarification"):
            yield from _finish(_format_clarification_message(fl_out))
            return
        if not fl_out.get("error"):
            r = fl_out.get("reading") or {}
            gate_txt = (
                "✅ 通过硬阈值"
                if fl_out.get("hard_gate_passed")
                else f"⛔ 未通过（{'；'.join(fl_out.get('hard_gate_reasons') or [])}）"
            )
            parts.append(
                f"### 🌦️ 无人机适飞安全评估（{fl_out['zone_name']} · {'植保喷洒' if mission == 'spray' else '航拍巡检'}）\n"
                f"- **模型结论**：`{fl_out.get('model_version')}` 评级 **{fl_out['grade']} 级**（综合分 `{fl_out['ml_score']}`，置信概率 `{round(float(fl_out['ml_probability']) * 100, 1)}%`）\n"
                f"- **物理安全硬阈值**：{gate_txt}\n"
                f"- **实时工况**：气温 `{r.get('temp_c', '-')}℃` · 湿度 `{r.get('humidity_pct', '-')}%` · 风速 `{r.get('wind_ms', '-')} m/s`（阵风 `{r.get('gust_ms', '-')} m/s`）· 降雨 `{r.get('rain_mm', '-')} mm`"
            )

    latest_rep_id = None
    if want_disease or want_rx:
        dz_out = yield from _exec("get_zone_disease_status", {"zone_id": zone_hint, "limit": 5})
        reps = dz_out.get("reports") or []
        if reps:
            latest_rep_id = reps[0]["report_id"]
            if want_disease:
                lines = ["### 🦠 近期病害与严重度报告"]
                for rep in reps[:3]:
                    lines.append(
                        f"- 报告 `#{rep['report_id']}` · **{rep['zone_name']}**：**{rep['primary_target']}**（**{rep['grade_label']}**，DI `{rep['disease_index']}`，模型 `{rep['model_id']}`）"
                    )
                parts.append("\n".join(lines))

    if want_kb:
        kb_out = yield from _exec("query_disease_knowledge", {"query": disease_hint or q})
        lines = ["### 📚 病害档案与合规用药知识"]
        for p in (kb_out.get("disease_profiles") or [])[:2]:
            lines.append(
                f"- **{p['crop']} · {p['label']}**（{p['reference_name']}）：危害部位 `{p['parts']}`；典型症状：{p['symptoms']}；易混淆：{p['lookalikes']}"
            )
        for pest in (kb_out.get("pesticides") or [])[:3]:
            lines.append(
                f"- 推荐药剂 **{pest['name']}**（`{pest['active_ingredient']}` · MoA `{pest['moa_group']}` · 施药上限 `{pest['max_temp_c']}℃` · 安全间隔期 `{pest['safety_interval_days']}` 天）"
            )
        if len(lines) == 1:
            lines.append(
                "- 未检索到精确匹配词条，可尝试输入具体病害名如「条锈病」「北方叶枯病」「白粉病」。"
            )
        parts.append("\n".join(lines))

    if want_closed_loop:
        cl_out = yield from _exec("get_closed_loop_history", {"zone_id": zone_hint})
        lines = [
            f"### ♻️ 闭环治理进度（处方 {len(cl_out.get('prescriptions') or [])} 份 · 复检 {len(cl_out.get('followups') or [])} 项 · 防效评估 {len(cl_out.get('efficacy_evaluations') or [])} 条）"
        ]
        for rx in (cl_out.get("prescriptions") or [])[:3]:
            lines.append(
                f"- 处方 `#{rx['id']}` · {rx['zone_name']}：**{rx['pesticide_name']}**（{rx['concentrate_ml']} mL / 兑水 {rx['water_liters']} L，状态 `{rx['approval_status']}`）"
            )
        for ev in (cl_out.get("efficacy_evaluations") or [])[:2]:
            lines.append(
                f"- 防效评估 `#{ev['id']}`：病情指数 `{ev['before_di']} → {ev['after_di']}`（下降 **`{ev['reduction_rate_pct']}%`**，结论：{ev['verdict']}）"
            )
        parts.append("\n".join(lines))

    if want_camera_models:
        cm_out = yield from _exec("get_camera_and_models_status", {})
        cam = cm_out.get("camera") or {}
        ms = cm_out.get("models") or []
        lines = [
            "### 📹 实时摄像头与模型注册中心",
            f"- **实时图传**：{'🟢 运行中' if cam.get('running') else '⚪ 待机中'}（当前模型 `{cam.get('model_id') or '-'}`，最新识别 `{cam.get('last_label') or '-'}`）",
            f"- **可用模型（共 {len(ms)} 个）**："
            + "、".join(f"`{m['model_id']}`（{m['name']}）" for m in ms[:5]),
        ]
        parts.append("\n".join(lines))

    # ---- HITL Action Proposals ----
    if want_rx:
        comp_out = yield from _exec(
            "check_spray_compliance", {"zone_id": zone_hint, "disease_label": disease_hint or ""}
        )
        if comp_out.get("needs_clarification"):
            parts.append(_format_clarification_message(comp_out))
        else:
            rx_act = yield from _exec(
                "propose_prescription_order",
                {
                    "zone_id": comp_out.get("zone_id") or zone_hint,
                    "severity_report_id": latest_rep_id,
                },
            )
            if rx_act.get("needs_clarification"):
                parts.append(_format_clarification_message(rx_act))
            elif rx_act.get("action_id"):
                if rx_act.get("blocked_by_safety"):
                    parts.append(
                        f"### ⛔ 处方工单已被安全护栏拦截\n{rx_act['summary']}\n- 拦截原因：{'；'.join(rx_act.get('safety_notes') or [])}"
                    )
                else:
                    parts.append(
                        f"### 💊 已起草分级配药处方（待您审批确认）\n{rx_act['summary']}\n请在下方 **审批卡片** 中点击「确认执行」以正式写入处方库并记录审计日志。"
                    )
            elif rx_act.get("error"):
                parts.append(f"- **处方起草提示**：{rx_act['error']}")

    if want_followup:
        delay_h = _extract_delay_hours(q)
        fu_act = yield from _exec(
            "propose_followup_schedule",
            {"zone_id": zone_hint, "delay_hours": delay_h, "note": "Agent 自动排程闭环复检"},
        )
        if fu_act.get("needs_clarification"):
            parts.append(_format_clarification_message(fu_act))
        elif fu_act.get("action_id"):
            parts.append(f"### 📅 已生成复检排程建议（待您审批确认）\n{fu_act['summary']}")

    if want_switch_model:
        target_mid = _extract_model_id(q, db)
        if target_mid:
            sw_act = yield from _exec("propose_switch_camera_model", {"model_id": target_mid})
            if sw_act.get("action_id"):
                parts.append(
                    f"### 📹 已准备热切换模型至 `{target_mid}`（待您确认）\n点击下方审批卡片确认后立即生效。"
                )

    if want_pdf:
        pdf_act = yield from _exec("propose_export_pdf_report", {"zone_id": zone_hint})
        if pdf_act.get("action_id"):
            parts.append(f"### 📄 已定位可导出的处方 PDF 审计报告\n{pdf_act['summary']}")

    final_text = (
        "\n\n".join(parts)
        if parts
        else "已读取当前农田工作台上下文，请告诉我你需要查询的监测区、病害或拟执行的闭环操作。"
    )
    yield from _finish(final_text)


def iter_agent_turn(
    db,
    app,
    *,
    session_id: str,
    username: str,
    user_text: str,
    history: list[dict[str, Any]],
    ui_context: dict[str, Any] | None = None,
    image_path: Path | None = None,
    image_paths: list[Path] | None = None,
    stream_tokens: bool = True,
):
    """Run one complete dual-engine Agent turn as an event generator (SSE-friendly, single-thread SQLite safe).

    Yields (event_name, payload) tuples where event_name in:
      'tool_start', 'tool_result', 'action_card', 'token', '_result'
    """
    t0 = time.perf_counter()
    turn_id = f"turn_{uuid4().hex[:12]}"
    ui_ctx = dict(ui_context or {})
    traces: list[dict[str, Any]] = []
    actions: list[dict[str, Any]] = []
    prior_tool_outputs: dict[str, dict[str, Any]] = {}
    image_result: dict[str, Any] | None = None
    consultation_result: dict[str, Any] | None = None

    all_images: list[Path] = []
    if image_paths:
        all_images.extend(p for p in image_paths if p is not None and p.is_file())
    if image_path is not None and image_path.is_file() and image_path not in all_images:
        all_images.insert(0, image_path)

    want_multi_soil = len(all_images) >= 2 or (
        len(all_images) == 1
        and any(k in user_text for k in ("会诊", "缺素", "土壤", "联合处方", "叶面肥", "叶面微肥"))
    )

    if want_multi_soil and all_images:
        spec = TOOL_MAP["consult_multi_photos_with_soil"]
        yield (
            "tool_start",
            {
                "turn_id": turn_id,
                "source": "multimodal_precheck",
                "tool": "consult_multi_photos_with_soil",
                "title": spec["title"],
                "access": spec["access"],
            },
        )
        cons_out, cons_tr = run_tool(
            db,
            app,
            tool_name="consult_multi_photos_with_soil",
            args={
                "image_paths": [str(p) for p in all_images[:5]],
                "zone_id": _extract_zone_hint(user_text, ui_ctx),
            },
            session_id=session_id,
            username=username,
            turn_id=turn_id,
            source="multimodal_precheck",
            ui_context=ui_ctx,
        )
        traces.append(cons_tr)
        prior_tool_outputs["consult_multi_photos_with_soil"] = cons_out
        consultation_result = cons_out
        if cons_out.get("photo_results"):
            image_result = cons_out["photo_results"][0]
        yield ("tool_result", cons_tr)
    elif len(all_images) == 1:
        spec = TOOL_MAP["diagnose_uploaded_image"]
        yield (
            "tool_start",
            {
                "turn_id": turn_id,
                "source": "multimodal_precheck",
                "tool": "diagnose_uploaded_image",
                "title": spec["title"],
                "access": spec["access"],
            },
        )
        img_args: dict[str, Any] = {"image_path": str(all_images[0])}
        img_zone = _extract_zone_hint(user_text, ui_ctx)
        if img_zone:
            img_args["zone_id"] = img_zone
        img_out, img_tr = run_tool(
            db,
            app,
            tool_name="diagnose_uploaded_image",
            args=img_args,
            session_id=session_id,
            username=username,
            turn_id=turn_id,
            source="multimodal_precheck",
            ui_context=ui_ctx,
        )
        traces.append(img_tr)
        prior_tool_outputs["diagnose_uploaded_image"] = img_out
        image_result = img_out
        yield ("tool_result", img_tr)

    engine_mode = "deterministic_offline"
    fallback_from: str | None = None
    llm_attempted = bool(load_llm_config(_runtime_dir(app))["configured"])
    reply: str | None = None
    for ev_name, payload in _iter_llm_react(
        db,
        app,
        session_id=session_id,
        username=username,
        turn_id=turn_id,
        user_text=user_text,
        history=history,
        ui_context=ui_ctx,
        image_result=image_result,
        consultation_result=consultation_result,
        traces=traces,
        actions=actions,
        prior_tool_outputs=prior_tool_outputs,
        stream_tokens=stream_tokens,
    ):
        if ev_name == "_reply":
            reply = payload
        else:
            yield (ev_name, payload)

    if reply is not None:
        engine_mode = "llm_function_calling"
    else:
        if llm_attempted:
            fallback_from = "llm_function_calling"
        for ev_name, payload in _iter_deterministic_react(
            db,
            app,
            session_id=session_id,
            username=username,
            turn_id=turn_id,
            user_text=user_text,
            ui_context=ui_ctx,
            image_result=image_result,
            consultation_result=consultation_result,
            traces=traces,
            actions=actions,
            prior_tool_outputs=prior_tool_outputs,
            stream_tokens=stream_tokens,
        ):
            if ev_name == "_reply":
                reply = payload or ""
            else:
                yield (ev_name, payload)

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    action_ids = [a["action_id"] for a in actions if a.get("action_id")]
    db.execute(
        """INSERT OR REPLACE INTO agent_turns(
             id, session_id, username, engine_mode, fallback_from,
             tool_calls_json, action_ids_json, latency_ms, created_at
           ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            turn_id,
            session_id,
            username,
            engine_mode,
            fallback_from,
            json.dumps(traces, ensure_ascii=False),
            json.dumps(action_ids, ensure_ascii=False),
            elapsed_ms,
            datetime.now(TZ).isoformat(timespec="seconds"),
        ),
    )
    yield (
        "_result",
        {
            "turn_id": turn_id,
            "reply": reply or "",
            "engine_mode": engine_mode,
            "fallback_from": fallback_from,
            "trace": traces,
            "actions": actions,
            "image_diagnosis": image_result,
            "consultation": consultation_result,
            "latency_ms": elapsed_ms,
        },
    )


def run_agent_turn(
    db,
    app,
    *,
    session_id: str,
    username: str,
    user_text: str,
    history: list[dict[str, Any]],
    ui_context: dict[str, Any] | None = None,
    image_path: Path | None = None,
    image_paths: list[Path] | None = None,
) -> dict[str, Any]:
    """Run one complete dual-engine Agent turn (multimodal ONNX pre-diagnosis + LLM/Offline ReAct)."""
    result: dict[str, Any] | None = None
    for ev_name, payload in iter_agent_turn(
        db,
        app,
        session_id=session_id,
        username=username,
        user_text=user_text,
        history=history,
        ui_context=ui_context,
        image_path=image_path,
        image_paths=image_paths,
        stream_tokens=False,
    ):
        if ev_name == "_result":
            result = payload
    return result or {
        "reply": "",
        "engine_mode": "deterministic_offline",
        "trace": [],
        "actions": [],
        "image_diagnosis": None,
        "consultation": None,
        "latency_ms": 0.0,
    }
