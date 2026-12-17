"""Persisted speech generations (the audio library), backed by object storage.

Best-effort by design: a failure to persist must never break /api/speak, so
save_generation swallows storage errors and returns None. Lives under
accounts.account_base(account_id) like everything else an account owns.
"""
import json
import secrets

from accounts import account_base


def _index_key(account_id: str) -> str:
    return account_base(account_id) + "generations/index.json"


def _audio_key(account_id: str, generation_id: str) -> str:
    return account_base(account_id) + "generations/" + generation_id + ".wav"


def _load(storage, account_id: str) -> list[dict]:
    try:
        raw = storage.get(_index_key(account_id))
    except KeyError:
        return []
    try:
        data = json.loads(raw)
    except ValueError:
        return []
    return data.get("generations", []) if isinstance(data, dict) else []


def _save(storage, account_id: str, entries: list[dict]) -> None:
    storage.put(
        _index_key(account_id),
        json.dumps({"generations": entries}, ensure_ascii=False).encode("utf-8"),
    )


def save_generation(storage, account_id: str, *, text: str, wav_bytes: bytes, now: float,
                    dataset_id=None, voice=None, max_keep: int = 50) -> dict | None:
    """Persist a generation and return its record, or None if storage failed.
    Never raises: callers (/api/speak) must keep working when the library can't save."""
    try:
        gid = secrets.token_hex(8)
        record = {
            "id": gid, "text": text, "created_at": now,
            "dataset_id": dataset_id, "voice": voice, "bytes": len(wav_bytes),
        }
        storage.put(_audio_key(account_id, gid), wav_bytes)
        entries = _load(storage, account_id)
        entries.append(record)  # stored oldest -> newest
        if len(entries) > max_keep:
            overflow = entries[: len(entries) - max_keep]
            entries = entries[len(entries) - max_keep:]
            for old in overflow:
                try:
                    storage.delete(_audio_key(account_id, old["id"]))
                except Exception:
                    pass
        _save(storage, account_id, entries)
        return record
    except Exception:
        return None


def list_generations(storage, account_id: str) -> list[dict]:
    return list(reversed(_load(storage, account_id)))  # newest first


def get_generation_audio(storage, account_id: str, generation_id: str) -> bytes:
    return storage.get(_audio_key(account_id, generation_id))  # KeyError if missing


def delete_generation(storage, account_id: str, generation_id: str) -> None:
    entries = [e for e in _load(storage, account_id) if e["id"] != generation_id]
    _save(storage, account_id, entries)
    try:
        storage.delete(_audio_key(account_id, generation_id))
    except Exception:
        pass
