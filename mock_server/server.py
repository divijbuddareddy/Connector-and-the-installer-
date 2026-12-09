"""Stand-in for the HRMS Attendance API (PRD section 9) used to develop and test
the Connector before the real backend exists. Not for production.

Run:  python -m mock_server.server --port 8099
Admin helpers (not part of the real API) live under /admin/*.
"""
import argparse
import hashlib
import json
import secrets
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

MODEL_VERSION = "sface-2021dec"


def _h(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


class State:
    def __init__(self):
        self.lock = threading.Lock()
        self.companies = {"ABC_PVT_LTD": {"employees": {}, "cameras": {}, "events": {}, "tpl_log": [],
                                          "settings": {}, "consent_withdrawn": set()}}
        self.setup_keys = {}        # key_hash -> {company, expires, used}
        self.connectors = {}        # token_hash -> {id, company, status, last_heartbeat, health}
        self.rate = {}              # connector_id -> [timestamps]
        self.rate_limit = 60
        self.counter = 0

    def next_cursor(self):
        self.counter += 1
        return f"{datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}#{self.counter}"


STATE = State()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    # ---- helpers ----
    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b""
        return json.loads(raw) if raw else {}

    def _send(self, code, obj, headers=None):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _auth(self):
        h = self.headers.get("Authorization", "")
        if not h.startswith("Bearer "):
            return None
        c = STATE.connectors.get(_h(h[7:]))
        return c if c and c["status"] == "active" else None

    # ---- routing ----
    def do_POST(self):
        self._route("POST")

    def do_PUT(self):
        self._route("PUT")

    def do_GET(self):
        self._route("GET")

    def _route(self, method):
        u = urlparse(self.path)
        path, q = u.path, parse_qs(u.query)
        try:
            if path.startswith("/admin/"):
                return self._admin(method, path, q)
            if (method, path) == ("POST", "/api/attendance/connectors/pair"):
                return self._pair()
            conn = self._auth()
            if not conn:
                return self._send(401, {"error": "unauthorized"})
            with STATE.lock:
                now = time.time()
                ts = [t for t in STATE.rate.get(conn["id"], []) if now - t < 60]
                if len(ts) >= STATE.rate_limit:
                    return self._send(429, {"error": "rate_limited"}, {"Retry-After": "2"})
                ts.append(now)
                STATE.rate[conn["id"]] = ts
            if (method, path) == ("POST", "/api/attendance/connectors/heartbeat"):
                return self._heartbeat(conn)
            if (method, path) == ("PUT", "/api/attendance/connectors/cameras"):
                return self._cameras(conn)
            if (method, path) == ("GET", "/api/attendance/templates"):
                return self._templates(conn, q)
            if (method, path) == ("POST", "/api/attendance/events"):
                return self._events(conn)
            self._send(404, {"error": "not_found"})
        except json.JSONDecodeError:
            self._send(400, {"error": "bad_json"})

    # ---- real endpoints ----
    def _pair(self):
        b = self._body()
        with STATE.lock:
            rec = STATE.setup_keys.get(_h(b.get("setup_key", "")))
            if (not rec or rec["used"] or rec["company"] != b.get("company_code")
                    or rec["expires"] < time.time()):
                return self._send(403, {"error": "invalid_setup_key"})
            rec["used"] = True
            token = "ct_" + secrets.token_urlsafe(32)
            cid = "c_" + uuid.uuid4().hex[:8]
            STATE.connectors[_h(token)] = {"id": cid, "company": rec["company"], "status": "active",
                                           "name": b.get("pc_name"), "last_heartbeat": None, "health": {}}
        self._send(200, {"connector_id": cid, "token": token})

    def _heartbeat(self, conn):
        b = self._body()
        with STATE.lock:
            conn["last_heartbeat"] = time.time()
            conn["health"] = b
            co = STATE.companies[conn["company"]]
            cams = [{"camera_id": k, "name": v["name"], "direction": v["direction"]}
                    for k, v in co["cameras"].items() if v.get("override")]
            for k in list(co["cameras"]):
                co["cameras"][k].pop("override", None)
            settings = dict(co["settings"])
        self._send(200, {"server_time": datetime.now(timezone.utc).isoformat(),
                         "settings": settings, "cameras": cams})

    def _cameras(self, conn):
        b = self._body()
        with STATE.lock:
            co = STATE.companies[conn["company"]]
            for c in b.get("cameras", []):
                co["cameras"][c["camera_id"]] = {"name": c.get("name"), "direction": c.get("direction"),
                                                 "connector": conn["id"]}
        self._send(200, {"ok": True})

    def _templates(self, conn, q):
        since = (q.get("since") or [""])[0]
        with STATE.lock:
            co = STATE.companies[conn["company"]]
            upserts, deletes = [], []
            start = int(since.split("#")[1]) if "#" in since else 0
            for seq, kind, emp in co["tpl_log"]:
                if seq <= start:
                    continue
                if kind == "up" and emp in co["employees"]:
                    e = co["employees"][emp]
                    upserts.append({"employee_id": emp, "name": e["name"], "templates": e["templates"]})
                elif kind == "del":
                    deletes.append(emp)
            cursor = f"mock#{STATE.counter}"
        self._send(200, {"cursor": cursor, "model_version": MODEL_VERSION,
                         "upserts": upserts, "deletes": deletes})

    def _events(self, conn):
        b = self._body()
        evs = b.get("events")
        if not isinstance(evs, list) or len(evs) > 100:
            return self._send(400, {"error": "bad_batch"})
        results = []
        now = datetime.now(timezone.utc)
        with STATE.lock:
            co = STATE.companies[conn["company"]]
            for e in evs:
                eid = e.get("event_id")
                if eid in co["events"]:
                    results.append({"event_id": eid, "status": "duplicate"})
                    continue
                if e.get("employee_id") not in co["employees"]:
                    results.append({"event_id": eid, "status": "rejected", "reason": "unknown_employee"})
                    continue
                if e.get("employee_id") in co["consent_withdrawn"]:
                    results.append({"event_id": eid, "status": "rejected", "reason": "no_consent"})
                    continue
                if e.get("camera_id") not in co["cameras"]:
                    results.append({"event_id": eid, "status": "rejected", "reason": "unknown_camera"})
                    continue
                try:
                    t = datetime.fromisoformat(e["occurred_at"])
                except Exception:  # noqa: BLE001
                    results.append({"event_id": eid, "status": "rejected", "reason": "bad_time"})
                    continue
                if t < now - timedelta(days=7) or t > now + timedelta(minutes=5):
                    results.append({"event_id": eid, "status": "rejected", "reason": "bad_time"})
                    continue
                e = dict(e, received_at=now.isoformat(), connector_id=conn["id"])
                co["events"][eid] = e
                results.append({"event_id": eid, "status": "saved"})
        self._send(200, {"results": results})

    # ---- admin (test helpers, not part of the real API) ----
    def _admin(self, method, path, q):
        b = self._body() if method in ("POST", "PUT") else {}
        co = STATE.companies.setdefault(b.get("company", "ABC_PVT_LTD"),
                                        {"employees": {}, "cameras": {}, "events": {}, "tpl_log": [],
                                         "settings": {}, "consent_withdrawn": set()})
        with STATE.lock:
            if path == "/admin/setup-key":
                key = (b.get("key") or secrets.token_hex(4).upper())
                STATE.setup_keys[_h(key)] = {"company": b.get("company", "ABC_PVT_LTD"), "used": False,
                                             "expires": time.time() + b.get("ttl", 86400)}
                return self._send(200, {"setup_key": key})
            if path == "/admin/enroll":
                co["employees"][b["employee_id"]] = {"name": b.get("name", ""), "templates": b["templates"]}
                STATE.counter += 1
                co["tpl_log"].append((STATE.counter, "up", b["employee_id"]))
                return self._send(200, {"ok": True})
            if path == "/admin/delete-employee":
                co["employees"].pop(b["employee_id"], None)
                STATE.counter += 1
                co["tpl_log"].append((STATE.counter, "del", b["employee_id"]))
                return self._send(200, {"ok": True})
            if path == "/admin/revoke":
                for c in STATE.connectors.values():
                    c["status"] = "revoked"
                return self._send(200, {"ok": True})
            if path == "/admin/settings":
                co["settings"].update(b.get("settings", {}))
                return self._send(200, {"ok": True})
            if path == "/admin/set-camera":
                co["cameras"][b["camera_id"]].update(b["fields"], override=True)
                return self._send(200, {"ok": True})
            if path == "/admin/rate-limit":
                STATE.rate_limit = b["limit"]
                return self._send(200, {"ok": True})
            if path == "/admin/events":
                return self._send(200, {"events": list(co["events"].values())})
            if path == "/admin/connectors":
                return self._send(200, {"connectors": list(STATE.connectors.values())})
        self._send(404, {"error": "no_admin_route"})


def start(port: int = 0):
    """Start in a background thread. Returns (server, base_url)."""
    global STATE
    STATE = State()
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8099)
    args = ap.parse_args()
    srv = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"Mock HRMS attendance API on http://127.0.0.1:{args.port}")
    STATE.setup_keys[_h("TEST-KEY1")] = {"company": "ABC_PVT_LTD", "used": False, "expires": time.time() + 86400}
    print("Dev setup key (company ABC_PVT_LTD): TEST-KEY1")
    srv.serve_forever()
