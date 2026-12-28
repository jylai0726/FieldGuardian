# 文件：src/steel/frame_source/__init__.py
# 作用：frame_source 的门面。别人只需要：
#
#     from steel.frame_source import create_frame_source
#     with create_frame_source("0") as source:     # "0" / "a.mp4" / "rtsp://…" / "a.bmp" / "某文件夹"
#         for frame in source:
#             frame.image                          # BGR 的 numpy 图
#
# 本模块不 import 宿主项目（steel 的其他部分）里的任何东西，整个文件夹可以拷到别的项目直接用。
# 原设计：雨霓同学 / Matri（ODPlatform frame_source）；本版为课程修订版 0.4.0。

__version__ = "0.4.0"

from fieldguardian.app.frame_source.core import (
    CAMERA_BACKENDS,
    CAMERA_CODECS,
    IMAGE_EXTENSIONS,
    STREAM_SCHEMES,
    VIDEO_EXTENSIONS,
    CameraConfig,
    CameraIntrinsics,
    Frame,
    FrameInfo,
    FrameSource,
    ImageConfig,
    ImageFolderConfig,
    SourceConfig,
    SourceOpenError,
    SourceType,
    VideoConfig,
    build_from_config,
    build_from_string,
    is_stream_url,
    list_sources,
    register_source,
)
from fieldguardian.app.frame_source.factory import create_frame_source
from fieldguardian.app.frame_source.sources import (
    CameraSource,
    ImageFolderSource,
    ImageSource,
    VideoSource,
)  # 这一行触发四个内置源登记，不能删
from fieldguardian.app.frame_source.wrappers import SourceReadError, ThreadedSource

__all__ = [
    "CAMERA_BACKENDS",
    "CAMERA_CODECS",
    "IMAGE_EXTENSIONS",
    "STREAM_SCHEMES",
    "VIDEO_EXTENSIONS",
    "CameraConfig",
    "CameraIntrinsics",
    "CameraSource",
    "Frame",
    "FrameInfo",
    "FrameSource",
    "ImageConfig",
    "ImageFolderConfig",
    "ImageFolderSource",
    "ImageSource",
    "SourceConfig",
    "SourceOpenError",
    "SourceReadError",
    "SourceType",
    "ThreadedSource",
    "VideoConfig",
    "VideoSource",
    "__version__",
    "build_from_config",
    "build_from_string",
    "create_frame_source",
    "is_stream_url",
    "list_sources",
    "register_source",
]
