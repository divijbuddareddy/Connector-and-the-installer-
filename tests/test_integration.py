import threading
import time
import uuid
from datetime import datetime, timedelta

import numpy as np
import pytest

from connector.api_client import ApiClient, ApiError, Unauthorized
from connector.decision import EventGate
from connector.matcher import Matcher, encode_template
from connector.pipeline import CameraPipeline, now_iso
from connector.sync import EventSender, Heartbeat, TemplateSync, load_matcher_templates
from connector.vision import Face
from tests.helpers import admin


def pair(server, store, key="K1"):
    admin(server, "/admin/setup-key", {"key": key})
    r = ApiClient(server).pair("ABC_PVT_LTD", key, "Pune PC")
    store.save_pairing(server, "ABC_PVT_LTD", "Pune PC", r["connector_id"], r["token"])
    api = ApiClient(server, r["token"])
    api.put_cameras([{"camera_id": "cam1", "name": "Main", "direction": "IN"}])
    return api, r["connector_id"]


def ev(emp="EMP1", **kw):
    e = {"event_id": str(uuid.uuid4()), "employee_id": emp, "camera_id": "cam1", "direction": "IN",
         "occurred_at": now_iso(), "confidence": 0.9, "model_version": "sface-2021dec"}
    e.update(kw)
    return e


def enroll(server, emp="EMP1"):
    admin(server, "/admin/enroll", {"employee_id": emp, "name": emp,
                                    "templates": [encode_template(np.ones(128, np.float32))]})


def test_pairing_single_use_and_wrong_key(server, store):
    admin(server, "/admin/setup-key", {"key": "ONCE"})
    api = ApiClient(server)
    assert api.pair("ABC_PVT_LTD", "ONCE", "PC")["token"]
    with pytest.raises(ApiError) as e:
        api.pair("ABC_PVT_LTD", "ONCE", "PC")          # single-use
    assert e.value.status == 403
    with pytest.raises(ApiError):
        api.pair("ABC_PVT_LTD", "NOPE", "PC")
    admin(server, "/admin/setup-key", {"key": "OLD", "ttl": -1})
    with pytest.raises(ApiError):
        api.pair("ABC_PVT_LTD", "OLD", "PC")           # expired


def test_event_saved_then_duplicate_then_removed(server, store):
    api, cid = pair(server, store)
    enroll(server)
    e = ev()
    store.enqueue(e)
    sender = EventSender(store, api, cid)
    assert sender.send_once() == 1 and store.queue_size() == 0
    # same id sent again (a retry) -> duplicate, treated as success
    store.enqueue(dict(e))
    assert sender.send_once() == 1 and store.queue_size() == 0
    saved = admin(server, "/admin/events")["events"]
    assert len(saved) == 1


def test_rejections_are_dropped_not_retried(server, store):
    api, cid = pair(server, store)
    enroll(server)
    old = (datetime.now().astimezone() - timedelta(days=8)).isoformat(timespec="seconds")
    store.enqueue(ev("GHOST"))                       # unknown employee
    store.enqueue(ev(camera_id="camX"))              # unknown camera
    store.enqueue(ev(occurred_at=old))               # bad time
    sender = EventSender(store, api, cid)
    sender.send_once()
    assert store.queue_size() == 0
    assert {r["reason"] for r in sender.rejected} == {"unknown_employee", "unknown_camera", "bad_time"}


def test_batches_of_100(server, store):
    api, cid = pair(server, store)
    enroll(server)
    for _ in range(250):
        store.enqueue(ev())
    sender = EventSender(store, api, cid)
    assert sender.send_once() == 100 and store.queue_size() == 150
    sender.send_once(); sender.send_once()
    assert store.queue_size() == 0
    assert len(admin(server, "/admin/events")["events"]) == 250


def test_outage_then_recovery_keeps_original_times(server, store):
    api, cid = pair(server, store)
    enroll(server)
    original = ev(occurred_at=(datetime.now().astimezone() - timedelta(hours=1)).isoformat(timespec="seconds"))
    store.enqueue(original)
    dead = ApiClient("http://127.0.0.1:1", api.token, timeout=1)   # internet down
    sender = EventSender(store, dead, cid)
    with pytest.raises(Exception):
        sender.send_once()
    assert store.queue_size() == 1                  # nothing lost
    sender.api = api                                # connection returns
    assert sender.send_once() == 1
    saved = admin(server, "/admin/events")["events"][0]
    assert saved["occurred_at"] == original["occurred_at"]


