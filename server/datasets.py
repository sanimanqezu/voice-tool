"""Voice dataset model: datasets -> sessions -> segments, in object storage.

Everything an account owns lives under accounts.account_base(account_id). A
dataset has a manifest (source of truth for its config, stats roll-up, and -
added in the segments layer - the idempotency map), plus a lightweight entry in
the account's datasets index that list_datasets() reads without touching each
manifest. The index is the authority for which dataset is `active`.
"""
import hashlib
import json
import secrets
import zipfile

from accounts import account_base
from dataset import _Sink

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


class SegmentNotFound(Exception):
    pass


class IdempotencyConflict(Exception):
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


def update_segment_config(storage, account_id: str, dataset_id: str, cfg: dict) -> dict:
    manifest = get_manifest(storage, account_id, dataset_id)
    merged = dict(manifest.get("segment_config", DEFAULT_SEGMENT_CONFIG))
    for k in ("min_s", "target_s", "max_s"):
        if k in cfg:
            try:
                merged[k] = float(cfg[k])
            except (TypeError, ValueError):
                raise InvalidInput(f"{k} must be a number") from None
    if not (0 < merged["min_s"] <= merged["target_s"] <= merged["max_s"]):
        raise InvalidInput("segment lengths must satisfy 0 < min <= target <= max")
    manifest["segment_config"] = merged
    _save_manifest(storage, account_id, manifest)
    return merged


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


# --- sessions ---


def _sessions_prefix(account_id: str, dataset_id: str) -> str:
    return dataset_prefix(account_id, dataset_id) + "sessions/"


def _session_key(account_id: str, dataset_id: str, session_id: str) -> str:
    return _sessions_prefix(account_id, dataset_id) + session_id + ".json"


def create_session(storage, account_id: str, dataset_id: str, source: str,
                   original_name, now: float) -> dict:
    if source not in ("record", "upload"):
        raise InvalidInput("source must be 'record' or 'upload'")
    # Confirm the dataset exists (and is this account's).
    get_manifest(storage, account_id, dataset_id)
    session = {
        "id": secrets.token_hex(8),
        "source": source,
        "original_name": original_name,
        "created_at": now,
        "segment_ids": [],
    }
    storage.put(
        _session_key(account_id, dataset_id, session["id"]),
        json.dumps(session, ensure_ascii=False).encode("utf-8"),
    )
    return session


def get_session(storage, account_id: str, dataset_id: str, session_id: str) -> dict | None:
    try:
        return json.loads(storage.get(_session_key(account_id, dataset_id, session_id)))
    except (KeyError, ValueError):
        return None


def put_session_original(storage, account_id: str, dataset_id: str, session_id: str,
                         data: bytes, ext: str) -> str:
    ext = (ext or "bin").lstrip(".")
    key = _sessions_prefix(account_id, dataset_id) + session_id + "/original." + ext
    storage.put(key, data)
    return key


# --- segments ---


def _segments_prefix(account_id: str, dataset_id: str) -> str:
    return dataset_prefix(account_id, dataset_id) + "segments/"


def _segment_audio_key(account_id: str, dataset_id: str, segment_id: str) -> str:
    return _segments_prefix(account_id, dataset_id) + segment_id + ".wav"


def _segment_json_key(account_id: str, dataset_id: str, segment_id: str) -> str:
    return _segments_prefix(account_id, dataset_id) + segment_id + ".json"


def _flagged(quality: dict) -> bool:
    return bool(
        quality.get("too_short")
        or quality.get("clipped_pct", 0.0) > 1.0
        or quality.get("peak", 0.0) >= 0.99
    )


def is_usable(segment: dict, *, min_s: float, max_s: float) -> bool:
    if not (segment.get("transcript") or "").strip():
        return False
    duration = segment.get("duration_s", 0.0)
    if not (min_s <= duration <= max_s):
        return False
    return not _flagged(segment.get("quality", {}))


def list_segments(storage, account_id: str, dataset_id: str) -> list[dict]:
    out = []
    for key in storage.list(_segments_prefix(account_id, dataset_id)):
        if key.endswith(".json"):
            try:
                out.append(json.loads(storage.get(key)))
            except (KeyError, ValueError):
                continue
    out.sort(key=lambda s: (s.get("created_at", 0.0), s.get("id", "")))
    return out


def get_segment(storage, account_id: str, dataset_id: str, segment_id: str) -> dict:
    try:
        return json.loads(storage.get(_segment_json_key(account_id, dataset_id, segment_id)))
    except (KeyError, ValueError):
        raise SegmentNotFound(segment_id) from None


def get_segment_audio(storage, account_id: str, dataset_id: str, segment_id: str) -> bytes:
    try:
        return storage.get(_segment_audio_key(account_id, dataset_id, segment_id))
    except KeyError:
        raise SegmentNotFound(segment_id) from None


def rebuild_stats(storage, account_id: str, dataset_id: str) -> dict:
    manifest = get_manifest(storage, account_id, dataset_id)
    cfg = manifest.get("segment_config", DEFAULT_SEGMENT_CONFIG)
    segments = list_segments(storage, account_id, dataset_id)
    stats = {
        "segment_count": len(segments),
        "total_seconds": sum(s.get("duration_s", 0.0) for s in segments),
        "usable_seconds": sum(
            s.get("duration_s", 0.0) for s in segments
            if is_usable(s, min_s=cfg["min_s"], max_s=cfg["max_s"])
        ),
        "transcribed_count": sum(1 for s in segments if (s.get("transcript") or "").strip()),
        "flagged_count": sum(1 for s in segments if _flagged(s.get("quality", {}))),
        "needs_review_count": sum(1 for s in segments if not s.get("reviewed")),
        "updated_at": max((s.get("created_at", 0.0) for s in segments), default=manifest["stats"].get("updated_at", 0.0)),
    }
    manifest["stats"] = stats
    _save_manifest(storage, account_id, manifest)
    # Keep the cheap index copy in step so list_datasets() stays one read.
    entries = _load_index(storage, account_id)
    for e in entries:
        if e["id"] == dataset_id:
            e["stats"] = stats
    _save_index(storage, account_id, entries)
    return stats


