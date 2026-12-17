"""Availability of an account's local avatar worker.

So the frontend never pretends a talking-head video can be made when it cannot:
the local worker announces itself here (and whether its engine is actually
loaded/ready) on a heartbeat; ``status`` reports ready only while that heartbeat
is fresh AND the engine is ready. No worker running, or a NotReady engine, means
ready=False and the UI disables generation. Mirrors ``voice_endpoint.py``.
"""
import json

from accounts import account_base

KEY = "avatars/worker.json"
DEFAULT_TTL = 90.0  # the worker heartbeats more often than this


def register(storage, account_id: str, now: float, engine_ready: bool = False) -> None:
    storage.put(
        account_base(account_id) + KEY,
        json.dumps({"ts": now, "engine_ready": bool(engine_ready)}).encode("utf-8"),
    )


def read(storage, account_id: str) -> dict | None:
    try:
        rec = json.loads(storage.get(account_base(account_id) + KEY))
    except (KeyError, ValueError):
        return None
    return rec if isinstance(rec, dict) and "ts" in rec else None


def status(storage, account_id: str, now: float, ttl: float = DEFAULT_TTL) -> dict:
    rec = read(storage, account_id)
    if not rec:
        return {"ready": False, "worker_online": False}
    try:
        fresh = (now - float(rec["ts"])) <= ttl
    except (TypeError, ValueError):
        fresh = False
    return {"ready": bool(fresh and rec.get("engine_ready")), "worker_online": bool(fresh)}