def test_sender_loop_backoff_then_drains(server, store):
    api, cid = pair(server, store)
    enroll(server)
    store.enqueue(ev())
    store.set("server_settings", {"send_interval_seconds": 0.1})
    sender = EventSender(store, api, cid)
    stop = threading.Event()
    t = threading.Thread(target=sender.run, args=(stop, lambda: None), daemon=True)
    t.start()
    for _ in range(50):
        if store.queue_size() == 0:
            break
        time.sleep(0.1)
    stop.set()
    assert store.queue_size() == 0


def test_revocation_gives_401_and_wipes(server, store):
    api, cid = pair(server, store)
    enroll(server)
    TemplateSync(store, api, lambda: None).sync_once()
    assert store.templates()
    admin(server, "/admin/revoke")
    with pytest.raises(Unauthorized):
        api.post_events(cid, [])
    called = []
    store.enqueue(ev())
    sender = EventSender(store, api, cid)
    stop = threading.Event()
    t = threading.Thread(target=sender.run, args=(stop, lambda: called.append(1)), daemon=True)
    t.start(); t.join(5)
    assert called
    store.clear_pairing_and_data()
    assert not store.paired and not store.templates()


def test_template_sync_upsert_delete_and_cursor(server, store):
    api, _ = pair(server, store)
    enroll(server, "EMP1"); enroll(server, "EMP2")
    changes = []
    ts = TemplateSync(store, api, lambda: changes.append(1))
    assert ts.sync_once() and set(store.templates()) == {"EMP1", "EMP2"}
    assert not ts.sync_once()                              # cursor: nothing new
    admin(server, "/admin/delete-employee", {"employee_id": "EMP2"})
    assert ts.sync_once() and set(store.templates()) == {"EMP1"}   # removed locally at once
    m = Matcher(); m.load(load_matcher_templates(store))
    assert m.size == 1


def test_heartbeat_settings_clock_and_camera_override(server, store):
    api, _ = pair(server, store)
    admin(server, "/admin/settings", {"settings": {"cooldown_seconds": 300, "bogus": 1}})
    admin(server, "/admin/set-camera", {"camera_id": "cam1", "fields": {"direction": "OUT"}})
    got = {}
    hb = Heartbeat(store, api, lambda: [{"camera_id": "cam1", "status": "online", "fps": 7.5}],
                   lambda r: got.update(r))
    hb.beat_once()
    assert store.settings()["cooldown_seconds"] == 300
    assert "bogus" not in store.settings()
    assert got["cameras"][0]["direction"] == "OUT"
    assert abs(hb.clock_offset) < 5
    health = admin(server, "/admin/connectors")["connectors"][0]["health"]
    assert health["cameras"][0]["fps"] == 7.5 and "password" not in str(health)


def test_rate_limit_429_has_retry_after(server, store):
    api, cid = pair(server, store)
    admin(server, "/admin/rate-limit", {"limit": 3})   # pair() already used 1 request
    api.heartbeat({}); api.heartbeat({})
    with pytest.raises(ApiError) as e:
        api.heartbeat({})
    assert e.value.status == 429 and e.value.retry_after == 2


def test_bad_batch_is_400_and_saves_nothing(server, store):
    api, cid = pair(server, store)
    enroll(server)
    with pytest.raises(ApiError) as e:
        api.post_events(cid, [ev() for _ in range(101)])
    assert e.value.status == 400
    assert admin(server, "/admin/events")["events"] == []


# ---------- pipeline with a stub engine (no real faces needed) ----------
class StubEngine:
    def __init__(self, faces_per_frame):
        self.seq = list(faces_per_frame)

    def is_too_dark(self, frame, thr):
        return False

    def faces(self, frame, check_quality=True):
        return self.seq.pop(0) if self.seq else []


def face(vec, cx=500, cy=500):
    return Face((cx - 50, cy - 50, 100, 100), (cx, cy), 90.0, vec, np.zeros(15))


