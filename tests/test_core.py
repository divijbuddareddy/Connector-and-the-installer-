import numpy as np
import pytest

from connector import secure
from connector.decision import CrossingLine, DirectionTracker, DoorArea, EventGate, FrameVoter
from connector.matcher import Matcher, decode_template, encode_template
from connector.rtsp import build_rtsp_url, mask_url


def test_rtsp_urls():
    assert build_rtsp_url("Hikvision", "192.168.1.100", 554, "u", "p", 1) == \
        "rtsp://u:p@192.168.1.100:554/Streaming/Channels/101"
    assert build_rtsp_url("Hikvision", "1.2.3.4", 554, "u", "p", 3, substream=True).endswith("/Channels/302")
    assert build_rtsp_url("Dahua", "1.2.3.4", 554, "u", "p", 2) == \
        "rtsp://u:p@1.2.3.4:554/cam/realmonitor?channel=2&subtype=0"
    assert build_rtsp_url("CP Plus", "1.2.3.4", 554, "u", "p").endswith("channel=1&subtype=0")
    with pytest.raises(ValueError):
        build_rtsp_url("Other", "1.2.3.4", 554, "u", "p")


def test_rtsp_special_chars_encoded_and_masked():
    url = build_rtsp_url("Hikvision", "1.2.3.4", 554, "admin", "p@ss:w/rd")
    assert "p%40ss%3Aw%2Frd" in url
    assert "p@ss" not in url.split("@", 1)[0]
    assert "w%2Frd" not in mask_url(url) and "***" in mask_url(url)


def test_secure_roundtrip():
    blob = secure.protect(b"secret-token")
    assert b"secret-token" not in blob
    assert secure.unprotect(blob) == b"secret-token"


def test_store_encrypts_and_roundtrips(store):
    store.save_camera({"camera_id": "c1", "name": "Main", "direction": "IN", "kind": "rtsp",
                       "brand": "Hikvision", "ip": "1.2.3.4", "password": "hunter2"})
    raw = store._db.execute("SELECT data FROM cameras").fetchone()[0]
    assert b"hunter2" not in raw
    assert store.cameras()[0]["password"] == "hunter2"
    store.save_pairing("http://x", "ABC", "PC", "c_1", "tok123")
    raw = store._db.execute("SELECT v FROM kv WHERE k='token'").fetchone()[0]
    assert b"tok123" not in raw and store.get("token", secret=True) == "tok123"


def test_queue_survives_reopen_and_dedupes(tmp_path):
    from connector.store import Store
    s = Store(tmp_path / "q.db")
    assert s.enqueue({"event_id": "e1", "employee_id": "EMP1"})
    assert not s.enqueue({"event_id": "e1"})           # same id never doubles
    s.close()
    s2 = Store(tmp_path / "q.db")                      # "restart"
    assert s2.queue_size() == 1 and s2.peek(10)[0]["employee_id"] == "EMP1"
    s2.remove(["e1"])
    assert s2.queue_size() == 0


def test_purge_never_below_7_days(store):
    import time
    store.enqueue({"event_id": "old"})
    store._db.execute("UPDATE queue SET created_at=?", (time.time() - 5 * 86400,))
    store.purge_old(1)          # asking for 1 day is clamped to 7
    assert store.queue_size() == 1
    store._db.execute("UPDATE queue SET created_at=?", (time.time() - 20 * 86400,))
    store.purge_old(14)
    assert store.queue_size() == 0


def _vec(seed):
    return np.random.RandomState(seed).randn(128).astype(np.float32)


def test_template_codec():
    v = _vec(1)
    assert np.allclose(decode_template(encode_template(v)), v)


def test_matcher_threshold_and_margin():
    a, b = _vec(1), _vec(2)
    m = Matcher(threshold=0.363, margin=0.05)
    m.load({"A": [a], "B": [b]})
    emp, score = m.match(a + 0.1 * _vec(3))
    assert emp == "A" and score > 0.9
    assert m.match(_vec(99))[0] is None                 # stranger
    # twins: B is almost A -> best and second too close -> unknown
    m.load({"A": [a], "B": [a + 0.01 * _vec(4)]})
    assert m.match(a)[0] is None
    # best template per employee
    m.load({"A": [_vec(7), a], "B": [b]})
    assert m.match(a)[0] == "A"


def test_matcher_empty():
    assert Matcher().match(_vec(1)) == (None, 0.0)


def test_two_of_five_frames():
    v = FrameVoter(2, 5)
    assert v.update({"E1"}) == set()          # 1 of 5: not yet
    assert v.update({"E1"}) == {"E1"}         # 2 of 5
    v2 = FrameVoter(2, 5)
    v2.update({"E1"})
    for _ in range(5):
        v2.update(set())
    assert v2.update({"E1"}) == set()         # old hit fell out of the window


def test_door_area():
    d = DoorArea(0.25, 0.25, 0.5, 0.5)
    assert d.contains(500, 500, 1000, 1000)
    assert not d.contains(50, 50, 1000, 1000)


def test_crossing_line_in_out():
    # horizontal line at y=0.5, inside = bottom half
    line = CrossingLine((0, 0.5), (1, 0.5), inside=(0.5, 0.9))
    t = DirectionTracker(line)
    assert t.update("E", (0.5, 0.2), 0) is None
    assert t.update("E", (0.5, 0.8), 1) == "IN"
    assert t.update("E", (0.5, 0.2), 2) == "OUT"
    assert t.update("F", (0.5, 0.8), 100) is None
    assert t.update("F", (0.5, 0.2), 130) is None       # lost for >10 s: no crossing claimed


def test_cooldown_and_cross_camera():
    g = EventGate(cooldown=120, cross_camera=60)
    assert g.allow("E", "IN", 0)
    assert not g.allow("E", "IN", 30)         # same camera lingering
    assert not g.allow("E", "IN", 59)         # second camera, same person
    assert not g.allow("E", "IN", 119)
    assert g.allow("E", "IN", 121)
    assert g.allow("E", "OUT", 5)             # leaving right after arriving is a real OUT
    assert EventGate(10, 60).window == 60     # cross-camera floor
