# 文件：src/steel/frame_source/core/__init__.py
# 作用：core 子包的门面：把类型、配置、协议、注册表从这里统一导出。
#       （这个文件要等 core 里四个文件都写完才填，否则 import 会找不到还没写的文件。）

# 从同一个子包的四个文件里把常用的名字取出来，放在 core 这一层：
# 别处写 from .core import Frame 就行，不用记它具体在 types.py 还是 base.py 里
from fieldguardian.app.frame_source.core.base import FrameSource, SourceOpenError
from fieldguardian.app.frame_source.core.config import (
    CAMERA_BACKENDS,
    CAMERA_CODECS,
    CameraConfig,
    ImageConfig,
    ImageFolderConfig,
    SourceConfig,
    VideoConfig,
)
from fieldguardian.app.frame_source.core.registry import (
    build_from_config,
    build_from_string,
    list_sources,
    register_source,
)
from fieldguardian.app.frame_source.core.types import (
    IMAGE_EXTENSIONS,
    STREAM_SCHEMES,
    VIDEO_EXTENSIONS,
    CameraIntrinsics,
    Frame,
    FrameInfo,
    SourceType,
    is_stream_url,
)

# __all__：声明“这个包对外公开哪些名字”；from .core import * 时只导入这些
__all__ = [
    "CAMERA_BACKENDS",
    "CAMERA_CODECS",
    "IMAGE_EXTENSIONS",
    "STREAM_SCHEMES",
    "VIDEO_EXTENSIONS",
    "CameraConfig",
    "CameraIntrinsics",
    "Frame",
    "FrameInfo",
    "FrameSource",
    "ImageConfig",
    "ImageFolderConfig",
    "SourceConfig",
    "SourceOpenError",
    "SourceType",
    "VideoConfig",
    "build_from_config",
    "build_from_string",
    "is_stream_url",
    "list_sources",
    "register_source",
]
