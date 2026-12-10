# -*- coding: utf-8 -*-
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

from .core import (CAMERA_BACKENDS, CAMERA_CODECS, IMAGE_EXTENSIONS, STREAM_SCHEMES, VIDEO_EXTENSIONS,
                   CameraConfig, CameraIntrinsics, Frame, FrameInfo, FrameSource, ImageConfig, ImageFolderConfig,
                   SourceConfig, SourceOpenError, SourceType, VideoConfig, build_from_config, build_from_string,
                   is_stream_url, list_sources, register_source)
from .factory import create_frame_source
from .sources import CameraSource, ImageFolderSource, ImageSource, VideoSource   # 这一行触发四个内置源登记，不能删
from .wrappers import SourceReadError, ThreadedSource

__all__ = [
    "__version__", "create_frame_source",
    "SourceType", "FrameInfo", "Frame", "CameraIntrinsics",
    "IMAGE_EXTENSIONS", "VIDEO_EXTENSIONS", "STREAM_SCHEMES", "is_stream_url",
    "SourceConfig", "CameraConfig", "VideoConfig", "ImageConfig", "ImageFolderConfig",
    "CAMERA_BACKENDS", "CAMERA_CODECS",
    "FrameSource", "SourceOpenError", "SourceReadError", "ThreadedSource",
    "register_source", "build_from_config", "build_from_string", "list_sources",
    "CameraSource", "ImageSource", "ImageFolderSource", "VideoSource",
]
