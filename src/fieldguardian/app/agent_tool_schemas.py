"""Declarative OpenAI Function-Calling schemas and trace summarizer for the 16 FieldGuardian Agent tools."""

from __future__ import annotations

from typing import Any

# ---- OpenAI Function Calling Tool Schemas (16 Grounded Domain Tools: 10 Read + 6 HITL Write) ----

TOOL_SPECS: list[dict[str, Any]] = [
    {
        "name": "get_cockpit_overview",
        "access": "read",
        "title": "读取多监测区态势与适飞总览",
        "description": "获取全部启用农田监测区的气象、土壤、ML 适飞评级与待复核/待处方统计总览。",
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "assess_zone_flight_safety",
        "access": "read",
        "title": "评估指定监测区无人机适飞安全",
        "description": "调用物理安全硬阈值与 HGB+MLP v3.0 集成模型，评估指定区域当前是否适合巡检(scout)或喷洒(spray)。",
        "parameters": {
            "type": "object",
            "properties": {
                "zone_id": {
                    "type": "string",
                    "description": "监测区 ID 或名称，如 zone_1、郑州东区小麦",
                },
                "mission_type": {
                    "type": "string",
                    "enum": ["scout", "spray"],
                    "description": "作业类型：scout 巡检 / spray 喷洒",
                },
            },
            "required": [],
        },
    },
    {
        "name": "get_zone_disease_status",
        "access": "read",
        "title": "查询监测区近期病害与严重度报告",
        "description": "查询指定监测区或全局最新的病害严重度评估报告、待人工复核照片与路由决策状态。",
        "parameters": {
            "type": "object",
            "properties": {
                "zone_id": {"type": "string", "description": "可选，监测区 ID 或名称"},
                "limit": {"type": "integer", "description": "返回记录条数上限（默认 6）"},
            },
            "required": [],
        },
    },
    {
        "name": "diagnose_uploaded_image",
        "access": "read",
        "title": "调用本地 ONNX 视觉引擎识别病叶图片",
        "description": "使用本地已注册 ONNX/YOLO 模型对用户拖入的叶片图片进行识别、温度缩放校准、OOD 拒识与病斑严重度分级。",
        "parameters": {
            "type": "object",
            "properties": {
                "image_path": {"type": "string", "description": "本地图片路径（系统自动注入）"},
                "model_id": {
                    "type": "string",
                    "description": "可选，指定注册模型 ID（默认自动路由）",
                },
                "zone_id": {"type": "string", "description": "关联监测区 ID"},
            },
            "required": ["image_path"],
        },
    },
    {
        "name": "query_disease_knowledge",
        "access": "read",
        "title": "检索病害知识库与合规药剂档案",
        "description": "检索小麦/玉米/大豆病害的田间症状、易混淆病害、拍摄建议，以及合规推荐农药、作用机理(MoA)与安全间隔期。",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "病害名称、作物名或药剂关键词，如 条锈病、北方叶枯病",
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "get_closed_loop_history",
        "access": "read",
        "title": "查询处方工单、喷洒与复检防效闭环",
        "description": "查看指定区域或全局的配药处方、执行进度、24h/7d 复检排期与历史防效评估（病情指数下降率）。",
        "parameters": {
            "type": "object",
            "properties": {
                "zone_id": {"type": "string", "description": "可选，监测区 ID 或名称"},
            },
            "required": [],
        },
    },
    {
        "name": "get_camera_and_models_status",
        "access": "read",
        "title": "读取实时摄像头巡检与注册模型清单",
        "description": "获取当前外接/演示摄像头实时运行状态、当前热切换模型，以及全部可用 ONNX/YOLO 注册模型与指标。",
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "check_spray_compliance",
        "access": "read",
        "title": "校核施药安全红线、温度上限与抗性轮换",
        "description": "综合气象风速/降雨硬阈值、气温上限、近期 MoA 作用机理轮换记录，给出确定性合规判定与预估配药方案。",
        "parameters": {
            "type": "object",
            "properties": {
                "zone_id": {"type": "string", "description": "监测区 ID 或名称"},
                "disease_label": {"type": "string", "description": "目标病害名称，如 条锈病"},
                "severity_level": {"type": "integer", "description": "可选，严重度等级 0-4"},
            },
            "required": [],
        },
    },
    {
        "name": "consult_multi_photos_with_soil",
        "access": "read",
        "title": "多图田间会诊与土壤缺素鉴别",
        "description": "对同一田块上传的 1-5 张叶片照片批量调用本地 ONNX 视觉引擎，汇总地块级病情指数（DI），并交叉核验地块土壤微素（N/Zn/B/Fe/pH），鉴别侵染性病害与生理缺素黄化，给出叶面微肥配伍方案。",
        "parameters": {
            "type": "object",
            "properties": {
                "zone_id": {
                    "type": "string",
                    "description": "监测区 ID 或名称，如 zone_1、1号小麦田",
                },
                "image_paths": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "可选，多张叶片图片路径列表（系统自动注入；省略时结合该地块近期病情报告与土壤档案做鉴别）",
                },
                "model_id": {"type": "string", "description": "可选，指定注册视觉模型 ID"},
            },
            "required": [],
        },
    },
    {
        "name": "plan_multi_zone_flight_schedule",
        "access": "read",
        "title": "多田块 48h 气象窗口与无人机联防排班规划",
        "description": "读取全部监测区未来 48 小时逐小时气象预报与病害紧迫度，自动规划无冲突的无人机联防作业航次顺序、起降时段、电池组数、药箱补液次数与恶劣天气错峰延后方案。",
        "parameters": {
            "type": "object",
            "properties": {
                "mission_type": {
                    "type": "string",
                    "enum": ["spray", "scout"],
                    "description": "联防任务类型：spray 植保喷洒（默认）/ scout 航拍巡检",
                },
                "horizon_hours": {
                    "type": "integer",
                    "description": "预报排班时间跨度（小时，默认 48，范围 12-72）",
                },
                "drone_count": {
                    "type": "integer",
                    "description": "可用无人机架次并发数（默认 1，范围 1-4）",
                },
                "battery_endurance_min": {
                    "type": "integer",
                    "description": "单组电池有效作业续航（分钟，默认 25）",
                },
                "tank_capacity_l": {
                    "type": "number",
                    "description": "单架植保无人机药箱容积（升，默认 16）",
                },
            },
            "required": [],
        },
    },
    {
        "name": "get_reinspection_assistant",
        "access": "read",
        "title": "地块复检助手（补拍清单、证据链与可比性核查）",
        "description": "只读核查已施药/到期复检地块，按作业 ID 关联施药前后照片、病情报告与人工复核记录，输出待天气改善/已逾期/证据不足原因及补拍清单（不可比时不输出防效百分比）。",
        "parameters": {
            "type": "object",
            "properties": {
                "zone_id": {
                    "type": "string",
                    "description": "可选，监测区 ID 或名称（留空则检查全部已启用地块）",
                },
                "window_hours": {
                    "type": "integer",
                    "description": "可选，回溯时间窗小时数（默认 72，范围 12-336）",
                },
                "page": {"type": "integer", "description": "页码（默认 1）"},
                "page_size": {"type": "integer", "description": "每页条数（默认 20，最大 100）"},
            },
            "required": [],
        },
    },
    {
        "name": "query_model_archive",
        "access": "read",
        "title": "查询模型版本档案、训练数据规模与评测边界（只读）",
        "description": "只读查询指定作物或模型的训练/验证/测试图片数量、Top-1/Macro F1、数据采集时间地点核实状态及权重版本依据，严禁虚构未知字段。",
        "parameters": {
            "type": "object",
            "properties": {
                "model_id": {
                    "type": "string",
                    "description": "可选，模型 ID 或作物关键词（如 wheat_disease_v2、小麦、玉米、大豆、检测）",
                },
                "version": {"type": "string", "description": "可选，指定历史版本号"},
            },
            "required": [],
        },
    },
    {
        "name": "query_disease_calendar",
        "access": "read",
        "title": "查询病害历史监测日历与已核实地区时间证据（只读）",
        "description": "只读按地区、年份、月份、作物查询已核实的官方历史预报、田间调查（发现/未发现）及本地人工核验案例；无证据时明确说明未知，绝不跨地区或跨年份外推。",
        "parameters": {
            "type": "object",
            "properties": {
                "region": {
                    "type": "string",
                    "description": "可选，地市名称（如 郑州、许昌、洛阳，默认 all）",
                },
                "year": {"type": "integer", "description": "可选，资料年份（默认 2026）"},
                "month": {"type": "integer", "description": "可选，查询月份 1-12"},
                "crop": {"type": "string", "description": "可选，作物标识 wheat / corn / soybean"},
                "disease": {"type": "string", "description": "可选，病害名称关键词"},
            },
            "required": [],
        },
    },
    {
        "name": "query_recognition_analytics",
        "access": "read",
        "title": "查询识别分析统计、复核覆盖率与排行汇总（只读）",
        "description": "只读按当前业务范围（真实/演示）查询已保存照片、最新预测数、有效复核覆盖率、当前链路已通知照片数及病害排行，严格隔离演示与真实统计。",
        "parameters": {
            "type": "object",
            "properties": {
                "scope": {
                    "type": "string",
                    "enum": ["real", "demo", "all"],
                    "description": "数据范围：real 真实业务（默认）/ demo 演示记录 / all 分栏对照",
                },
                "crop": {"type": "string", "description": "可选，作物过滤 wheat / corn / soybean"},
                "model_version": {"type": "string", "description": "可选，按最新预测模型版本过滤"},
            },
            "required": [],
        },
    },
    # ---- 6 HITL Write-Approved Tools ----
    {
        "name": "propose_prescription_order",
        "access": "write_hitl",
        "required_roles": ("admin", "agronomist"),
        "title": "起草分级配药处方工单（需人工审批）",
        "description": "基于指定监测区最新严重度报告与合规药剂库起草分级配药处方；若气象违反安全硬阈值则拦截无人机喷洒。",
        "parameters": {
            "type": "object",
            "properties": {
                "zone_id": {"type": "string", "description": "监测区 ID 或名称"},
                "severity_report_id": {"type": "integer", "description": "可选，指定严重度报告 ID"},
                "force_rotate_moa": {"type": "boolean", "description": "是否强制轮换抗性机理分组"},
            },
            "required": [],
        },
    },
    {
        "name": "propose_followup_schedule",
        "access": "write_hitl",
        "required_roles": ("admin", "agronomist", "operator"),
        "title": "排程闭环复检任务（需人工审批）",
        "description": "为指定监测区安排 24 小时、7 天（168h）或 14 天（336h）后的无人机闭环复检任务。",
        "parameters": {
            "type": "object",
            "properties": {
                "zone_id": {"type": "string", "description": "监测区 ID 或名称"},
                "delay_hours": {
                    "type": "integer",
                    "description": "复检间隔小时数（常见 24 / 168 / 336）",
                },
                "note": {"type": "string", "description": "复检备注说明"},
            },
            "required": [],
        },
    },
    {
        "name": "propose_switch_camera_model",
        "access": "write_hitl",
        "required_roles": ("admin", "agronomist", "operator"),
        "title": "热切换实时巡检视觉模型（需人工审批）",
        "description": "将实时摄像头图传推理切换至指定的已注册模型（如 wheat_lesion_det_v1 或 corn_disease_v2）。",
        "parameters": {
            "type": "object",
            "properties": {
                "model_id": {"type": "string", "description": "目标注册模型 ID"},
            },
            "required": ["model_id"],
        },
    },
    {
        "name": "propose_export_pdf_report",
        "access": "write_hitl",
        "required_roles": ("admin", "agronomist", "operator", "viewer"),
        "title": "生成巡检与处方 PDF 审计报告（需确认）",
        "description": "定位指定或最新的处方记录，生成可供下载归档的 PDF 诊断与配药报告。",
        "parameters": {
            "type": "object",
            "properties": {
                "prescription_id": {
                    "type": "integer",
                    "description": "可选，指定处方 ID（默认最新）",
                },
                "zone_id": {"type": "string", "description": "可选，按监测区筛选最新处方"},
            },
            "required": [],
        },
    },
    {
        "name": "propose_joint_prescription_order",
        "access": "write_hitl",
        "required_roles": ("admin", "agronomist"),
        "title": "起草「杀菌剂 + 叶面微肥」联合处方工单（需人工审批）",
        "description": "根据多图田间会诊汇总的地块病情指数与土壤缺素鉴别结果，起草「杀菌剂 + 螯合叶面微肥」桶混联合处方或纯叶面微肥矫正处方（自动执行气象/温度/抗性轮换硬护栏校验）。",
        "parameters": {
            "type": "object",
            "properties": {
                "zone_id": {"type": "string", "description": "监测区 ID 或名称"},
                "disease_label": {"type": "string", "description": "会诊确认的主病害名称"},
                "severity_level": {"type": "integer", "description": "汇总严重度等级 0-4"},
                "disease_index": {"type": "number", "description": "汇总地块病情指数 DI（0-100）"},
                "photo_count": {"type": "integer", "description": "参与会诊的叶片照片张数"},
                "severity_report_id": {
                    "type": "integer",
                    "description": "可选，已有关联严重度报告 ID",
                },
                "force_rotate_moa": {"type": "boolean", "description": "是否强制轮换抗性机理分组"},
            },
            "required": [],
        },
    },
    {
        "name": "propose_batch_flight_dispatch",
        "access": "write_hitl",
        "required_roles": ("admin", "agronomist", "operator"),
        "title": "批量下发多田块联防航次排班单（需人工审批）",
        "description": "将 48h 多田块协同排班规划转化为批量无人机联防调度审批卡片，人工确认后写入各监测区 flight_dispatches 排班表并记入审计日志。",
        "parameters": {
            "type": "object",
            "properties": {
                "mission_type": {
                    "type": "string",
                    "enum": ["spray", "scout"],
                    "description": "作业类型：spray 植保喷洒 / scout 航拍巡检",
                },
                "horizon_hours": {"type": "integer", "description": "排班窗口小时数（默认 48）"},
                "drone_count": {"type": "integer", "description": "并发无人机数量（默认 1）"},
            },
            "required": [],
        },
    },
]

