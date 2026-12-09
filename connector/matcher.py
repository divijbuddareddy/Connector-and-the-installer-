"""Template matching (PRD section 11): cosine similarity, best template per
employee, threshold + margin over the second-best person."""
import base64
from typing import Dict, List, Optional, Tuple

import numpy as np


def decode_template(b64: str) -> np.ndarray:
    v = np.frombuffer(base64.b64decode(b64), dtype=np.float32).copy()
    return v


def encode_template(v: np.ndarray) -> str:
    return base64.b64encode(np.asarray(v, dtype=np.float32).tobytes()).decode()


def _norm(m: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(m, axis=-1, keepdims=True)
    n[n == 0] = 1.0
    return m / n


class Matcher:
    def __init__(self, threshold: float = 0.363, margin: float = 0.05):
        self.threshold = threshold
        self.margin = margin
        self._mat = np.zeros((0, 128), dtype=np.float32)
        self._owner: List[str] = []
        self._emps: List[str] = []

    def load(self, templates: Dict[str, List[np.ndarray]]):
        rows, owner = [], []
        for emp, vecs in templates.items():
            for v in vecs:
                rows.append(np.asarray(v, dtype=np.float32).reshape(-1))
                owner.append(emp)
        self._mat = _norm(np.stack(rows)) if rows else np.zeros((0, 128), dtype=np.float32)
        self._owner = owner
        self._emps = sorted(set(owner))

    @property
    def size(self) -> int:
        return len(self._emps)

    def match(self, feature: np.ndarray) -> Tuple[Optional[str], float]:
        """Return (employee_id or None, best_score)."""
        if not len(self._owner):
            return None, 0.0
        f = _norm(np.asarray(feature, dtype=np.float32).reshape(1, -1))[0]
        scores = self._mat @ f
        best: Dict[str, float] = {}
        for s, e in zip(scores, self._owner):
            if s > best.get(e, -2.0):
                best[e] = float(s)
        ranked = sorted(best.items(), key=lambda kv: kv[1], reverse=True)
        top_emp, top = ranked[0]
        second = ranked[1][1] if len(ranked) > 1 else -1.0
        if top >= self.threshold and (top - second) >= self.margin:
            return top_emp, top
        return None, top
