"""HTTPS client for the Attendance API (PRD section 9). Standard library only."""
import json
import ssl
import urllib.error
import urllib.request
from typing import Optional

from . import __version__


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

    def _request(self, method: str, path: str, body=None, auth=True):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base_url + path, data=data, method=method)
        req.add_header("Content-Type", "application/json")
        req.add_header("User-Agent", f"FaceConnector/{__version__}")
        if auth and self.token:
            req.add_header("Authorization", f"Bearer {self.token}")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout, context=self._ctx) as r:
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
