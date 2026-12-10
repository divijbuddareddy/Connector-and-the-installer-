"""Linux / macOS support: key-file encryption, data folders, webcam backend, entry point."""
import os
import subprocess
import sys
from pathlib import Path

import cv2
import pytest

from connector import camera, config, secure
from connector.store import Store

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def keyfile(monkeypatch, tmp_path):
    monkeypatch.setenv("FACECONN_SECRET_BACKEND", "keyfile")
    monkeypatch.setenv("FACECONN_HOME", str(tmp_path))
    secure._KEY_CACHE.clear()
    yield tmp_path
    secure._KEY_CACHE.clear()


def test_keyfile_roundtrip_and_not_plain(keyfile):
    blob = secure.protect(b"fcon_secret-token")
    assert blob.startswith(b"AESG:")
    assert b"fcon_secret-token" not in blob
    assert secure.unprotect(blob) == b"fcon_secret-token"
    assert secure.protect(b"x") != secure.protect(b"x")      # random nonce
    key = keyfile / "secret.key"
    assert key.exists() and len(key.read_bytes()) == 32


def test_keyfile_survives_restart(keyfile):
    blob = secure.protect(b"queued event")
    secure._KEY_CACHE.clear()                               # new process
    assert secure.unprotect(blob) == b"queued event"


def test_keyfile_tamper_and_wrong_key_rejected(keyfile):
    blob = bytearray(secure.protect(b"template"))
    blob[-1] ^= 1
    with pytest.raises(Exception):
        secure.unprotect(bytes(blob))
    good = secure.protect(b"template")
    (keyfile / "secret.key").write_bytes(os.urandom(32))
    secure._KEY_CACHE.clear()
    with pytest.raises(Exception):
        secure.unprotect(good)


def test_damaged_key_file(keyfile):
    (keyfile / "secret.key").write_bytes(b"short")
    with pytest.raises(OSError):
        secure.protect(b"x")


def test_old_plain_data_still_readable(keyfile):
    assert secure.unprotect(b"PLAIN:hello") == b"hello"


def test_store_on_keyfile_backend(keyfile):
    s = Store(keyfile / "c.db")
    s.save_pairing("https://hrms", "acme", "PC1", "con_1", "fcon_tok")
    s.save_camera({"camera_id": "c1", "name": "Door", "direction": "IN", "kind": "rtsp",
                   "brand": "Hikvision", "ip": "10.0.0.5", "port": 554,
                   "username": "admin", "password": "cam-pass-123", "channel": 1})
    s.close()
    raw = (keyfile / "c.db").read_bytes()
    assert b"cam-pass-123" not in raw and b"fcon_tok" not in raw
    secure._KEY_CACHE.clear()
    s = Store(keyfile / "c.db")
    assert s.paired
    assert s.cameras()[0]["password"] == "cam-pass-123"
    s.close()


@pytest.mark.parametrize("platform,backend", [
    ("win32", cv2.CAP_DSHOW), ("darwin", cv2.CAP_AVFOUNDATION),
    ("linux", cv2.CAP_V4L2), ("freebsd14", cv2.CAP_ANY)])
def test_usb_backend_per_os(monkeypatch, platform, backend):
    monkeypatch.setattr(camera.sys, "platform", platform)
    assert camera.usb_backend() == backend


def test_mac_data_dir(monkeypatch, tmp_path):
    monkeypatch.delenv("FACECONN_HOME", raising=False)
    monkeypatch.setattr(config.os, "name", "posix")
    monkeypatch.setattr(config.sys, "platform", "darwin")
    monkeypatch.setattr(config.Path, "home", classmethod(lambda cls: tmp_path))
    assert config.data_dir() == tmp_path / "Library" / "Application Support" / "FaceAttendanceConnector"


def test_linux_dev_data_dir_without_package(monkeypatch, tmp_path):
    monkeypatch.delenv("FACECONN_HOME", raising=False)
    monkeypatch.setattr(config.os, "name", "posix")
    monkeypatch.setattr(config.sys, "platform", "linux")
    monkeypatch.setattr(config, "LINUX_SYSTEM_DIR", tmp_path / "not-installed")
    monkeypatch.setattr(config.Path, "home", classmethod(lambda cls: tmp_path))
    assert config.data_dir() == tmp_path / ".faceconn"


def test_entry_unix_runs_cli(tmp_path):
    env = dict(os.environ, FACECONN_HOME=str(tmp_path), PYTHONPATH=str(ROOT))
    r = subprocess.run([sys.executable, str(ROOT / "installer" / "entry_unix.py"), "list"],
                       capture_output=True, text=True, env=env, cwd=str(tmp_path), timeout=60)
    assert r.returncode == 0, r.stderr
    assert "paired: False" in r.stdout


def test_shell_scripts_use_lf():
    files = list((ROOT / "installer" / "linux").iterdir()) + \
        [p for p in (ROOT / "installer" / "macos").rglob("*") if p.is_file()]
    for p in files:
        assert b"\r\n" not in p.read_bytes(), f"{p.name} has Windows line endings"
