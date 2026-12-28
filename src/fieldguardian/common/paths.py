"""工作区定位与路径：全项目唯一知道目录结构的地方（ADR 0005）。

工作区是平台所有文件的根，根目录放一个标记文件 fg-workspace.yaml。定位顺序：

1. 环境变量 FG_HOME：显式指定，用于测试和部署。指向的目录没有标记文件时直接报错，
   不再继续查找，避免“以为在用 A，实际在用 B”。
2. 从本文件所在位置逐级向上，第一个含有标记文件的目录（若为打包后的桌面可执行文件，则检查可执行文件所在目录）。

导入本模块时不查找，第一次调用 get_workspace() 时才查找。这样即使找不到工作区，
``fg --help`` 这类不需要工作区的命令也能正常运行。
"""

import os
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from fieldguardian.common.errors import ConfigError, WorkspaceError
from fieldguardian.common.fileio import atomic_write_text
from fieldguardian.common.naming import check_name

MARKER = "fg-workspace.yaml"  # 标记文件名
ENV_HOME = "FG_HOME"  # 显式指定工作区的环境变量
NO_DATASET = "_workspace"  # 不属于任何数据集的运行放在 runs/_workspace/ 下


@dataclass(frozen=True)
class Area:
    """工作区里的一个区域：一个目录，以及平台对它的规则。

    Attributes:
        name: 相对工作区根目录的路径，用正斜杠分隔，例如 "runs"、".fg"。
        cleanable: 能不能清理。只有能从原始数据和代码重新生成的内容（生成区）才能清理。
        by_dataset: 内部是否按数据集分子目录（<区域>/<数据集>/…），决定 --dataset 能不能清理它。
        note: 用途说明，写给人看。
    """

    name: str
    cleanable: bool
    by_dataset: bool
    note: str


# 区域表（ADR 0012）：工作区里每一个区域都在这里登记一行，初始化和清理都只读这张表。
# 规矩：以后任何阶段需要新的位置存放生成物，先在这里登记，再加进 .gitignore，然后才能写入。
AREAS: dict[str, Area] = {
    "runs": Area("runs", cleanable=True, by_dataset=True, note="运行记录与产物"),
    ".fg": Area(".fg", cleanable=False, by_dataset=False, note="平台元数据：操作历史、回收区"),
    "configs": Area(
        "configs", cleanable=False, by_dataset=False, note="人写的配置：进 git，程序只读"
    ),
    "user_config": Area(
        "user_config",
        cleanable=False,
        by_dataset=False,
        note="本机用户持久化配置（桌面偏好、LLM 模型与密钥）：永不清理、不进 git",
    ),
    "data/raw": Area("data/raw", cleanable=False, by_dataset=True, note="原始数据：只读，永不清理"),
    "data/processed": Area(
        "data/processed", cleanable=True, by_dataset=True, note="数据处理结果：可以重新生成"
    ),
    "artifacts": Area(
        "artifacts",
        cleanable=True,
        by_dataset=False,
        note="评测报告、导出包与演示产物：可以重新生成",
    ),
    "runtime/cache": Area(
        "runtime/cache",
        cleanable=True,
        by_dataset=False,
        note="运行时可重建缓存（YOLO/ONNX 临时缓存）：可以重新生成",
    ),
    "runtime/diagnostics": Area(
        "runtime/diagnostics",
        cleanable=True,
        by_dataset=False,
        note="桌面端诊断压缩包快照：可以重新生成",
    ),
    "runtime/exports": Area(
        "runtime/exports",
        cleanable=True,
        by_dataset=False,
        note="主动学习导出的临时数据集压缩包：可以重新生成",
    ),
}

MARKER_TEMPLATE = """\
# FieldGuardian（农田卫士）工作区标记文件。
# 这个文件所在的目录就是工作区根目录，平台的所有路径都相对它计算。
# 不要删除或移动它；需要换位置时，把整个工作区目录一起移动。
version: 1
"""


