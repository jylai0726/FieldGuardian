"""架构适应度测试：自动检查模块依赖方向、区域表防线与版本一致性（ADR 0006、ADR 0012）。

依赖方向只能是：命令行（fieldguardian.cli）→ 功能模块（reset / data / app）→ 基础层（fieldguardian.common）。
且功能子域内部：
- fieldguardian.common 仅依赖自身与根包；
- fieldguardian.reset 仅依赖 common 与自身；
- fieldguardian.data.core 仅依赖 common 与自身（严禁依赖 app / reset / cli / data 子包）；
- fieldguardian.data.<subpkg> 仅依赖 common、data.core 与自身（严禁依赖 app / reset / cli / 同级 data 子包）；
- fieldguardian.app 严禁依赖 cli。
"""

from __future__ import annotations

import ast
from pathlib import Path

from fieldguardian import __version__
from fieldguardian.app.desktop_runtime import preflight_check
from fieldguardian.app.observability import APP_VERSION
from fieldguardian.common.paths import AREAS

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC = REPO_ROOT / "src"


def fg_imports_from_source(source: str) -> set[str]:
    """解析源码中导入的所有 fieldguardian 绝对模块/成员路径（含 `from fieldguardian import cli`）。"""
    tree = ast.parse(source)
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.add(node.module)
            for alias in node.names:
                if alias.name != "*":
                    found.add(f"{node.module}.{alias.name}")
    return {name for name in found if name == "fieldguardian" or name.startswith("fieldguardian.")}


def fg_imports(path: Path) -> set[str]:
    return fg_imports_from_source(path.read_text(encoding="utf-8"))


def module_name(path: Path) -> str:
    """src/fieldguardian/common/paths.py -> fieldguardian.common.paths"""
    return ".".join(path.relative_to(SRC).with_suffix("").parts)


def all_modules() -> dict[str, set[str]]:
    """{模块名: 它导入的 fieldguardian 模块集合}"""
    return {module_name(p): fg_imports(p) for p in (SRC / "fieldguardian").rglob("*.py")}


def _is_in_scope(imp: str, prefix: str) -> bool:
    return imp == prefix or imp.startswith(prefix + ".")


def _is_root_attr_only(imp: str) -> bool:
    """`from fieldguardian import __version__` 等根包公开属性允许引用，但子包名（cli/app/data/reset）不行。"""
    if imp == "fieldguardian":
        return True
    parts = imp.split(".")
    return (
        len(parts) == 2
        and parts[0] == "fieldguardian"
        and parts[1]
        not in {
            "cli",
            "common",
            "reset",
            "data",
            "app",
        }
    )


def data_part(module: str) -> str | None:
    """模块属于数据模块的哪一部分："core"、功能子包名（如 "convert"），或 None。"""
    parts = module.split(".")
    return parts[2] if len(parts) >= 3 and parts[1] == "data" else None


def find_architecture_violations(graph: dict[str, set[str]]) -> list[str]:
    """给定模块依赖图，返回所有违反分层架构约束的错误描述列表。"""
    violations: list[str] = []
    for module, imports in sorted(graph.items()):
        # 1. common 只能依赖自身与根包属性
        if _is_in_scope(module, "fieldguardian.common"):
            bad = sorted(
                i
                for i in imports
                if not (_is_root_attr_only(i) or _is_in_scope(i, "fieldguardian.common"))
            )
            if bad:
                violations.append(f"{module} 不应依赖 {bad}：基础层不许依赖命令行和功能模块")
            continue

        # 2. 只有 cli（和 __main__）可以依赖 cli
        if not (_is_in_scope(module, "fieldguardian.cli") or module == "fieldguardian.__main__"):
            bad_cli = sorted(i for i in imports if _is_in_scope(i, "fieldguardian.cli"))
            if bad_cli:
                violations.append(f"{module} 不应依赖命令行 {bad_cli}")

        # 3. reset 只能依赖 common 与自身
        if _is_in_scope(module, "fieldguardian.reset"):
            bad = sorted(
                i
                for i in imports
                if not (
                    _is_root_attr_only(i)
                    or _is_in_scope(i, "fieldguardian.common")
                    or _is_in_scope(i, "fieldguardian.reset")
                )
            )
            if bad:
                violations.append(f"{module} 不应依赖 {bad}：reset 只允许依赖 common 与自身")

        # 4. data.core 只能依赖 common 与 data.core（禁止依赖 app / reset / cli / data 子包）
        part = data_part(module)
        if part == "core":
            bad = sorted(
                i
                for i in imports
                if not (
                    _is_root_attr_only(i)
                    or _is_in_scope(i, "fieldguardian.common")
                    or _is_in_scope(i, "fieldguardian.data.core")
                    or i == "fieldguardian.data"
                )
            )
            if bad:
                violations.append(f"{module} 不应依赖 {bad}：data.core 不能依赖 app 或其他功能子包")
        elif part not in (None, "__init__"):
            # 5. data.<subpkg> 只能依赖 common、data.core 与自身（禁止依赖 app / reset / cli / 同级子包）
            own_prefix = f"fieldguardian.data.{part}"
            bad = sorted(
                i
                for i in imports
                if not (
                    _is_root_attr_only(i)
                    or _is_in_scope(i, "fieldguardian.common")
                    or _is_in_scope(i, "fieldguardian.data.core")
                    or _is_in_scope(i, own_prefix)
                    or i == "fieldguardian.data"
                )
            )
            if bad:
                violations.append(
                    f"{module} 不应依赖 {bad}：data.{part} 只允许依赖 common、data.core 与自身"
                )
    return violations


