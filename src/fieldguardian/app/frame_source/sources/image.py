# 文件：src/steel/frame_source/sources/image.py
# 作用：两种图片源。
#   ImageSource       单张图片：只产出一帧
#   ImageFolderSource 图片文件夹：按“自然顺序”逐张产出，坏图跳过
#
# 两者都登记了字符串规则（文件路径能“自证身份”）：
#   以图片扩展名结尾的字符串 → 单张图片；已存在的文件夹 → 图片文件夹

from __future__ import annotations

import logging
import re
from pathlib import Path

import cv2
import numpy as np

from fieldguardian.app.frame_source.core.base import FrameSource, SourceOpenError
from fieldguardian.app.frame_source.core.config import ImageConfig, ImageFolderConfig
from fieldguardian.app.frame_source.core.registry import register_source
from fieldguardian.app.frame_source.core.types import (
    IMAGE_EXTENSIONS,
    Frame,
    FrameInfo,
    SourceType,
    is_stream_url,
)

logger = logging.getLogger(__name__)


def imread(path) -> np.ndarray | None:
    """读一张图，返回 BGR 数组；读不出返回 None。

    不直接用 cv2.imread：它在 Windows 上遇到中文路径会悄悄返回 None。
    先用 numpy 把文件按字节读进来，再交给 cv2.imdecode 解码，就没有这个问题。
    """
    try:
        data = np.fromfile(str(path), dtype=np.uint8)  # 把整个文件按字节读进来（一个一维数组）
    except OSError:  # 文件不存在、没权限……
        return None
    if data.size == 0:  # 空文件
        return None
    return cv2.imdecode(data, cv2.IMREAD_COLOR)  # IMREAD_COLOR：灰度图也统一成 3 通道 BGR


def natural_key(path: Path) -> list:
    """自然排序的“钥匙”：把文件名里的数字当数字比。

    普通排序：Cr_1, Cr_10, Cr_2   （按字符比较，"1" < "2"，所以 10 排在 2 前面）
    自然排序：Cr_1, Cr_2, Cr_10   （人期望的顺序；对“视频抽出来的帧”尤其重要）
    """
    # re.split(r"(\d+)", "Cr_10.bmp") → ["Cr_", "10", ".bmp"]：把数字段单独切出来；
    # 数字段转成 int 比大小，其余转小写比大小。Python 比较列表时逐个元素比
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", path.name)]


@register_source(
    ImageConfig,
    # 不是网址、并且以图片扩展名结尾 → 归单张图片
    str_matcher=lambda s: (not is_stream_url(s)) and Path(s).suffix.lower() in IMAGE_EXTENSIONS,
    str_to_config=lambda s: ImageConfig(path=s),
)
class ImageSource(FrameSource):
    """单张图片。读一次就结束。"""

    def _open(self) -> None:
        self._image = imread(self.config.path)  # 打开时就把图读进来
        if self._image is None:
            raise SourceOpenError(f"无法解码图片（文件损坏或格式不支持）: {self.config.path}")
        self._done = False  # 还没交出过这一帧

    def _read(self) -> Frame | None:
        if self._done:  # 已经交出过了：单张图只有一帧
            return None
        self._done = True
        h, w = self._image.shape[:2]
        info = FrameInfo(
            width=w,
            height=h,
            source_type=SourceType.IMAGE,
            source=self.identity,
            frame_index=0,
            total_frames=1,
            filename=Path(self.config.path).name,
        )
        return Frame(image=self._image, info=info)

    def _close(self) -> None:
        self._image = None  # 丢掉图片引用，内存可以回收

    def get_source_type(self) -> str:
        return SourceType.IMAGE


@register_source(
    ImageFolderConfig,
    str_matcher=lambda s: Path(s).is_dir(),  # 已存在的文件夹 → 归文件夹源
    str_to_config=lambda s: ImageFolderConfig(path=s),
)
class ImageFolderSource(FrameSource):
    """图片文件夹。按自然顺序逐张产出；读不出的坏图跳过并警告。"""

    def _open(self) -> None:
        folder = Path(self.config.path)
        # iterdir()：只列这一层（不进子文件夹）；只留扩展名是图片的文件；按自然顺序排
        self._files = sorted(
            (p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS),
            key=natural_key,
        )
        if not self._files:
            raise SourceOpenError(
                f"文件夹里没有图片: {folder}（支持的扩展名: {sorted(IMAGE_EXTENSIONS)}；"
                f"子文件夹里的图片不会被读取）"
            )
        self._pos = 0  # 下一张要读的下标
        logger.info(f"文件夹共 {len(self._files)} 张图片: {folder}")

    def _read(self) -> Frame | None:
        # 用 while 而不是 if：遇到坏图就跳过，接着读下一张，直到读到一张好图或者读完
        while self._pos < len(self._files):
            idx = self._pos  # 这张图在列表里的下标，就是它的帧号
            path = self._files[idx]
            self._pos += 1  # 先挪到下一张，坏图 continue 时也不会原地打转
            img = imread(path)
            if img is None:
                logger.warning(f"跳过无法读取的图片: {path}")
                continue
            h, w = img.shape[:2]
            info = FrameInfo(
                width=w,
                height=h,
                source_type=SourceType.IMAGE_FOLDER,
                source=self.identity,
                frame_index=idx,
                total_frames=len(self._files),
                filename=path.name,
            )
            return Frame(image=img, info=info)
        return None  # 整个列表读完了

    def _skip(self, n: int) -> bool:
        self._pos += n  # 文件夹跳帧：改一下下标就行，不用真的读图
        return self._pos < len(self._files)

    def _close(self) -> None:
        self._files = []  # 清空文件列表；下次 open 会重新列

    def get_source_type(self) -> str:
        return SourceType.IMAGE_FOLDER

    @property
    def seekable(self) -> bool:
        return True

    def _seek(self, frame: int | None, time_sec: float | None) -> bool:
        if frame is None or not 0 <= frame < len(self._files):
            logger.warning(f"文件夹只支持按下标 seek(frame=N)，且 0 ≤ N < {len(self._files)}")
            return False
        self._pos = frame
        return True