def run_pipeline(cam, frames, settings, gate=None, matcher=None):
    out = []
    p = CameraPipeline(cam, StubEngine(frames), matcher, gate or EventGate(120, 60), settings, out.append)
    frame = np.full((1000, 1000, 3), 128, np.uint8)
    for i in range(len(frames)):
        p.process(frame, float(i))
    return out


def test_pipeline_event_needs_two_frames_and_cooldown():
    from connector.config import DEFAULTS
    a = np.random.RandomState(1).randn(128).astype(np.float32)
    m = Matcher(); m.load({"EMP1": [a]})
    cam = {"camera_id": "cam1", "direction": "IN"}
    f = lambda: [face(a)]
    assert run_pipeline(cam, [f()], DEFAULTS, matcher=m) == []                   # 1 frame: nothing
    out = run_pipeline(cam, [f() for _ in range(8)], DEFAULTS, matcher=m)        # lingering
    assert len(out) == 1 and out[0]["employee_id"] == "EMP1" and out[0]["direction"] == "IN"
    stranger = np.random.RandomState(9).randn(128).astype(np.float32)
    assert run_pipeline(cam, [[face(stranger)] for _ in range(6)], DEFAULTS, matcher=m) == []


def test_pipeline_door_area_ignores_outside():
    from connector.config import DEFAULTS
    a = np.random.RandomState(1).randn(128).astype(np.float32)
    m = Matcher(); m.load({"EMP1": [a]})
    cam = {"camera_id": "cam1", "direction": "IN", "door_area": {"x": 0.0, "y": 0.0, "w": 0.3, "h": 0.3}}
    assert run_pipeline(cam, [[face(a, 800, 800)] for _ in range(6)], DEFAULTS, matcher=m) == []
    assert run_pipeline(cam, [[face(a, 100, 100)] for _ in range(6)], DEFAULTS, matcher=m)


def test_pipeline_both_camera_uses_walking_direction():
    from connector.config import DEFAULTS
    a = np.random.RandomState(1).randn(128).astype(np.float32)
    m = Matcher(); m.load({"EMP1": [a]})
    cam = {"camera_id": "cam1", "direction": "BOTH",
           "line": {"p1": [0, 0.5], "p2": [1, 0.5], "inside": [0.5, 0.9]}}
    walk_in = [[face(a, 500, y)] for y in (200, 350, 450, 550, 650, 750)]
    out = run_pipeline(cam, walk_in, DEFAULTS, matcher=m)
    assert [e["direction"] for e in out] == ["IN"]
    walk_out = [[face(a, 500, y)] for y in (750, 650, 550, 450, 350, 250)]
    out = run_pipeline(cam, walk_out, DEFAULTS, matcher=m)
    assert [e["direction"] for e in out] == ["OUT"]
    standing = [[face(a, 500, 300)] for _ in range(8)]                 # no crossing -> no event
    assert run_pipeline(cam, standing, DEFAULTS, matcher=m) == []


def test_two_cameras_one_person_one_event():
    from connector.config import DEFAULTS
    a = np.random.RandomState(1).randn(128).astype(np.float32)
    m = Matcher(); m.load({"EMP1": [a]})
    gate, out = EventGate(120, 60), []
    for cid in ("cam1", "cam2"):
        p = CameraPipeline({"camera_id": cid, "direction": "IN"}, StubEngine([[face(a)]] * 4), m, gate,
                           DEFAULTS, out.append)
        for i in range(4):
            p.process(np.full((1000, 1000, 3), 128, np.uint8), 10.0 + i)
    assert len(out) == 1


def test_snapshot_limit_and_no_snapshot_by_default():
    from connector.config import DEFAULTS
    a = np.random.RandomState(1).randn(128).astype(np.float32)
    m = Matcher(); m.load({"EMP1": [a]})
    cam = {"camera_id": "cam1", "direction": "IN"}
    assert "snapshot" not in run_pipeline(cam, [[face(a)]] * 4, DEFAULTS, matcher=m)[0]
    s = dict(DEFAULTS, snapshots_enabled=True)
    frame = np.random.RandomState(0).randint(0, 255, (1000, 1000, 3), dtype=np.uint8)
    out = []
    p = CameraPipeline(cam, StubEngine([[face(a)]] * 4), m, EventGate(), s, out.append)
    for i in range(4):
        p.process(frame, float(i))
    import base64
    assert len(base64.b64decode(out[0]["snapshot"])) <= 20 * 1024
