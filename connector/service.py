"""Orchestrator: runs cameras, pipelines and the sync loops (the 'service')."""
import logging
import threading
from typing import Dict, Optional

from .api_client import ApiClient
from .camera import CameraWorker
from .decision import EventGate
from .matcher import Matcher
from .pipeline import CameraPipeline
from .store import Store
from .sync import EventSender, Heartbeat, TemplateSync, load_matcher_templates

log = logging.getLogger("connector.service")


class ConnectorService:
    def __init__(self, store: Store, engine_factory=None):
        self.store = store
        self.stop_event = threading.Event()
        self.revoked = threading.Event()
        self.engine_factory = engine_factory or self._default_engine
        s = store.settings()
        self.matcher = Matcher(s["match_threshold"], s["match_margin"])
        self.gate = EventGate(s["cooldown_seconds"], s["cross_camera_seconds"])
        self.workers: Dict[str, CameraWorker] = {}
        self.pipelines: Dict[str, CameraPipeline] = {}
        self.threads = []
        self._cam_lock = threading.Lock()
        self._seen = {}
        self.api: Optional[ApiClient] = None

    @staticmethod
    def _default_engine(settings):
        from .vision import FaceEngine
        return FaceEngine(settings)

    # ---- lifecycle ----
    def start(self):
        if not self.store.paired:
            raise RuntimeError("Not paired. Pair this PC with the HRMS first.")
        self.api = ApiClient(self.store.get("base_url"), self.store.get("token", secret=True))
        cid = self.store.get("connector_id")
        self.reload_matcher()
        self.tsync = TemplateSync(self.store, self.api, self.reload_matcher)
        self.sender = EventSender(self.store, self.api, cid)
        self.hb = Heartbeat(self.store, self.api, self.camera_status, self.apply_server_response)
        try:
            self.api.put_cameras(self._camera_report())
        except Exception as e:  # noqa: BLE001
            log.info("camera report failed: %s", e)
        for target in (self.tsync.run, self.sender.run, self.hb.run):
            t = threading.Thread(target=target, args=(self.stop_event, self._on_revoked), daemon=True)
            t.start()
            self.threads.append(t)
        self._seen = {"cameras": self.store.revision("cameras"), "templates": self.store.revision("templates")}
        self.start_cameras()
        t = threading.Thread(target=self.watch_changes, daemon=True, name="watch-changes")
        t.start()
        self.threads.append(t)
        log.info("connector running with %d camera(s)", len(self.workers))

    def stop(self):
        self.stop_event.set()
        for w in list(self.workers.values()):
            w.stop()

    def _on_revoked(self):
        """CON-02: stop processing, clear templates, wait for re-pairing."""
        log.error("Disconnected by your admin")
        self.revoked.set()
        self.stop()
        self.store.clear_pairing_and_data()

    # ---- cameras ----
    def start_cameras(self):
        s = self.store.settings()
        for cam in self.store.cameras():
            if cam.get("enabled", True) is False:
                continue
            engine = self.engine_factory(s)
            pipe = CameraPipeline(cam, engine, self.matcher, self.gate, s, self.store.enqueue)
            worker = CameraWorker(cam, lambda f, t, p=pipe: p.process(f, t),
                                  s["process_fps"], s["camera_retry_seconds"])
            self.pipelines[cam["camera_id"]] = pipe
            self.workers[cam["camera_id"]] = worker
            worker.start()

    def reload_cameras(self):
        """Apply camera edits made in the settings window without restarting the service."""
        with self._cam_lock:
            old = list(self.workers.values())
            for w in old:
                w.stop()
            for w in old:
                w.join(timeout=5)
            self.workers.clear()
            self.pipelines.clear()
            self.start_cameras()
        try:
            if self.api:
                self.api.put_cameras(self._camera_report())
        except Exception as e:  # noqa: BLE001
            log.info("camera report failed: %s", e)
        log.info("cameras reloaded: %d camera(s)", len(self.workers))

    def watch_changes(self, poll_seconds: float = 3.0):
        """Pick up cameras / employees saved by the settings window (a separate process)."""
        while not self.stop_event.wait(poll_seconds):
            try:
                cams, tpl = self.store.revision("cameras"), self.store.revision("templates")
                if tpl != self._seen.get("templates"):
                    self._seen["templates"] = tpl
                    self.reload_matcher()
                if cams != self._seen.get("cameras"):
                    self._seen["cameras"] = cams
                    self.reload_cameras()
            except Exception:  # noqa: BLE001 - never kill the watcher
                log.exception("change watcher failed")

    def _camera_report(self):
        return [{"camera_id": c["camera_id"], "name": c["name"], "direction": c["direction"]}
                for c in self.store.cameras()]

    def camera_status(self):
        out = []
        for cid, w in self.workers.items():
            p = self.pipelines.get(cid)
            out.append({"camera_id": cid, "status": w.status, "fps": round(w.fps, 1),
                        "too_dark": bool(p and p.too_dark), "error": w.last_error})
        return out

    # ---- changes from the server ----
    def reload_matcher(self):
        s = self.store.settings()
        self.matcher.threshold, self.matcher.margin = s["match_threshold"], s["match_margin"]
        self.matcher.load(load_matcher_templates(self.store))
        log.info("templates loaded: %d employee(s)", self.matcher.size)

    def apply_server_response(self, resp: dict):
        s = self.store.settings()
        self.gate.set_cooldown(s["cooldown_seconds"], s["cross_camera_seconds"])
        for upd in resp.get("cameras", []):          # HR renamed / changed direction (HR-02)
            for cam in self.store.cameras():
                if cam["camera_id"] == upd.get("camera_id"):
                    cam.update({k: upd[k] for k in ("name", "direction") if k in upd})
                    self.store.save_camera(cam)
                    self._seen["cameras"] = self.store.revision("cameras")   # our own edit: no restart
                    p = self.pipelines.get(cam["camera_id"])
                    if p and "direction" in upd:
                        p.direction = upd["direction"]
