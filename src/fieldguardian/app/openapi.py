"""Auto-generated OpenAPI 3.0.3 specification and offline CSP-compliant API Docs UI."""

from __future__ import annotations

import re

from flask import Blueprint, jsonify, render_template, request

from fieldguardian.app.observability import APP_VERSION

_PARAM_RE = re.compile(r"<(?:(?P<conv>[a-zA-Z_]+):)?(?P<name>[a-zA-Z_][a-zA-Z0-9_]*)>")

_TAG_RULES = [
    ("/api/health", "Health & Observability", "系统存活与就绪探针"),
    ("/api/openapi", "Health & Observability", "接口文档元数据"),
    ("/api/docs", "Health & Observability", "交互式接口文档"),
    ("/api/auth", "Authentication & RBAC", "身份认证、改密与会话"),
    ("/api/users", "Authentication & RBAC", "RBAC 多角色用户管理"),
    ("/api/audit-logs", "System Governance", "不可篡改操作审计日志与导出"),
    ("/api/system", "System Governance", "数据库版本迁移与在线热备份"),
    ("/api/zones", "Zones & Sensors", "多区域传感与土壤监测"),
    ("/api/weather", "Zones & Sensors", "气象预报与地理编码"),
    ("/api/flight", "Flight ML & Dispatch", "ML 适飞评估"),
    ("/api/dispatches", "Flight ML & Dispatch", "巡田自动/人工派发"),
    ("/api/camera", "Live Camera (frame_source)", "外接摄像头实时图传与抓拍"),
    ("/api/registry", "Model Registry & Routing", "插件式模型注册中心"),
    ("/api/routes", "Model Registry & Routing", "Agent 智能选模路由"),
    ("/api/severity", "Closed-Loop Prescription", "病情指数 (DI) 与分级"),
    ("/api/prescriptions", "Closed-Loop Prescription", "历史防效智能配药"),
    ("/api/dispense", "Closed-Loop Prescription", "自动配药机/具身机器人"),
    ("/api/spray", "Closed-Loop Prescription", "自动值守无人喷洒"),
    ("/api/followups", "Closed-Loop Prescription", "24h 复检调度"),
    ("/api/efficacy", "Closed-Loop Prescription", "药效评估与台账反哺"),
    ("/api/pesticides", "Closed-Loop Prescription", "农药知识库"),
    ("/api/phone", "Phone Pairing & Upload", "局域网/公网手机扫码上传"),
    ("/api/drone-returns", "Drone Base Return", "基地自动回传监听"),
    ("/api/ml/", "Analytics & Insights", "识别统计与模型洞察"),
    ("/api/insights", "Analytics & Insights", "数据集概览与统计"),
    ("/api/v2/", "Cockpit", "全闭环运行态势驾驶舱"),
    ("/api/tasks", "Tasks & Photos", "航拍任务与图像入库"),
    ("/api/photos", "Tasks & Photos", "照片管理、推理与人工复核"),
    ("/api/notifications", "Tasks & Photos", "站内植保处理通知"),
    ("/api/fields", "Tasks & Photos", "田块与作物档案"),
    ("/api/crops", "Tasks & Photos", "作物字典"),
]


def _classify_tag(path: str) -> str:
    for prefix, tag, _desc in _TAG_RULES:
        if path.startswith(prefix):
            return tag
    return "General"


def _openapi_path_and_params(rule_str: str):
    params = []

    def _repl(match):
        conv = match.group("conv") or "string"
        name = match.group("name")
        schema_type = "integer" if conv == "int" else "number" if conv == "float" else "string"
        params.append(
            {
                "name": name,
                "in": "path",
                "required": True,
                "schema": {"type": schema_type},
            }
        )
        return "{" + name + "}"

    return _PARAM_RE.sub(_repl, rule_str), params


def build_openapi_spec(app, server_url: str = "http://127.0.0.1:5000") -> dict:
    paths: dict[str, dict] = {}
    used_tags: set[str] = set()

    for rule in sorted(app.url_map.iter_rules(), key=lambda r: r.rule):
        if not rule.rule.startswith("/api/"):
            continue
        oa_path, path_params = _openapi_path_and_params(rule.rule)
        view_fn = app.view_functions.get(rule.endpoint)
        doc = (getattr(view_fn, "__doc__", None) or "").strip()
        summary = doc.splitlines()[0].strip() if doc else f"{rule.endpoint}"
        tag = _classify_tag(rule.rule)
        used_tags.add(tag)

        methods = sorted(m for m in rule.methods if m not in ("HEAD", "OPTIONS"))
        entry = paths.setdefault(oa_path, {})
        is_public = rule.endpoint in (
            "observability.health_live",
            "observability.health_ready",
            "phone_status",
            "phone_upload",
        )
        for method in methods:
            op = {
                "tags": [tag],
                "summary": summary,
                "operationId": f"{method.lower()}_{rule.endpoint.replace('.', '_')}",
                "responses": {
                    "200": {"description": "操作成功 (JSON 或流式响应)"},
                    "400": {"description": "参数校验失败"},
                },
            }
            if doc and "\n" in doc:
                op["description"] = doc
            if path_params:
                op["parameters"] = path_params
            if not is_public:
                op["responses"]["401"] = {"description": "未登录或会话已过期"}
                op["security"] = [{"SessionCookie": []}]
            if method in ("POST", "PATCH", "PUT", "DELETE") and not is_public:
                op["responses"]["403"] = {"description": "CSRF Token 校验失败"}
                op["parameters"] = [
                    *op.get("parameters", []),
                    {
                        "name": "X-CSRF-Token",
                        "in": "header",
                        "required": True,
                        "schema": {"type": "string"},
                        "description": "登录页面下发的会话防跨站令牌",
                    },
                ]
            entry[method.lower()] = op

    tag_desc_map = {tag: desc for _p, tag, desc in _TAG_RULES}
    tags = [{"name": t, "description": tag_desc_map.get(t, "")} for t in sorted(used_tags)]

    return {
        "openapi": "3.0.3",
        "info": {
            "title": "农田卫士 (FieldGuardian) 智慧植保企业级 API",
            "version": APP_VERSION,
            "description": "统一单仓双端（Web + Desktop）REST API 规范，覆盖多区传感气象、ML 适飞调度、外接摄像头实时图传、插件式模型注册与 Agent 路由、病情指数分级、智能配药与 24h 闭环。",
        },
        "servers": [{"url": server_url}],
        "tags": tags,
        "components": {
            "securitySchemes": {
                "SessionCookie": {
                    "type": "apiKey",
                    "in": "cookie",
                    "name": "farmguard_session",
                }
            }
        },
        "paths": paths,
    }


def setup_openapi(app) -> None:
    bp = Blueprint("openapi", __name__)

    @bp.get("/api/openapi.json")
    def openapi_json():
        """Export live OpenAPI 3.0.3 JSON specification for all registered API endpoints."""
        origin = request.host_url.rstrip("/")
        return jsonify(build_openapi_spec(app, server_url=origin))

    @bp.get("/api/docs")
    def api_docs():
        """Interactive offline-capable OpenAPI 3.0 documentation explorer."""
        return render_template("api_docs.html", version=APP_VERSION)

    app.register_blueprint(bp)
