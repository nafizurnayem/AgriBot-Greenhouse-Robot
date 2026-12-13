from __future__ import annotations
import threading
import time
from typing import Any
import cv2
import numpy as np
from PIL import Image


class CameraWorker:
    """One camera owner; live preview does not run or share the classifier."""
    def __init__(self, workflow=None, *, width=640, height=480, inference_interval=.75):
        self.width, self.height = int(width), int(height)
        self._lock = threading.Lock()
        self._start_lock = threading.Lock()
        self._thread = None
        self._stop = threading.Event()
        self._latest_jpeg = None
        self._latest_rgb = None
        self._frame_at = 0.0
        self._error = None
        self._clients = threading.BoundedSemaphore(2)

    @property
    def running(self):
        return bool(self._thread and self._thread.is_alive())

    def start(self):
        with self._start_lock:
            if self.running: return
            with self._lock:
                self._latest_rgb = self._latest_jpeg = None
                self._frame_at = 0.0
                self._error = None
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name='camera-worker', daemon=True)
            self._thread.start()

    def stop(self):
        with self._start_lock:
            self._stop.set()
            if self._thread: self._thread.join(timeout=4)

    def status(self) -> dict[str, Any]:
        with self._lock:
            age = time.monotonic() - self._frame_at if self._frame_at else None
            return {'running': self.running, 'error': self._error, 'frame_size': [self.width, self.height],
                    'frame_age_seconds': round(age, 2) if age is not None else None,
                    'frame_ready': bool(self.running and age is not None and age <= 2),
                    'inference_mode': 'on_capture_only', 'latest_result': None}

    def latest_image(self):
        with self._lock:
            if not self.running or self._latest_rgb is None or time.monotonic() - self._frame_at > 2:
                raise RuntimeError(self._error or 'No fresh camera frame. Start live video and wait a moment.')
            return Image.fromarray(self._latest_rgb.copy())

    def wait_ready(self, timeout=6):
        self.start()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.status()['frame_ready']: return
            if not self.running: break
            time.sleep(.05)
        raise RuntimeError(self.status()['error'] or 'Camera is still starting; try again shortly.')

    def _run(self):
        camera = None
        try:
            from libcamera import controls
            from picamera2 import Picamera2
            camera = Picamera2(0)
            camera.configure(camera.create_preview_configuration(main={'format':'RGB888','size':(self.width,self.height)}, buffer_count=4))
            try: camera.set_controls({'AfMode':controls.AfModeEnum.Continuous})
            except RuntimeError: pass
            camera.start()
            if self._stop.wait(1.5): return
            while not self._stop.is_set():
                bgr = camera.capture_array('main')
                rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
                ok, encoded = cv2.imencode('.jpg', bgr, [int(cv2.IMWRITE_JPEG_QUALITY),80])
                if not ok: continue
                with self._lock:
                    self._latest_rgb = rgb
                    self._latest_jpeg = encoded.tobytes()
                    self._frame_at = time.monotonic()
                    self._error = None
                self._stop.wait(.04)
        except Exception as exc:
            with self._lock: self._error = f'{type(exc).__name__}: {exc}'
        finally:
            if camera:
                try: camera.stop(); camera.close()
                except Exception: pass

    def stream(self):
        if not self._clients.acquire(blocking=False):
            raise RuntimeError('Two live viewers are already connected. Close another camera tab.')
        try:
            self.wait_ready()
        except Exception:
            self._clients.release()
            raise
        return self._frames()

    def _frames(self):
        try:
            while self.running and not self._stop.is_set():
                with self._lock:
                    jpeg, age = self._latest_jpeg, time.monotonic() - self._frame_at
                if age > 2: break
                if jpeg:
                    yield b'--frame\r\nContent-Type: image/jpeg\r\n\r\n' + jpeg + b'\r\n'
                self._stop.wait(.1)
        finally:
            self._clients.release()

    def mjpeg(self):
        return self.stream()
