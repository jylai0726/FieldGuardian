"""Decoupled live drone camera engine built on farmguard.frame_source.

Enterprise real-time pipeline:
- Capture thread (25-30 FPS): reads latest frame via ThreadedSource(drop_old=True),
  renders optional lightweight bounding-box overlay, encodes JPEG ONLY when viewers are connected
  (idle CPU saving), supports local MP4 recording and exponential-backoff auto-reconnect for USB/RTSP.
- Zero-disk-IO async inference thread: passes in-memory OpenCV BGR frames directly to ONNX/PyTorch
  models without writing temporary JPEGs to disk, stabilizes predictions via a sliding-window smoother,
  and supports automatic high-severity snapshot capture with desktop alert callbacks.
- Snapshot bridge: saves clean full-res frames into the active monitoring zone's task.
"""

from __future__ import annotations

import atexit
import contextlib
import io
import json
import logging
import os
import re
import subprocess
import threading
import time
from collections import Counter, deque
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from flask import Blueprint, Response, abort, jsonify, request, send_from_directory
from werkzeug.datastructures import FileStorage

from fieldguardian.app.db import get_db
from fieldguardian.app.frame_source import (
    CameraConfig,
    ImageFolderConfig,
    create_frame_source,
)
from fieldguardian.app.registry import predict_with_registered_model

logger = logging.getLogger("fieldguardian.app.camera")
TZ = timezone(timedelta(hours=8))

SEVERITY_BGR = {
    0: (153, 211, 52),  # emerald
    1: (248, 189, 56),  # sky/cyan
    2: (36, 191, 251),  # amber
    3: (22, 115, 249),  # orange
    4: (94, 63, 244),  # rose/red
}

RECONNECT_BACKOFF_SECONDS = (1.0, 2.0, 4.0, 6.0, 8.0)
_SAFE_MP4 = re.compile(r"^[A-Za-z0-9._-]+\.mp4$")
_WMI_NAME_CACHE: tuple[float, list[str]] = (0.0, [])


def _now_iso():
    return datetime.now(TZ).isoformat(timespec="seconds")


def _windows_camera_friendly_names() -> list[str]:
    """Query Windows PnP camera friendly names (cached for 20s) without third-party COM packages."""
    global _WMI_NAME_CACHE
    if os.name != "nt":
        return []
    now = time.monotonic()
    if now - _WMI_NAME_CACHE[0] < 20.0:
        return list(_WMI_NAME_CACHE[1])
    names: list[str] = []
    try:
        cmd = [
            "powershell",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            "Get-CimInstance Win32_PnPEntity | Where-Object { $_.PNPClass -in @('Camera','Image') -and $_.Status -eq 'OK' } | Select-Object -ExpandProperty Name | ConvertTo-Json -Compress",
        ]
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=2.5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        raw = (proc.stdout or "").strip()
        if raw:
            parsed = json.loads(raw)
            if isinstance(parsed, str):
                names = [parsed.strip()]
            elif isinstance(parsed, list):
                names = [str(item).strip() for item in parsed if str(item).strip()]
    except Exception as exc:
        logger.debug("Windows camera name discovery skipped: %s", exc)
    _WMI_NAME_CACHE = (now, names)
    return list(names)


class PredictionSmoother:
    """Sliding-window majority + EMA smoother to prevent live-stream label & severity flicker."""

    def __init__(self, window_size: int = 5):
        self.window_size = max(1, int(window_size))
        self._history: deque[dict[str, Any]] = deque(maxlen=self.window_size)

    def reset(self) -> None:
        self._history.clear()

    def update(self, raw_result: dict[str, Any]) -> dict[str, Any]:
        if not raw_result or raw_result.get("error"):
            return raw_result
        entry = {
            "primary_label": str(raw_result.get("primary_label") or "健康"),
            "severity_level": int(raw_result.get("severity_level") or 0),
            "lesion_area_ratio": float(raw_result.get("lesion_area_ratio") or 0.0),
            "confidence": float(
                raw_result.get("disease_confidence") or raw_result.get("confidence") or 0.0
            ),
        }
        self._history.append(entry)
        n = len(self._history)
        if n == 1:
            return {**raw_result, "smoothed": False, "smooth_window": 1}

        # Recency-weighted voting for primary label
        label_weights: Counter[str] = Counter()
        for idx, item in enumerate(self._history):
            w = 0.6 + 0.15 * idx
            label_weights[item["primary_label"]] += w * max(0.35, item["confidence"])
        stable_label = label_weights.most_common(1)[0][0]

        # Weighted EMA for area ratio and rounded weighted average for severity level
        weights = [0.6 + 0.15 * idx for idx in range(n)]
        w_sum = sum(weights)
        ema_area = (
            sum(
                w * item["lesion_area_ratio"]
                for w, item in zip(weights, self._history, strict=False)
            )
            / w_sum
        )
        if stable_label == "健康":
            stable_level = 0
            ema_area = 0.0
        else:
            lvl_vals = [
                item["severity_level"]
                for item in self._history
                if item["primary_label"] == stable_label
            ]
            stable_level = (
                round(sum(lvl_vals) / max(len(lvl_vals), 1))
                if lvl_vals
                else entry["severity_level"]
            )

        grade_names = ("健康", "轻度", "中度", "重度", "极重度")
        stable_level = max(0, min(4, stable_level))

        smoothed = dict(raw_result)
        smoothed["raw_primary_label"] = entry["primary_label"]
        smoothed["primary_label"] = stable_label
        smoothed["severity_level"] = stable_level
        smoothed["grade_label"] = grade_names[stable_level]
        smoothed["lesion_area_ratio"] = round(ema_area, 4)
        smoothed["smoothed"] = True
        smoothed["smooth_window"] = n
        return smoothed


