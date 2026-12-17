"""Non-destructive import of legacy prompt-keyed clips into the new dataset model.

Reads the old accounts/<id>/dataset/ tree (dataset.py) and copies each clip into
an "Imported voice" dataset as a session + segment. It never deletes or rewrites
the old tree. A marker (datasets/migration.json) records per-clip status so an
interrupted run resumes without creating duplicates; add_segment's idempotency
key gives a second layer of duplicate protection. Count is verified before the
marker is flagged completed.
"""
import io
import json

import soundfile

import dataset
import datasets
from accounts import account_base


def migration_marker_key(account_id: str) -> str:
    return account_base(account_id) + "datasets/migration.json"


def _legacy_prefix(account_id: str) -> str:
    return account_base(account_id) + dataset.PREFIX


def _load_marker(storage, account_id: str) -> dict:
    try:
        raw = storage.get(migration_marker_key(account_id))
    except KeyError:
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _save_marker(storage, account_id: str, marker: dict) -> None:
    storage.put(
        migration_marker_key(account_id),
        json.dumps(marker, ensure_ascii=False).encode("utf-8"),
    )


def _duration_s(wav_bytes: bytes) -> float:
    try:
        info = soundfile.info(io.BytesIO(wav_bytes))
        return info.frames / info.samplerate if info.samplerate else 0.0
    except Exception:
        return 0.0


def migrate_legacy(storage, account_id: str, now: float) -> dict:
    legacy_prefix = _legacy_prefix(account_id)
    progress = dataset.load_progress(storage, prefix=legacy_prefix)
    total = len(progress)

    marker = _load_marker(storage, account_id)
    dataset_id = marker.get("dataset_id")
    if dataset_id is None:
        ds = datasets.create_dataset(storage, account_id, "Imported voice", now)
        dataset_id = ds["id"]
        marker = {"status": "in_progress", "dataset_id": dataset_id, "clips": {}, "failed": []}
        _save_marker(storage, account_id, marker)

    manifest = datasets.get_manifest(storage, account_id, dataset_id)
    cfg = manifest["segment_config"]
    clips = marker.setdefault("clips", {})
    failed = marker.setdefault("failed", [])
    failed_ids = {str(f["clip_id"]) for f in failed}

    for text, info in sorted(progress.items(), key=lambda kv: kv[1]["clip_id"]):
        clip_id = info["clip_id"]
        cid = str(clip_id)
        if clips.get(cid) == "completed":
            continue
        clips[cid] = "in_progress"
        _save_marker(storage, account_id, marker)  # persist before copy so a crash resumes here

        try:
            wav_bytes = storage.get(dataset._wav_key(legacy_prefix, clip_id))
        except KeyError:
            # A missing legacy object is a per-clip data problem, not an outage:
            # record it and move on. A real storage outage (put/get raising
            # elsewhere) propagates so the run can be resumed from the marker.
            clips[cid] = "failed"
            if cid not in failed_ids:
                failed.append({"clip_id": clip_id, "reason": "legacy audio missing"})
                failed_ids.add(cid)
            _save_marker(storage, account_id, marker)
            continue

        try:
            master_bytes = storage.get(dataset._master_key(legacy_prefix, clip_id))
        except KeyError:
            master_bytes = None

        duration = _duration_s(wav_bytes)
        session = datasets.create_session(storage, account_id, dataset_id, "record", None, now)
        if master_bytes is not None:
            datasets.put_session_original(storage, account_id, dataset_id, session["id"], master_bytes, "wav")
        quality = {
            "rms": 0.0, "peak": 0.0, "clipped_pct": 0.0, "silence_ratio": 0.0,
            "too_short": duration < cfg["min_s"],
        }
        datasets.add_segment(
            storage, account_id, dataset_id,
            wav_bytes=wav_bytes, transcript=text, transcript_source="prompt",
            duration_s=duration, quality=quality, session_id=session["id"],
            idempotency_key="legacy-%d" % clip_id, now=now, needs_split=duration > cfg["max_s"],
        )
        clips[cid] = "completed"
        _save_marker(storage, account_id, marker)

    imported = sum(1 for v in clips.values() if v == "completed")
    status = "completed" if imported == total else "partial"
    report = {"status": status, "imported": imported, "total": total, "failed": failed}
    marker["status"] = status
    marker["report"] = report
    _save_marker(storage, account_id, marker)
    return report
