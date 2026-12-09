"""RTSP link builders (PRD Appendix A, CON-03)."""
from urllib.parse import quote

BRANDS = ("Hikvision", "Dahua", "CP Plus", "Other")
DEVICE_TYPES = ("NVR", "DVR", "IP camera")


def build_rtsp_url(brand: str, ip: str, port: int, username: str, password: str,
                   channel: int = 1, substream: bool = False) -> str:
    """Build the RTSP link. Main stream by default (faces need resolution).
    Special characters in credentials are URL-encoded."""
    auth = f"{quote(username, safe='')}:{quote(password, safe='')}@" if username else ""
    host = f"{ip}:{int(port)}"
    b = brand.strip().lower()
    if b == "hikvision":
        # Hikvision: channel N main = N01, sub = N02
        return f"rtsp://{auth}{host}/Streaming/Channels/{int(channel)}{'02' if substream else '01'}"
    if b in ("dahua", "cp plus", "cpplus"):
        return (f"rtsp://{auth}{host}/cam/realmonitor"
                f"?channel={int(channel)}&subtype={1 if substream else 0}")
    raise ValueError("Brand 'Other' needs a pasted RTSP URL")


def mask_url(url: str) -> str:
    """URL safe to log/show: password replaced."""
    if "@" in url and "://" in url:
        scheme, rest = url.split("://", 1)
        creds, host = rest.rsplit("@", 1)
        user = creds.split(":", 1)[0]
        return f"{scheme}://{user}:***@{host}"
    return url
