"""Phase 1: local enrollment and picking up camera/employee edits without a restart."""
import os
import shutil
import time

import numpy as np
import pytest

from connector.api_client import ApiClient
from connector.config import models_dir
from connector.enroll import enroll_folder, parse_name
from connector.service import ConnectorService
from tests.helpers import admin


def test_parse_name():
    assert parse_name("EMP023_1") == ("EMP023", "")
    assert parse_name("EMP023") == ("EMP023", "")
    assert parse_name("EMP023_Priya Sharma_2") == ("EMP023", "Priya Sharma")
    assert parse_name("EMP-7") == ("EMP-7", "")


def test_store_revision_changes_on_edits(store):
    r0 = store.revision("cameras")
    store.save_camera({"camera_id": "c1", "name": "A", "direction": "IN", "kind": "usb", "usb_index": 0})
    r1 = store.revision("cameras")
    store.delete_camera("c1")
    assert r0 != r1 != store.revision("cameras")
    t0 = store.revision("templates")
    store.upsert_template("E1", "x", ["AAAA"])
    assert store.revision("templates") != t0


def test_service_picks_up_new_camera_and_employee_without_restart(server, store):
    admin(server, "/admin/setup-key", {"key": "HOT"})
    r = ApiClient(server).pair("ABC_PVT_LTD", "HOT", "PC")
    store.save_pairing(server, "ABC_PVT_LTD", "PC", r["connector_id"], r["token"])
    svc = ConnectorService(store, engine_factory=lambda s: object())
    svc.start()
    try:
        assert not svc.workers
        store.save_camera({"camera_id": "door", "name": "Door", "direction": "IN", "kind": "usb", "usb_index": 99})
        store.upsert_template("EMP1", "One", [__import__("connector.matcher", fromlist=["x"]).encode_template(np.ones(128, np.float32))])
        deadline = time.time() + 10
        while time.time() < deadline and not ("door" in svc.workers and svc.matcher.size == 1):
            time.sleep(0.2)
        assert "door" in svc.workers and svc.matcher.size == 1
        store.delete_camera("door")
        deadline = time.time() + 10
        while time.time() < deadline and svc.workers:
            time.sleep(0.2)
        assert not svc.workers
    finally:
        svc.stop()


PHOTO = os.environ.get("FACECONN_TEST_FACE")
real = pytest.mark.skipif(not (PHOTO and os.path.exists(PHOTO) and (models_dir() / "sface.onnx").exists()),
                          reason="needs FACECONN_TEST_FACE photo and models/")


@real
def test_enroll_folder_with_real_models(store, tmp_path):
    import cv2
    folder = tmp_path / "photos"
    folder.mkdir()
    shutil.copy(PHOTO, folder / "EMP023_Priya_1.jpg")
    shutil.copy(PHOTO, folder / "EMP023_Priya_2.jpg")
    cv2.imwrite(str(folder / "EMP999_1.jpg"), np.full((300, 300, 3), 127, np.uint8))   # no face
    (folder / "notes.txt").write_text("ignored")
    rep = enroll_folder(store, folder)
    assert rep["employees"] == {"EMP023": 2}
    bad = [f for f in rep["files"] if not f[1]]
    assert len(bad) == 1 and "no face" in bad[0][2]
    t = store.templates()["EMP023"]
    assert t["name"] == "Priya" and len(t["templates"]) == 2
    # re-running with replace keeps 2; without replace it appends
    enroll_folder(store, folder, replace=False)
    assert len(store.templates()["EMP023"]["templates"]) == 4


def test_api_client_tries_ipv4_before_broken_ipv6(monkeypatch):
    """DNS gives an unreachable IPv6 address first (common with Cloudflare); we must not wait on it."""
    import socket
    import time
    from connector import api_client
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]
    infos = [(socket.AF_INET6, socket.SOCK_STREAM, 0, "", ("2001:db8::1", port, 0, 0)),
             (socket.AF_INET, socket.SOCK_STREAM, 0, "", ("127.0.0.1", port))]
    monkeypatch.setattr(api_client.socket, "getaddrinfo", lambda *a, **k: list(infos))
    t = time.time()
    s = api_client._create_connection(("hrms.example", port), 30)
    assert s.getpeername()[0] == "127.0.0.1"
    assert time.time() - t < 2
    s.close()
    srv.close()
    conn = api_client._HTTPSConnection("hrms.example", 443)
    assert conn._create_connection is api_client._create_connection
