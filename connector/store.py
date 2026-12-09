"""Local encrypted storage: settings, cameras, templates and the offline queue.

One SQLite file. Anything sensitive (token, camera passwords, templates, queued
events) is encrypted with connector.secure before it is written (SEC-05).
"""
import base64
import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Optional

from . import secure
from .config import DEFAULTS, data_dir

SCHEMA = """
CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v BLOB);
CREATE TABLE IF NOT EXISTS cameras (camera_id TEXT PRIMARY KEY, data BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS templates (employee_id TEXT PRIMARY KEY, data BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS queue (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  event_id TEXT UNIQUE NOT NULL,
  payload BLOB NOT NULL,
  created_at REAL NOT NULL);
"""


class Store:
    def __init__(self, path: Optional[Path] = None):
        self.path = Path(path) if path else data_dir() / "connector.db"
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(self.path), check_same_thread=False)
        self._db.executescript(SCHEMA)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.commit()

    # ---- key/value ----
    def set(self, key: str, value, secret: bool = False):
        raw = json.dumps(value).encode()
        blob = secure.protect(raw) if secret else raw
        with self._lock:
            self._db.execute("INSERT OR REPLACE INTO kv(k,v) VALUES(?,?)", (key, blob))
            self._db.commit()

    def get(self, key: str, default=None, secret: bool = False):
        with self._lock:
            row = self._db.execute("SELECT v FROM kv WHERE k=?", (key,)).fetchone()
        if not row:
            return default
        raw = secure.unprotect(row[0]) if secret else row[0]
        return json.loads(raw)

    def delete(self, key: str):
        with self._lock:
            self._db.execute("DELETE FROM kv WHERE k=?", (key,))
            self._db.commit()

    # ---- change counter: lets the service notice edits made by the settings window ----
    def _bump(self, what: str):
        self._db.execute("INSERT OR REPLACE INTO kv(k,v) VALUES(?,?)",
                         ("rev_" + what, json.dumps(time.time_ns()).encode()))

    def revision(self, what: str):
        return self.get("rev_" + what, 0)

    # ---- pairing ----
    @property
    def paired(self) -> bool:
        return bool(self.get("token", secret=True))

    def save_pairing(self, base_url, company_code, pc_name, connector_id, token):
        self.set("base_url", base_url)
        self.set("company_code", company_code)
        self.set("pc_name", pc_name)
        self.set("connector_id", connector_id)
        self.set("token", token, secret=True)

    def clear_pairing_and_data(self):
        """CON-02: revoked -> forget token and delete templates."""
        with self._lock:
            for k in ("token", "connector_id", "template_cursor", "model_version"):
                self._db.execute("DELETE FROM kv WHERE k=?", (k,))
            self._db.execute("DELETE FROM templates")
            self._db.commit()

    # ---- settings pushed by the server (cooldown etc.) ----
    def settings(self) -> dict:
        s = dict(DEFAULTS)
        s.update(self.get("server_settings", {}) or {})
        return s

    def update_server_settings(self, new: dict):
        cur = self.get("server_settings", {}) or {}
        cur.update({k: v for k, v in new.items() if k in DEFAULTS})
        self.set("server_settings", cur)

    # ---- cameras (password encrypted, never sent anywhere) ----
    def save_camera(self, cam: dict):
        data = dict(cam)
        if data.get("password"):
            data["password"] = base64.b64encode(secure.protect_str(data["password"])).decode()
        if data.get("rtsp_url"):
            data["rtsp_url"] = base64.b64encode(secure.protect_str(data["rtsp_url"])).decode()
        blob = secure.protect(json.dumps(data).encode())
        with self._lock:
            self._db.execute("INSERT OR REPLACE INTO cameras(camera_id,data) VALUES(?,?)",
                             (cam["camera_id"], blob))
            self._bump("cameras")
            self._db.commit()

    def cameras(self) -> list:
        with self._lock:
            rows = self._db.execute("SELECT data FROM cameras ORDER BY camera_id").fetchall()
        out = []
        for (blob,) in rows:
            d = json.loads(secure.unprotect(blob))
            for f in ("password", "rtsp_url"):
                if d.get(f):
                    d[f] = secure.unprotect_str(base64.b64decode(d[f]))
            out.append(d)
        return out

    def delete_camera(self, camera_id: str):
        with self._lock:
            self._db.execute("DELETE FROM cameras WHERE camera_id=?", (camera_id,))
            self._bump("cameras")
            self._db.commit()

    # ---- templates ----
    def upsert_template(self, employee_id: str, name: str, templates_b64: list):
        blob = secure.protect(json.dumps({"name": name, "templates": templates_b64}).encode())
        with self._lock:
            self._db.execute("INSERT OR REPLACE INTO templates(employee_id,data) VALUES(?,?)",
                             (employee_id, blob))
            self._bump("templates")
            self._db.commit()

    def delete_template(self, employee_id: str):
        with self._lock:
            self._db.execute("DELETE FROM templates WHERE employee_id=?", (employee_id,))
            self._bump("templates")
            self._db.commit()

    def templates(self) -> dict:
        with self._lock:
            rows = self._db.execute("SELECT employee_id,data FROM templates").fetchall()
        return {eid: json.loads(secure.unprotect(blob)) for eid, blob in rows}

    # ---- offline queue (CON-11) ----
    def enqueue(self, event: dict) -> bool:
        blob = secure.protect(json.dumps(event).encode())
        with self._lock:
            try:
                self._db.execute("INSERT INTO queue(event_id,payload,created_at) VALUES(?,?,?)",
                                 (event["event_id"], blob, time.time()))
                self._db.commit()
                return True
            except sqlite3.IntegrityError:
                return False

    def peek(self, n: int) -> list:
        with self._lock:
            rows = self._db.execute(
                "SELECT payload FROM queue ORDER BY id LIMIT ?", (n,)).fetchall()
        return [json.loads(secure.unprotect(r[0])) for r in rows]

    def remove(self, event_ids: list):
        if not event_ids:
            return
        with self._lock:
            self._db.executemany("DELETE FROM queue WHERE event_id=?", [(e,) for e in event_ids])
            self._db.commit()

    def queue_size(self) -> int:
        with self._lock:
            return self._db.execute("SELECT COUNT(*) FROM queue").fetchone()[0]

    def purge_old(self, keep_days: int):
        keep_days = max(keep_days, 7)  # never below the 7-day guarantee
        cutoff = time.time() - keep_days * 86400
        with self._lock:
            self._db.execute("DELETE FROM queue WHERE created_at < ?", (cutoff,))
            self._db.commit()

    def close(self):
        with self._lock:
            self._db.close()
