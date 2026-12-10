"""Camera sources and the capture thread (CON-03, CON-04, CON-14)."""
import os
import sys
import threading
import time
from typing import Callable, Optional

import cv2

from .rtsp import build_rtsp_url

# TCP is far more reliable than UDP over office LANs / Wi-Fi.
os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp|stimeout;8000000")


def source_target(cam: dict):
    """Return what cv2.VideoCapture should open for a camera config."""
    kind = cam.get("kind", "rtsp")
    if kind == "usb":
        return int(cam.get("usb_index", 0))
    if kind in ("url", "file"):
        return cam["rtsp_url"]
    if cam.get("brand", "Other") == "Other" or cam.get("rtsp_url"):
        if not cam.get("rtsp_url"):
            raise ValueError("Paste the RTSP URL for brand 'Other'")
        return cam["rtsp_url"]
    return build_rtsp_url(cam["brand"], cam["ip"], int(cam.get("port", 554)),
                          cam.get("username", ""), cam.get("password", ""),
                          int(cam.get("channel", 1)))


def usb_backend() -> int:
    """OpenCV capture backend for USB / built-in webcams on this OS."""
    if sys.platform == "win32":
        return cv2.CAP_DSHOW
    if sys.platform == "darwin":
        return cv2.CAP_AVFOUNDATION
    if sys.platform.startswith("linux"):
        return cv2.CAP_V4L2
    return cv2.CAP_ANY


def open_capture(cam: dict) -> cv2.VideoCapture:
    target = source_target(cam)
    if isinstance(target, int):
        return cv2.VideoCapture(target, usb_backend())
    if str(target).lower().startswith("rtsp"):
        return cv2.VideoCapture(target, cv2.CAP_FFMPEG)
    return cv2.VideoCapture(target)


def list_usb_cameras(max_index: int = 5) -> list:
    found = []
    for i in range(max_index):
        cap = cv2.VideoCapture(i, usb_backend())
        if cap.isOpened():
            ok, _ = cap.read()
            if ok:
                found.append(i)
        cap.release()
    return found


class CameraWorker(threading.Thread):
    """Reads one camera, throttles to process_fps, calls `on_frame(frame, now)`.
    Reconnects every `retry_seconds` when the camera drops."""

    def __init__(self, cam: dict, on_frame: Callable, process_fps: float = 8,
                 retry_seconds: float = 30, loop_file: bool = False):
        super().__init__(daemon=True, name=f"cam-{cam['camera_id']}")
        self.cam = cam
        self.on_frame = on_frame
        self.interval = 1.0 / max(process_fps, 1)
        self.retry = retry_seconds
        self.loop_file = loop_file
        self.stop_event = threading.Event()
        self.status = "offline"      # online | offline
        self.fps = 0.0
        self.last_error: Optional[str] = None
        self.finished = False         # True when a file source ended

    def stop(self):
        self.stop_event.set()

    def run(self):
        while not self.stop_event.is_set():
            cap = None
            try:
                cap = open_capture(self.cam)
                if not cap.isOpened():
                    raise RuntimeError("cannot open camera")
                self.status, self.last_error = "online", None
                self._read_loop(cap)
                if self.cam.get("kind") == "file" and not self.loop_file:
                    self.finished = True
                    self.status = "offline"
                    return
            except Exception as e:  # noqa: BLE001 - keep the service alive
                self.status, self.last_error = "offline", str(e)
            finally:
                if cap is not None:
                    cap.release()
            self.status = "offline"
            self.stop_event.wait(self.retry)

    def _read_loop(self, cap):
        last_proc = 0.0
        count, t0 = 0, time.time()
        fails = 0
        is_file = self.cam.get("kind") == "file"
        while not self.stop_event.is_set():
            ok, frame = cap.read()
            if not ok:
                fails += 1
                if is_file or fails > 50:
                    return
                time.sleep(0.05)
                continue
            fails = 0
            now = time.time()
            if is_file:                       # video files: process every frame in order
                pass
            elif now - last_proc < self.interval:
                continue                      # drop frames to hold the target fps
            last_proc = now
            count += 1
            if now - t0 >= 5:
                self.fps, count, t0 = count / (now - t0), 0, now
            self.on_frame(frame, now)
