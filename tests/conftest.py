"""全局测试夹具：Windows 安全临时目录 + ODPlatform 隔离工作区夹具。"""

from pathlib import Path
from uuid import uuid4

import pytest

from fieldguardian.common import paths


@pytest.fixture
def tmp_path() -> Path:
    """在工作区 artifacts/test-runs/ 下创建临时目录，避免 Windows 受限环境 ACL 冲突。"""
    path = Path(__file__).resolve().parents[1] / "artifacts" / "test-runs" / uuid4().hex
    path.mkdir(parents=True)
    return path


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """创建一个干净的隔离工作区并通过 FG_HOME 指向它，测试结束后清缓存。"""
    root = tmp_path / "ws"
    paths.init_workspace(root)
    monkeypatch.setenv(paths.ENV_HOME, str(root))
    paths.clear_cache()
    yield root
    paths.clear_cache()