def test_real_codebase_has_zero_architecture_violations():
    graph = all_modules()
    assert any(_is_in_scope(m, "fieldguardian.app") for m in graph)
    assert any(data_part(m) == "core" for m in graph)
    assert any(data_part(m) not in (None, "core", "__init__") for m in graph)
    violations = find_architecture_violations(graph)
    assert violations == [], "\n".join(violations)


def test_architecture_checker_catches_negative_counterexamples():
    """反例回归：确保 `from fieldguardian import cli`、`data.core -> app` 等违规写法会被精准拦截。"""
    cases = [
        ("fieldguardian.app.web", "from fieldguardian import cli\n", "命令行"),
        ("fieldguardian.app.web", "import fieldguardian.cli.app\n", "命令行"),
        ("fieldguardian.data.core.sample", "from fieldguardian.app import db\n", "data.core"),
        ("fieldguardian.data.core.sample", "from fieldguardian.data import convert\n", "data.core"),
        ("fieldguardian.data.convert.voc", "from fieldguardian.app import web\n", "data.convert"),
        ("fieldguardian.reset.clean", "from fieldguardian.data import core\n", "reset"),
        ("fieldguardian.common.paths", "from fieldguardian import app\n", "基础层"),
    ]
    for mod, src, expected_keyword in cases:
        v = find_architecture_violations({mod: fg_imports_from_source(src)})
        assert v, f"预期捕获违规导入但漏判：{mod} <- {src.strip()}"
        assert any(expected_keyword in msg for msg in v), f"报错信息不匹配：{v}"

    # 正例：common 中 `from fieldguardian import __version__` 必须放行
    ok_v = find_architecture_violations(
        {
            "fieldguardian.common.run": fg_imports_from_source(
                "from fieldguardian import __version__\n"
            )
        }
    )
    assert ok_v == []


def test_cleanable_areas_are_gitignored():
    """ADR 0012：每一个登记为可清理的区域都必须在 .gitignore 中以 /<area>/ 忽略。"""
    lines = {
        line.strip()
        for line in (REPO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    }
    for area in AREAS.values():
        if area.cleanable:
            expected = f"/{area.name}/"
            assert expected in lines, f"可清理区域 {area.name} 漏写了 .gitignore 规则：{expected}"
    assert "data/" not in lines, ".gitignore 不能写裸 data/，否则会误忽略 src/fieldguardian/data/"


def test_unified_version_across_package_health_and_preflight(tmp_path: Path):
    """包版本、健康探针、OpenAPI 文档与桌面自检必须统一采用 fieldguardian.__version__。"""
    from fieldguardian.app.web import create_app

    assert __version__ == APP_VERSION
    assert preflight_check(REPO_ROOT, mode="source")["version"] == __version__

    app = create_app(
        {
            "TESTING": True,
            "DATABASE": str(tmp_path / "ver.sqlite3"),
            "UPLOAD_DIR": str(tmp_path / "uploads"),
            "RUNTIME_DIR": str(tmp_path / "runtime"),
            "MODEL_AUTOLOAD": False,
            "ANALYSIS_BACKGROUND": False,
        }
    )
    c = app.test_client()
    assert c.get("/api/health/live").get_json()["version"] == __version__
    assert c.get("/api/health/ready").get_json()["version"] == __version__
    import re

    tok = re.search(
        r'name="csrf_token" value="([^"]+)"', c.get("/login").get_data(as_text=True)
    ).group(1)
    assert (
        c.post(
            "/login", data={"username": "404", "password": "123456", "csrf_token": tok}
        ).status_code
        == 303
    )
    assert c.get("/api/openapi.json").get_json()["info"]["version"] == __version__


def test_packaging_and_installer_version_and_lock_contract():
    """封包脚本与 Inno Setup 安装器必须对齐项目版本、使用 uv.lock 且仅打包脱敏 seed_data/。"""
    import re
    import tomllib

    pyproj = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproj["project"]["version"] == __version__
    build_deps = pyproj.get("dependency-groups", {}).get("build", [])
    assert any(d.lower().startswith("pyinstaller") for d in build_deps)

    iss_text = (REPO_ROOT / "installer" / "FieldGuardian.iss").read_text(encoding="utf-8")
    m = re.search(r'#define\s+MyAppVersion\s+"([^"]+)"', iss_text)
    assert m is not None, "FieldGuardian.iss 缺少 MyAppVersion 定义"
    assert m.group(1) == __version__
    assert "#ifndef MyAppVersion" in iss_text

    ps1_text = (REPO_ROOT / "scripts" / "build_desktop_lite.ps1").read_text(encoding="utf-8")
    assert "uv lock --check" in ps1_text
    assert "uv sync --locked --no-dev --group build" in ps1_text
    assert "sklearn_version" in ps1_text
    assert "/DMyAppVersion=" in ps1_text
    assert r"seed_data\farmguard.sqlite3" in ps1_text
    assert r"seed_data\uploads" in ps1_text
    assert "-m pip install" not in ps1_text
    assert r"\data\farmguard.sqlite3" not in ps1_text
    assert r"\data\uploads" not in ps1_text
    assert "4.3.1" not in ps1_text