TOOL_MAP: dict[str, dict[str, Any]] = {t["name"]: t for t in TOOL_SPECS}


def openai_tool_definitions() -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t["description"],
                "parameters": t["parameters"],
            },
        }
        for t in TOOL_SPECS
    ]


ZONE_REQUIRED_TOOLS = frozenset(
    {
        "assess_zone_flight_safety",
        "check_spray_compliance",
        "consult_multi_photos_with_soil",
        "propose_prescription_order",
        "propose_joint_prescription_order",
        "propose_followup_schedule",
    }
)

ZONE_OPTIONAL_TOOLS = frozenset(
    {
        "get_zone_disease_status",
        "get_closed_loop_history",
        "get_reinspection_assistant",
        "propose_export_pdf_report",
        "diagnose_uploaded_image",
    }
)


def _match_zone_strict(rows: list[Any], zone_hint: str) -> Any | None:
    hint = zone_hint.strip().lower()
    if not hint:
        return None
    for r in rows:
        if r["id"].lower() == hint:
            return r
    for r in rows:
        if hint in (r["name"] or "").lower() or hint in (r["region"] or "").lower():
            return r
    crop_aliases = {
        "wheat": ("小麦", "麦田", "zone_1", "1号", "一号"),
        "corn": ("玉米", "苞米", "zone_2", "2号", "二号"),
        "soybean": ("大豆", "黄豆", "zone_3", "3号", "三号"),
    }
    for crop_id, aliases in crop_aliases.items():
        if any(a in hint for a in aliases):
            for r in rows:
                if (r["crop"] or "").lower() == crop_id or any(
                    a in (r["name"] or "").lower() for a in aliases
                ):
                    return r
    return None


