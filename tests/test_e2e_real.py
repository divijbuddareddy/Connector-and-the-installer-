"""End to end with the REAL face models and a video file standing in for a camera.
Needs a photo with one clear face: set FACECONN_TEST_FACE=path/to/photo.jpg (skipped otherwise)."""
import os
import time

import cv2
import numpy as np
import pytest

from connector.api_client import ApiClient
from connector.config import DEFAULTS, models_dir
from connector.matcher import encode_template
from connector.service import ConnectorService
from tests.helpers import admin

PHOTO = os.environ.get("FACECONN_TEST_FACE")
pytestmark = pytest.mark.skipif(
    not (PHOTO and os.path.exists(PHOTO) and (models_dir() / "sface.onnx").exists()),
    reason="needs FACECONN_TEST_FACE photo and models/ downloaded")


def make_video(path, img, n=15, fps=8):
    h, w = img.shape[:2]
    vw = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    for _ in range(n):
        vw.write(img)
    vw.release()


def test_real_models_recognise_enrolled_person_and_ignore_stranger(server, store, tmp_path):
    from connector.vision import FaceEngine
    img = cv2.resize(cv2.imread(PHOTO), None, fx=2, fy=2)         # big enough to pass the 80 px gate
    eng = FaceEngine(dict(DEFAULTS))
    faces = eng.faces(img)
    assert len(faces) == 1, "photo must contain exactly one usable face"

    # server side: enroll the person
    admin(server, "/admin/setup-key", {"key": "E2E"})
    r = ApiClient(server).pair("ABC_PVT_LTD", "E2E", "Test PC")
    store.save_pairing(server, "ABC_PVT_LTD", "Test PC", r["connector_id"], r["token"])
    admin(server, "/admin/enroll", {"employee_id": "EMP023", "name": "Ravi Kumar",
                                    "templates": [encode_template(faces[0].feature)]})

    # camera = video of that person at the door; second camera = a blank scene (no one)
    make_video(tmp_path / "door.mp4", img)
    make_video(tmp_path / "empty.mp4", np.full_like(img, 90))
    store.save_camera({"camera_id": "cam_door", "name": "Main door", "direction": "IN",
                       "kind": "file", "rtsp_url": str(tmp_path / "door.mp4")})
    store.save_camera({"camera_id": "cam_empty", "name": "Empty", "direction": "OUT",
                       "kind": "file", "rtsp_url": str(tmp_path / "empty.mp4")})
    store.set("server_settings", {"send_interval_seconds": 0.2})

    svc = ConnectorService(store)
    svc.start()
    try:
        deadline = time.time() + 40
        events = []
        while time.time() < deadline:
            events = admin(server, "/admin/events")["events"]
            if events:
                break
            time.sleep(0.3)
        time.sleep(1.5)
        events = admin(server, "/admin/events")["events"]
    finally:
        svc.stop()

    assert len(events) == 1, events                      # linger in view -> exactly one event
    e = events[0]
    assert e["employee_id"] == "EMP023" and e["direction"] == "IN" and e["camera_id"] == "cam_door"
    assert e["confidence"] > 0.9 and e["model_version"] == "sface-2021dec"
    assert store.queue_size() == 0