# 受保护的条目（ADR 0012）：清理和恢复的第二道防线，与区域表分开维护。
# 即使区域表写错了，这里列出的条目（以及它们的内部和上级目录）也删不到。
PROTECTED = (
    MARKER,
    ".fg",
    "configs",
    "user_config",
    "data/raw",
    "models",
    "seed_data",
    "templates",
    "static",
    "data/farmguard.sqlite3",
    "data/uploads",
    "runtime/desktop_settings.json",
    "runtime/llm_config.json",
)


def find_workspace(start: Path) -> Path | None:
    """从 start 开始逐级向上查找标记文件。

    Args:
        start: 起点，可以是目录，也可以是文件（从它所在的目录开始找）。

    Returns:
        第一个含有标记文件的目录（绝对路径）；一直找到根目录都没有时返回 None。
    """
    start = Path(start).resolve()
    folder = start if start.is_dir() else start.parent
    for candidate in (folder, *folder.parents):
        if (candidate / MARKER).is_file():
            return candidate
    return None


def get_workspace() -> Path:
    """返回工作区根目录（绝对路径）。

    Raises:
        WorkspaceError: FG_HOME 指向的目录没有标记文件，或者从代码位置向上找不到工作区。
    """
    return _locate(os.environ.get(ENV_HOME))


@lru_cache(maxsize=8)
def _locate(home: str | None) -> Path:
    """真正的查找逻辑。按 FG_HOME 的值缓存：测试里换了 FG_HOME，缓存的键也随之改变。"""
    if home:
        root = Path(home).expanduser().resolve()
        if not (root / MARKER).is_file():
            raise WorkspaceError(
                f"环境变量 {ENV_HOME} 指向 {root}，但那里没有 {MARKER}",
                hint=f"先执行 fg init {root} 创建工作区，或把 {ENV_HOME} 改成正确的目录",
            )
        return root
    found = find_workspace(Path(__file__))
    if found is None and getattr(sys, "frozen", False):
        found = find_workspace(Path(sys.executable))
    if found is None:
        raise WorkspaceError(
            f"找不到工作区：从代码所在位置向上没有找到 {MARKER}",
            hint=f"在仓库根目录执行 fg init，或设置环境变量 {ENV_HOME} 指向工作区",
        )
    return found


def clear_cache() -> None:
    """清空查找结果的缓存。创建了新工作区之后、测试切换工作区时调用。"""
    _locate.cache_clear()


def _dir_is_writable(directory: Path) -> bool:
    try:
        directory.mkdir(parents=True, exist_ok=True)
        probe = directory / f".fg_write_probe_{os.getpid()}"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def resolve_resource_root() -> Path:
    """解析只读应用资源根（templates / static / models / datasets / seed_data）。

    - PyInstaller 打包模式：返回 ``sys._MEIPASS``（存在时）或可执行文件目录。
    - 源码/可编辑开发模式：返回仓库根目录。
    """
    if getattr(sys, "frozen", False):
        if hasattr(sys, "_MEIPASS"):
            return Path(sys._MEIPASS).resolve()
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[3]


def resolve_app_workspace(*, frozen: bool | None = None, resource_root: Path | None = None) -> Path:
    """全入口统一的「可写工作区根」解析规则（CLI / Web / Desktop / Agent 共享）。

    优先级（严格递增覆盖，避免隐式串写）：
    1. ``FG_HOME`` 环境变量：显式指定工作区；目录缺少 ``fg-workspace.yaml`` 时直接抛 ``WorkspaceError``。
    2. ``FARMGUARD_DATA_DIR`` 环境变量：兼容旧配置与 Inno Setup 安装包；若末级为 ``data`` 则取其父目录。
    3. 打包桌面模式（``sys.frozen``）：可执行文件目录可写则用之，否则回落到 ``%LOCALAPPDATA%\\FieldGuardian``。
    4. 源码模式：从代码位置向上查找 ``fg-workspace.yaml``；若未找到则回落到只读资源根。
    """
    env_home = (os.environ.get(ENV_HOME) or "").strip()
    if env_home:
        return _locate(env_home)

    env_data = (os.environ.get("FARMGUARD_DATA_DIR") or "").strip()
    if env_data:
        p = Path(env_data).expanduser().resolve()
        return p.parent if p.name.lower() == "data" else p

    is_frozen = getattr(sys, "frozen", False) if frozen is None else bool(frozen)
    if is_frozen:
        exe_dir = Path(sys.executable).resolve().parent
        if _dir_is_writable(exe_dir / "runtime"):
            return exe_dir
        local_app = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        return (local_app / "FieldGuardian").resolve()

    base = resource_root.resolve() if resource_root is not None else Path(__file__).resolve()
    found = find_workspace(base)
    if found is not None:
        return found
    return resource_root.resolve() if resource_root is not None else resolve_resource_root()


