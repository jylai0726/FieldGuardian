"""Decoupled live drone camera simulator built on farmguard.frame_source.

Architecture (zero UI lag):
- Capture thread (25-30 FPS): reads latest frame via ThreadedSource(drop_old=True),
  renders optional lightweight bounding-box overlay, encodes JPEG for MJPEG stream.
- Async inference thread (2 Hz): independently runs the selected registered model
  on the latest frame and publishes structured disease/severity telemetry.
- Snapshot bridge: saves clean full-res frames into the active monitoring zone's
  task via FieldGuardian's unified upload -> Agent route -> severity -> prescription loop.
"""
from __future__ import annotations

import atexit
import io
import logging
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import cv2
import numpy as np
from flask import Blueprint, Response, abort, current_app, jsonify, request
from werkzeug.datastructures import FileStorage

from .db import get_db
from .frame_source import CameraConfig, ImageFolderConfig, SourceOpenError, create_frame_source
from .registry import predict_with_registered_model

logger = logging.getLogger('farmguard.camera')
TZ = timezone(timedelta(hours=8))

SEVERITY_BGR = {
    0: (153, 211, 52),   # emerald
    1: (248, 189, 56),   # sky/cyan
    2: (36, 191, 251),   # amber
    3: (22, 115, 249),   # orange
    4: (94, 63, 244),    # rose/red
}


def _now_iso():
    return datetime.now(TZ).isoformat(timespec='seconds')


