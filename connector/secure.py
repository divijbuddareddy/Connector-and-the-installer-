"""Encryption at rest for secrets on the PC (PRD CON-01, CON-05, SEC-05).

Windows: DPAPI in machine scope, so the background service and the settings
window can both read it.

Linux and macOS: AES-256-GCM with a random key kept in `secret.key` in the data
folder. Only the connector's own account (Mac: the logged-in user; Linux: the
`faceconn` service account and members of the `faceconn` group) can read that
file, which is the same protection DPAPI machine scope gives on Windows.

Old data written with the plain marker (dev builds before 0.2) is still read.
"""
import ctypes
import os
import sys
from pathlib import Path

IS_WINDOWS = sys.platform == "win32"
_MARK_PLAIN = b"PLAIN:"
_MARK_DPAPI = b"DPAPI:"
_MARK_AES = b"AESG:"
CRYPTPROTECT_LOCAL_MACHINE = 0x4
CRYPTPROTECT_UI_FORBIDDEN = 0x1


def _backend() -> str:
    """'dpapi' or 'keyfile'. FACECONN_SECRET_BACKEND=keyfile forces the key file (tests)."""
    forced = os.environ.get("FACECONN_SECRET_BACKEND", "").lower()
    if forced in ("dpapi", "keyfile"):
        return forced
    return "dpapi" if IS_WINDOWS else "keyfile"


# ---------------------------------------------------------------- DPAPI (Windows)

if IS_WINDOWS:
    import ctypes.wintypes as wt

    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    def _to_blob(data: bytes):
        buf = ctypes.create_string_buffer(data, len(data))
        return _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf

    def _from_blob(blob) -> bytes:
        out = ctypes.string_at(blob.pbData, blob.cbData)
        ctypes.windll.kernel32.LocalFree(blob.pbData)
        return out


def _dpapi_protect(data: bytes) -> bytes:
    blob_in, _keep = _to_blob(data)
    blob_out = _Blob()
    ok = ctypes.windll.crypt32.CryptProtectData(
        ctypes.byref(blob_in), None, None, None, None,
        CRYPTPROTECT_LOCAL_MACHINE | CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(blob_out))
    if not ok:
        raise OSError("CryptProtectData failed")
    return _MARK_DPAPI + _from_blob(blob_out)


def _dpapi_unprotect(data: bytes) -> bytes:
    if not IS_WINDOWS:
        raise OSError("This data was encrypted on Windows and cannot be read on this OS")
    blob_in, _keep = _to_blob(data)
    blob_out = _Blob()
    ok = ctypes.windll.crypt32.CryptUnprotectData(
        ctypes.byref(blob_in), None, None, None, None,
        CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(blob_out))
    if not ok:
        raise OSError("CryptUnprotectData failed")
    return _from_blob(blob_out)


# ---------------------------------------------------------------- key file (Linux / macOS)

_KEY_CACHE = {}


def key_path() -> Path:
    from .config import data_dir
    return data_dir() / "secret.key"


def _load_key() -> bytes:
    path = key_path()
    cached = _KEY_CACHE.get(str(path))
    if cached:
        return cached
    if not path.exists():
        key = os.urandom(32)
        # 0660: the service account and the faceconn group (Linux); on macOS the data
        # folder itself is private to the user. O_EXCL: two processes never both write one.
        try:
            fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o660)
            with os.fdopen(fd, "wb") as f:
                f.write(key)
        except FileExistsError:
            pass
    key = path.read_bytes()
    if len(key) != 32:
        raise OSError(f"{path} is damaged (expected 32 bytes)")
    _KEY_CACHE[str(path)] = key
    return key


def _aes():
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    return AESGCM(_load_key())


def _keyfile_protect(data: bytes) -> bytes:
    nonce = os.urandom(12)
    return _MARK_AES + nonce + _aes().encrypt(nonce, data, None)


def _keyfile_unprotect(data: bytes) -> bytes:
    return _aes().decrypt(data[:12], data[12:], None)


# ---------------------------------------------------------------- public API

def protect(data: bytes) -> bytes:
    if _backend() == "dpapi":
        return _dpapi_protect(data)
    return _keyfile_protect(data)


def unprotect(data: bytes) -> bytes:
    if data.startswith(_MARK_PLAIN):
        return data[len(_MARK_PLAIN):]
    if data.startswith(_MARK_DPAPI):
        return _dpapi_unprotect(data[len(_MARK_DPAPI):])
    if data.startswith(_MARK_AES):
        return _keyfile_unprotect(data[len(_MARK_AES):])
    raise ValueError("unknown protected-data format")


def protect_str(s: str) -> bytes:
    return protect(s.encode("utf-8"))


def unprotect_str(b: bytes) -> str:
    return unprotect(b).decode("utf-8")
