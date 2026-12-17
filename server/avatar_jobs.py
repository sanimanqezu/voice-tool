"""Account-isolated avatar-generation jobs, backed by object storage.

Talking-head render on a 4 GB GPU takes minutes, far longer than an HTTP request
across the quick tunnel or Render may stay open, so avatar generation is a job
queue rather than a synchronous proxy like /api/speak. A job's whole lifecycle -
queued, processing, completed, failed, cancelled - lives as one record in a JSON
index under ``accounts/<id>/avatars/index.json`` (same convention as
``generations.py``); the finished MP4 is a sibling object. No database is added.

Concurrency: the backend serializes every index write under a process-local lock
(uvicorn runs ``--workers 1``), so the read-modify-write here is atomic as long
as callers hold that lock - the same contract generations/datasets rely on.
``claim_next`` is what makes a job single-owner: it marks a job ``processing``
with a time-boxed lease, so a second polling worker sees it taken and skips it,
and a job whose worker died (expired lease) is reclaimed rather than lost.
"""
import json
import re
import secrets

from accounts import account_base

LEASE_SECONDS = 600.0  # a claimed job is the worker's for this long before it may be reclaimed
DEFAULT_MAX_ATTEMPTS = 2  # one retry for recoverable failures
VALID_RESOLUTIONS = (256, 512)  # start at 256 on 4 GB; 512 needs more VRAM
MAX_KEEP = 50

STATUS_QUEUED = "queued"
STATUS_PROCESSING = "processing"
STATUS_COMPLETED = "completed"
STATUS_FAILED = "failed"
STATUS_CANCELLED = "cancelled"
ACTIVE = (STATUS_QUEUED, STATUS_PROCESSING)

_SAFE_ID = re.compile(r"^[A-Za-z0-9_-]+$")
_INTERNAL_FIELDS = ("video_key", "lease_until", "cancel_requested", "max_attempts")


class InvalidJob(Exception):
    """The job request failed validation."""


# --- keys ---

def _index_key(account_id: str) -> str:
    return account_base(account_id) + "avatars/index.json"


def _video_key(account_id: str, job_id: str) -> str:
    return account_base(account_id) + "avatars/" + job_id + ".mp4"


# --- index io (callers hold the backend write lock) ---

def _load(storage, account_id: str) -> list[dict]:
    try:
        raw = storage.get(_index_key(account_id))
    except KeyError:
        return []
    try:
        data = json.loads(raw)
    except ValueError:
        return []
    return data.get("jobs", []) if isinstance(data, dict) else []


def _save(storage, account_id: str, jobs: list[dict]) -> None:
    storage.put(
        _index_key(account_id),
        json.dumps({"jobs": jobs}, ensure_ascii=False).encode("utf-8"),
    )


def _find(jobs: list[dict], job_id: str) -> dict:
    for j in jobs:
        if j["id"] == job_id:
            return j
    raise KeyError(job_id)


# --- validation ---

def _validate_audio(audio) -> dict:
    if not isinstance(audio, dict) or audio.get("type") not in ("generation", "upload"):
        raise InvalidJob("audio must be {type: generation|upload, id}")
    aid = audio.get("id")
    if not (isinstance(aid, str) and _SAFE_ID.match(aid)):
        raise InvalidJob("audio id is invalid")
    return {"type": audio["type"], "id": aid}


def valid_resolution(resolution) -> bool:
    return resolution in VALID_RESOLUTIONS


# --- public shaping ---

def public_job(job: dict) -> dict:
    """A job record safe to hand the frontend: no internal storage keys or lease
    bookkeeping, plus a plain ``has_video`` flag."""
    pub = {k: v for k, v in job.items() if k not in _INTERNAL_FIELDS}
    pub["has_video"] = job.get("status") == STATUS_COMPLETED and bool(job.get("video_key"))
    return pub


# --- lifecycle ---

def create_job(storage, account_id: str, *, audio, portrait_id, resolution=256,
               settings=None, now: float, max_attempts: int = DEFAULT_MAX_ATTEMPTS) -> dict:
    audio = _validate_audio(audio)
    if not (isinstance(portrait_id, str) and _SAFE_ID.match(portrait_id)):
        raise InvalidJob("portrait_id is invalid")
    if not valid_resolution(resolution):
        raise InvalidJob(f"resolution must be one of {VALID_RESOLUTIONS}")
    if settings is not None and not isinstance(settings, dict):
        raise InvalidJob("settings must be an object")
    job = {
        "id": secrets.token_hex(8),
        "status": STATUS_QUEUED,
        "audio": audio,
        "portrait_id": portrait_id,
        "resolution": resolution,
        "settings": settings or {},
        "progress": None,
        "error": None,
        "video_key": None,
        "attempts": 0,
        "max_attempts": int(max_attempts),
        "lease_until": None,
        "cancel_requested": False,
        "created_at": now,
        "updated_at": now,
    }
    jobs = _load(storage, account_id)
    jobs.append(job)
    if len(jobs) > MAX_KEEP:
        overflow, jobs = jobs[: len(jobs) - MAX_KEEP], jobs[len(jobs) - MAX_KEEP:]
        for old in overflow:
            if old.get("video_key"):
                try:
                    storage.delete(_video_key(account_id, old["id"]))
                except Exception:
                    pass
    _save(storage, account_id, jobs)
    return job


