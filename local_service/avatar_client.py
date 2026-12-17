"""HTTP client the local worker uses to talk to the backend's avatar endpoints.

Authenticates with the account's own token (the same Colab token the voice path
uses) - there is no separate worker credential. Stdlib urllib only. The transport
is injectable so the client tests run without a server.
"""
import json
import secrets
import urllib.error
import urllib.request


class AvatarClientError(Exception):
    """A backend call returned a non-success status."""


def build_multipart(field: str, filename: str, content: bytes, content_type: str):
    """A minimal multipart/form-data body with one file field. Returns
    (body_bytes, content_type_header)."""
    boundary = "----voicetool" + secrets.token_hex(8)
    body = b"".join([
        f"--{boundary}\r\n".encode(),
        f'Content-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'.encode(),
        f"Content-Type: {content_type}\r\n\r\n".encode(),
        content,
        b"\r\n",
        f"--{boundary}--\r\n".encode(),
    ])
    return body, f"multipart/form-data; boundary={boundary}"


def _urllib_request(method, url, headers, data, timeout):
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers or {}), e.read()


class AvatarClient:
    def __init__(self, backend_url, token, request=None, timeout=60.0):
        self._base = backend_url.rstrip("/")
        self._token = token
        self._request = request or _urllib_request
        self._timeout = timeout

    def _headers(self, extra=None):
        h = {"Authorization": "Bearer " + self._token}
        if extra:
            h.update(extra)
        return h

    def claim(self):
        status, _, body = self._request(
            "POST", self._base + "/api/avatar/worker/claim", self._headers(), None, self._timeout
        )
        if status == 200 and body:
            return json.loads(body)
        return None  # 204 (idle) or anything else: nothing to do

    def fetch_job_audio(self, jid):
        status, _, body = self._request(
            "GET", f"{self._base}/api/avatar/jobs/{jid}/audio", self._headers(), None, self._timeout
        )
        if status != 200:
            raise AvatarClientError(f"audio fetch failed ({status})")
        return body

    def fetch_portrait(self, pid):
        status, headers, body = self._request(
            "GET", f"{self._base}/api/avatar/portraits/{pid}", self._headers(), None, self._timeout
        )
        if status != 200:
            raise AvatarClientError(f"portrait fetch failed ({status})")
        ctype = headers.get("Content-Type") or headers.get("content-type") or "image/png"
        return body, ctype

    def heartbeat(self, jid, progress=None):
        data = json.dumps({"progress": progress}).encode()
        status, _, body = self._request(
            "POST", f"{self._base}/api/avatar/worker/jobs/{jid}/heartbeat",
            self._headers({"Content-Type": "application/json"}), data, self._timeout,
        )
        if status != 200 or not body:
            return {"cancel_requested": False, "status": "unknown"}
        return json.loads(body)

    def complete(self, jid, video_path):
        with open(video_path, "rb") as f:
            content = f.read()
        body, ctype = build_multipart("video", "out.mp4", content, "video/mp4")
        status, _, _ = self._request(
            "POST", f"{self._base}/api/avatar/worker/jobs/{jid}/complete",
            self._headers({"Content-Type": ctype}), body, self._timeout,
        )
        if status != 200:
            raise AvatarClientError(f"complete failed ({status})")

    def announce(self, engine_ready):
        """Heartbeat the worker's presence (and whether its engine is ready) so
        the backend's /api/avatar/status can gate the UI."""
        data = json.dumps({"engine_ready": bool(engine_ready)}).encode()
        try:
            self._request(
                "POST", f"{self._base}/api/avatar/worker/heartbeat",
                self._headers({"Content-Type": "application/json"}), data, self._timeout,
            )
        except Exception:
            pass  # availability is best-effort; never crash the worker over it

    def fail(self, jid, error, recoverable=False):
        data = json.dumps({"error": error, "recoverable": recoverable}).encode()
        self._request(
            "POST", f"{self._base}/api/avatar/worker/jobs/{jid}/fail",
            self._headers({"Content-Type": "application/json"}), data, self._timeout,
        )
