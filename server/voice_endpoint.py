"""Registry for the live Colab synthesis endpoint.

The Colab notebook posts its public tunnel URL here (via the API); the backend
proxies /api/speak to it while it is fresh. Stored as a tiny JSON object so it
survives a backend restart within a Colab session.
"""
import json

KEY = "voice/endpoint.json"
DEFAULT_TTL = 300.0


def register(storage, url: str, now: float) -> None:
    storage.put(KEY, json.dumps({"url": url, "ts": now}).encode("utf-8"))


def read(storage) -> dict | None:
    try:
        rec = json.loads(storage.get(KEY))
    except (KeyError, ValueError):
        return None
    if not isinstance(rec, dict) or "url" not in rec or "ts" not in rec:
        return None
    return rec


def is_fresh(record: dict | None, now: float, ttl: float = DEFAULT_TTL) -> bool:
    if not record:
        return False
    try:
        return (now - float(record["ts"])) <= ttl
    except (KeyError, TypeError, ValueError):
        return False


def live_url(storage, now: float, ttl: float = DEFAULT_TTL) -> str | None:
    rec = read(storage)
    if is_fresh(rec, now, ttl):
        return str(rec["url"])
    return None
