import os
os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")

import sys
import time
import threading
from typing import Any, Dict, Optional, Tuple

import cv2
cv2.setNumThreads(0)

from PySide6.QtCore import QThread, Signal

from ultralytics import YOLO

from cv_keypoints import extract_right_side_keypoints


def _now() -> float:
    return time.time()


def _backend_flag() -> int:
    # Pick a stable backend per platform
    if sys.platform.startswith("win"):
        return cv2.CAP_DSHOW
    if sys.platform == "darwin":
        return cv2.CAP_AVFOUNDATION
    return 0


def _to_qimage_bgr(frame_bgr):
    # Lazy import to keep worker light when preview is off
    from PySide6.QtGui import QImage
    h, w = frame_bgr.shape[:2]
    rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
    return QImage(rgb.data, w, h, 3*w, QImage.Format_RGB888).copy()


class CVWorker(QThread):
    # Signals
    log = Signal(str)
    ready = Signal()
    preview_frame = Signal(object)  # QImage

    def __init__(
        self,
        model_path: str,
        camera_index: int = 0,
        fps_cap: float = 20.0,
        preview_fps: float = 12.0,
    ) -> None:
        super().__init__()
        self.model_path = model_path
        self.camera_index = camera_index
        self.fps_cap = fps_cap
        self.preview_fps = preview_fps

        self._stop = threading.Event()
        self._stream_lock = threading.Lock()
        self._stream_active = False
        self._preview_on = True

        # callback hooks (set by UI controller)
        self.on_keypoints = None  # callable(payload_dict)
        self.on_desktop_ready = None  # callable()

    def stop(self) -> None:
        self._stop.set()

    def set_streaming(self, active: bool) -> None:
        with self._stream_lock:
            self._stream_active = bool(active)

    def set_preview(self, active: bool) -> None:
        with self._stream_lock:
            self._preview_on = bool(active)

    def update_camera_index(self, idx: int) -> None:
        # takes effect next reopen
        self.camera_index = idx

    def run(self) -> None:
        self._stop.clear()

        self.log.emit("[CV] Loading YOLO model...")
        try:
            model = YOLO(self.model_path)
        except Exception as e:
            self.log.emit(f"[CV] Failed to load model: {e}")
            return
        self.log.emit("[CV] Model loaded.")

        cap = None
        sent_ready = False
        frame_id = 0

        min_dt = (1.0 / self.fps_cap) if self.fps_cap and self.fps_cap > 0 else 0.0
        last_send = 0.0

        prev_dt = (1.0 / self.preview_fps) if self.preview_fps and self.preview_fps > 0 else 0.0
        last_prev = 0.0

        fail_count = 0

        def open_cam() -> Optional[Any]:
            nonlocal cap
            if cap is not None:
                try:
                    cap.release()
                except Exception:
                    pass
            backend = _backend_flag()
            cap = cv2.VideoCapture(self.camera_index, backend) if backend != 0 else cv2.VideoCapture(self.camera_index)
            if not cap.isOpened():
                return None
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
            cap.set(cv2.CAP_PROP_FPS, 30)
            # warmup
            t0 = _now()
            frame0 = None
            while _now() - t0 < 4.0 and not self._stop.is_set():
                ok, f = cap.read()
                if ok and f is not None:
                    frame0 = f
                    break
                time.sleep(0.03)
            return frame0

        frame0 = open_cam()
        if frame0 is None:
            self.log.emit("[CV] Could not open camera / no frames yet. Will keep retrying...")
        else:
            try:
                _ = model(frame0, verbose=False)
                sent_ready = True
                self.ready.emit()
                if callable(self.on_desktop_ready):
                    self.on_desktop_ready()
                self.log.emit("[CV] DESKTOP_READY (camera+model warmed).")
            except Exception as e:
                self.log.emit(f"[CV] YOLO warmup failed: {e}")

        while not self._stop.is_set():
            if cap is None or not cap.isOpened():
                frame0 = open_cam()
                if frame0 is None:
                    time.sleep(0.25)
                    continue

            ok, frame = cap.read()
            if (not ok) or frame is None:
                fail_count += 1
                if fail_count >= 20:
                    self.log.emit("[CV] Re-opening camera...")
                    frame0 = open_cam()
                    fail_count = 0
                time.sleep(0.05)
                continue
            fail_count = 0

            # send desktop ready once we have first good frame and can warmup
            if not sent_ready:
                try:
                    _ = model(frame, verbose=False)
                    sent_ready = True
                    self.ready.emit()
                    if callable(self.on_desktop_ready):
                        self.on_desktop_ready()
                    self.log.emit("[CV] DESKTOP_READY (recovered).")
                except Exception as e:
                    self.log.emit(f"[CV] YOLO warmup retry failed: {e}")

            frame_id += 1
            h, w = frame.shape[:2]
            t = _now()

            with self._stream_lock:
                stream_active = self._stream_active
                preview_on = self._preview_on

            # optional preview
            if preview_on and (t - last_prev) >= prev_dt:
                try:
                    qimg = _to_qimage_bgr(frame)
                    self.preview_frame.emit(qimg)
                except Exception:
                    pass
                last_prev = t

            if stream_active and (t - last_send) >= min_dt:
                try:
                    results = model(frame, verbose=False)
                    result0 = results[0] if results else None
                    kp = extract_right_side_keypoints(result0)

                    conf = 0.0
                    try:
                        if kp is not None and getattr(result0, "boxes", None) is not None and len(result0.boxes) > 0:
                            conf = float(result0.boxes.conf[0])
                    except Exception:
                        conf = 0.0

                    payload: Dict[str, Any] = {
                        "frame_id": frame_id,
                        "w": int(w),
                        "h": int(h),
                        "kp": kp,
                        "confidence": float(conf),
                    }
                    if callable(self.on_keypoints):
                        self.on_keypoints(payload)
                    last_send = t
                except Exception as e:
                    self.log.emit(f"[CV] Inference error: {e}")

            time.sleep(0.001)

        try:
            if cap is not None:
                cap.release()
        except Exception:
            pass
        self.log.emit("[CV] Stopped.")