class LiveCameraManager:
    def __init__(self, app, save_photo, new_task):
        self.app = app
        self.save_photo = save_photo
        self.new_task = new_task
        self._lock = threading.RLock()
        self._cond = threading.Condition(self._lock)
        self._stream_cond = threading.Condition(self._lock)
        self._stop_event = threading.Event()
        self._capture_thread: threading.Thread | None = None
        self._encode_thread: threading.Thread | None = None
        self._infer_thread: threading.Thread | None = None
        self._source = None
        self._smoother = PredictionSmoother(window_size=5)

        self.running = False
        self.source_spec = "0"
        self.backend = "msmf" if os.name == "nt" else "auto"
        self.width = 1280
        self.height = 720
        self.target_fps = 90
        self.codec = "MJPG"
        self.zone_id = "zone_1"
        self.model_id = "wheat_disease_v2"
        self.infer_enabled = True
        self.overlay_enabled = True
        self.infer_interval = 0.6
        self.auto_capture_severity = 0  # 0=off, 3=L3+, 4=L4
        self._last_auto_capture_ts = 0.0
        self.auto_captured_count = 0

        self.active_task_id: int | None = None
        self.captured_count = 0
        self.error: str | None = None
        self.reconnecting = False
        self.reconnect_attempt = 0

        self._latest_bgr: np.ndarray | None = None
        self._latest_jpeg: bytes | None = None
        self._frame_seq = 0
        self._jpeg_seq = 0
        self._stream_fps = 0.0
        self._preview_fps = 0.0
        self._driver_fps: float | None = None
        self._frame_size = (0, 0)
        self._latest_result: dict | None = None
        self._started_at: str | None = None
        self.max_streams = max(1, int(app.config.get("MAX_MJPEG_CLIENTS", 6)))
        self._active_streams = 0
        self._infer_error_count = 0

        # Local MP4 recorder state
        self._writer: cv2.VideoWriter | None = None
        self._recording_path: Path | None = None
        self._recording_with_overlay = True
        self._recording_frames = 0
        self._recording_started_at: str | None = None

        # Optional desktop alert callback (title, message)
        self._alert_callback: Callable[[str, str], None] | None = None

        atexit.register(self.stop)

    def set_alert_callback(self, callback: Callable[[str, str], None] | None) -> None:
        with self._lock:
            self._alert_callback = callback

    def _emit_alert(self, title: str, message: str) -> None:
        cb = self._alert_callback
        if cb is not None:
            try:
                cb(title, message)
            except Exception as exc:
                logger.debug("Desktop alert callback failed: %s", exc)

    def _recordings_dir(self) -> Path:
        base_root = Path(self.app.config.get("PROJECT_ROOT") or Path(self.app.root_path).parents[2])
        data_dir = Path(self.app.config.get("UPLOAD_DIR", base_root / "data" / "uploads")).parent
        rec_dir = data_dir / "recordings"
        rec_dir.mkdir(parents=True, exist_ok=True)
        return rec_dir

    def _is_reconnectable_source(self) -> bool:
        spec = self.source_spec.lower()
        if spec == "demo:samples":
            return False
        if spec.isascii() and spec.isdigit():
            return True
        return spec.startswith(("rtsp://", "rtmp://", "http://", "https://"))

    def probe_devices(self, max_index=4):
        """Quickly probe available USB cameras with real Windows friendly names when available."""
        devices = []
        active_cam_id = None
        with self._lock:
            if self.running and self.source_spec.isdigit():
                active_cam_id = int(self.source_spec)

        friendly_names = _windows_camera_friendly_names()
        os.environ.setdefault("OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS", "0")
        backend_flag = cv2.CAP_DSHOW if os.name == "nt" else cv2.CAP_ANY

        for idx in range(max_index):
            friendly = friendly_names[idx] if idx < len(friendly_names) else ""
            prefix = f"{friendly} (#{idx})" if friendly else f"外接/本机摄像头 #{idx}"
            if idx == active_cam_id:
                devices.append(
                    {
                        "id": str(idx),
                        "label": f"{prefix}（当前运行中 {self._frame_size[0]}×{self._frame_size[1]}）",
                        "friendly_name": friendly or None,
                        "kind": "camera",
                        "in_use": True,
                    }
                )
                continue
            cap = None
            try:
                cap = cv2.VideoCapture(idx, backend_flag)
                if cap is not None and cap.isOpened():
                    ok, frame = cap.read()
                    if ok and frame is not None:
                        h, w = frame.shape[:2]
                        devices.append(
                            {
                                "id": str(idx),
                                "label": f"{prefix} ({w}×{h})",
                                "friendly_name": friendly or None,
                                "kind": "camera",
                                "in_use": False,
                            }
                        )
            except Exception as exc:
                logger.debug("Camera probe index %s failed: %s", idx, exc)
            finally:
                if cap is not None:
                    cap.release()

        # Built-in demo folder source so users without a camera plugged in can preview real-time inference
        base_root = Path(self.app.config.get("PROJECT_ROOT") or Path(self.app.root_path).parents[2])
        demo_dir = base_root / "training" / "demo"
        if not demo_dir.is_dir():
            demo_dir = base_root / "datasets" / "original"
        if demo_dir.is_dir():
            devices.append(
                {
                    "id": "demo:samples",
                    "label": "内置农田航拍演示源（无摄像头也可预览实时识别）",
                    "kind": "demo",
                    "in_use": self.running and self.source_spec == "demo:samples",
                }
            )
        return devices

    def start(
        self,
        source="0",
        backend="msmf",
        width=1280,
        height=720,
        fps=90,
        codec="MJPG",
        zone_id="zone_1",
        model_id="wheat_disease_v2",
        infer_enabled=True,
        overlay_enabled=True,
        infer_interval=0.6,
        auto_capture_severity=0,
    ):
        self.stop()
        with self._lock:
            self.source_spec = str(source).strip() or "0"
            req_backend = str(backend or ("msmf" if os.name == "nt" else "auto")).strip().lower()
            self.backend = (
                req_backend if req_backend in ("auto", "dshow", "msmf", "v4l2") else "msmf"
            )
            self.width = max(320, min(3840, int(width)))
            self.height = max(240, min(2160, int(height)))
            self.target_fps = max(15, min(240, int(fps or 90)))
            req_codec = str(codec or "MJPG").strip().upper()
            self.codec = req_codec if req_codec in ("MJPG", "YUYV", "H264") else "MJPG"
            self.zone_id = zone_id or "zone_1"
            self.model_id = model_id or "wheat_disease_v2"
            self.infer_enabled = bool(infer_enabled)
            self.overlay_enabled = bool(overlay_enabled)
            self.infer_interval = max(0.25, min(5.0, float(infer_interval)))
            self.auto_capture_severity = max(0, min(4, int(auto_capture_severity or 0)))
            self.active_task_id = None
            self.captured_count = 0
            self.auto_captured_count = 0
            self._last_auto_capture_ts = 0.0
            self.error = None
            self.reconnecting = False
            self.reconnect_attempt = 0
            self._latest_bgr = None
            self._latest_jpeg = None
            self._latest_result = None
            self._smoother.reset()
            self._frame_seq = 0
            self._jpeg_seq = 0
            self._stream_fps = 0.0
            self._preview_fps = 0.0
            self._driver_fps = None
            self._stop_event.clear()

            src = self._build_source()
            try:
                src.open()
            except Exception as exc:
                # Windows high-FPS resilience: if msmf fails to open an older camera, fall back cleanly to dshow
                if (
                    os.name == "nt"
                    and self.source_spec.isascii()
                    and self.source_spec.isdigit()
                    and self.backend == "msmf"
                ):
                    logger.warning(
                        "MSMF open failed for camera %s (%s); falling back to dshow",
                        self.source_spec,
                        exc,
                    )
                    self.backend = "dshow"
                    src = self._build_source()
                    try:
                        src.open()
                    except Exception as fb_exc:
                        self.error = str(fb_exc)
                        raise ValueError(
                            f"无法打开视频源 ({self.source_spec})：{fb_exc}"
                        ) from fb_exc
                else:
                    self.error = str(exc)
                    raise ValueError(f"无法打开视频源 ({self.source_spec})：{exc}") from exc

            inner = getattr(src, "inner", src)
            raw_drv_fps = getattr(inner, "_fps", None)
            self._driver_fps = round(float(raw_drv_fps), 1) if raw_drv_fps else None
            self._source = src
            self.running = True
            self._started_at = _now_iso()
            self._capture_thread = threading.Thread(
                target=self._capture_loop, name="fg-cam-capture", daemon=True
            )
            self._encode_thread = threading.Thread(
                target=self._encode_loop, name="fg-cam-encode", daemon=True
            )
            self._infer_thread = threading.Thread(
                target=self._infer_loop, name="fg-cam-infer", daemon=True
            )
            self._capture_thread.start()
            self._encode_thread.start()
            self._infer_thread.start()
        return self.status()

    def _build_source(self):
        spec = self.source_spec
        if spec == "demo:samples":
            root = Path(self.app.config.get("PROJECT_ROOT") or Path(self.app.root_path).parents[2])
            folder = root / "training" / "demo"
            if not folder.is_dir() or not any(folder.glob("*.jpg")):
                nested = sorted(folder.rglob("*.jpg")) if folder.is_dir() else []
                if nested:
                    folder = nested[0].parent
                else:
                    candidates = sorted((root / "datasets" / "original").rglob("*.jpg"))
                    folder = candidates[0].parent if candidates else root / "data" / "uploads"
            return create_frame_source(ImageFolderConfig(path=str(folder)), threaded=False)
        if spec.isascii() and spec.isdigit():
            cfg = CameraConfig(
                camera_id=int(spec),
                width=self.width,
                height=self.height,
                fps=self.target_fps,
                backend=self.backend,
                codec=self.codec,
            )
            return create_frame_source(cfg, threaded=True)
        return create_frame_source(spec, threaded=True)

    def update_options(
        self,
        *,
        zone_id=None,
        model_id=None,
        infer_enabled=None,
        overlay_enabled=None,
        infer_interval=None,
        auto_capture_severity=None,
    ):
        with self._lock:
            if zone_id is not None:
                if zone_id != self.zone_id:
                    self.active_task_id = None
                self.zone_id = zone_id
            if model_id is not None:
                self.model_id = model_id
                self._latest_result = None
                self._smoother.reset()
            if infer_enabled is not None:
                self.infer_enabled = bool(infer_enabled)
            if overlay_enabled is not None:
                self.overlay_enabled = bool(overlay_enabled)
            if infer_interval is not None:
                self.infer_interval = max(0.25, min(5.0, float(infer_interval)))
            if auto_capture_severity is not None:
                self.auto_capture_severity = max(0, min(4, int(auto_capture_severity)))
        return self.status()

    def start_recording(self, *, with_overlay: bool = True) -> dict[str, Any]:
        with self._lock:
            if not self.running or self._latest_bgr is None:
                raise ValueError("摄像头尚未启动或未获取到首帧，无法开始录像")
            if self._writer is not None:
                return self.recording_status()
            h, w = self._latest_bgr.shape[:2]
            fps = max(8.0, min(120.0, float(self._stream_fps or self.target_fps or 30.0)))
            rec_dir = self._recordings_dir()
            stamp = datetime.now(TZ).strftime("%Y%m%d_%H%M%S")
            out_path = rec_dir / f"rec_{self.zone_id}_{stamp}.mp4"
            fourcc = cv2.VideoWriter_fourcc(*"mp4v")
            writer = cv2.VideoWriter(str(out_path), fourcc, fps, (w, h))
            if not writer.isOpened():
                raise ValueError("初始化本地 MP4 录像编码器失败")
            self._writer = writer
            self._recording_path = out_path
            self._recording_with_overlay = bool(with_overlay)
            self._recording_frames = 0
            self._recording_started_at = _now_iso()
            return self.recording_status()

    def stop_recording(self) -> dict[str, Any]:
        with self._lock:
            writer = self._writer
            rec_path = self._recording_path
            frames = self._recording_frames
            started = self._recording_started_at
            self._writer = None
            self._recording_path = None
            self._recording_frames = 0
            self._recording_started_at = None
        if writer is not None:
            try:
                writer.release()
            except Exception as exc:
                logger.warning("Release video writer failed: %s", exc)
        size_bytes = rec_path.stat().st_size if rec_path and rec_path.is_file() else 0
        return {
            "recording": False,
            "saved_file": rec_path.name if rec_path else None,
            "download_url": f"/api/camera/recordings/{rec_path.name}" if rec_path else None,
            "frames": frames,
            "size_bytes": size_bytes,
            "started_at": started,
        }

    def recording_status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "recording": self._writer is not None,
                "filename": self._recording_path.name if self._recording_path else None,
                "with_overlay": self._recording_with_overlay,
                "frames": self._recording_frames,
                "started_at": self._recording_started_at,
            }

    def list_recordings(self) -> list[dict[str, Any]]:
        rec_dir = self._recordings_dir()
        items = []
        for fp in sorted(rec_dir.glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True)[:20]:
            items.append(
                {
                    "filename": fp.name,
                    "size_bytes": fp.stat().st_size,
                    "modified_at": datetime.fromtimestamp(fp.stat().st_mtime, TZ).isoformat(
                        timespec="seconds"
                    ),
                    "download_url": f"/api/camera/recordings/{fp.name}",
                }
            )
        return items

    def stop(self):
        self._stop_event.set()
        with self._cond:
            self.running = False
            self.reconnecting = False
            self._cond.notify_all()
            self._stream_cond.notify_all()
        for thr in (self._capture_thread, self._encode_thread, self._infer_thread):
            if thr is not None and thr.is_alive() and thr is not threading.current_thread():
                thr.join(timeout=3.0)
        self._capture_thread = None
        self._encode_thread = None
        self._infer_thread = None
        self.stop_recording()
        with self._lock:
            if self._source is not None:
                try:
                    self._source.close()
                except Exception as exc:
                    logger.warning("Closing camera source failed: %s", exc)
                self._source = None
            self._stream_fps = 0.0
            self._preview_fps = 0.0
            self._driver_fps = None

    def _draw_overlay(self, bgr: np.ndarray) -> np.ndarray:
        canvas = bgr.copy()
        h, w = canvas.shape[:2]
        res = self._latest_result
        if res and self.overlay_enabled:
            sev = int(res.get("severity_level", 0))
            color = SEVERITY_BGR.get(sev, (248, 189, 56))
            for idx, det in enumerate(res.get("detections") or []):
                box = det.get("bbox")
                if not box or len(box) != 4:
                    continue
                x1, y1 = int(box[0] * w), int(box[1] * h)
                x2, y2 = int(box[2] * w), int(box[3] * h)
                cv2.rectangle(canvas, (x1, y1), (x2, y2), color, 2)
                tag = f"L{sev} #{idx + 1} {int(float(det.get('confidence', 0)) * 100)}%"
                cv2.rectangle(canvas, (x1, max(0, y1 - 20)), (min(w, x1 + 118), y1), color, -1)
                cv2.putText(
                    canvas,
                    tag,
                    (x1 + 4, max(14, y1 - 5)),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.45,
                    (15, 15, 25),
                    1,
                    cv2.LINE_AA,
                )
        # Subtle viewfinder reticle + ASCII telemetry corner
        cx, cy = w // 2, h // 2
        cv2.line(canvas, (cx - 14, cy), (cx + 14, cy), (220, 240, 255), 1)
        cv2.line(canvas, (cx, cy - 14), (cx, cy + 14), (220, 240, 255), 1)
        rec_flag = " | REC" if self._writer is not None else ""
        hud_text = f"DRONE LIVE | {w}x{h} | {self._stream_fps:.1f} FPS{rec_flag}"
        cv2.rectangle(canvas, (10, 10), (335 if rec_flag else 290, 36), (18, 16, 46), -1)
        cv2.putText(
            canvas,
            hud_text,
            (18, 28),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.52,
            (125, 211, 252) if not rec_flag else (120, 130, 255),
            1,
            cv2.LINE_AA,
        )
        return canvas

    def _render_reconnect_placeholder(self, attempt: int, max_attempts: int) -> bytes | None:
        w = self._frame_size[0] or self.width or 960
        h = self._frame_size[1] or self.height or 540
        canvas = np.full((h, w, 3), (38, 18, 18), dtype=np.uint8)
        msg = f"SIGNAL LOST - RECONNECTING ({attempt}/{max_attempts})..."
        cv2.putText(
            canvas,
            msg,
            (max(20, w // 2 - 220), h // 2),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.72,
            (125, 211, 252),
            2,
            cv2.LINE_AA,
        )
        ok, enc = cv2.imencode(".jpg", canvas, [int(cv2.IMWRITE_JPEG_QUALITY), 72])
        return enc.tobytes() if ok else None

    def _try_reconnect(self) -> bool:
        """Exponential backoff auto-reconnect for USB cameras and RTSP/RTMP streams."""
        total = len(RECONNECT_BACKOFF_SECONDS)
        with self._lock:
            old = self._source
            self._source = None
            self.reconnecting = True
        if old is not None:
            with contextlib.suppress(Exception):
                old.close()

        for idx, delay in enumerate(RECONNECT_BACKOFF_SECONDS, start=1):
            if self._stop_event.is_set():
                return False
            with self._cond:
                self.reconnect_attempt = idx
                self.error = f"图传信号中断，正在自动重连（第 {idx}/{total} 次）…"
                placeholder = self._render_reconnect_placeholder(idx, total)
                if placeholder is not None:
                    self._latest_jpeg = placeholder
                    self._jpeg_seq += 1
                    self._frame_seq += 1
                self._cond.notify_all()
                self._stream_cond.notify_all()
            if self._stop_event.wait(delay):
                return False
            try:
                src = self._build_source()
                src.open()
                with self._cond:
                    self._source = src
                    self.reconnecting = False
                    self.reconnect_attempt = 0
                    self.error = None
                    self._cond.notify_all()
                logger.info("Camera source %s reconnected on attempt %d", self.source_spec, idx)
                return True
            except Exception as exc:
                logger.warning(
                    "Reconnect attempt %d/%d failed for %s: %s", idx, total, self.source_spec, exc
                )
        return False

    def _capture_loop(self):
        """High-FPS non-blocking capture loop: grabs raw frames without waiting on JPEG encode."""
        is_demo = self.source_spec == "demo:samples"
        fps_ticks: deque[float] = deque()
        while not self._stop_event.is_set():
            src = self._source
            if src is None:
                break
            try:
                frame = src.read()
                if frame is None:
                    if is_demo:
                        src.close()
                        src.open()
                        continue
                    if self._is_reconnectable_source() and self._try_reconnect():
                        continue
                    with self._cond:
                        self.error = "视频流已断开或读帧结束"
                        self.running = False
                        self.reconnecting = False
                        self._cond.notify_all()
                        self._stream_cond.notify_all()
                    break
                bgr = frame.image
                if bgr is None or bgr.size == 0:
                    continue
                if is_demo:
                    bgr = cv2.resize(bgr, (960, 540), interpolation=cv2.INTER_AREA)
                now_t = time.perf_counter()
                fps_ticks.append(now_t)
                while len(fps_ticks) > 2 and now_t - fps_ticks[0] > 1.0:
                    fps_ticks.popleft()
                cur_fps = (
                    (len(fps_ticks) - 1) / max(now_t - fps_ticks[0], 0.02)
                    if len(fps_ticks) > 1
                    else 1.0
                )
                if is_demo:
                    cur_fps = min(cur_fps, 15.0)

                # Local MP4 recording hook (only copies/draws when actively recording)
                with self._lock:
                    if self._writer is not None:
                        rec_frame = self._draw_overlay(bgr) if self._recording_with_overlay else bgr
                        self._writer.write(rec_frame)
                        self._recording_frames += 1

                with self._cond:
                    self._latest_bgr = bgr
                    self._frame_seq += 1
                    self._stream_fps = round(cur_fps, 1)
                    self._frame_size = (bgr.shape[1], bgr.shape[0])
                    self._cond.notify_all()
                if is_demo:
                    self._stop_event.wait(1.2)
            except Exception as exc:
                if self._is_reconnectable_source() and self._try_reconnect():
                    continue
                with self._cond:
                    self.error = f"采集异常：{exc}"
                    self.running = False
                    self.reconnecting = False
                    self._cond.notify_all()
                    self._stream_cond.notify_all()
                break

    def _encode_loop(self):
        """Decoupled drop-old MJPEG encoder: encodes only the latest frame when clients watch."""
        last_encoded_seq = -1
        enc_ticks: deque[float] = deque()
        while not self._stop_event.is_set():
            with self._cond:
                while (
                    not self._stop_event.is_set()
                    and self.running
                    and (
                        self._latest_bgr is None
                        or self._frame_seq == last_encoded_seq
                        or (self._active_streams <= 0 and self._latest_jpeg is not None)
                    )
                ):
                    self._cond.wait(timeout=0.5)
                if self._stop_event.is_set() or not self.running:
                    break
                if self._latest_bgr is None or self._frame_seq == last_encoded_seq:
                    continue
                bgr = self._latest_bgr
                seq = self._frame_seq
                high_fps = self.target_fps >= 60 or self._stream_fps >= 50.0

            target_canvas = self._draw_overlay(bgr)
            jpeg_q = 70 if high_fps else 78
            ok, enc = cv2.imencode(".jpg", target_canvas, [int(cv2.IMWRITE_JPEG_QUALITY), jpeg_q])
            if not ok:
                last_encoded_seq = seq
                continue

            now_t = time.perf_counter()
            enc_ticks.append(now_t)
            while len(enc_ticks) > 2 and now_t - enc_ticks[0] > 1.0:
                enc_ticks.popleft()
            p_fps = (
                (len(enc_ticks) - 1) / max(now_t - enc_ticks[0], 0.02)
                if len(enc_ticks) > 1
                else 1.0
            )
            last_encoded_seq = seq
            with self._stream_cond:
                self._latest_jpeg = enc.tobytes()
                self._jpeg_seq += 1
                self._preview_fps = round(p_fps, 1)
                self._stream_cond.notify_all()

    def _infer_loop(self):
        """Zero-disk-IO in-memory inference loop with sliding-window smoothing & high-severity auto-capture."""
        last_seq = -1

        while not self._stop_event.is_set():
            self._stop_event.wait(self.infer_interval)
            if self._stop_event.is_set():
                break
            with self._lock:
                if (
                    not self.running
                    or self.reconnecting
                    or not self.infer_enabled
                    or self._latest_bgr is None
                ):
                    continue
                if self._frame_seq == last_seq:
                    continue
                frame_copy = self._latest_bgr.copy()
                last_seq = self._frame_seq
                model_id = self.model_id
                zone_id = self.zone_id
                auto_sev = self.auto_capture_severity

            try:
                with self.app.app_context():
                    db = get_db()
                    zone = db.execute(
                        "SELECT crop, name FROM sensor_zones WHERE id=?", (zone_id,)
                    ).fetchone()
                    crop_hint = zone["crop"] if zone else None
                    zone_name = zone["name"] if zone else zone_id
                    # Pass in-memory BGR ndarray directly: ZERO disk write/read!
                    raw_res = predict_with_registered_model(
                        db,
                        model_id,
                        frame_copy,
                        crop_hint=crop_hint,
                        fallback_adapter=self.app.config.get("MODEL_ADAPTER"),
                    )
                    res = self._smoother.update(raw_res)
                    res["analyzed_at"] = _now_iso()
                    res["zero_copy_memory"] = True
                    with self._lock:
                        self._latest_result = res

                    # Optional high-severity auto-capture with 30s cooldown
                    sev_lv = int(res.get("severity_level") or 0)
                    now_m = time.monotonic()
                    if (
                        auto_sev > 0
                        and sev_lv >= auto_sev
                        and (now_m - self._last_auto_capture_ts) >= 30.0
                    ):
                        self._last_auto_capture_ts = now_m
                        try:
                            cap_info = self.capture_snapshot(
                                zone_id=zone_id, note=f"高危自动抓拍 L{sev_lv}"
                            )
                            with self._lock:
                                self.auto_captured_count += 1
                            label = res.get("primary_label", "病害")
                            self._emit_alert(
                                f"高危病害告警（{res.get('grade_label', f'L{sev_lv}')}）",
                                f"{zone_name} 检出 {label}，已自动抓拍入库任务 #{cap_info['task_id']}",
                            )
                        except Exception as cap_exc:
                            logger.warning("Auto-capture snapshot failed: %s", cap_exc)
            except Exception as exc:
                logger.warning("Live camera async inference failed [model=%s]: %s", model_id, exc)
                with self._lock:
                    self._infer_error_count += 1
                    self._latest_result = {
                        "error": str(exc),
                        "analyzed_at": _now_iso(),
                        "model_id": model_id,
                    }

    def acquire_stream_slot(self) -> bool:
        with self._cond:
            if self._active_streams >= self.max_streams:
                return False
            self._active_streams += 1
            self._cond.notify_all()
            return True

    def release_stream_slot(self) -> None:
        with self._cond:
            self._active_streams = max(0, self._active_streams - 1)
            self._cond.notify_all()

    def mjpeg_frames(self, already_acquired: bool = False):
        if not already_acquired and not self.acquire_stream_slot():
            return
        last_seq = -1
        try:
            while True:
                with self._stream_cond:
                    if not self.running:
                        break
                    if self._jpeg_seq == last_seq or self._latest_jpeg is None:
                        self._stream_cond.wait(timeout=1.5)
                    if not self.running or self._latest_jpeg is None:
                        break
                    if self._jpeg_seq == last_seq:
                        continue
                    last_seq = self._jpeg_seq
                    chunk = self._latest_jpeg
                yield (
                    b"--frame\r\n"
                    b"Content-Type: image/jpeg\r\n"
                    b"Content-Length: " + str(len(chunk)).encode() + b"\r\n\r\n" + chunk + b"\r\n"
                )
        finally:
            self.release_stream_slot()

    def capture_snapshot(self, zone_id=None, note=None):
        with self._lock:
            if not self.running or self._latest_bgr is None:
                raise ValueError("摄像头尚未启动或未获取到有效画面")
            bgr = self._latest_bgr.copy()
            target_zone = zone_id or self.zone_id
            active_tid = self.active_task_id

        ok, enc = cv2.imencode(".jpg", bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
        if not ok:
            raise ValueError("当前帧编码失败")
        jpg_bytes = enc.tobytes()

        db = get_db()
        zone = db.execute(
            "SELECT * FROM sensor_zones WHERE id=? AND enabled=1", (target_zone,)
        ).fetchone()
        if not zone:
            raise ValueError("所选监测区域不存在")

        if active_tid:
            exists = db.execute(
                "SELECT id FROM tasks WHERE id=? AND zone_id=?", (active_tid, target_zone)
            ).fetchone()
            if not exists:
                active_tid = None

        if not active_tid:
            task_name = f"{zone['name']} · 实时图传抓拍 {datetime.now(TZ):%m-%d %H:%M}"
            resp = self.app.make_response(
                self.new_task(
                    {
                        "name": task_name,
                        "zone_id": target_zone,
                        "crop": zone["crop"],
                        "source": "drone",
                        "import_type": "drone_import",
                        "drone_id": f"LIVE-CAM-{self.source_spec}",
                        "batch": f"CAM-{datetime.now(TZ):%Y%m%d%H%M}",
                        "is_demo": True,
                        "auto_analyze": True,
                    }
                )
            )
            if resp.status_code >= 400:
                raise ValueError("创建实时抓拍任务失败")
            active_tid = resp.get_json()["id"]
            with self._lock:
                self.active_task_id = active_tid

        fname = f"drone_live_{datetime.now(TZ):%Y%m%d_%H%M%S}_{self._frame_seq}.jpg"
        storage = FileStorage(
            stream=io.BytesIO(jpg_bytes), filename=fname, content_type="image/jpeg"
        )
        res, status_code = self.save_photo(active_tid, storage)
        if status_code >= 400:
            raise ValueError(res.get("error") or "抓拍图片入库失败")

        with self._lock:
            self.captured_count += 1
        return {
            "photo_id": res["id"],
            "task_id": active_tid,
            "zone_id": target_zone,
            "filename": fname,
            "duplicate": res.get("duplicate", False),
            "captured_count": self.captured_count,
            "message": f"已抓拍原图并入库任务 #{active_tid}，已自动触发模拟 Agent 选模与病情分级！",
        }

    def status(self):
        with self._lock:
            return {
                "running": self.running,
                "source": self.source_spec,
                "backend": self.backend,
                "codec": self.codec,
                "width": self._frame_size[0] or self.width,
                "height": self._frame_size[1] or self.height,
                "fps": self._stream_fps,
                "capture_fps": self._stream_fps,
                "preview_fps": self._preview_fps,
                "target_fps": self.target_fps,
                "driver_fps": self._driver_fps,
                "frame_seq": self._frame_seq,
                "zone_id": self.zone_id,
                "model_id": self.model_id,
                "infer_enabled": self.infer_enabled,
                "overlay_enabled": self.overlay_enabled,
                "infer_interval": self.infer_interval,
                "auto_capture_severity": self.auto_capture_severity,
                "auto_captured_count": self.auto_captured_count,
                "active_task_id": self.active_task_id,
                "captured_count": self.captured_count,
                "started_at": self._started_at,
                "error": self.error,
                "reconnecting": self.reconnecting,
                "reconnect_attempt": self.reconnect_attempt,
                "latest_result": self._latest_result,
                "active_streams": self._active_streams,
                "max_streams": self.max_streams,
                "infer_error_count": self._infer_error_count,
                "recording": self._writer is not None,
                "recording_file": self._recording_path.name if self._recording_path else None,
                "recording_frames": self._recording_frames,
            }


def setup_camera(app, save_photo, new_task):
    manager = LiveCameraManager(app, save_photo, new_task)
    app.extensions["camera_manager"] = manager
    bp = Blueprint("camera", __name__)

    @bp.get("/api/camera/devices")
    def camera_devices():
        return jsonify(devices=manager.probe_devices(), status=manager.status())

    @bp.get("/api/camera/status")
    def camera_status():
        return jsonify(manager.status())

    @bp.post("/api/camera/start")
    def camera_start():
        d = request.get_json(silent=True) or {}
        try:
            st = manager.start(
                source=d.get("source", "0"),
                backend=d.get("backend", "msmf" if os.name == "nt" else "auto"),
                width=d.get("width", 1280),
                height=d.get("height", 720),
                fps=d.get("fps", 90),
                codec=d.get("codec", "MJPG"),
                zone_id=d.get("zone_id", "zone_1"),
                model_id=d.get("model_id", "wheat_disease_v2"),
                infer_enabled=d.get("infer_enabled", True),
                overlay_enabled=d.get("overlay_enabled", True),
                infer_interval=d.get("infer_interval", 0.6),
                auto_capture_severity=d.get("auto_capture_severity", 0),
            )
            return jsonify(st)
        except ValueError as exc:
            abort(400, description=str(exc))

    @bp.post("/api/camera/stop")
    def camera_stop():
        manager.stop()
        return jsonify(manager.status())

    @bp.patch("/api/camera/options")
    def camera_options():
        d = request.get_json(silent=True) or {}
        st = manager.update_options(
            zone_id=d.get("zone_id"),
            model_id=d.get("model_id"),
            infer_enabled=d.get("infer_enabled"),
            overlay_enabled=d.get("overlay_enabled"),
            infer_interval=d.get("infer_interval"),
            auto_capture_severity=d.get("auto_capture_severity"),
        )
        return jsonify(st)

    @bp.get("/api/camera/stream")
    def camera_stream():
        if not manager.running:
            abort(409, description="摄像头尚未启动")
        if not manager.acquire_stream_slot():
            abort(
                429,
                description=f"实时图传并发连接已达上限 ({manager.max_streams})，请关闭多余页面后重试",
            )
        return Response(
            manager.mjpeg_frames(already_acquired=True),
            mimetype="multipart/x-mixed-replace; boundary=frame",
            headers={"Cache-Control": "no-store, no-cache, must-revalidate", "Pragma": "no-cache"},
        )

    @bp.post("/api/camera/snapshot")
    def camera_snapshot():
        d = request.get_json(silent=True) or {}
        try:
            return jsonify(
                manager.capture_snapshot(zone_id=d.get("zone_id"), note=d.get("note"))
            ), 201
        except ValueError as exc:
            abort(409, description=str(exc))

    @bp.post("/api/camera/record/start")
    def camera_record_start():
        d = request.get_json(silent=True) or {}
        try:
            return jsonify(
                manager.start_recording(with_overlay=bool(d.get("with_overlay", True)))
            ), 201
        except ValueError as exc:
            abort(409, description=str(exc))

    @bp.post("/api/camera/record/stop")
    def camera_record_stop():
        return jsonify(manager.stop_recording())

    @bp.get("/api/camera/recordings")
    def camera_recordings_list():
        return jsonify(recordings=manager.list_recordings(), status=manager.recording_status())

    @bp.get("/api/camera/recordings/<path:filename>")
    def camera_recording_download(filename: str):
        if not _SAFE_MP4.match(filename):
            abort(400, description="无效的录像文件名")
        rec_dir = manager._recordings_dir()
        if not (rec_dir / filename).is_file():
            abort(404, description="录像文件不存在")
        return send_from_directory(rec_dir, filename, as_attachment=True, download_name=filename)

    app.register_blueprint(bp)
