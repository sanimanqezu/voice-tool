"""Read Colab-written fine-tune status from storage."""
import json
import time

from storage import Storage

STATUS_KEY = "training/status.json"
STALL_AFTER_S = 600


def read_status(storage: Storage, now: float | None = None) -> dict:
    try:
        raw = json.loads(storage.get(STATUS_KEY).decode("utf-8"))
    except (KeyError, ValueError, TypeError):
        return {"status": "idle"}
    if not isinstance(raw, dict):
        return {"status": "idle"}
    if raw.get("status") == "training":
        now = time.time() if now is None else now
        updated = raw.get("updated_at")
        if isinstance(updated, (int, float)) and now - updated > STALL_AFTER_S:
            raw = {**raw, "status": "stalled"}
    return raw
