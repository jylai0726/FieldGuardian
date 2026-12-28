"""架构适应度测试：自动检查模块依赖方向与区域表防线（ADR 0006、ADR 0012）。

依赖方向只能是：命令行（fieldguardian.cli）→ 功能模块（reset / data / app）→ 基础层（fieldguardian.common）。
"""

import ast
from pathlib import Path

from fieldguardian.common.paths import AREAS

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC = REPO_ROOT / "src"


def fg_imports(path: Path) -> set[str]:
    """找出一个源文件里导入的所有 fieldguardian 绝对模块名（相对导入已由 ruff TID252 禁止）。"""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.add(node.module)
    return {name for name in found if name == "fieldguardian" or name.startswith("fieldguardian.")}


def module_name(path: Path) -> str:
    """src/fieldguardian/common/paths.py -> fieldguardian.common.paths"""
    return ".".join(path.relative_to(SRC).with_suffix("").parts)


def all_modules() -> dict[str, set[str]]:
    """{模块名: 它导入的 fieldguardian 模块集合}"""
    return {module_name(p): fg_imports(p) for p in (SRC / "fieldguardian").rglob("*.py")}


def test_common_depends_only_on_itself():
    """基础层只能依赖根包 fieldguardian（读版本号）和基础层自己。"""
    for module, imports in all_modules().items():
        if not module.startswith("fieldguardian.common"):
            continue
        bad = {
            i for i in imports if i != "fieldguardian" and not i.startswith("fieldguardian.common")
        }
        assert not bad, f"{module} 不应依赖 {sorted(bad)}：基础层不许依赖命令行和功能模块"


def test_only_cli_depends_on_cli():
    """命令行是最外层：只有命令行自己（和 __main__）可以导入它。"""
    for module, imports in all_modules().items():
        if module.startswith("fieldguardian.cli") or module == "fieldguardian.__main__":
            continue
        bad = {i for i in imports if i.startswith("fieldguardian.cli")}
        assert not bad, f"{module} 不应依赖命令行 {sorted(bad)}"


def is_feature(module: str) -> bool:
    """是不是功能模块：fieldguardian 下除命令行、基础层、根包和入口之外的子包。"""
    parts = module.split(".")
    return len(parts) >= 2 and parts[1] not in {"cli", "common", "__init__", "__main__"}


def test_features_do_not_depend_on_cli():
    """功能模块在中间层：只能依赖基础层和功能模块，不能依赖命令行。"""
    features = {m: imports for m, imports in all_modules().items() if is_feature(m)}
    assert features, "没有找到任何功能模块：规则可能写错了，这条测试在空转"
    for module, imports in features.items():
        bad = {i for i in imports if i.startswith("fieldguardian.cli")}
        assert not bad, f"功能模块 {module} 不应依赖命令行 {sorted(bad)}"


def data_part(module: str) -> str | None:
    """模块属于数据模块的哪一部分："core"、功能子包名（如 "convert"），或 None。"""
    parts = module.split(".")
    return parts[2] if len(parts) >= 3 and parts[1] == "data" else None


def test_data_core_depends_on_no_subpackage():
    """data.core 只依赖基础层和自己，不依赖任何功能子包。"""
    for module, imports in all_modules().items():
        if data_part(module) != "core":
            continue
        bad = {i for i in imports if data_part(i) not in (None, "core")}
        assert not bad, f"{module} 不应依赖 {sorted(bad)}：core 不能依赖功能子包"


def test_data_subpackages_depend_only_on_core():
    """数据模块的功能子包只依赖 data.core，彼此不互相依赖。"""
    subpackages = set()
    for module, imports in all_modules().items():
        part = data_part(module)
        if part in (None, "core", "__init__"):
            continue
        subpackages.add(part)
        bad = {i for i in imports if data_part(i) not in (None, "core", part)}
        assert not bad, f"{module} 不应依赖 {sorted(bad)}：功能子包只依赖 data.core"
    assert subpackages, "没有找到任何数据功能子包：规则可能写错了，这条测试在空转"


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
