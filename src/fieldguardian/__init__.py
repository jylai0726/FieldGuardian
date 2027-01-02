"""FieldGuardian（农田卫士）根包：唯一对外暴露平台版本号。"""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("fieldguardian")
except PackageNotFoundError:  # 未安装直接导入源码时的兜底
    __version__ = "4.10.0"

__all__ = ["__version__"]
