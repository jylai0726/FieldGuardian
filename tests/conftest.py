from pathlib import Path
from uuid import uuid4

import pytest


@pytest.fixture
def tmp_path():
    # 用普通目录继承工作区权限，避免 Windows 受限运行器中 mkdtemp(0700) 的 ACL 冲突。
    path = Path(__file__).resolve().parents[1] / "artifacts" / "test-runs" / uuid4().hex
    path.mkdir(parents=True)
    return path