def resolve_data_dir(work_root: Path | None = None) -> Path:
    """解析业务数据目录（SQLite / uploads / drone_return）。

    若设置了 ``FG_HOME``，始终以 ``<FG_HOME>/data`` 为准；
    否则若设置了 ``FARMGUARD_DATA_DIR``，直接使用其指向的目录；
    其他情况使用 ``<work_root>/data``。
    """
    env_home = (os.environ.get(ENV_HOME) or "").strip()
    if env_home:
        return _locate(env_home) / "data"
    env_data = (os.environ.get("FARMGUARD_DATA_DIR") or "").strip()
    if env_data:
        return Path(env_data).expanduser().resolve()
    root = Path(work_root).resolve() if work_root is not None else resolve_app_workspace()
    return root / "data"


def user_config_dir(root: Path | None = None) -> Path:
    """持久用户配置目录：<工作区>/user_config（永不清理、不进 git）。"""
    base = Path(root).resolve() if root is not None else resolve_app_workspace()
    return base / "user_config"


def runtime_cache_dir(root: Path | None = None) -> Path:
    """可清理运行时缓存目录：<工作区>/runtime/cache。"""
    base = Path(root).resolve() if root is not None else resolve_app_workspace()
    return base / "runtime" / "cache"


def area_dir(name: str) -> Path:
    """一个已登记区域的目录：<工作区>/<区域路径>。

    Args:
        name: 区域名，必须是 AREAS 里的键，例如 "runs"。

    Raises:
        ValueError: 区域没有登记。这是程序缺陷：新位置要先登记再使用，不能自己拼目录。
    """
    if name not in AREAS:
        raise ValueError(f"区域 {name!r} 没有在 paths.AREAS 中登记，已登记的有：{', '.join(AREAS)}")
    return get_workspace() / AREAS[name].name


def runs_dir() -> Path:
    """运行记录的根目录：<工作区>/runs。"""
    return area_dir("runs")


def trash_dir() -> Path:
    """回收区：<工作区>/.fg/trash。每次清理在这里建一个以编号命名的子目录。"""
    return area_dir(".fg") / "trash"


def history_file() -> Path:
    """操作历史：<工作区>/.fg/history.jsonl。清理、恢复、清空各追加一行。"""
    return area_dir(".fg") / "history.jsonl"


def dataset_config_path(name: str) -> Path:
    """数据集配置文件：<工作区>/configs/datasets/<名称>.yaml。

    Raises:
        InvalidNameError: 数据集名不合法。
    """
    check_name(name, "数据集名")
    return area_dir("configs") / "datasets" / f"{name}.yaml"


def processed_dir(name: str) -> Path:
    """一个数据集的处理结果目录：<工作区>/data/processed/<名称>。

    Raises:
        InvalidNameError: 数据集名不合法。
    """
    check_name(name, "数据集名")
    return area_dir("data/processed") / name


def raw_source_dir(rel: str) -> Path:
    """原始数据目录：<工作区>/data/raw/<rel>。rel 来自数据集配置的 source.dir。

    Args:
        rel: 相对 data/raw/ 的路径，用正斜杠分隔，例如 "wheat_lesion" 或 "wheat_lesion/voc"。

    Raises:
        ConfigError: rel 为空、是绝对路径，或者用 .. 跳出了 data/raw/。
    """
    parts = rel.replace("\\", "/").split("/") if isinstance(rel, str) else []
    if not rel or rel.startswith("/") or ":" in rel or any(p in ("", ".", "..") for p in parts):
        raise ConfigError(
            f"原始数据目录“{rel}”不合法：必须是 data/raw/ 下的相对路径",
            hint="写成 wheat_lesion 或 wheat_lesion/voc 这样的形式，不要以 / 开头，也不要用 ..",
        )
    return area_dir("data/raw").joinpath(*parts)


