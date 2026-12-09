"""Supervisor loop shared by the Windows service and `connector run`:
waits until paired, runs the service, and after a revocation waits for re-pairing."""
import logging
import threading

from .service import ConnectorService
from .store import Store

log = logging.getLogger("connector.runner")


def run_forever(stop: threading.Event, store_factory=Store, poll_seconds: float = 15):
    while not stop.is_set():
        store = store_factory()
        try:
            if not store.paired:
                log.info("Not paired yet; waiting for pairing")
                stop.wait(poll_seconds)
                continue
            svc = ConnectorService(store)
            try:
                svc.start()
            except Exception:  # noqa: BLE001 - never let the service die
                log.exception("start failed; retrying")
                svc.stop()
                stop.wait(poll_seconds)
                continue
            while not stop.is_set() and not svc.revoked.is_set():
                stop.wait(1)
            svc.stop()
            if svc.revoked.is_set():
                log.error("Disconnected by your admin; waiting for a new setup key")
        finally:
            store.close()
