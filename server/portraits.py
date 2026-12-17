"""Saved portrait images (the avatar face library), backed by object storage.

Private, per-account, and listable so the user can reuse a portrait across many
avatar jobs. Same index+object convention as ``generations.py``; lives under
``accounts/<id>/portraits/``. Validation of the bytes happens at the API edge
(``avatar_media.validate_portrait_image``) before anything is stored here.
"""
import json
import secrets

from accounts import account_base


def _index_key(account_id: str) -> str:
    return account_base(account_id) + "portraits/index.json"


def _image_key(account_id: str, portrait_id: str, ext: str) -> str:
    return account_base(account_id) + "portraits/" + portrait_id + "." + ext


def _load(storage, account_id: str) -> list[dict]:
    try:
        raw = storage.get(_index_key(account_id))
    except KeyError:
        return []
    try:
        data = json.loads(raw)
    except ValueError:
        return []
    return data.get("portraits", []) if isinstance(data, dict) else []


def _save(storage, account_id: str, entries: list[dict]) -> None:
    storage.put(
        _index_key(account_id),
        json.dumps({"portraits": entries}, ensure_ascii=False).encode("utf-8"),
    )


def _find(entries: list[dict], portrait_id: str) -> dict:
    for e in entries:
        if e["id"] == portrait_id:
            return e
    raise KeyError(portrait_id)


def save_portrait(storage, account_id: str, *, data: bytes, ext: str,
                  content_type: str, now: float, max_keep: int = 50) -> dict:
    pid = secrets.token_hex(8)
    record = {"id": pid, "ext": ext, "content_type": content_type,
              "bytes": len(data), "created_at": now}
    storage.put(_image_key(account_id, pid, ext), data)
    entries = _load(storage, account_id)
    entries.append(record)
    if len(entries) > max_keep:
        overflow, entries = entries[: len(entries) - max_keep], entries[len(entries) - max_keep:]
        for old in overflow:
            try:
                storage.delete(_image_key(account_id, old["id"], old["ext"]))
            except Exception:
                pass
    _save(storage, account_id, entries)
    return record


def list_portraits(storage, account_id: str) -> list[dict]:
    return list(reversed(_load(storage, account_id)))  # newest first


def get_portrait(storage, account_id: str, portrait_id: str) -> tuple[bytes, str]:
    rec = _find(_load(storage, account_id), portrait_id)  # KeyError if missing
    return storage.get(_image_key(account_id, portrait_id, rec["ext"])), rec["content_type"]


def delete_portrait(storage, account_id: str, portrait_id: str) -> None:
    entries = _load(storage, account_id)
    try:
        rec = _find(entries, portrait_id)
    except KeyError:
        return
    entries = [e for e in entries if e["id"] != portrait_id]
    _save(storage, account_id, entries)
    try:
        storage.delete(_image_key(account_id, portrait_id, rec["ext"]))
    except Exception:
        pass
