"""Background loops: event sender, template sync, heartbeat (CON-10..CON-13)."""
import logging
import threading
import time
from datetime import datetime, timezone
from typing import Callable, Optional

from . import MODEL_VERSION, __version__
from .api_client import ApiClient, ApiError, Unauthorized
from .matcher import decode_template
from .store import Store

log = logging.getLogger("connector.sync")


class Revoked(Exception):
    pass


class EventSender:
    """Sends queued events in batches. Removes an event only after the server
    answers 'saved', 'duplicate' or a permanent 'rejected'. Back-off 2 s -> 5 min."""

    def __init__(self, store: Store, api: ApiClient, connector_id: str):
        self.store, self.api, self.connector_id = store, api, connector_id
        self.backoff = 2.0
        self.rejected = []

    def send_once(self) -> int:
        """Try one batch. Returns number of events removed from the queue."""
        s = self.store.settings()
        batch = self.store.peek(s["batch_size"])
        if not batch:
            return 0
        resp = self.api.post_events(self.connector_id, batch)   # may raise
        done = []
        for r in resp.get("results", []):
            st = r.get("status")
            if st in ("saved", "duplicate"):
                done.append(r["event_id"])
            elif st == "rejected":
                done.append(r["event_id"])       # permanent: retrying cannot help
                self.rejected.append(r)
                log.warning("event rejected: %s", r)
        self.store.remove(done)
        return len(done)

    def run(self, stop: threading.Event, on_revoked: Callable):
        while not stop.is_set():
            wait = self.store.settings()["send_interval_seconds"]
            try:
                n = self.send_once()
                self.backoff = 2.0
                if n and self.store.queue_size():
                    wait = 0.2       # more waiting: drain quickly
            except Unauthorized:
                on_revoked()
                return
            except ApiError as e:
                wait = e.retry_after or self.backoff
                self.backoff = min(self.backoff * 2, 300.0)
            except Exception as e:  # noqa: BLE001 - network down etc.
                log.info("send failed (%s); retrying in %.0fs", e, self.backoff)
                wait = self.backoff
                self.backoff = min(self.backoff * 2, 300.0)
            stop.wait(wait)


class TemplateSync:
    def __init__(self, store: Store, api: ApiClient, on_changed: Callable):
        self.store, self.api, self.on_changed = store, api, on_changed
        self.model_mismatch = False

    def sync_once(self) -> bool:
        cursor = self.store.get("template_cursor", "") or ""
        r = self.api.get_templates(cursor)
        mv = r.get("model_version")
        if mv and mv != MODEL_VERSION:
            self.model_mismatch = True
            log.error("template model %s != local %s; not applying", mv, MODEL_VERSION)
            return False
        self.model_mismatch = False
        changed = False
        for item in r.get("upserts", []):
            self.store.upsert_template(item["employee_id"], item.get("name", ""), item["templates"])
            changed = True
        for emp in r.get("deletes", []):
            self.store.delete_template(emp)       # removed employees deleted at once
            changed = True
        if r.get("cursor"):
            self.store.set("template_cursor", r["cursor"])
        if changed:
            self.on_changed()
        return changed

    def run(self, stop: threading.Event, on_revoked: Callable):
        while not stop.is_set():
            try:
                self.sync_once()
            except Unauthorized:
                on_revoked()
                return
            except Exception as e:  # noqa: BLE001
                log.info("template sync failed: %s", e)
            stop.wait(self.store.settings()["template_sync_seconds"])


def load_matcher_templates(store: Store) -> dict:
    return {eid: [decode_template(t) for t in d["templates"]]
            for eid, d in store.templates().items()}


class Heartbeat:
    def __init__(self, store: Store, api: ApiClient, camera_status: Callable[[], list],
                 on_settings: Callable[[dict], None]):
        self.store, self.api = store, api
        self.camera_status, self.on_settings = camera_status, on_settings
        self.clock_offset = 0.0

    def beat_once(self):
        cpu = mem = None
        try:
            import psutil
            cpu, mem = psutil.cpu_percent(None), psutil.virtual_memory().percent
        except Exception:  # noqa: BLE001
            pass
        sent_at = time.time()
        resp = self.api.heartbeat({
            "version": __version__,
            "model_version": MODEL_VERSION,
            "cameras": self.camera_status(),
            "queue_size": self.store.queue_size(),
            "cpu_percent": cpu, "memory_percent": mem,
            "clock_offset_seconds": round(self.clock_offset, 2),
            "sent_at": datetime.fromtimestamp(sent_at, timezone.utc).isoformat(),
        })
        st = resp.get("server_time")
        if st:
            server = datetime.fromisoformat(st.replace("Z", "+00:00")).timestamp()
            self.clock_offset = sent_at - server      # PC clock minus server clock
        if resp.get("settings"):
            self.store.update_server_settings(resp["settings"])
        self.on_settings(resp)
        return resp

    def run(self, stop: threading.Event, on_revoked: Callable):
        while not stop.is_set():
            try:
                self.beat_once()
            except Unauthorized:
                on_revoked()
                return
            except Exception as e:  # noqa: BLE001
                log.info("heartbeat failed: %s", e)
            stop.wait(self.store.settings()["heartbeat_seconds"])
