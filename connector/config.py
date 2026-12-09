"""Paths and default settings."""
import os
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


def data_dir() -> Path:
    env = os.environ.get("FACECONN_HOME")
    if env:
        p = Path(env)
    elif os.name == "nt":
        p = Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "FaceAttendanceConnector"
    else:
        p = Path.home() / ".faceconn"
    p.mkdir(parents=True, exist_ok=True)
    return p


def models_dir() -> Path:
    env = os.environ.get("FACECONN_MODELS")
    if env:
        return Path(env)
    # dev layout: <repo>/models ; installed layout: <app>/models
    return Path(__file__).resolve().parent.parent / "models"
