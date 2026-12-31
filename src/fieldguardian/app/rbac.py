"""Role-Based Access Control (RBAC) policy matrix for FieldGuardian Enterprise."""

from __future__ import annotations

import re

ROLES: dict[str, dict] = {
    "admin": {
        "label": "系统管理员",
        "description": "全系统管理权限（用户与角色、插件注册、数据库备份、审计导出及全部植保业务）",
    },
    "agronomist": {
        "label": "植保技术师",
        "description": "病害人工复核、模型路由审核、病情调级、处方生成与签发、药效评估与审计查看",
    },
    "operator": {
        "label": "飞手运维员",
        "description": "传感气象同步、适飞调度派发、外接摄像头图传抓拍、航拍任务入库及配药喷洒执行",
    },
    "viewer": {
        "label": "只读访客",
        "description": "数据大屏、统计洞察、3D 流程对比、照片与 PDF 报告只读查看（拦截所有写操作）",
    },
}

SELF_REGISTER_ROLES: tuple[str, ...] = ("agronomist", "operator", "viewer")

_ADMIN_ONLY_WRITE_PATTERNS = (
    re.compile(r"^/api/users(?:/.*)?$"),
    re.compile(r"^/api/system/backups(?:/.*)?$"),
    re.compile(r"^/api/crops$"),
    re.compile(r"^/api/registry/models(?:/scan)?$"),
    re.compile(r"^/api/registry/models/[^/]+$"),
    re.compile(r"^/api/registry/archives(?:/.*)?$"),
    re.compile(r"^/api/agent/llm-config(?:/test)?$"),
)

_AGRONOMIST_WRITE_PATTERNS = (
    re.compile(r"^/api/routes/\d+/(?:approve|reject)$"),
    re.compile(r"^/api/severity/\d+$"),
    re.compile(r"^/api/prescriptions(?:/.*)?$"),
    re.compile(r"^/api/efficacy(?:/.*)?$"),
    re.compile(r"^/api/photos/\d+/(?:reviews|notifications)$"),
    re.compile(r"^/api/notifications(?:/.*)?$"),
    re.compile(r"^/api/ml/active-learning/export$"),
    re.compile(r"^/api/diseases/(?:events|references)/[^/]+/(?:retract|restore)$"),
)


def role_label(role: str) -> str:
    return ROLES.get(role, {}).get("label", role)


def role_permissions(role: str) -> list[str]:
    if role == "admin":
        return [
            "users.manage",
            "backups.manage",
            "audit.read",
            "registry.manage",
            "routes.approve",
            "prescriptions.approve",
            "reviews.write",
            "camera.operate",
            "dispatch.operate",
            "photos.delete",
            "reports.export",
        ]
    if role == "agronomist":
        return [
            "audit.read",
            "routes.approve",
            "prescriptions.approve",
            "reviews.write",
            "camera.operate",
            "dispatch.operate",
            "reports.export",
        ]
    if role == "operator":
        return ["camera.operate", "dispatch.operate", "reports.export"]
    return ["reports.export"]


def check_rbac_access(role: str, method: str, path: str) -> tuple[bool, str | None]:
    """Evaluate central RBAC policy for an authenticated API request."""
    role = role if role in ROLES else "viewer"
    if role == "admin":
        return True, None

    method = method.upper()

    # Self-service auth actions allowed for every authenticated user
    if path in ("/api/auth/logout", "/api/auth/password", "/api/auth/me"):
        return True, None

    # Agent chat, SSE stream, proactive alerts & session management allowed for all roles
    # (actual DB writes are strictly checked at HITL confirm time)
    if path in (
        "/api/agent/chat",
        "/api/agent/chat/stream",
        "/api/agent/sessions",
        "/api/agent/alerts",
    ) or re.match(r"^/api/agent/actions/[^/]+/(?:confirm|reject)$", path):
        return True, None

    # Read-level restrictions for sensitive governance routes
    if method in ("GET", "HEAD", "OPTIONS"):
        if path.startswith("/api/users") or path.startswith("/api/system/backups"):
            return False, f"当前角色「{role_label(role)}」无权访问系统管理资源，需要系统管理员权限"
        if path.startswith("/api/audit-logs") and role not in ("admin", "agronomist"):
            return (
                False,
                f"当前角色「{role_label(role)}」无权查看审计日志，需要植保技术师或管理员权限",
            )
        return True, None

    # Viewer is strictly read-only for all business mutations
    if role == "viewer":
        return False, "当前角色「只读访客」仅允许浏览与导出报告，无权执行写操作"

    # Destructive deletions (zones, photos) require admin
    if method == "DELETE" and (path.startswith("/api/zones/") or path.startswith("/api/photos/")):
        return (
            False,
            f"当前角色「{role_label(role)}」无权删除核心监测区或照片档案，需要系统管理员权限",
        )

    # Admin-only management writes (user mgmt, backups, model registry mutations)
    if any(pat.match(path) for pat in _ADMIN_ONLY_WRITE_PATTERNS):
        return (
            False,
            f"当前角色「{role_label(role)}」无权执行系统或模型注册变更，需要系统管理员权限",
        )

    # Agronomist-only professional sign-off writes
    if any(pat.match(path) for pat in _AGRONOMIST_WRITE_PATTERNS) and role != "agronomist":
        return (
            False,
            f"当前角色「{role_label(role)}」无权执行病害复核、路由审核或处方签发，需要植保技术师或管理员权限",
        )

    return True, None
