"""Command line for setup and running: python -m connector <command>."""
import argparse
import json
import logging
import re
import sys
import time

from . import __version__
from .api_client import ApiClient, ApiError
from .camera import list_usb_cameras
from .config import data_dir
from .rtsp import mask_url
from .store import Store


def _slug(name: str) -> str:
    return "cam_" + re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def setup_logging():
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.FileHandler(data_dir() / "connector.log", encoding="utf-8"),
                  logging.StreamHandler()])


def cmd_pair(a, store):
    api = ApiClient(a.server)
    try:
        r = api.pair(a.company, a.key, a.name)
    except ApiError as e:
        print(f"Pairing failed: {e}")
        return 1
    store.save_pairing(a.server, a.company, a.name, r["connector_id"], r["token"])
    print(f"Paired as {r['connector_id']}")
    return 0


def cmd_add_camera(a, store):
    cam = {"camera_id": a.id or _slug(a.name), "name": a.name, "direction": a.direction.upper(),
           "kind": a.kind}
    if a.kind == "rtsp":
        cam.update(brand=a.brand, device_type=a.device_type, ip=a.ip, port=a.port,
                   username=a.username, password=a.password, channel=a.channel)
    elif a.kind in ("url", "file"):
        cam["rtsp_url"] = a.url
    elif a.kind == "usb":
        cam["usb_index"] = a.usb_index
    if a.door:
        x, y, w, h = [float(v) for v in a.door.split(",")]
        cam["door_area"] = {"x": x, "y": y, "w": w, "h": h}
    if a.line:
        v = [float(x) for x in a.line.split(",")]
        cam["line"] = {"p1": v[0:2], "p2": v[2:4], "inside": v[4:6]}
    store.save_camera(cam)
    print(f"Saved camera {cam['camera_id']}")
    return 0


def cmd_test_camera(a, store):
    from .probe import test_camera
    cam = next((c for c in store.cameras() if c["camera_id"] == a.id), None)
    if not cam:
        print("No such camera")
        return 1
    engine = None
    try:
        from .vision import FaceEngine
        engine = FaceEngine(store.settings())
    except Exception as e:  # noqa: BLE001
        print(f"(face check skipped: {e})")
    r = test_camera(cam, engine)
    jpeg = r.pop("preview_jpeg", b"")
    if jpeg and a.save_preview:
        open(a.save_preview, "wb").write(jpeg)
    print(json.dumps(r, indent=2))
    return 0 if r.get("ok") else 2


def cmd_list(a, store):
    print("paired:", store.paired, "|", store.get("company_code"), store.get("pc_name"))
    for c in store.cameras():
        shown = mask_url(c["rtsp_url"]) if c.get("rtsp_url") else f"{c.get('ip','')}:{c.get('port','')}"
        print(f" - {c['camera_id']}: {c['name']} [{c['direction']}] {c.get('kind')} {shown}")
    print("queue:", store.queue_size(), "| templates:", len(store.templates()))
    return 0


def cmd_usb(a, store):
    print("USB cameras:", list_usb_cameras())
    return 0


def cmd_run(a, store):
    import threading
    from .runner import run_forever
    setup_logging()
    stop = threading.Event()
    # systemd (Linux) and launchd (macOS) stop the service with SIGTERM: finish cleanly
    # so queued events are flushed to the database.
    import signal
    for sig in ("SIGTERM", "SIGHUP"):
        if hasattr(signal, sig):
            signal.signal(getattr(signal, sig), lambda *_: stop.set())
    path = store.path
    store.close()
    try:
        run_forever(stop, store_factory=lambda: Store(path))
    except KeyboardInterrupt:
        stop.set()
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="connector", description=f"Face Attendance Connector {__version__}")
    p.add_argument("--db", help="path to the local database (default: data dir)")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("pair"); s.add_argument("--server", required=True)
    s.add_argument("--company", required=True); s.add_argument("--key", required=True)
    s.add_argument("--name", required=True); s.set_defaults(fn=cmd_pair)

    s = sub.add_parser("add-camera"); s.add_argument("--name", required=True)
    s.add_argument("--id"); s.add_argument("--direction", default="entry",
                   choices=["entry", "exit", "both", "IN", "OUT", "BOTH"])
    s.add_argument("--kind", default="rtsp", choices=["rtsp", "usb", "url", "file"])
    s.add_argument("--brand", default="Hikvision"); s.add_argument("--device-type", default="NVR")
    s.add_argument("--ip"); s.add_argument("--port", type=int, default=554)
    s.add_argument("--username", default=""); s.add_argument("--password", default="")
    s.add_argument("--channel", type=int, default=1); s.add_argument("--url")
    s.add_argument("--usb-index", type=int, default=0)
    s.add_argument("--door", help="x,y,w,h as 0..1 fractions")
    s.add_argument("--line", help="x1,y1,x2,y2,insideX,insideY (0..1) for Both cameras")
    s.set_defaults(fn=cmd_add_camera)

    s = sub.add_parser("test-camera"); s.add_argument("id"); s.add_argument("--save-preview")
    s.set_defaults(fn=cmd_test_camera)
    sub.add_parser("list").set_defaults(fn=cmd_list)
    sub.add_parser("usb").set_defaults(fn=cmd_usb)
    sub.add_parser("run").set_defaults(fn=cmd_run)

    a = p.parse_args(argv)
    if getattr(a, "direction", None):
        a.direction = {"entry": "IN", "exit": "OUT", "both": "BOTH"}.get(a.direction, a.direction)
    store = Store(a.db) if a.db else Store()
    return a.fn(a, store)


if __name__ == "__main__":
    sys.exit(main())
