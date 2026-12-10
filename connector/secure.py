"""Encryption at rest for secrets on the PC (PRD CON-01, CON-05, SEC-05).

Uses Windows DPAPI (machine scope, so the background service and the settings
window can both read it). On non-Windows systems (dev/CI only) data is stored
with a plain marker prefix and a warning flag is exposed.
"""
import ctypes
import ctypes.wintypes as wt
import sys

IS_WINDOWS = sys.platform == "win32"
_MARK_PLAIN = b"PLAIN:"
_MARK_DPAPI = b"DPAPI:"
CRYPTPROTECT_LOCAL_MACHINE = 0x4
CRYPTPROTECT_UI_FORBIDDEN = 0x1


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _to_blob(data: bytes) -> _Blob:
    buf = ctypes.create_string_buffer(data, len(data))
    return _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf


def _from_blob(blob: _Blob) -> bytes:
    out = ctypes.string_at(blob.pbData, blob.cbData)
    ctypes.windll.kernel32.LocalFree(blob.pbData)
    return out


def protect(data: bytes) -> bytes:
    if not IS_WINDOWS:
        return _MARK_PLAIN + data
    blob_in, _keep = _to_blob(data)
    blob_out = _Blob()
    ok = ctypes.windll.crypt32.CryptProtectData(
        ctypes.byref(blob_in), None, None, None, None,
        CRYPTPROTECT_LOCAL_MACHINE | CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(blob_out))
    if not ok:
        raise OSError("CryptProtectData failed")
    return _MARK_DPAPI + _from_blob(blob_out)


def unprotect(data: bytes) -> bytes:
    if data.startswith(_MARK_PLAIN):
        return data[len(_MARK_PLAIN):]
    if not data.startswith(_MARK_DPAPI):
        raise ValueError("unknown protected-data format")
    if not IS_WINDOWS:
        raise OSError("DPAPI data cannot be read on this OS")
    blob_in, _keep = _to_blob(data[len(_MARK_DPAPI):])
    blob_out = _Blob()
    ok = ctypes.windll.crypt32.CryptUnprotectData(
        ctypes.byref(blob_in), None, None, None, None,
        CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(blob_out))
    if not ok:
        raise OSError("CryptUnprotectData failed")
    return _from_blob(blob_out)


def protect_str(s: str) -> bytes:
    return protect(s.encode("utf-8"))


def unprotect_str(b: bytes) -> str:
    return unprotect(b).decode("utf-8")
