"""Local enrollment: turn a folder of employee photos into face templates.

File names:  EMP023_1.jpg, EMP023_2.jpg  ->  employee EMP023 (several photos each)
             EMP023.jpg                   ->  employee EMP023
An optional name can be put in the middle:  EMP023_Priya Sharma_1.jpg
This is the offline version of the HR enrollment screen (PRD HR-01) for testing the
Connector before the HRMS has its enrollment pages.
"""
import re
from pathlib import Path
from typing import Dict, List

import cv2
import numpy as np

from .matcher import encode_template
from .store import Store

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
_NUM = re.compile(r"_\d+$")


def parse_name(stem: str):
    """'EMP023_Priya Sharma_2' -> ('EMP023', 'Priya Sharma')."""
    stem = _NUM.sub("", stem)
    parts = [p for p in re.split(r"[_]", stem) if p]
    emp = parts[0].strip()
    name = " ".join(parts[1:]).strip()
    return emp, name


def _read(path: Path):
    data = np.fromfile(str(path), dtype=np.uint8)      # works with non-ASCII Windows paths
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


def template_from_image(engine, img):
    """Return (feature or None, reason). Exactly one clear, front-facing face is required."""
    faces = engine.detect(img)
    if not faces:
        return None, "no face found"
    if len(faces) > 1:
        return None, f"{len(faces)} faces in the photo (use one person per photo)"
    f = faces[0]
    if not engine.passes_quality(img, f):
        return None, "face too small, blurry or turned away"
    return engine.embed(img, f), ""


def enroll_folder(store: Store, folder, engine=None, replace: bool = True) -> Dict:
    """Enroll every photo in `folder`. Returns a report:
    {"employees": {id: n_templates}, "files": [(filename, ok, message)]}."""
    if engine is None:
        from .vision import FaceEngine
        s = dict(store.settings())
        s["min_eye_distance_px"] = min(s["min_eye_distance_px"], 40)   # ID photos are close-ups, not door shots
        engine = FaceEngine(s)
    folder = Path(folder)
    files = sorted(p for p in folder.iterdir() if p.suffix.lower() in IMAGE_EXT)
    per_emp: Dict[str, List[str]] = {}
    names: Dict[str, str] = {}
    report = []
    for p in files:
        emp, name = parse_name(p.stem)
        img = _read(p)
        if img is None:
            report.append((p.name, False, "cannot read this image"))
            continue
        feat, why = template_from_image(engine, img)
        if feat is None:
            report.append((p.name, False, why))
            continue
        per_emp.setdefault(emp, []).append(encode_template(feat))
        if name:
            names[emp] = name
        report.append((p.name, True, f"added to {emp}"))
    for emp, tpls in per_emp.items():
        old = {} if replace else store.templates().get(emp, {})
        store.upsert_template(emp, names.get(emp) or old.get("name", ""), old.get("templates", []) + tpls)
    return {"employees": {e: len(t) for e, t in per_emp.items()}, "files": report}
