# -*- coding: utf-8 -*-
# 文件：src/steel/frame_source/sources/__init__.py
# 作用：import 这个子包 = import 四个源 = 四个 @register_source 执行 = 四个源登记进注册表。
#       （这个文件要等 image、video、camera 三个文件都写完再填。）

from .camera import CameraSource
from .image import ImageFolderSource, ImageSource
from .video import VideoSource

__all__ = ["CameraSource", "ImageSource", "ImageFolderSource", "VideoSource"]