def add_segment(storage, account_id: str, dataset_id: str, *, wav_bytes: bytes,
                transcript: str, transcript_source: str, duration_s: float,
                quality: dict, session_id: str, idempotency_key: str, now: float,
                needs_split: bool = False) -> dict:
    manifest = get_manifest(storage, account_id, dataset_id)
    checksum = hashlib.sha256(wav_bytes).hexdigest()
    idem = manifest.get("idempotency", {})
    prior = idem.get(idempotency_key)
    if prior is not None:
        if prior.get("checksum") == checksum:
            return {"id": prior["segment_id"], "duplicate": True}
        raise IdempotencyConflict(idempotency_key)

    segment_id = secrets.token_hex(8)
    segment = {
        "id": segment_id,
        "session_id": session_id,
        "transcript": transcript or "",
        "transcript_source": transcript_source,
        "duration_s": duration_s,
        "quality": quality,
        "reviewed": transcript_source == "typed",
        "needs_split": needs_split,
        "checksum": checksum,
        "created_at": now,
    }
    # Audio object first: a crash must never leave metadata pointing at a missing object.
    storage.put(_segment_audio_key(account_id, dataset_id, segment_id), wav_bytes)
    storage.put(
        _segment_json_key(account_id, dataset_id, segment_id),
        json.dumps(segment, ensure_ascii=False).encode("utf-8"),
    )
    # Record the idempotency entry only after the segment is durably written.
    idem[idempotency_key] = {"segment_id": segment_id, "checksum": checksum}
    manifest["idempotency"] = idem
    _save_manifest(storage, account_id, manifest)
    # Link into its session (best-effort; the segment itself carries session_id).
    session = get_session(storage, account_id, dataset_id, session_id)
    if session is not None:
        session.setdefault("segment_ids", []).append(segment_id)
        storage.put(
            _session_key(account_id, dataset_id, session_id),
            json.dumps(session, ensure_ascii=False).encode("utf-8"),
        )
    rebuild_stats(storage, account_id, dataset_id)
    return {"id": segment_id, "duplicate": False}


def update_transcript(storage, account_id: str, dataset_id: str, segment_id: str,
                      transcript: str, now: float) -> dict:
    segment = get_segment(storage, account_id, dataset_id, segment_id)
    segment["transcript"] = transcript or ""
    segment["transcript_source"] = "typed"
    segment["reviewed"] = True
    segment["transcript_modified_at"] = now
    storage.put(
        _segment_json_key(account_id, dataset_id, segment_id),
        json.dumps(segment, ensure_ascii=False).encode("utf-8"),
    )
    rebuild_stats(storage, account_id, dataset_id)
    return segment


def delete_segment(storage, account_id: str, dataset_id: str, segment_id: str) -> None:
    get_segment(storage, account_id, dataset_id, segment_id)  # raise SegmentNotFound if absent
    storage.delete(_segment_audio_key(account_id, dataset_id, segment_id))
    storage.delete(_segment_json_key(account_id, dataset_id, segment_id))
    # Drop idempotency entries pointing at this segment. Otherwise a re-upload with
    # the same key is reported as a duplicate of a segment that no longer exists --
    # a silently lost segment on the resume-after-refresh flow.
    manifest = get_manifest(storage, account_id, dataset_id)
    idem = manifest.get("idempotency", {})
    stale = [k for k, v in idem.items() if v.get("segment_id") == segment_id]
    if stale:
        for k in stale:
            del idem[k]
        manifest["idempotency"] = idem
        _save_manifest(storage, account_id, manifest)
    rebuild_stats(storage, account_id, dataset_id)


# --- export ---


def _flatten(text: str) -> str:
    parts = text.splitlines()
    return " ".join(parts) if parts else text


def build_export_stream(storage, account_id: str, dataset_id: str):
    """Stream a zip rooted at ``dataset/`` with metadata.csv + wavs/ + masters/,
    holding one object in memory at a time. Only usable segments are included,
    renumbered clip_0001.. in the segments' (created_at, id) order. wavs/ and
    masters/ carry the same 24 kHz bytes so today's Colab notebook - which reads
    audio from masters/ - consumes the export unmodified.
    """
    manifest = get_manifest(storage, account_id, dataset_id)
    cfg = manifest.get("segment_config", DEFAULT_SEGMENT_CONFIG)
    usable = [
        s for s in list_segments(storage, account_id, dataset_id)
        if is_usable(s, min_s=cfg["min_s"], max_s=cfg["max_s"])
    ]
    metadata = "".join(
        "wavs/clip_%04d.wav|%s\n" % (i, _flatten(seg.get("transcript") or ""))
        for i, seg in enumerate(usable, start=1)
    ).encode("utf-8")

    sink = _Sink()
    with zipfile.ZipFile(sink, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("dataset/metadata.csv", metadata)
        chunk = sink.drain()
        if chunk:
            yield chunk
        for i, seg in enumerate(usable, start=1):
            name = "clip_%04d.wav" % i
            audio_bytes = get_segment_audio(storage, account_id, dataset_id, seg["id"])
            for folder in ("wavs", "masters"):
                zf.writestr("dataset/%s/%s" % (folder, name), audio_bytes)
                chunk = sink.drain()
                if chunk:
                    yield chunk
    tail = sink.drain()
    if tail:
        yield tail
