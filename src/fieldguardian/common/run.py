"""运行记录（ADR 0010）：一次运行一个目录，run.json 记录身份与结局。

每一次“运行”（数据处理、评测、服务巡检、训练……）都放在 start_run 里执行：

    with start_run("data", dataset="wheat_lesion", config=cfg) as run:
        run.add_input("dataset", "wheat_lesion@3f9a1c2b7e4d")
        report = run.path("report.json")
        run.summary["samples"] = 1200

目录结构：runs/<数据集>/<阶段>/<运行编号>/，不属于任何数据集的运行放在 runs/_workspace/ 下。
"""

from __future__ import annotations

import contextvars
import hashlib
import logging
import platform
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from fieldguardian import __version__
from fieldguardian.common.fileio import write_json, write_yaml
from fieldguardian.common.logs import add_file_handler, remove_handler
from fieldguardian.common.naming import check_name, new_run_id
from fieldguardian.common.paths import NO_DATASET, get_workspace, run_dir

logger = logging.getLogger(__name__)

RUN_FILE = "run.json"
LOG_FILE = "run.log"
CONFIG_FILE = "config.yaml"

_current: contextvars.ContextVar[Run | None] = contextvars.ContextVar(
    "fg_current_run", default=None
)


@dataclass
class Run:
    """一次运行。由 start_run 创建，不要自己构造。"""

    stage: str
    dataset: str | None
    run_id: str
    dir: Path
    info: dict[str, Any]
    summary: dict[str, Any] = field(default_factory=dict)
    _on_close: list[Callable[[Run], None]] = field(default_factory=list, repr=False)
    _outcome_status: str | None = field(default=None, repr=False)
    _outcome_error: dict[str, str] | None = field(default=None, repr=False)

    def mark_failed(self, message: str, *, error_type: str = "BusinessCheckFailed") -> None:
        """标记本次运行的业务验收未通过（区分于程序崩溃，使 run.json 与 fg runs 准确展示失败状态）。"""
        self._outcome_status = "failed"
        self._outcome_error = {"type": error_type, "message": message}

    @property
    def ref(self) -> str:
        """运行的引用：数据集/阶段/运行编号，例如 "_workspace/init/20261228-101500-a7c1"。"""
        return f"{self.dataset or NO_DATASET}/{self.stage}/{self.run_id}"

    def path(self, *parts: str) -> Path:
        """运行目录里某个产物的路径，父目录会自动创建。"""
        target = self.dir.joinpath(*parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        return target

    def add_input(self, name: str, ref: str) -> None:
        """记录这次运行用到的输入（另一次运行的引用、数据集版本等），立即写进 run.json。"""
        self.info["inputs"][name] = ref
        self._save()

    def on_close(self, callback: Callable[[Run], None]) -> None:
        """登记一个在运行结束时调用的回调。同一个回调重复登记只算一次。"""
        if callback not in self._on_close:
            self._on_close.append(callback)

    def _save(self) -> None:
        write_json(self.dir / RUN_FILE, self.info)


def current_run() -> Run | None:
    """返回当前正在进行的运行；不在任何运行之中时返回 None。"""
    return _current.get()


@contextmanager
def start_run(
    stage: str,
    *,
    dataset: str | None = None,
    config: dict[str, Any] | None = None,
    command: str | None = None,
) -> Iterator[Run]:
    """开始一次运行。

    Args:
        stage: 阶段名，必须符合命名规则。
        dataset: 数据集名，必须符合命名规则；不属于任何数据集时不传。
        config: 实际生效的配置，会写成运行目录里的 config.yaml。
        command: 触发这次运行的命令；不传时取当前进程的命令行。

    Yields:
        Run 对象。

    Raises:
        InvalidNameError: 阶段名或数据集名不合法。
        RuntimeError: 已经在一次运行之中（运行不能嵌套，属于程序缺陷）。
    """
    if _current.get() is not None:
        raise RuntimeError("运行不能嵌套：已经在一次运行之中")
    check_name(stage, "阶段名")
    if dataset is not None:
        check_name(dataset, "数据集名")

    folder, run_id = _create_dir(stage, dataset)
    info: dict[str, Any] = {
        "ref": f"{dataset or NO_DATASET}/{stage}/{run_id}",
        "run_id": run_id,
        "stage": stage,
        "dataset": dataset,
        "command": command or _command_line(),
        "status": "running",
        "started_at": _now(),
        "ended_at": None,
        "duration_s": None,
        "code": _code_version(),
        "env": _environment(),
        "inputs": {},
        "summary": {},
        "error": None,
    }
    run = Run(stage, dataset, run_id, folder, info)
    if config is not None:
        write_yaml(run.path(CONFIG_FILE), config, header="本次运行实际生效的配置（由程序生成）")
    run._save()

    handler = add_file_handler(folder / LOG_FILE)
    token = _current.set(run)
    started = time.perf_counter()
    status, error = "succeeded", None
    logger.info("开始运行 %s", run.ref)
    env_info, code_info = run.info["env"], run.info["code"]
    logger.debug(
        "运行环境：Python %s，%s，fieldguardian %s，代码 %s",
        env_info.get("python"),
        env_info.get("os"),
        env_info.get("fieldguardian"),
        code_info.get("git_commit") or "不在 git 仓库里",
    )
    try:
        yield run
    except KeyboardInterrupt:
        status, error = "interrupted", {"type": "KeyboardInterrupt", "message": "用户中断"}
        raise
    except SystemExit as exc:
        if exc.code not in (0, None):
            status, error = "failed", {"type": "SystemExit", "message": str(exc.code)}
        raise
    except BaseException as exc:
        status, error = "failed", {"type": type(exc).__name__, "message": str(exc)}
        logger.debug("运行失败", exc_info=True)
        raise
    finally:
        if status == "succeeded" and run._outcome_status is not None:
            status = run._outcome_status
            error = run._outcome_error
        for callback in list(run._on_close):
            try:
                callback(run)
            except Exception:
                logger.warning("运行结束时的回调出错", exc_info=True)
        info.update(
            status=status,
            error=error,
            ended_at=_now(),
            duration_s=round(time.perf_counter() - started, 3),
            summary=run.summary,
        )
        run._save()
        logger.info("运行结束 %s：%s", run.ref, status)
        _current.reset(token)
        remove_handler(handler)


def _create_dir(stage: str, dataset: str | None) -> tuple[Path, str]:
    """新建运行目录。万一编号撞了（目录已存在），换一个编号重试。"""
    for _ in range(5):
        run_id = new_run_id()
        folder = run_dir(stage, run_id, dataset)
        try:
            folder.mkdir(parents=True, exist_ok=False)
            return folder, run_id
        except FileExistsError:
            continue
    raise RuntimeError("连续 5 次生成的运行编号都已存在")


def _now() -> str:
    """带时区的当前时间，精确到秒，例如 2026-12-28T10:15:00+08:00。"""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _command_line() -> str:
    """当前进程的命令行，例如 "fg init"。"""
    return " ".join([Path(sys.argv[0]).name, *sys.argv[1:]])


def _code_version() -> dict[str, Any]:
    """代码版本：git 提交号、有没有未提交的改动、uv.lock 的哈希。取不到时为 None。"""
    root = get_workspace()

    def git(*args: str) -> str | None:
        try:
            done = subprocess.run(
                ["git", *args],
                cwd=root,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=5,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        return (done.stdout or "").strip() if done.returncode == 0 else None

    commit = git("rev-parse", "--short", "HEAD")
    status = git("status", "--porcelain")
    lock = root / "uv.lock"
    return {
        "git_commit": commit,
        "dirty": bool(status) if status is not None else None,
        "lock": "sha256:" + hashlib.sha256(lock.read_bytes()).hexdigest()
        if lock.exists()
        else None,
    }


def _environment() -> dict[str, str]:
    """运行环境：Python 版本、操作系统、平台版本。"""
    return {
        "python": platform.python_version(),
        "os": f"{platform.system()}-{platform.release()}",
        "fieldguardian": __version__,
    }
