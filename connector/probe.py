"""Test connection (CON-06): live frame, resolution, fps, face size and clear errors."""
import hashlib
import re
import socket
import time
from typing import Optional
from urllib.parse import urlparse, unquote

import cv2

from .camera import open_capture, source_target


def _digest_header(method, uri, user, pw, www_auth):
    f = dict(re.findall(r'(\w+)="?([^",]+)"?', www_auth))
    ha1 = hashlib.md5(f"{user}:{f.get('realm','')}:{pw}".encode()).hexdigest()
    ha2 = hashlib.md5(f"{method}:{uri}".encode()).hexdigest()
    resp = hashlib.md5(f"{ha1}:{f.get('nonce','')}:{ha2}".encode()).hexdigest()
    return (f'Digest username="{user}", realm="{f.get("realm","")}", nonce="{f.get("nonce","")}", '
            f'uri="{uri}", response="{resp}"')


def rtsp_check(url: str, timeout: float = 5.0) -> dict:
    """Raw RTSP DESCRIBE to tell apart the usual setup mistakes."""
    u = urlparse(url)
    host, port = u.hostname, u.port or 554
    user, pw = unquote(u.username or ""), unquote(u.password or "")
    clean = f"rtsp://{host}:{port}{u.path or '/'}" + (f"?{u.query}" if u.query else "")
    try:
        s = socket.create_connection((host, port), timeout=timeout)
    except socket.timeout:
        return {"ok": False, "error": "ip_unreachable", "message": "Camera IP not reachable (timeout)."}
    except ConnectionRefusedError:
        return {"ok": False, "error": "rtsp_off", "message": "Connection refused. Is RTSP enabled / is the port right?"}
    except OSError as e:
        return {"ok": False, "error": "ip_unreachable", "message": f"Camera IP not reachable ({e})."}
    try:
        s.settimeout(timeout)

        def send(cseq, extra=""):
            s.sendall((f"DESCRIBE {clean} RTSP/1.0\r\nCSeq: {cseq}\r\nAccept: application/sdp\r\n{extra}\r\n").encode())
            data = b""
            while b"\r\n\r\n" not in data:
                chunk = s.recv(4096)
                if not chunk:
                    break
                data += chunk
            return data.decode("latin1", "replace")

        resp = send(1)
        code = int(resp.split(" ", 2)[1]) if resp.startswith("RTSP/") else 0
        if code == 401:
            m = re.search(r"WWW-Authenticate:\s*(.+)", resp, re.I)
            if not user or not m or "digest" not in m.group(1).lower():
                # basic auth
                import base64
                extra = f"Authorization: Basic {base64.b64encode(f'{user}:{pw}'.encode()).decode()}\r\n"
            else:
                extra = f"Authorization: {_digest_header('DESCRIBE', clean, user, pw, m.group(1))}\r\n"
            resp = send(2, extra)
            code = int(resp.split(" ", 2)[1]) if resp.startswith("RTSP/") else 0
            if code == 401:
                return {"ok": False, "error": "wrong_password", "message": "Wrong username or password."}
        if code == 404:
            return {"ok": False, "error": "wrong_channel", "message": "Channel/stream not found on the device."}
        if code != 200:
            return {"ok": False, "error": "rtsp_error", "message": f"Camera answered RTSP {code}."}
        return {"ok": True, "sdp": resp}
    except socket.timeout:
        return {"ok": False, "error": "ip_unreachable", "message": "Camera did not answer in time."}
    finally:
        s.close()


def test_camera(cam: dict, engine=None) -> dict:
    """Return {ok, error, message, width, height, fps, face_size, preview_jpeg}."""
    result = {"ok": False}
    target = source_target(cam)
    if isinstance(target, str) and target.lower().startswith("rtsp"):
        chk = rtsp_check(target)
        if not chk["ok"]:
            return chk
    cap = open_capture(cam)
    try:
        if not cap.isOpened():
            return {"ok": False, "error": "cannot_open", "message": "Could not open the stream."}
        frame, t0, n = None, time.time(), 0
        while time.time() - t0 < 4.0:
            ok, f = cap.read()
            if ok:
                frame, n = f, n + 1
            elif frame is None and time.time() - t0 > 3:
                break
        if frame is None:
            return {"ok": False, "error": "unsupported_codec",
                    "message": "Connected but no picture. Codec may be unsupported; try the sub-stream."}
        h, w = frame.shape[:2]
        elapsed = max(time.time() - t0, 0.001)
        result.update(ok=True, width=w, height=h, fps=round(n / elapsed, 1))
        result["face_size"] = "No face in view"
        if engine is not None:
            faces = engine.faces(frame, check_quality=False)
            if faces:
                best = max(faces, key=lambda f: f.eye_distance)
                result["eye_distance_px"] = round(best.eye_distance)
                result["face_size"] = "Good" if best.eye_distance >= 80 else "Too small - move or zoom the camera"
        okj, buf = cv2.imencode(".jpg", frame)
        result["preview_jpeg"] = bytes(buf) if okj else b""
        return result
    finally:
        cap.release()
