# 文件：src/steel/frame_source/sources/camera.py
# 作用：摄像头源。登记了字符串规则：纯数字（"0"、"1"）= 默认的彩色摄像头。
#
# 摄像头参数的三条“撞墙经验”（来自原作者的实测）：
#   ① 想要高帧率，必须先把编码设成 MJPG（未压缩的 YUYV 带宽不够）；
#   ② cap.set() 只是“请求”，要真正 read 一帧，驱动才会协商生效；所以打开时先读一帧扔掉；
#   ③ 设置顺序：编码 → 分辨率 → 帧率。Windows 的 MSMF 后端顺序错了高帧率会失效。
#
# 和视频源的区别：
#   - 摄像头是实时的，没有“跳帧”（想降频请在消费端丢帧），不能 seek，没有总帧数；
#   - 偶尔丢一帧很常见（USB 抖动），连续失败 max_read_failures 次才认为摄像头断了。
#
# 深度、红外相机同样是编号 0、1……但它们不走字符串规则，必须传各自的配置对象——
# 这正是“配置类型做派发”的意义（见 core/registry.py 开头的说明）。

from __future__ import annotations

import logging
import os
import time

import cv2

from fieldguardian.app.frame_source.core.base import FrameSource, SourceOpenError
from fieldguardian.app.frame_source.core.config import CameraConfig
from fieldguardian.app.frame_source.core.registry import register_source
from fieldguardian.app.frame_source.core.types import Frame, FrameInfo, SourceType

logger = logging.getLogger(__name__)

# 配置里写的后端名 → OpenCV 的常量
_BACKENDS = {
    "auto": cv2.CAP_ANY,
    "msmf": cv2.CAP_MSMF,
    "dshow": cv2.CAP_DSHOW,
    "v4l2": cv2.CAP_V4L2,
}


@register_source(
    CameraConfig,
    str_matcher=lambda s: s.isascii() and s.isdigit(),  # 只认 0-9 组成的字符串（排除全角数字等）
    str_to_config=lambda s: CameraConfig(camera_id=int(s)),
)
class CameraSource(FrameSource):
    def _open(self) -> None:
        cfg: CameraConfig = self.config  # 类型标注：告诉读者（和 PyCharm）这里是摄像头配置
        if os.name == "nt" and cfg.backend in ("msmf", "auto"):
            # Windows MSMF 后端默认开启硬件转换，会让打开摄像头慢十几秒并拖慢高帧率协商。
            # 注意：这是进程级的环境变量，会影响本进程里之后打开的所有 MSMF 摄像头。
            os.environ.setdefault("OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS", "0")

        # VideoCapture(编号, 后端)：打开第几个摄像头，用哪种系统接口
        self._cap = cv2.VideoCapture(cfg.camera_id, _BACKENDS[cfg.backend])
        if not self._cap.isOpened():
            self._cap.release()
            raise SourceOpenError(
                f"打不开摄像头 {cfg.camera_id}（backend={cfg.backend}）："
                f"检查编号是否正确、是否被其他软件（会议、相机 App）占用"
            )

        # 低延迟缓冲：尽量只保留 1 帧驱动缓存，避免高帧率下画面堆积延迟
        self._cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

        # 撞墙 ①③：编码 → 分辨率 → 帧率
        # FOURCC：四个字母表示的编码，*cfg.codec 把 "MJPG" 拆成 "M","J","P","G" 四个参数
        self._cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*cfg.codec))
        self._cap.set(cv2.CAP_PROP_FRAME_WIDTH, cfg.width)
        self._cap.set(cv2.CAP_PROP_FRAME_HEIGHT, cfg.height)
        self._cap.set(cv2.CAP_PROP_FPS, cfg.fps)

        # 撞墙 ②：读一帧，触发驱动协商
        ok, _ = self._cap.read()  # 这一帧不要（用 _ 接住），只为触发协商
        if not ok:
            self._cap.release()
            raise SourceOpenError(
                f"摄像头 {cfg.camera_id} 打开了但读不到画面（换个 backend 试试，如 dshow 或 msmf）"
            )

        # 读回“协商后”的值，和请求不一致就提醒
        w = int(self._cap.get(cv2.CAP_PROP_FRAME_WIDTH))  # get：读回驱动实际采用的值
        h = int(self._cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        reported_fps = self._cap.get(cv2.CAP_PROP_FPS)
        fourcc_int = int(self._cap.get(cv2.CAP_PROP_FOURCC) or 0)
        actual_codec = (
            "".join(chr((fourcc_int >> (8 * i)) & 0xFF) for i in range(4)).strip()
            if fourcc_int > 0
            else cfg.codec
        )
        self._actual_codec = actual_codec or cfg.codec
        if (w, h) != (cfg.width, cfg.height):
            logger.warning(f"分辨率：请求 {cfg.width}x{cfg.height}，实际 {w}x{h}")
        if reported_fps and reported_fps > 0 and reported_fps < cfg.fps * 0.8:
            logger.warning(
                f"帧率：请求 {cfg.fps} FPS，驱动协商 {reported_fps:.1f} FPS（codec={self._actual_codec}，backend={cfg.backend}）"
            )
        # 注意：这是“驱动报告的”帧率，不一定是真实帧率；真实帧率请在消费端测（比如 FPSMeter）
        self._fps = float(reported_fps) if reported_fps and reported_fps > 0 else None
        logger.info(
            f"摄像头 {cfg.camera_id} 就绪：{w}x{h} @ {self._fps} FPS（codec={self._actual_codec}，backend={cfg.backend}）"
        )

        self._index = 0  # 帧号从 0 开始（重新打开会重新从 0 数）
        self._t0 = time.perf_counter()  # 时间戳从打开时算起

    def _read(self) -> Frame | None:
        ok, img = self._cap.read()
        failures = 0
        while not ok and failures < self.config.max_read_failures:  # 偶尔丢帧：重试
            failures += 1
            time.sleep(0.01)  # 等 10 毫秒再试，给驱动一点恢复时间
            ok, img = self._cap.read()
        if not ok:
            logger.error(
                f"摄像头 {self.config.camera_id} 连续 {failures} 次读不到画面，结束（是不是被拔掉了？）"
            )
            return None
        if failures:  # 重试后读到了：只在 DEBUG 级别记一笔，平时不刷屏
            logger.debug(f"摄像头丢了 {failures} 帧后恢复")

        idx = self._index
        self._index += 1
        h, w = img.shape[:2]
        info = FrameInfo(
            width=w,
            height=h,
            source_type=SourceType.CAMERA,
            source=self.identity,
            frame_index=idx,
            total_frames=None,
            timestamp=time.perf_counter() - self._t0,
            fps=self._fps,
            filename=None,
        )
        return Frame(image=img, info=info)

    def _close(self) -> None:
        self._cap.release()  # 释放摄像头：不释放的话，别的程序就用不了它

    def get_source_type(self) -> str:
        return SourceType.CAMERA

    def set_stride(self, stride: int) -> None:
        # 实时源跳帧没有意义（下一帧本来就是“现在”的画面）。不报错，只提醒，步长保持 1。
        if stride != 1:
            logger.warning("摄像头不支持 stride；想降低处理频率，请在循环里自己隔几帧处理一次")
