"""Template service used by the HRMS enrollment screen."""
import base64
import json
import os
import threading
import urllib.error
import urllib.request

import cv2
import numpy as np
import pytest

from connector.config import models_dir
from connector.matcher import decode_template
from template_service.server import make_server

PHOTO = os.environ.get("FACECONN_TEST_FACE")
KEY = "k" * 20


@pytest.fixture
def svc():
    srv = make_server("127.0.0.1", 0, KEY)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def post(url, body, key=KEY):
    req = urllib.request.Request(url + "/templates", json.dumps(body).encode(),
                                 {"Content-Type": "application/json", "X-Service-Key": key})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_wrong_key_and_bad_body(svc):
    assert post(svc, {"images": ["x"]}, key="nope")[0] == 401
    assert post(svc, {"images": []})[0] == 400
    assert post(svc, {"nothing": 1})[0] == 400
    assert post(svc, {"images": ["x"] * 9})[0] == 400


@pytest.mark.skipif(not (PHOTO and os.path.exists(PHOTO) and (models_dir() / "sface.onnx").exists()),
                    reason="needs FACECONN_TEST_FACE photo and models/")
def test_templates_from_real_photo(svc):
    good = base64.b64encode(open(PHOTO, "rb").read()).decode()
    blank = base64.b64encode(cv2.imencode(".jpg", np.full((300, 300, 3), 127, np.uint8))[1].tobytes()).decode()
    code, r = post(svc, {"images": [good, blank, "not-an-image"]})
    assert code == 200 and r["model_version"] == "sface-2021dec"
    ok, none_, junk = r["results"]
    assert ok["ok"] and decode_template(ok["template"]).shape == (128,)
    assert not none_["ok"] and "no face" in none_["reason"]
    assert not junk["ok"]