class LiveCameraManager:
    def __init__(self, app, save_photo, new_task):
        self.app = app
        self.save_photo = save_photo
        self.new_task = new_task
        self._lock = threading.RLock()
        self._cond = threading.Condition(self._lock)
        self._stop_event = threading.Event()
        self._capture_thread: threading.Thread | None = None
        self._infer_thread: threading.Thread | None = None
        self._source = None

        self.running = False
        self.source_spec = '0'
        self.backend = 'dshow'
        self.width = 960
        self.height = 540
        self.zone_id = 'zone_1'
        self.model_id = 'wheat_disease_v2'
        self.infer_enabled = True
        self.overlay_enabled = True
        self.infer_interval = 0.6
        self.active_task_id: int | None = None
        self.captured_count = 0
        self.error: str | None = None

        self._latest_bgr: np.ndarray | None = None
        self._latest_jpeg: bytes | None = None
        self._frame_seq = 0
        self._stream_fps = 0.0
        self._frame_size = (0, 0)
        self._latest_result: dict | None = None
        self._started_at: str | None = None
        self.max_streams = max(1, int(app.config.get('MAX_MJPEG_CLIENTS', 6)))
        self._active_streams = 0
        self._infer_error_count = 0

        atexit.register(self.stop)

    def probe_devices(self, max_index=4):
        """Quickly probe available USB cameras on Windows/Linux without blocking on open streams."""
        devices = []
        active_cam_id = None
        with self._lock:
            if self.running and self.source_spec.isdigit():
                active_cam_id = int(self.source_spec)

        os.environ.setdefault('OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS', '0')
        backend_flag = cv2.CAP_DSHOW if os.name == 'nt' else cv2.CAP_ANY

        for idx in range(max_index):
            if idx == active_cam_id:
                devices.append({
                    'id': str(idx),
                    'label': f'摄像头 #{idx}（当前运行中 {self._frame_size[0]}×{self._frame_size[1]}）',
                    'kind': 'camera',
                    'in_use': True,
                })
                continue
            cap = None
            try:
                cap = cv2.VideoCapture(idx, backend_flag)
                if cap is not None and cap.isOpened():
                    ok, frame = cap.read()
                    if ok and frame is not None:
                        h, w = frame.shape[:2]
                        devices.append({
                            'id': str(idx),
                            'label': f'外接/本机摄像头 #{idx} ({w}×{h})',
                            'kind': 'camera',
                            'in_use': False,
                        })
            except Exception as exc:
                logger.debug('Camera probe index %s failed: %s', idx, exc)
            finally:
                if cap is not None:
                    cap.release()

        # Always include built-in demo folder source so users without a camera plugged in can still preview!
        demo_dir = Path(self.app.root_path).parent / 'training' / 'demo'
        if not demo_dir.is_dir():
            demo_dir = Path(self.app.root_path).parent / 'datasets' / 'original'
        if demo_dir.is_dir():
            devices.append({
                'id': 'demo:samples',
                'label': '内置农田航拍演示源（无摄像头也可预览实时识别）',
                'kind': 'demo',
                'in_use': self.running and self.source_spec == 'demo:samples',
            })
        return devices

    def start(self, source='0', backend='dshow', width=960, height=540, zone_id='zone_1',
              model_id='wheat_disease_v2', infer_enabled=True, overlay_enabled=True, infer_interval=0.6):
        self.stop()
        with self._lock:
            self.source_spec = str(source).strip() or '0'
            self.backend = backend if backend in ('auto', 'dshow', 'msmf', 'v4l2') else 'dshow'
            self.width = max(320, min(1920, int(width)))
            self.height = max(240, min(1080, int(height)))
            self.zone_id = zone_id or 'zone_1'
            self.model_id = model_id or 'wheat_disease_v2'
            self.infer_enabled = bool(infer_enabled)
            self.overlay_enabled = bool(overlay_enabled)
            self.infer_interval = max(0.25, min(5.0, float(infer_interval)))
            self.active_task_id = None
            self.captured_count = 0
            self.error = None
            self._latest_bgr = None
            self._latest_jpeg = None
            self._latest_result = None
            self._frame_seq = 0
            self._stream_fps = 0.0
            self._stop_event.clear()

            src = self._build_source()
            try:
                src.open()
            except Exception as exc:
                self.error = str(exc)
                raise ValueError(f'无法打开视频源 ({self.source_spec})：{exc}') from exc

            self._source = src
            self.running = True
            self._started_at = _now_iso()
            self._capture_thread = threading.Thread(target=self._capture_loop, name='fg-cam-capture', daemon=True)
            self._infer_thread = threading.Thread(target=self._infer_loop, name='fg-cam-infer', daemon=True)
            self._capture_thread.start()
            self._infer_thread.start()
        return self.status()

    def _build_source(self):
        spec = self.source_spec
        if spec == 'demo:samples':
            root = Path(self.app.root_path).parent
            folder = root / 'training' / 'demo'
            if not folder.is_dir() or not any(folder.glob('*.jpg')):
                # Find any folder under datasets/original that has images
                candidates = list((root / 'datasets' / 'original').rglob('*.jpg'))
                folder = candidates[0].parent if candidates else root / 'data' / 'uploads'
            return create_frame_source(ImageFolderConfig(path=str(folder)), threaded=False)
        if spec.isascii() and spec.isdigit():
            cfg = CameraConfig(
                camera_id=int(spec),
                width=self.width,
                height=self.height,
                fps=30,
                backend=self.backend,
                codec='MJPG',
            )
            return create_frame_source(cfg, threaded=True)
        # Supports rtsp://, rtmp://, http://, or local video/image path via frame_source registry!
        return create_frame_source(spec, threaded=True)

    def update_options(self, *, zone_id=None, model_id=None, infer_enabled=None,
                       overlay_enabled=None, infer_interval=None):
        with self._lock:
            if zone_id is not None:
                if zone_id != self.zone_id:
                    self.active_task_id = None
                self.zone_id = zone_id
            if model_id is not None:
                self.model_id = model_id
                self._latest_result = None
            if infer_enabled is not None:
                self.infer_enabled = bool(infer_enabled)
            if overlay_enabled is not None:
                self.overlay_enabled = bool(overlay_enabled)
            if infer_interval is not None:
                self.infer_interval = max(0.25, min(5.0, float(infer_interval)))
        return self.status()

    def stop(self):
        self._stop_event.set()
        with self._cond:
            self.running = False
            self._cond.notify_all()
        for thr in (self._capture_thread, self._infer_thread):
            if thr is not None and thr.is_alive() and thr is not threading.current_thread():
                thr.join(timeout=3.0)
        self._capture_thread = None
        self._infer_thread = None
        with self._lock:
            if self._source is not None:
                try:
                    self._source.close()
                except Exception as exc:
                    logger.warning('Closing camera source failed: %s', exc)
                self._source = None
            self._stream_fps = 0.0

    def _draw_overlay(self, bgr: np.ndarray) -> np.ndarray:
        canvas = bgr.copy()
        h, w = canvas.shape[:2]
        res = self._latest_result
        if res and self.overlay_enabled:
            sev = int(res.get('severity_level', 0))
            color = SEVERITY_BGR.get(sev, (248, 189, 56))
            for idx, det in enumerate(res.get('detections') or []):
                box = det.get('bbox')
                if not box or len(box) != 4:
                    continue
                x1, y1 = int(box[0] * w), int(box[1] * h)
                x2, y2 = int(box[2] * w), int(box[3] * h)
                cv2.rectangle(canvas, (x1, y1), (x2, y2), color, 2)
                tag = f"L{sev} #{idx+1} {int(float(det.get('confidence', 0)) * 100)}%"
                cv2.rectangle(canvas, (x1, max(0, y1 - 20)), (min(w, x1 + 118), y1), color, -1)
                cv2.putText(canvas, tag, (x1 + 4, max(14, y1 - 5)),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.45, (15, 15, 25), 1, cv2.LINE_AA)
        # Subtle viewfinder reticle + ASCII telemetry corner
        cx, cy = w // 2, h // 2
        cv2.line(canvas, (cx - 14, cy), (cx + 14, cy), (220, 240, 255), 1)
        cv2.line(canvas, (cx, cy - 14), (cx, cy + 14), (220, 240, 255), 1)
        hud_text = f"DRONE LIVE | {w}x{h} | {self._stream_fps:.1f} FPS"
        cv2.rectangle(canvas, (10, 10), (290, 36), (18, 16, 46), -1)
        cv2.putText(canvas, hud_text, (18, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.52, (165, 243, 252), 1, cv2.LINE_AA)
        return canvas

    def _capture_loop(self):
        is_demo = self.source_spec == 'demo:samples'
        fps_ticks = []
        while not self._stop_event.is_set():
            src = self._source
            if src is None:
                break
            try:
                frame = src.read()
                if frame is None:
                    if is_demo:
                        # Loop demo image folder seamlessly
                        src.close()
                        src.open()
                        continue
                    with self._cond:
                        self.error = '视频流已断开或读帧结束'
                        self.running = False
                        self._cond.notify_all()
                    break
                bgr = frame.image
                if bgr is None or bgr.size == 0:
                    continue
                if is_demo:
                    # Normalize demo images to smooth 16:9 canvas
                    bgr = cv2.resize(bgr, (960, 540), interpolation=cv2.INTER_AREA)
                now_t = time.perf_counter()
                fps_ticks.append(now_t)
                fps_ticks = [t for t in fps_ticks if now_t - t <= 1.5]
                cur_fps = len(fps_ticks) / max(now_t - fps_ticks[0], 0.05) if len(fps_ticks) > 1 else 1.0
                if is_demo:
                    cur_fps = min(cur_fps, 15.0)

                rendered = self._draw_overlay(bgr)
                ok, enc = cv2.imencode('.jpg', rendered, [int(cv2.IMWRITE_JPEG_QUALITY), 78])
                if ok:
                    with self._cond:
                        self._latest_bgr = bgr
                        self._latest_jpeg = enc.tobytes()
                        self._frame_seq += 1
                        self._stream_fps = round(cur_fps, 1)
                        self._frame_size = (bgr.shape[1], bgr.shape[0])
                        self._cond.notify_all()
                if is_demo:
                    self._stop_event.wait(1.2)
            except Exception as exc:
                with self._cond:
                    self.error = f'采集异常：{exc}'
                    self.running = False
                    self._cond.notify_all()
                break

    def _infer_loop(self):
        tmp_dir = Path(self.app.config['UPLOAD_DIR']) / '.live_cam'
        tmp_dir.mkdir(parents=True, exist_ok=True)
        tmp_file = tmp_dir / 'latest_probe.jpg'
        last_seq = -1

        while not self._stop_event.is_set():
            self._stop_event.wait(self.infer_interval)
            if self._stop_event.is_set():
                break
            with self._lock:
                if not self.running or not self.infer_enabled or self._latest_bgr is None:
                    continue
                if self._frame_seq == last_seq:
                    continue
                frame_copy = self._latest_bgr.copy()
                last_seq = self._frame_seq
                model_id = self.model_id
                zone_id = self.zone_id

            try:
                ok, buf = cv2.imencode('.jpg', frame_copy, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
                if not ok:
                    continue
                tmp_file.write_bytes(buf.tobytes())
                with self.app.app_context():
                    db = get_db()
                    zone = db.execute('SELECT crop FROM sensor_zones WHERE id=?', (zone_id,)).fetchone()
                    crop_hint = zone['crop'] if zone else None
                    res = predict_with_registered_model(
                        db, model_id, tmp_file, crop_hint=crop_hint,
                        fallback_adapter=self.app.config.get('MODEL_ADAPTER'),
                    )
                    res['analyzed_at'] = _now_iso()
                    with self._lock:
                        self._latest_result = res
            except Exception as exc:
                logger.warning('Live camera async inference failed [model=%s]: %s', model_id, exc)
                with self._lock:
                    self._infer_error_count += 1
                    self._latest_result = {
                        'error': str(exc),
                        'analyzed_at': _now_iso(),
                        'model_id': model_id,
                    }

    def acquire_stream_slot(self) -> bool:
        with self._lock:
            if self._active_streams >= self.max_streams:
                return False
            self._active_streams += 1
            return True

    def release_stream_slot(self) -> None:
        with self._lock:
            self._active_streams = max(0, self._active_streams - 1)

    def mjpeg_frames(self, already_acquired: bool = False):
        if not already_acquired and not self.acquire_stream_slot():
            return
        last_seq = -1
        try:
            while True:
                with self._cond:
                    if not self.running:
                        break
                    if self._frame_seq == last_seq or self._latest_jpeg is None:
                        self._cond.wait(timeout=1.5)
                    if not self.running or self._latest_jpeg is None:
                        break
                    if self._frame_seq == last_seq:
                        continue
                    last_seq = self._frame_seq
                    chunk = self._latest_jpeg
                yield (
                    b'--frame\r\n'
                    b'Content-Type: image/jpeg\r\n'
                    b'Content-Length: ' + str(len(chunk)).encode() + b'\r\n\r\n'
                    + chunk + b'\r\n'
                )
        finally:
            self.release_stream_slot()

    def capture_snapshot(self, zone_id=None, note=None):
        with self._lock:
            if not self.running or self._latest_bgr is None:
                raise ValueError('摄像头尚未启动或未获取到有效画面')
            bgr = self._latest_bgr.copy()
            target_zone = zone_id or self.zone_id
            active_tid = self.active_task_id

        ok, enc = cv2.imencode('.jpg', bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
        if not ok:
            raise ValueError('当前帧编码失败')
        jpg_bytes = enc.tobytes()

        db = get_db()
        zone = db.execute('SELECT * FROM sensor_zones WHERE id=? AND enabled=1', (target_zone,)).fetchone()
        if not zone:
            raise ValueError('所选监测区域不存在')

        if active_tid:
            exists = db.execute('SELECT id FROM tasks WHERE id=? AND zone_id=?', (active_tid, target_zone)).fetchone()
            if not exists:
                active_tid = None

        if not active_tid:
            task_name = f"{zone['name']} · 实时图传抓拍 {datetime.now(TZ):%m-%d %H:%M}"
            resp = self.app.make_response(self.new_task({
                'name': task_name,
                'zone_id': target_zone,
                'crop': zone['crop'],
                'source': 'drone',
                'import_type': 'drone_import',
                'drone_id': f'LIVE-CAM-{self.source_spec}',
                'batch': f'CAM-{datetime.now(TZ):%Y%m%d%H%M}',
                'is_demo': True,
                'auto_analyze': True,
            }))
            if resp.status_code >= 400:
                raise ValueError('创建实时抓拍任务失败')
            active_tid = resp.get_json()['id']
            with self._lock:
                self.active_task_id = active_tid

        fname = f"drone_live_{datetime.now(TZ):%Y%m%d_%H%M%S}_{self._frame_seq}.jpg"
        storage = FileStorage(stream=io.BytesIO(jpg_bytes), filename=fname, content_type='image/jpeg')
        res, status_code = self.save_photo(active_tid, storage)
        if status_code >= 400:
            raise ValueError(res.get('error') or '抓拍图片入库失败')

        with self._lock:
            self.captured_count += 1
        return {
            'photo_id': res['id'],
            'task_id': active_tid,
            'zone_id': target_zone,
            'filename': fname,
            'duplicate': res.get('duplicate', False),
            'captured_count': self.captured_count,
            'message': f'已抓拍原图并入库任务 #{active_tid}，已自动触发模拟 Agent 选模与病情分级！',
        }

    def status(self):
        with self._lock:
            return {
                'running': self.running,
                'source': self.source_spec,
                'backend': self.backend,
                'width': self._frame_size[0] or self.width,
                'height': self._frame_size[1] or self.height,
                'fps': self._stream_fps,
                'frame_seq': self._frame_seq,
                'zone_id': self.zone_id,
                'model_id': self.model_id,
                'infer_enabled': self.infer_enabled,
                'overlay_enabled': self.overlay_enabled,
                'infer_interval': self.infer_interval,
                'active_task_id': self.active_task_id,
                'captured_count': self.captured_count,
                'started_at': self._started_at,
                'error': self.error,
                'latest_result': self._latest_result,
                'active_streams': self._active_streams,
                'max_streams': self.max_streams,
                'infer_error_count': self._infer_error_count,
            }


def setup_camera(app, save_photo, new_task):
    manager = LiveCameraManager(app, save_photo, new_task)
    app.extensions['camera_manager'] = manager
    bp = Blueprint('camera', __name__)

    @bp.get('/api/camera/devices')
    def camera_devices():
        return jsonify(devices=manager.probe_devices(), status=manager.status())

    @bp.get('/api/camera/status')
    def camera_status():
        return jsonify(manager.status())

    @bp.post('/api/camera/start')
    def camera_start():
        d = request.get_json(silent=True) or {}
        try:
            st = manager.start(
                source=d.get('source', '0'),
                backend=d.get('backend', 'dshow'),
                width=d.get('width', 960),
                height=d.get('height', 540),
                zone_id=d.get('zone_id', 'zone_1'),
                model_id=d.get('model_id', 'wheat_disease_v2'),
                infer_enabled=d.get('infer_enabled', True),
                overlay_enabled=d.get('overlay_enabled', True),
                infer_interval=d.get('infer_interval', 0.6),
            )
            return jsonify(st)
        except ValueError as exc:
            abort(400, description=str(exc))

    @bp.post('/api/camera/stop')
    def camera_stop():
        manager.stop()
        return jsonify(manager.status())

    @bp.patch('/api/camera/options')
    def camera_options():
        d = request.get_json(silent=True) or {}
        st = manager.update_options(
            zone_id=d.get('zone_id'),
            model_id=d.get('model_id'),
            infer_enabled=d.get('infer_enabled'),
            overlay_enabled=d.get('overlay_enabled'),
            infer_interval=d.get('infer_interval'),
        )
        return jsonify(st)

    @bp.get('/api/camera/stream')
    def camera_stream():
        if not manager.running:
            abort(409, description='摄像头尚未启动')
        if not manager.acquire_stream_slot():
            abort(429, description=f'实时图传并发连接已达上限 ({manager.max_streams})，请关闭多余页面后重试')
        return Response(
            manager.mjpeg_frames(already_acquired=True),
            mimetype='multipart/x-mixed-replace; boundary=frame',
            headers={'Cache-Control': 'no-store, no-cache, must-revalidate', 'Pragma': 'no-cache'},
        )

    @bp.post('/api/camera/snapshot')
    def camera_snapshot():
        d = request.get_json(silent=True) or {}
        try:
            return jsonify(manager.capture_snapshot(zone_id=d.get('zone_id'), note=d.get('note'))), 201
        except ValueError as exc:
            abort(409, description=str(exc))

    app.register_blueprint(bp)