def validate_tool_args(
    db,
    tool_name: str,
    args: dict[str, Any] | None,
    *,
    ui_context: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Unified parameter validator shared by online LLM calls, offline deterministic calls, and MCP.

    Returns ``(normalized_args, error_payload_or_None)``. In multi-zone farms, missing or invalid
    ``zone_id`` on zone-scoped tools returns an explicit clarification payload instead of silently
    defaulting to the first zone.
    """
    spec = TOOL_MAP.get(tool_name)
    if not spec:
        return {}, {"error": f"未注册工具：{tool_name}"}
    if args is not None and not isinstance(args, dict):
        return {}, {
            "error": "工具参数必须为 JSON 对象",
            "needs_clarification": True,
            "missing_fields": [],
        }
    clean = dict(args or {})
    missing: list[str] = []
    invalid: dict[str, str] = {}

    # 1. Explicit schema-required inputs
    if tool_name == "query_disease_knowledge" and not str(clean.get("query") or "").strip():
        missing.append("query")
    if tool_name == "propose_switch_camera_model" and not str(clean.get("model_id") or "").strip():
        missing.append("model_id")
    if tool_name == "diagnose_uploaded_image" and not str(clean.get("image_path") or "").strip():
        missing.append("image_path")

    # 2. Numeric & enum bounds
    if "mission_type" in clean and clean["mission_type"] is not None:
        mt = str(clean["mission_type"]).strip().lower()
        if mt not in ("spray", "scout"):
            invalid["mission_type"] = "作业类型须为 spray 或 scout"
        else:
            clean["mission_type"] = mt

    for field, lo, hi, label in (
        ("horizon_hours", 12, 72, "排班窗口小时数"),
        ("drone_count", 1, 4, "并发无人机架数"),
        ("delay_hours", 1, 720, "复检间隔小时数"),
        ("severity_level", 0, 4, "严重度等级"),
        ("limit", 1, 50, "查询条数上限"),
        ("window_hours", 12, 336, "回溯时间窗小时数"),
        ("page", 1, 1000, "页码"),
        ("page_size", 1, 100, "每页条数"),
        ("year", 2000, 2100, "资料年份"),
        ("month", 1, 12, "月份"),
    ):
        if field in clean and clean[field] is not None and clean[field] != "":
            val = clean[field]
            try:
                if isinstance(val, bool):
                    raise ValueError
                iv = int(val)
            except (TypeError, ValueError):
                invalid[field] = f"{label}须为整数"
            else:
                if not (lo <= iv <= hi):
                    invalid[field] = f"{label}须在 {lo}–{hi} 范围内（收到 {iv}）"
                else:
                    clean[field] = iv

    # 3. Zone resolution & multi-zone anti-default guard
    if db is not None and (tool_name in ZONE_REQUIRED_TOOLS or tool_name in ZONE_OPTIONAL_TOOLS):
        enabled_zones = db.execute(
            "SELECT id, name, region, crop FROM sensor_zones WHERE enabled=1 ORDER BY id"
        ).fetchall()
        avail = [{"zone_id": r["id"], "name": r["name"]} for r in enabled_zones]
        raw_zone = str(clean.get("zone_id") or "").strip()

        # Prescription with explicit severity_report_id can infer zone from that report
        if (
            not raw_zone
            and tool_name in ("propose_prescription_order", "propose_joint_prescription_order")
            and clean.get("severity_report_id")
        ):
            try:
                rep_row = db.execute(
                    "SELECT zone_id FROM severity_reports WHERE id=?",
                    (int(clean["severity_report_id"]),),
                ).fetchone()
                if rep_row:
                    raw_zone = str(rep_row["zone_id"])
            except (TypeError, ValueError):
                invalid["severity_report_id"] = "severity_report_id 须为有效整数"

        if raw_zone:
            matched = _match_zone_strict(enabled_zones, raw_zone)
            if matched is None:
                return clean, {
                    "error": f"未找到监测区「{raw_zone}」，请从已启用地块中选择明确地块",
                    "needs_clarification": True,
                    "missing_fields": ["zone_id"],
                    "invalid_fields": {"zone_id": f"不存在的监测区：{raw_zone}"},
                    "available_zones": avail,
                }
            clean["zone_id"] = matched["id"]
        elif tool_name in ZONE_REQUIRED_TOOLS:
            ctx_zone = str((ui_context or {}).get("zone_id") or "").strip()
            if ctx_zone:
                matched_ctx = _match_zone_strict(enabled_zones, ctx_zone)
                if matched_ctx is not None:
                    clean["zone_id"] = matched_ctx["id"]
            if not clean.get("zone_id"):
                if len(enabled_zones) == 1:
                    clean["zone_id"] = enabled_zones[0]["id"]
                else:
                    return clean, {
                        "error": "缺少目标监测区参数（当前存在多个地块，系统不会默选第一块地，请明确指定地块）",
                        "needs_clarification": True,
                        "missing_fields": ["zone_id"],
                        "available_zones": avail,
                    }

    if missing or invalid:
        parts: list[str] = []
        if missing:
            parts.append(f"缺少必填参数：{', '.join(missing)}")
        if invalid:
            parts.append("参数校验失败：" + "；".join(f"{k}: {v}" for k, v in invalid.items()))
        return clean, {
            "error": "；".join(parts),
            "needs_clarification": True,
            "missing_fields": missing,
            "invalid_fields": invalid,
        }

    return clean, None


def summarize_tool_output(tool_name: str, out: dict[str, Any]) -> str:
    if out.get("error"):
        return f"执行失败：{out['error']}"
    if tool_name == "get_reinspection_assistant":
        return (
            f"核查 {out.get('total', 0)} 项复检记录：需补拍/跟进 {out.get('needs_reshoot_count', 0)} 项，"
            f"前后可比 {out.get('comparable_count', 0)} 项"
        )
    if tool_name == "query_model_archive":
        items = out.get("models") or []
        if len(items) == 1:
            m = items[0]
            return f"已查询 {m.get('display_name')} ({m.get('version')})：训练 {m.get('train_images') if m.get('train_images') is not None else '待核实'} 张，采集时间/地点 {m.get('capture_time_status', '暂无记录')}"
        return f"已查询 {len(items)} 个已登记模型版本档案"
    if tool_name == "query_disease_calendar":
        cnt = out.get("matched_event_count", 0)
        return (
            f"检索 {out.get('region_label')} {out.get('year')} 年：{cnt} 条已核实历史记录"
            if cnt
            else f"{out.get('region_label')} {out.get('year')} 年：暂无已核实资料"
        )
    if tool_name == "query_recognition_analytics":
        cov = out.get("review_coverage")
        cov_str = f"{cov * 100:.1f}%" if cov is not None else "—"
        return f"[{out.get('scope_label')}] 保存 {out.get('total', 0)} 张 · 预测 {out.get('predicted', 0)} 张 · 复核覆盖率 {cov_str} · 已通知 {out.get('notifications', 0)} 张"
    if tool_name == "get_cockpit_overview":
        k = out.get("kpis", {})
        return f"已读取 {out.get('zone_count', 0)} 个监测区；待复核 {k.get('pending_reviews', 0)}、待审处方 {k.get('pending_prescriptions', 0)}、待复检 {k.get('scheduled_followups', 0)}"
    if tool_name == "assess_zone_flight_safety":
        gate = "通过" if out.get("hard_gate_passed") else "未通过（拦截）"
        return f"{out.get('zone_name')} · 适飞 {out.get('grade')} 级（{out.get('ml_score')} 分），硬阈值{gate}"
    if tool_name == "get_zone_disease_status":
        reps = out.get("reports") or []
        if not reps:
            return "暂无病害严重度评估报告"
        top = reps[0]
        return f"检出 {len(reps)} 条报告，最新：{top['zone_name']} · {top['primary_target']}（{top['grade_label']}）"
    if tool_name == "diagnose_uploaded_image":
        ood = " · 触发 OOD 拒识" if out.get("ood_flag") else ""
        return f"{out.get('inference_backend')} 识别：{out.get('primary_label')}（{round(float(out.get('confidence') or 0) * 100, 1)}%，{out.get('grade_label')}，{out.get('inference_ms')} ms{ood}）"
    if tool_name == "query_disease_knowledge":
        return f"命中 {len(out.get('disease_profiles') or [])} 条病害档案、{len(out.get('pesticides') or [])} 种合规药剂"
    if tool_name == "get_closed_loop_history":
        return f"处方 {len(out.get('prescriptions') or [])} 条、复检排期 {len(out.get('followups') or [])} 条、防效评估 {len(out.get('efficacy_evaluations') or [])} 条"
    if tool_name == "get_camera_and_models_status":
        cam = out.get("camera", {})
        return f"摄像头{'运行中' if cam.get('running') else '待机'}；已注册模型 {len(out.get('models') or [])} 个"
    if tool_name == "check_spray_compliance":
        if out.get("compliant_for_uav_spray"):
            return f"合规可喷洒：{out.get('zone_name')} · {out.get('disease_label')}（{out.get('grade_label')}）"
        return f"安全拦截：{'；'.join(out.get('safety_blocks') or [])}"
    if tool_name == "consult_multi_photos_with_soil":
        c = out.get("consensus") or {}
        d = out.get("differential_diagnosis") or {}
        s = out.get("soil_audit") or {}
        return (
            f"{out.get('zone_name')} · {c.get('photo_count', 0)}份样本会诊「{c.get('primary_target')}」"
            f"(DI {c.get('parcel_disease_index', 0)})；土壤：{s.get('status_label', '-')}；"
            f"结论：{d.get('recommended_action', '-')}"
        )
    if tool_name == "plan_multi_zone_flight_schedule":
        return (
            f"已规划 {out.get('scheduled_count', 0)}/{out.get('total_zones', 0)} 个监测区无冲突航次"
            f"（延后 {out.get('deferred_count', 0)} 个，总面积 {out.get('total_area_mu', 0)} 亩，"
            f"电池 {out.get('total_battery_packs', 0)} 组 / 补液 {out.get('total_tank_refills', 0)} 次）"
        )
    if out.get("action_id"):
        return f"{'已安全拦截' if out.get('blocked_by_safety') else '已生成待审批卡片'}：{out.get('title')}"
    return "已完成"
