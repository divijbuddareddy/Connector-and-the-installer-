"""Face detection (YuNet) and embedding (SFace) via OpenCV, with quality gates."""
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

import cv2
import numpy as np

from .config import models_dir


@dataclass
class Face:
    box: tuple              # x, y, w, h (pixels)
    center: tuple           # pixels
    eye_distance: float
    feature: Optional[np.ndarray]
    raw: np.ndarray         # YuNet row (for alignCrop)


def find_model(name: str) -> Path:
    p = models_dir() / name
    if not p.exists():
        raise FileNotFoundError(f"Model file missing: {p}. Run scripts/download_models.py")
    return p


class FaceEngine:
    def __init__(self, settings: dict):
        self.s = settings
        self._det = None
        self._rec = None
        self._size = None

    def _ensure(self, w: int, h: int):
        if self._det is None:
            self._det = cv2.FaceDetectorYN.create(str(find_model("yunet.onnx")), "", (w, h), 0.8, 0.3, 50)
            self._rec = cv2.FaceRecognizerSF.create(str(find_model("sface.onnx")), "")
        if self._size != (w, h):
            self._det.setInputSize((w, h))
            self._size = (w, h)

    @staticmethod
    def is_too_dark(frame, thr: float) -> bool:
        return float(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY).mean()) < thr

    def detect(self, frame) -> List[np.ndarray]:
        h, w = frame.shape[:2]
        self._ensure(w, h)
        _, faces = self._det.detect(frame)
        return [] if faces is None else list(faces)

    def passes_quality(self, frame, f: np.ndarray) -> bool:
        re, le, nose = f[4:6], f[6:8], f[8:10]   # right eye, left eye, nose tip
        eye_dist = float(np.hypot(*(re - le)))
        if eye_dist < self.s["min_eye_distance_px"]:
            return False
        mid_x = (re[0] + le[0]) / 2.0
        if abs(nose[0] - mid_x) / max(eye_dist, 1e-6) > self.s["max_yaw_ratio"]:
            return False
        x, y, w, h = [int(v) for v in f[:4]]
        crop = frame[max(y, 0):y + h, max(x, 0):x + w]
        if crop.size == 0:
            return False
        # normalise the crop size so the score doesn't depend on how big the face is
        gray = cv2.resize(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), (112, 112), interpolation=cv2.INTER_AREA)
        return cv2.Laplacian(gray, cv2.CV_64F).var() >= self.s["blur_threshold"]

    def embed(self, frame, f: np.ndarray) -> np.ndarray:
        aligned = self._rec.alignCrop(frame, f)
        return self._rec.feature(aligned).reshape(-1)

    def faces(self, frame, check_quality: bool = True) -> List[Face]:
        out = []
        for f in self.detect(frame):
            re, le = f[4:6], f[6:8]
            ed = float(np.hypot(*(re - le)))
            if check_quality and not self.passes_quality(frame, f):
                continue
            x, y, w, h = [float(v) for v in f[:4]]
            out.append(Face((x, y, w, h), (x + w / 2, y + h / 2), ed, self.embed(frame, f), f))
        return out