def run_dir(stage: str, run_id: str, dataset: str | None = None) -> Path:
    """一次运行的目录：<工作区>/runs/<数据集>/<阶段>/<运行编号>。

    Args:
        stage: 阶段名，例如 "data"。
        run_id: 运行编号。
        dataset: 数据集名；不属于任何数据集时不传，放在 _workspace 下。

    Raises:
        InvalidNameError: 阶段名或数据集名不合法。
    """
    check_name(stage, "阶段名")
    if dataset is not None:
        check_name(dataset, "数据集名")
    return runs_dir() / (dataset or NO_DATASET) / stage / run_id


def init_workspace(root: Path | None = None) -> tuple[Path, list[str]]:
    """在 root 创建或补齐工作区：标记文件，加上区域表里登记的每一个区域。已经存在的东西一律不修改。

    Args:
        root: 工作区根目录。不传时依次使用环境变量 FG_HOME、当前目录。

    Returns:
        (工作区根目录的绝对路径, 本次新建的条目列表)。
    """
    if root is None:
        root = Path(os.environ.get(ENV_HOME) or Path.cwd())
    root = Path(root).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    created: list[str] = []
    marker = root / MARKER
    if not marker.exists():
        atomic_write_text(marker, MARKER_TEMPLATE)
        created.append(MARKER)
    for area in AREAS.values():
        folder = root / area.name
        if not folder.exists():
            folder.mkdir(parents=True)
            created.append(f"{area.name}/")
    clear_cache()
    return root, created


def is_active_workspace(root: Path) -> bool:
    """root 是不是 get_workspace() 当前会找到的那个工作区。"""
    try:
        return get_workspace() == Path(root).resolve()
    except WorkspaceError:
        return False


def protected_reason(path: Path) -> str | None:
    """说明 path 为什么受保护；不受保护时返回 None。

    判断的是 path 本身所在的位置：如果它是软链接，不跟随到链接指向的地方。
    下面任意一条成立就受保护：

    1. 是工作区根目录；
    2. 不在工作区里面；
    3. 是 PROTECTED 里的条目、在它里面，或者是它的上级目录；
    4. 是 .git 目录或在它里面，或者直接包含 .git（那是一个代码仓库）。
    """
    root = get_workspace()
    target = _location(path)
    if target == root:
        return "是工作区根目录"
    if root not in target.parents:
        return "不在工作区里面"
    for item in PROTECTED:
        guarded = root / item
        if target == guarded or guarded in target.parents:
            return f"是受保护的 {item}，或在它里面"
        if target in guarded.parents:
            return f"包含受保护的 {item}"
    if ".git" in target.relative_to(root).parts or (target / ".git").exists(follow_symlinks=False):
        return "属于代码仓库（.git）"
    return None


def is_protected(path: Path) -> bool:
    """path 是否受保护。规则见 protected_reason。"""
    return protected_reason(path) is not None


def _norm_lexical(absolute: Path) -> Path:
    """仅按词法折叠 . 与 ..，不解析任何软链接（等效于 os.path.normpath 的纯 pathlib 实现）。"""
    parts: list[str] = []
    anchor = absolute.anchor
    for part in absolute.parts[1:] if anchor else absolute.parts:
        if part in ("", "."):
            continue
        if part == "..":
            if parts:
                parts.pop()
        else:
            parts.append(part)
    return Path(anchor, *parts) if anchor else Path(*parts)


def _location(path: Path) -> Path:
    """path 本身所在的绝对位置：规范化 . 和 ..，解析上级目录里的软链接，但不解析最后一级。"""
    absolute = _norm_lexical(Path(path).absolute())
    if absolute.parent == absolute:
        return absolute
    return absolute.parent.resolve() / absolute.name
