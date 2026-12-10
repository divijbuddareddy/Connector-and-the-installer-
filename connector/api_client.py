"""HTTPS client for the Attendance API (PRD section 9). Standard library only."""
import http.client
import json
import socket
import ssl
import urllib.error
import urllib.request
from typing import Optional

from . import __version__

# Many office networks get an IPv6 address from DNS (e.g. via Cloudflare) but cannot
# actually reach IPv6. Python then waits for each IPv6 attempt to time out (~40 s per
# request). Browsers fall back at once; we do the same: IPv4 first, short per-address wait.
PER_ADDRESS_CONNECT_SECONDS = 5.0


def _create_connection(address, timeout=socket._GLOBAL_DEFAULT_TIMEOUT, source_address=None, **_):
    host, port = address
    infos = socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM)
    infos.sort(key=lambda i: i[0] != socket.AF_INET)       # IPv4 addresses first
    use_default = timeout is socket._GLOBAL_DEFAULT_TIMEOUT or timeout is None
    per_try = PER_ADDRESS_CONNECT_SECONDS if use_default else min(PER_ADDRESS_CONNECT_SECONDS, timeout)
    last = None
    for family, socktype, proto, _canon, sockaddr in infos:
        sock = socket.socket(family, socktype, proto)
        try:
            sock.settimeout(per_try)
            if source_address:
                sock.bind(source_address)
            sock.connect(sockaddr)
            sock.settimeout(None if use_default else timeout)
            return sock
        except OSError as e:
            last = e
            sock.close()
    raise last or OSError(f"cannot resolve {host}")


# http.client sets self._create_connection in __init__, so override it per instance.
class _HTTPConnection(http.client.HTTPConnection):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._create_connection = _create_connection


class _HTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._create_connection = _create_connection


class _HTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(_HTTPConnection, req)


class _HTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_HTTPSConnection, req, context=self._context)


class ApiError(Exception):
    def __init__(self, status: int, body="", retry_after: Optional[float] = None):
        super().__init__(f"HTTP {status}: {body}")
        self.status = status
        self.body = body
        self.retry_after = retry_after


class Unauthorized(ApiError):
    """401: token revoked or invalid (CON-02)."""


class ApiClient:
    def __init__(self, base_url: str, token: Optional[str] = None, timeout: float = 20.0):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout
        self._ctx = ssl.create_default_context() if self.base_url.startswith("https") else None
        self._opener = urllib.request.build_opener(_HTTPHandler(), _HTTPSHandler(context=self._ctx))

    def _request(self, method: str, path: str, body=None, auth=True):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base_url + path, data=data, method=method)
        req.add_header("Content-Type", "application/json")
        req.add_header("User-Agent", f"FaceConnector/{__version__}")
        if auth and self.token:
            req.add_header("Authorization", f"Bearer {self.token}")
        try:
            with self._opener.open(req, timeout=self.timeout) as r:
                raw = r.read()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            text = e.read().decode("utf-8", "replace")
            if e.code == 401:
                raise Unauthorized(401, text)
            ra = e.headers.get("Retry-After")
            raise ApiError(e.code, text, float(ra) if ra and ra.replace(".", "").isdigit() else None)

    # --- endpoints ---
    def pair(self, company_code: str, setup_key: str, pc_name: str) -> dict:
        return self._request("POST", "/api/attendance/connectors/pair", {
            "company_code": company_code, "setup_key": setup_key, "pc_name": pc_name,
            "version": __version__}, auth=False)

    def heartbeat(self, payload: dict) -> dict:
        return self._request("POST", "/api/attendance/connectors/heartbeat", payload)

    def put_cameras(self, cameras: list) -> dict:
        return self._request("PUT", "/api/attendance/connectors/cameras", {"cameras": cameras})

    def get_templates(self, since: str = "") -> dict:
        from urllib.parse import quote
        return self._request("GET", f"/api/attendance/templates?since={quote(since)}")

    def post_events(self, connector_id: str, events: list) -> dict:
        return self._request("POST", "/api/attendance/events",
                             {"connector_id": connector_id, "events": events})
