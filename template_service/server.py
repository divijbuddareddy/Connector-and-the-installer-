"""Face template service: turns enrollment photos into face templates for the HRMS.

The HRMS (Node.js) cannot run the face model itself, so it posts the photos here. This uses exactly the same
detector, aligner and model as the Connector (connector.vision), so templates always match.

  POST /templates   header X-Service-Key: <FACE_TEMPLATE_SERVICE_KEY>
                    {"images": ["<base64 jpeg/png>", ...]}   (at most 8, each about 3 MB)
                 -> {"model_version": "sface-2021dec",
                     "results": [{"ok": true, "template": "<base64 float32[128]>"} | {"ok": false, "reason": "..."}]}
  GET  /health   -> {"ok": true}

Photos are processed in memory and never written to disk or logged.
Run:  FACE_TEMPLATE_SERVICE_KEY=secret python -m template_service.server [--host 127.0.0.1] [--port 8099]
Put it behind HTTPS (reverse proxy) when it is not on the same machine as the HRMS.
"""
import argparse
import base64
import hmac
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cv2
import numpy as np

from connector import MODEL_VERSION
from connector.config import DEFAULTS
from connector.enroll import template_from_image
from connector.matcher import encode_template

MAX_IMAGES = 8
MAX_BODY = 40 * 1024 * 1024

_engine = None
_engine_lock = threading.Lock()


def get_engine():
    global _engine
    if _engine is None:
        from connector.vision import FaceEngine
        s = dict(DEFAULTS)
        s["min_eye_distance_px"] = 40       # ID-style close-ups, not door shots
        _engine = FaceEngine(s)
    return _engine


def make_template(b64: str) -> dict:
    try:
        raw = base64.b64decode(b64, validate=False)
        img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    except Exception:  # noqa: BLE001
        img = None
    if img is None:
        return {"ok": False, "reason": "cannot read this image"}
    with _engine_lock:          # OpenCV's detector object is not thread-safe
        feat, why = template_from_image(get_engine(), img)
    if feat is None:
        return {"ok": False, "reason": why}
    return {"ok": True, "template": encode_template(feat)}


def make_handler(service_key: str):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):          # never log request details
            pass

        def _send(self, code, obj):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/health":
                return self._send(200, {"ok": True, "model_version": MODEL_VERSION})
            self._send(404, {"error": "not found"})

        def do_POST(self):
            if self.path != "/templates":
                return self._send(404, {"error": "not found"})
            given = self.headers.get("X-Service-Key", "")
            if not hmac.compare_digest(given.encode(), service_key.encode()):
                return self._send(401, {"error": "unauthorized"})
            try:
                n = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                n = -1
            if n <= 0 or n > MAX_BODY:
                return self._send(413 if n > MAX_BODY else 400, {"error": "bad body size"})
            try:
                body = json.loads(self.rfile.read(n))
                images = body["images"]
                assert isinstance(images, list) and 1 <= len(images) <= MAX_IMAGES
                assert all(isinstance(i, str) for i in images)
            except Exception:  # noqa: BLE001
                return self._send(400, {"error": f"send {{\"images\": [1..{MAX_IMAGES} base64 strings]}}"})
            self._send(200, {"model_version": MODEL_VERSION, "results": [make_template(i) for i in images]})
    return Handler


def make_server(host: str, port: int, service_key: str) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), make_handler(service_key))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8099)
    a = ap.parse_args()
    key = os.environ.get("FACE_TEMPLATE_SERVICE_KEY", "")
    if len(key) < 16:
        sys.exit("Set FACE_TEMPLATE_SERVICE_KEY to a secret of at least 16 characters.")
    get_engine()        # fail fast if the model files are missing
    print(f"template service on http://{a.host}:{a.port}  model={MODEL_VERSION}", flush=True)
    make_server(a.host, a.port, key).serve_forever()


if __name__ == "__main__":
    main()