def list_jobs(storage, account_id: str) -> list[dict]:
    return list(reversed(_load(storage, account_id)))  # newest first


def get_job(storage, account_id: str, job_id: str) -> dict:
    return _find(_load(storage, account_id), job_id)  # KeyError if missing


def claim_next(storage, account_id: str, now: float, lease_seconds: float = LEASE_SECONDS) -> dict | None:
    """Atomically hand the oldest claimable job to a worker, or None. Claimable =
    queued, or processing with an expired lease (its worker died). A reclaimed job
    whose attempts are already spent is marked failed and not handed out, so it is
    never lost yet never retried forever. Caller must hold the backend write lock."""
    jobs = _load(storage, account_id)
    changed = False
    claimed = None
    for job in jobs:  # oldest -> newest
        status = job.get("status")
        if status == STATUS_QUEUED:
            reclaim = False
        elif status == STATUS_PROCESSING and job.get("lease_until") is not None and job["lease_until"] <= now:
            reclaim = True
        else:
            continue
        if job.get("cancel_requested"):
            job.update(status=STATUS_CANCELLED, lease_until=None, updated_at=now)
            changed = True
            continue
        if job.get("attempts", 0) >= job.get("max_attempts", DEFAULT_MAX_ATTEMPTS):
            # Out of attempts (e.g. worker kept dying): fail rather than reclaim.
            job.update(status=STATUS_FAILED, lease_until=None, updated_at=now,
                       error=job.get("error") or "exceeded retry attempts")
            changed = True
            continue
        job.update(
            status=STATUS_PROCESSING,
            attempts=job.get("attempts", 0) + 1,
            lease_until=now + lease_seconds,
            updated_at=now,
        )
        claimed = job
        changed = True
        break
    if changed:
        _save(storage, account_id, jobs)
    return dict(claimed) if claimed else None


def heartbeat(storage, account_id: str, job_id: str, now: float,
              lease_seconds: float = LEASE_SECONDS, progress=None) -> dict:
    """Extend a processing job's lease and optionally record progress, so a long
    render is not reclaimed mid-flight."""
    jobs = _load(storage, account_id)
    job = _find(jobs, job_id)
    if job.get("status") == STATUS_PROCESSING:
        job["lease_until"] = now + lease_seconds
        if progress is not None:
            job["progress"] = float(progress)
        job["updated_at"] = now
        _save(storage, account_id, jobs)
    return dict(job)


def complete_job(storage, account_id: str, job_id: str, *, video_bytes: bytes, now: float) -> dict:
    jobs = _load(storage, account_id)
    job = _find(jobs, job_id)
    storage.put(_video_key(account_id, job_id), video_bytes)
    job.update(status=STATUS_COMPLETED, progress=1.0, error=None,
               video_key=_video_key(account_id, job_id), lease_until=None, updated_at=now)
    _save(storage, account_id, jobs)
    return dict(job)


def fail_job(storage, account_id: str, job_id: str, *, error: str, now: float,
             recoverable: bool = False) -> dict:
    """Record a failure. A recoverable failure with attempts left goes back to
    ``queued`` for retry; otherwise the job is marked ``failed``."""
    jobs = _load(storage, account_id)
    job = _find(jobs, job_id)
    retry = recoverable and job.get("attempts", 0) < job.get("max_attempts", DEFAULT_MAX_ATTEMPTS)
    job.update(
        status=STATUS_QUEUED if retry else STATUS_FAILED,
        error=error,
        lease_until=None,
        updated_at=now,
    )
    _save(storage, account_id, jobs)
    return dict(job)


def cancel_job(storage, account_id: str, job_id: str, now: float) -> dict:
    """Cancel a job: a queued job is cancelled outright; a processing job is
    flagged so its worker stops at the next checkpoint (it cannot be interrupted
    remotely). Completed/failed/cancelled jobs are returned unchanged."""
    jobs = _load(storage, account_id)
    job = _find(jobs, job_id)
    if job.get("status") == STATUS_QUEUED:
        job.update(status=STATUS_CANCELLED, lease_until=None, updated_at=now)
        _save(storage, account_id, jobs)
    elif job.get("status") == STATUS_PROCESSING:
        job["cancel_requested"] = True
        job["updated_at"] = now
        _save(storage, account_id, jobs)
    return dict(job)


def is_cancel_requested(storage, account_id: str, job_id: str) -> bool:
    try:
        return bool(_find(_load(storage, account_id), job_id).get("cancel_requested"))
    except KeyError:
        return False


def delete_job(storage, account_id: str, job_id: str) -> None:
    jobs = [j for j in _load(storage, account_id) if j["id"] != job_id]
    _save(storage, account_id, jobs)
    try:
        storage.delete(_video_key(account_id, job_id))
    except Exception:
        pass


def get_video(storage, account_id: str, job_id: str) -> bytes:
    return storage.get(_video_key(account_id, job_id))  # KeyError if missing
