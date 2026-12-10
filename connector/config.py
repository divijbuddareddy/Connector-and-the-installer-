"""Paths and default settings."""
import os
import sys
from pathlib import Path

DEFAULTS = {
    "cooldown_seconds": 120,        # CON-09, set by HR
    "cross_camera_seconds": 60,     # CON-09
    "snapshots_enabled": False,     # CON-15
    "keep_unknown_snapshots": False,
    "match_threshold": 0.363,       # SFace published cosine threshold (tuned in pilot)
    "match_margin": 0.05,           # PRD section 11
    "frames_required": 2,           # "at least 2 of the last 5 frames"
    "frames_window": 5,
    "min_eye_distance_px": 80,
    "max_yaw_ratio": 0.5,           # ~35 degrees
    "blur_threshold": 40.0,         # Laplacian variance
    "dark_threshold": 40.0,         # mean gray level
    "process_fps": 8,               # 5-10 fps
    "send_interval_seconds": 3,     # 2-5 s
    "batch_size": 100,
    "heartbeat_seconds": 60,
    "template_sync_seconds": 300,
    "camera_retry_seconds": 30,
    "queue_keep_days": 14,          # must be >= 7
}


# Linux: the .deb creates this folder (owner faceconn, group faceconn, mode 2770) so the
# background service and the settings window of any user in the faceconn group share it.
LINUX_SYSTEM_DIR = Path("/var/lib/face-attendance-connector")
_umask_set = False


def data_dir() -> Path:
    global _umask_set
    env = os.environ.get("FACECONN_HOME")
    if env:
        p = Path(env)
    elif os.name == "nt":
        p = Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "FaceAttendanceConnector"
    elif sys.platform == "darwin":
        # The Mac service is a per-user LaunchAgent (macOS only lets a logged-in
        # user's process use the camera), so the data lives with that user.
        p = Path.home() / "Library" / "Application Support" / "FaceAttendanceConnector"
    elif LINUX_SYSTEM_DIR.is_dir():
        p = LINUX_SYSTEM_DIR
        if not _umask_set:
            # files we create (database, key, log) must stay readable by the faceconn group
            os.umask(0o007)
            _umask_set = True
    else:
        p = Path.home() / ".faceconn"   # dev checkout without the .deb installed
    p.mkdir(parents=True, exist_ok=True)
    return p


def models_dir() -> Path:
    env = os.environ.get("FACECONN_MODELS")
    if env:
        return Path(env)
    # installed (PyInstaller) layout: <bundle>/models ; dev layout: <repo>/models
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle and (Path(bundle) / "models").is_dir():
        return Path(bundle) / "models"
    return Path(__file__).resolve().parent.parent / "models"
