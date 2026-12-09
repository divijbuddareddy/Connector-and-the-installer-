"""IN/OUT decision logic: multi-frame confirmation, door area, crossing line,
cool-down and cross-camera de-duplication (CON-07, CON-08, CON-09)."""
from collections import deque
from typing import Dict, Optional, Set, Tuple


class FrameVoter:
    """An employee is confirmed when matched in >= `required` of the last `window` frames."""

    def __init__(self, required: int = 2, window: int = 5):
        self.required = required
        self.history: deque = deque(maxlen=window)

    def update(self, matched: Set[str]) -> Set[str]:
        self.history.append(set(matched))
        counts: Dict[str, int] = {}
        for frame in self.history:
            for e in frame:
                counts[e] = counts.get(e, 0) + 1
        return {e for e, c in counts.items() if c >= self.required and e in matched}


class DoorArea:
    """Normalised rectangle (x, y, w, h) in 0..1 of the frame. Faces outside are ignored."""

    def __init__(self, x=0.0, y=0.0, w=1.0, h=1.0):
        self.x, self.y, self.w, self.h = x, y, w, h

    def contains(self, cx: float, cy: float, frame_w: int, frame_h: int) -> bool:
        nx, ny = cx / frame_w, cy / frame_h
        return self.x <= nx <= self.x + self.w and self.y <= ny <= self.y + self.h

    def to_dict(self):
        return {"x": self.x, "y": self.y, "w": self.w, "h": self.h}

    @classmethod
    def from_dict(cls, d):
        return cls(**d) if d else cls()


class CrossingLine:
    """Line p1->p2 (normalised) with `inside` a point on the inside of the building.
    Walking from the outside half to the inside half = IN, the reverse = OUT."""

    def __init__(self, p1: Tuple[float, float], p2: Tuple[float, float], inside: Tuple[float, float]):
        self.p1, self.p2, self.inside = p1, p2, inside
        self._inside_sign = self._side(inside)

    def _side(self, p) -> int:
        (x1, y1), (x2, y2) = self.p1, self.p2
        v = (x2 - x1) * (p[1] - y1) - (y2 - y1) * (p[0] - x1)
        return 1 if v > 0 else (-1 if v < 0 else 0)

    def side_is_inside(self, p) -> Optional[bool]:
        s = self._side(p)
        return None if s == 0 else (s == self._inside_sign)

    def to_dict(self):
        return {"p1": list(self.p1), "p2": list(self.p2), "inside": list(self.inside)}

    @classmethod
    def from_dict(cls, d):
        return cls(tuple(d["p1"]), tuple(d["p2"]), tuple(d["inside"])) if d else None


class DirectionTracker:
    """Per-employee crossing detection for 'Both' cameras."""

    def __init__(self, line: CrossingLine, forget_seconds: float = 10.0):
        self.line = line
        self.forget = forget_seconds
        self._last: Dict[str, Tuple[bool, float]] = {}

    def update(self, emp: str, point: Tuple[float, float], now: float) -> Optional[str]:
        inside = self.line.side_is_inside(point)
        if inside is None:
            return None
        prev = self._last.get(emp)
        self._last[emp] = (inside, now)
        if prev and now - prev[1] <= self.forget and prev[0] != inside:
            return "IN" if inside else "OUT"
        return None


class EventGate:
    """Cool-down per (employee, direction). The same person seen by two cameras
    within `cross_camera_seconds` is one event, so the effective window is the
    larger of the two settings."""

    def __init__(self, cooldown: float = 120.0, cross_camera: float = 60.0):
        self.window = max(cooldown, cross_camera)
        self._last: Dict[Tuple[str, str], float] = {}

    def set_cooldown(self, cooldown: float, cross_camera: float = 60.0):
        self.window = max(cooldown, cross_camera)

    def allow(self, emp: str, direction: str, now: float) -> bool:
        key = (emp, direction)
        last = self._last.get(key)
        if last is not None and now - last < self.window:
            return False
        self._last[key] = now
        return True
