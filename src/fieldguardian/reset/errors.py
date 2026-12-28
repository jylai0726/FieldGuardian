"""清理模块里属于整个模块的错误类型。

都继承 FgError：命令行统一显示“错误：……”“提示：……”，退出码 1（ADR 0004）。
"""

from fieldguardian.common.errors import FgError


class ProtectedPathError(FgError):
    """清理或恢复的范围里出现了受保护的路径，操作被拒绝。"""


class TrashError(FgError):
    """操作回收区的过程中出错，比如文件正被别的程序占用、没有权限。"""
