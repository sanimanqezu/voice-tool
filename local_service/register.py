"""Tell the backend where this service is reachable, and keep telling it.

Mirrors training/backend_client.py: authenticates with the per-account Colab
token (Bearer), fetches the shared passphrase, and POSTs the live tunnel URL to
/api/voice/endpoint on a heartbeat. Holds NO Backblaze key - weights come later
via assets.py/b2.py, not here.
"""
import json
import threading
import urllib.request


def _bearer(token: str) -> dict:
    return {"Authorization": "Bearer " + token}


def _http_get_json(url: str, headers: dict):
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode())


def _http_post_status(url: str, headers: dict, data: bytes) -> int:
    req = urllib.request.Request(url, data=data, method="POST", headers=headers or {})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.status


def fetch_passphrase(backend_url: str, token: str, http_get=_http_get_json) -> str:
    url = backend_url.rstrip("/") + "/api/voice/passphrase"
    data = http_get(url, dict(_bearer(token)))
    return (data.get("passphrase") or "").strip()


def register_endpoint(backend_url: str, token: str, public_url: str,
                      http_post=_http_post_status) -> int:
    url = backend_url.rstrip("/") + "/api/voice/endpoint"
    headers = dict(_bearer(token))
    headers["Content-Type"] = "application/json"
    data = json.dumps({"url": public_url}).encode()
    return http_post(url, headers, data)


def resolve_passphrase(settings, fetch=fetch_passphrase) -> str:
    """Use the explicit passphrase if set, else fetch it from the backend with
    the Colab token (as the notebook does). Empty string if neither is available.
    """
    if settings.passphrase:
        return settings.passphrase
    if settings.backend_url and settings.colab_token:
        return fetch(settings.backend_url, settings.colab_token)
    return ""


def heartbeat_loop(get_public_url, token, backend_url, interval, stop_event,
                   register=register_endpoint, on_result=None):
    """Re-register the current public URL every `interval` seconds until
    `stop_event` is set. `get_public_url()` returns the live tunnel URL (it can
    change when a quick tunnel restarts); a falsy value skips that cycle.
    """
    while not stop_event.is_set():
        public_url = get_public_url()
        if public_url:
            try:
                status = register(backend_url, token, public_url)
            except Exception as e:  # noqa: BLE001 - a transient network error must not kill the loop
                status = None
                if on_result:
                    on_result(public_url, status, e)
            else:
                if on_result:
                    on_result(public_url, status, None)
        stop_event.wait(interval)


def start_heartbeat(get_public_url, token, backend_url, interval,
                    register=register_endpoint, on_result=None):
    """Spawn heartbeat_loop in a daemon thread; return (thread, stop_event)."""
    stop_event = threading.Event()
    thread = threading.Thread(
        target=heartbeat_loop,
        args=(get_public_url, token, backend_url, interval, stop_event),
        kwargs={"register": register, "on_result": on_result},
        daemon=True,
    )
    thread.start()
    return thread, stop_event
