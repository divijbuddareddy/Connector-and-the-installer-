"""Per-camera pipeline: frame -> faces -> match -> confirm -> IN/OUT event."""
import base64
import uuid
from datetime import datetime
from typing import Callable, List, Optional

import cv2

from . import MODEL_VERSION
from .decision import CrossingLine, DirectionTracker, DoorArea, EventGate, FrameVoter


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def make_snapshot(frame, box, max_bytes: int = 20 * 1024) -> Optional[str]:
    x, y, w, h = [int(v) for v in box]
    pad = int(0.25 * max(w, h))
    crop = frame[max(y - pad, 0):y + h + pad, max(x - pad, 0):x + w + pad]
    if crop.size == 0:
        return None
    scale = 160.0 / max(crop.shape[:2])
    if scale < 1:
        crop = cv2.resize(crop, None, fx=scale, fy=scale)
    for q in (80, 65, 50, 35, 20):
        ok, buf = cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, q])
        if ok and len(buf) <= max_bytes:
            return base64.b64encode(bytes(buf)).decode()
    return None


class CameraPipeline:
    def __init__(self, cam: dict, engine, matcher, gate: EventGate, settings: dict,
                 on_event: Callable[[dict], None], clock: Callable[[], float] = None):
        self.cam, self.engine, self.matcher, self.gate = cam, engine, matcher, gate
        self.s = settings
        self.on_event = on_event
        self.door = DoorArea.from_dict(cam.get("door_area"))
        self.direction = cam.get("direction", "IN")      # IN | OUT | BOTH
        line = CrossingLine.from_dict(cam.get("line"))
        self.tracker = DirectionTracker(line) if (self.direction == "BOTH" and line) else None
        self.voter = FrameVoter(settings["frames_required"], settings["frames_window"])
        self._pending = {}        # emp -> (direction, t)
        self.too_dark = False
        self.last_event_at: Optional[str] = None

    def process(self, frame, now: float) -> List[dict]:
        self.too_dark = self.engine.is_too_dark(frame, self.s["dark_threshold"]) \
            if hasattr(self.engine, "is_too_dark") else False
        if self.too_dark:
            self.voter.update(set())
            return []
        h, w = frame.shape[:2]
        matched, info = set(), {}
        for face in self.engine.faces(frame):
            cx, cy = face.center
            if not self.door.contains(cx, cy, w, h):
                continue
            emp, score = self.matcher.match(face.feature)
            if emp is None:
                continue
            if emp not in info or score > info[emp][0]:
                info[emp] = (score, face)
            matched.add(emp)
            if self.tracker:
                d = self.tracker.update(emp, (cx / w, cy / h), now)
                if d:
                    self._pending[emp] = (d, now)
        confirmed = self.voter.update(matched)
        events = []
        for emp in confirmed:
            if self.direction == "BOTH":
                p = self._pending.get(emp)
                if not p or now - p[1] > 10:
                    continue
                direction = p[0]
            else:
                direction = self.direction
            if not self.gate.allow(emp, direction, now):
                continue
            score, face = info[emp]
            ev = {
                "event_id": str(uuid.uuid4()),
                "employee_id": emp,
                "camera_id": self.cam["camera_id"],
                "direction": direction,
                "occurred_at": now_iso(),
                "confidence": round(float(score), 4),
                "model_version": MODEL_VERSION,
            }
            if self.s.get("snapshots_enabled"):
                snap = make_snapshot(frame, face.box)
                if snap:
                    ev["snapshot"] = snap
            self._pending.pop(emp, None)
            self.last_event_at = ev["occurred_at"]
            events.append(ev)
            self.on_event(ev)
        return events
