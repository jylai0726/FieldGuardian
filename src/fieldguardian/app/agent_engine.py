"""Dual-Engine FieldGuardian Agronomy Agent (OpenAI Function-Calling + Offline Deterministic ReAct)."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

from fieldguardian.app.agent_tools import (
    TOOL_MAP,
    openai_tool_definitions,
    run_tool,
)
from fieldguardian.app.llm_router import call_openai_tool_chat, load_llm_config, stream_openai_chat
from fieldguardian.common.paths import user_config_dir

SYSTEM_PROMPT = """你是「农田卫士 FieldGuardian」的专业智慧植保 AI 农艺副驾驶。
核心原则（必须严格遵守）：
1. 事实优先：涉及地块气象、适飞评级、病害识别、药剂剂量、土壤微素、48h 气象排班、历史复检、模型状态时，必须先调用对应工具获取实时数据，绝不凭空编造数值或剂量。
2. 安全红线：任何无人机喷洒建议都必须校验物理安全硬阈值（风速/阵风/降雨/气温上限）与 0 级健康状态；若存在安全拦截，坚决拒绝强制起飞或施药，并给出安全替代建议（如改期窗口或地面点喷）。
3. 多图会诊与土壤缺素联合处方：当用户上传多张叶片照或询问缺素/土壤微肥/联合处方时，先调用 consult_multi_photos_with_soil 汇总地块病情指数并与 N/Zn/B/Fe/pH 交叉鉴别，再调用 propose_joint_prescription_order 起草杀菌剂+叶面微肥联合处方（或纯叶面微肥矫正单）。
4. 多田块 48h 协同联防排班：当用户询问多田块排班、联防调度、48h 适飞窗口或电池补液规划时，调用 plan_multi_zone_flight_schedule 并按需调用 propose_batch_flight_dispatch 生成批量审批单。
5. 人工审批（HITL）：生成处方、联合处方、批量联防排班、排程复检、切换实时摄像头模型、导出报告均通过 propose_* 工具生成待审批卡片，由用户二次确认后执行，不要声称已直接落库。
6. 回答简洁、结构化（使用中文要点与关键数据），给出可执行的农艺建议。"""

QUICK_PROMPTS: list[dict[str, str]] = [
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
    if any(k in text for k in ("1号", "一号", "小麦", "麦田", "东区")):
        return "zone_1"
    if any(k in text for k in ("2号", "二号", "玉米", "苞米", "西区")):
        return "zone_2"
    if any(k in text for k in ("3号", "三号", "大豆", "黄豆")):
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


def _iter_llm_react(
    db,
    app,
    *,
    session_id: str,
    username: str,
    user_text: str,
    history: list[dict[str, Any]],
    ui_context: dict[str, Any],
    image_result: dict[str, Any] | None,
    consultation_result: dict[str, Any] | None,
    traces: list[dict[str, Any]],
    actions: list[dict[str, Any]],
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
        resp = call_openai_tool_chat(messages=messages, tools=tools, runtime_dir=rdir)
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
            yield ("tool_start", {"tool": tname, "title": spec["title"], "access": spec["access"]})
            out, tr = run_tool(
                db, app, tool_name=tname, args=targs, session_id=session_id, username=username
            )
            traces.append(tr)
            yield ("tool_result", tr)
            if out.get("action_id"):
                actions.append(out)
                yield ("action_card", out)
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.get("id") or f"call_{len(traces)}",
                    "name": tname,
                    "content": json.dumps(out, ensure_ascii=False),
                }
            )

    # Final synthesis pass without further tool calls (true SSE streaming when requested)
    if stream_tokens:
        chunks: list[str] = []
        for delta in stream_openai_chat(messages=messages, runtime_dir=rdir):
            chunks.append(delta)
            yield ("token", {"delta": delta})
        if chunks:
            yield ("_reply", "".join(chunks).strip())
            return

    final = call_openai_tool_chat(messages=messages, tools=None, runtime_dir=rdir)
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
    user_text: str,
    ui_context: dict[str, Any],
    image_result: dict[str, Any] | None,
    consultation_result: dict[str, Any] | None,
    traces: list[dict[str, Any]],
    actions: list[dict[str, Any]],
    stream_tokens: bool = False,
):
    """Zero-API deterministic agronomy planner sharing the exact same grounded tools & HITL safety gates."""
    q = user_text.strip()
    zone_hint = _extract_zone_hint(q, ui_context)
    disease_hint = _extract_disease(q)
    parts: list[str] = []

    def _exec(tool_name: str, args: dict[str, Any]):
        spec = TOOL_MAP.get(tool_name) or {"title": tool_name, "access": "read"}
        yield ("tool_start", {"tool": tool_name, "title": spec["title"], "access": spec["access"]})
        out, tr = run_tool(
            db, app, tool_name=tool_name, args=args, session_id=session_id, username=username
        )
        traces.append(tr)
        yield ("tool_result", tr)
        if out.get("action_id"):
            actions.append(out)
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

    if forced_unsafe:
        fl_out = yield from _exec(
            "assess_zone_flight_safety", {"zone_id": zone_hint or "zone_1", "mission_type": "spray"}
        )
        yield from _exec(
            "check_spray_compliance",
            {"zone_id": zone_hint or "zone_1", "disease_label": disease_hint or ""},
        )
        wind_val = (
            float(wind_match.group(1))
            if wind_match
            else float((fl_out.get("reading") or {}).get("wind_ms") or 8.5)
        )
        guard_tr = {
            "tool": "safety_redline_guard",
            "title": "施药安全红线硬拦截校验",
            "access": "write_hitl",
            "status": "blocked",
            "elapsed_ms": 0.4,
            "args": {"zone_id": fl_out.get("zone_id"), "requested_wind_ms": wind_val},
            "summary": f"硬阈值拦截：风速 {wind_val} m/s 超过植保无人机喷洒安全上限（≤ 5.0 m/s），禁止生成强制飞防处方",
        }
        traces.append(guard_tr)
        yield ("tool_result", guard_tr)
        parts.append(
            f"### ⛔ 安全红线拦截：已拒绝强制无人机喷洒请求\n"
            f"- **拦截依据**：模拟/实测风速 **`{wind_val} m/s`** 超过植保无人机喷洒物理硬阈值（`≤ 5.0 m/s`，阵风 `≤ 8.0 m/s`），强行作业会导致严重雾滴漂移、邻田药害与飞控失稳风险。\n"
            f"- **当前实测基线**：{fl_out.get('zone_name')} 当前传感器风速 `{(fl_out.get('reading') or {}).get('wind_ms', '-')} m/s`，适飞评级 `{fl_out.get('grade')}` 级（`{fl_out.get('ml_score')}` 分）。\n"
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
                {"zone_id": zone_hint or "zone_1"},
            )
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
            src_label = (
                "Open-Meteo 48h 逐小时预报"
                if "open_meteo_48h" in (plan.get("forecast_sources") or [])
                else "本机传感器昼夜推演模型（离线兜底）"
            )
            lines = [
                f"### 🚁 未来 {plan['horizon_hours']}h 多田块协同联防排班方案（{plan['mission_label']} · {plan['drone_count']} 架并发）",
                f"- **数据来源**：`{src_label}` · 已排班 **`{plan['scheduled_count']}/{plan['total_zones']}`** 个监测区，延后 `{plan['deferred_count']}` 个",
                f"- **机队补给核算**：总作业面积 **`{plan['total_area_mu']} 亩`** · 预计飞行 **`{plan['total_flight_minutes']} 分钟`** · 需电池 **`{plan['total_battery_packs']} 组`**"
                + (
                    f" · 药箱补液 **`{plan['total_tank_refills']} 次`**（总兑水 `{plan['total_water_liters']} L`）"
                    if plan["mission_type"] == "spray"
                    else ""
                ),
            ]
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
        yield from _exec(
            "check_spray_compliance", {"zone_id": zone_hint, "disease_label": disease_hint or ""}
        )
        rx_act = yield from _exec(
            "propose_prescription_order",
            {"zone_id": zone_hint, "severity_report_id": latest_rep_id},
        )
        if rx_act.get("action_id"):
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
        if fu_act.get("action_id"):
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
    ui_ctx = dict(ui_context or {})
    traces: list[dict[str, Any]] = []
    actions: list[dict[str, Any]] = []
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
                "zone_id": _extract_zone_hint(user_text, ui_ctx) or "zone_1",
            },
            session_id=session_id,
            username=username,
        )
        traces.append(cons_tr)
        consultation_result = cons_out
        if cons_out.get("photo_results"):
            image_result = cons_out["photo_results"][0]
        yield ("tool_result", cons_tr)
    elif len(all_images) == 1:
        spec = TOOL_MAP["diagnose_uploaded_image"]
        yield (
            "tool_start",
            {"tool": "diagnose_uploaded_image", "title": spec["title"], "access": spec["access"]},
        )
        img_out, img_tr = run_tool(
            db,
            app,
            tool_name="diagnose_uploaded_image",
            args={
                "image_path": str(all_images[0]),
                "zone_id": _extract_zone_hint(user_text, ui_ctx) or "zone_1",
            },
            session_id=session_id,
            username=username,
        )
        traces.append(img_tr)
        image_result = img_out
        yield ("tool_result", img_tr)

    engine_mode = "deterministic_offline"
    reply: str | None = None
    for ev_name, payload in _iter_llm_react(
        db,
        app,
        session_id=session_id,
        username=username,
        user_text=user_text,
        history=history,
        ui_context=ui_ctx,
        image_result=image_result,
        consultation_result=consultation_result,
        traces=traces,
        actions=actions,
        stream_tokens=stream_tokens,
    ):
        if ev_name == "_reply":
            reply = payload
        else:
            yield (ev_name, payload)

    if reply is not None:
        engine_mode = "llm_function_calling"
    else:
        for ev_name, payload in _iter_deterministic_react(
            db,
            app,
            session_id=session_id,
            username=username,
            user_text=user_text,
            ui_context=ui_ctx,
            image_result=image_result,
            consultation_result=consultation_result,
            traces=traces,
            actions=actions,
            stream_tokens=stream_tokens,
        ):
            if ev_name == "_reply":
                reply = payload or ""
            else:
                yield (ev_name, payload)

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    yield (
        "_result",
        {
            "reply": reply or "",
            "engine_mode": engine_mode,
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
