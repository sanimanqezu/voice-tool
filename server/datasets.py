"""Voice dataset model: datasets -> sessions -> segments, in object storage.

Everything an account owns lives under accounts.account_base(account_id). A
dataset has a manifest (source of truth for its config, stats roll-up, and -
added in the segments layer - the idempotency map), plus a lightweight entry in
the account's datasets index that list_datasets() reads without touching each
manifest. The index is the authority for which dataset is `active`.
"""
import json
import secrets

from accounts import account_base

DEFAULT_SEGMENT_CONFIG = {"min_s": 3.0, "target_s": 8.0, "max_s": 12.0}

EMPTY_STATS = {
    "segment_count": 0,
    "total_seconds": 0.0,
    "usable_seconds": 0.0,
    "transcribed_count": 0,
    "flagged_count": 0,
    "needs_review_count": 0,
    "updated_at": 0.0,
}


class InvalidInput(Exception):
    pass


class DatasetNotFound(Exception):
    pass


class ManifestCorrupt(Exception):
    pass


def datasets_index_key(account_id: str) -> str:
    return account_base(account_id) + "datasets/index.json"


def dataset_prefix(account_id: str, dataset_id: str) -> str:
    return account_base(account_id) + "datasets/" + dataset_id + "/"


def manifest_key(account_id: str, dataset_id: str) -> str:
    return dataset_prefix(account_id, dataset_id) + "manifest.json"


def _load_index(storage, account_id: str) -> list[dict]:
    try:
        raw = storage.get(datasets_index_key(account_id))
    except KeyError:
        return []
    try:
        data = json.loads(raw)
    except ValueError:
        return []
    return data.get("datasets", []) if isinstance(data, dict) else []


def _save_index(storage, account_id: str, entries: list[dict]) -> None:
    storage.put(
        datasets_index_key(account_id),
        json.dumps({"datasets": entries}, ensure_ascii=False).encode("utf-8"),
    )


def _save_manifest(storage, account_id: str, manifest: dict) -> None:
    storage.put(
        manifest_key(account_id, manifest["id"]),
        json.dumps(manifest, ensure_ascii=False).encode("utf-8"),
    )


def _index_entry(manifest: dict, active: bool) -> dict:
    return {
        "id": manifest["id"],
        "name": manifest["name"],
        "created_at": manifest["created_at"],
        "active": active,
        "stats": manifest["stats"],
    }


def get_manifest(storage, account_id: str, dataset_id: str) -> dict:
    try:
        raw = storage.get(manifest_key(account_id, dataset_id))
    except KeyError:
        raise DatasetNotFound(dataset_id) from None
    try:
        manifest = json.loads(raw)
    except ValueError:
        raise ManifestCorrupt(dataset_id) from None
    if not isinstance(manifest, dict) or "id" not in manifest or "stats" not in manifest:
        raise ManifestCorrupt(dataset_id)
    return manifest


def list_datasets(storage, account_id: str) -> list[dict]:
    return _load_index(storage, account_id)


def create_dataset(storage, account_id: str, name: str, now: float) -> dict:
    name = (name or "").strip()
    if not name:
        raise InvalidInput("dataset name is required")
    dataset_id = secrets.token_hex(8)
    manifest = {
        "id": dataset_id,
        "name": name,
        "created_at": now,
        "segment_config": dict(DEFAULT_SEGMENT_CONFIG),
        "stats": {**EMPTY_STATS, "updated_at": now},
        "idempotency": {},
    }
    # Manifest first: a crash must never leave an index entry without a manifest.
    _save_manifest(storage, account_id, manifest)
    entries = _load_index(storage, account_id)
    for e in entries:
        e["active"] = False
    entry = _index_entry(manifest, active=True)
    entries.append(entry)
    _save_index(storage, account_id, entries)
    return entry


def rename_dataset(storage, account_id: str, dataset_id: str, name: str) -> dict:
    name = (name or "").strip()
    if not name:
        raise InvalidInput("dataset name is required")
    manifest = get_manifest(storage, account_id, dataset_id)
    manifest["name"] = name
    _save_manifest(storage, account_id, manifest)
    entries = _load_index(storage, account_id)
    updated = None
    for e in entries:
        if e["id"] == dataset_id:
            e["name"] = name
            updated = e
    if updated is None:
        raise DatasetNotFound(dataset_id)
    _save_index(storage, account_id, entries)
    return updated


def set_active(storage, account_id: str, dataset_id: str) -> None:
    entries = _load_index(storage, account_id)
    if dataset_id not in [e["id"] for e in entries]:
        raise DatasetNotFound(dataset_id)
    for e in entries:
        e["active"] = e["id"] == dataset_id
    _save_index(storage, account_id, entries)


def delete_dataset(storage, account_id: str, dataset_id: str) -> dict:
    deleted = 0
    failed: list[str] = []
    for key in storage.list(dataset_prefix(account_id, dataset_id)):
        try:
            storage.delete(key)
            deleted += 1
        except Exception:
            failed.append(key)
    if not failed:
        entries = [e for e in _load_index(storage, account_id) if e["id"] != dataset_id]
        _save_index(storage, account_id, entries)
    return {"deleted": deleted, "failed": failed}
