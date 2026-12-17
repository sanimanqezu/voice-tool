import pytest

import avatar_jobs
from storage import LocalStorage


@pytest.fixture
def storage(tmp_path):
    return LocalStorage(tmp_path)


def gen_audio():
    return {"type": "generation", "id": "abc123"}


def mk(storage, account="a", **kw):
    kw.setdefault("audio", gen_audio())
    kw.setdefault("portrait_id", "p1")
    return avatar_jobs.create_job(storage, account, now=1.0, **kw)


# --- creation & validation ---

def test_create_job_is_queued_and_listed(storage):
    job = mk(storage)
    assert job["status"] == "queued"
    assert job["attempts"] == 0
    assert job["resolution"] == 256
    listed = avatar_jobs.list_jobs(storage, "a")
    assert [j["id"] for j in listed] == [job["id"]]


def test_create_rejects_bad_resolution(storage):
    with pytest.raises(avatar_jobs.InvalidJob):
        mk(storage, resolution=123)


def test_create_rejects_bad_audio_ref(storage):
    with pytest.raises(avatar_jobs.InvalidJob):
        avatar_jobs.create_job(storage, "a", audio={"type": "nope", "id": "x"}, portrait_id="p1", now=1.0)
    with pytest.raises(avatar_jobs.InvalidJob):
        avatar_jobs.create_job(storage, "a", audio={"type": "generation", "id": "bad/id"}, portrait_id="p1", now=1.0)


def test_create_rejects_bad_portrait_id(storage):
    with pytest.raises(avatar_jobs.InvalidJob):
        avatar_jobs.create_job(storage, "a", audio=gen_audio(), portrait_id="../etc", now=1.0)


def test_public_job_hides_internal_fields(storage):
    job = mk(storage)
    pub = avatar_jobs.public_job(job)
    assert "video_key" not in pub and "lease_until" not in pub and "cancel_requested" not in pub
    assert pub["has_video"] is False
    assert pub["id"] == job["id"] and pub["status"] == "queued"


# --- claim / lease / double-processing ---

def test_claim_next_marks_processing_and_blocks_second_worker(storage):
    job = mk(storage)
    claimed = avatar_jobs.claim_next(storage, "a", now=10.0)
    assert claimed["id"] == job["id"]
    assert claimed["status"] == "processing"
    assert claimed["attempts"] == 1
    assert claimed["lease_until"] == 10.0 + avatar_jobs.LEASE_SECONDS
    # A second poll while the lease is fresh hands out nothing.
    assert avatar_jobs.claim_next(storage, "a", now=11.0) is None


def test_claim_next_picks_oldest_queued(storage):
    j1 = avatar_jobs.create_job(storage, "a", audio=gen_audio(), portrait_id="p1", now=1.0)
    j2 = avatar_jobs.create_job(storage, "a", audio=gen_audio(), portrait_id="p1", now=2.0)
    assert avatar_jobs.claim_next(storage, "a", now=5.0)["id"] == j1["id"]


def test_expired_lease_is_reclaimed_after_worker_death(storage):
    mk(storage)
    first = avatar_jobs.claim_next(storage, "a", now=10.0)
    # Nothing reclaimable while the lease is fresh.
    assert avatar_jobs.claim_next(storage, "a", now=10.0 + avatar_jobs.LEASE_SECONDS - 1) is None
    reclaimed = avatar_jobs.claim_next(storage, "a", now=10.0 + avatar_jobs.LEASE_SECONDS + 1)
    assert reclaimed["id"] == first["id"]
    assert reclaimed["attempts"] == 2


def test_claim_fails_job_once_attempts_exhausted(storage):
    mk(storage, max_attempts=1)
    avatar_jobs.claim_next(storage, "a", now=10.0)  # attempts -> 1
    # Lease expired, but attempts already == max: don't hand it out again, fail it.
    assert avatar_jobs.claim_next(storage, "a", now=10.0 + avatar_jobs.LEASE_SECONDS + 1) is None
    job = avatar_jobs.get_job(storage, "a", avatar_jobs.list_jobs(storage, "a")[0]["id"])
    assert job["status"] == "failed"


# --- completion / failure / retry ---

def test_complete_job_stores_video(storage):
    job = mk(storage)
    avatar_jobs.claim_next(storage, "a", now=10.0)
    done = avatar_jobs.complete_job(storage, "a", job["id"], video_bytes=b"MP4DATA", now=20.0)
    assert done["status"] == "completed"
    assert done["progress"] == 1.0
    assert avatar_jobs.get_video(storage, "a", job["id"]) == b"MP4DATA"
    assert avatar_jobs.public_job(done)["has_video"] is True


def test_fail_recoverable_requeues_then_fails(storage):
    job = mk(storage, max_attempts=2)
    avatar_jobs.claim_next(storage, "a", now=10.0)  # attempts 1
    back = avatar_jobs.fail_job(storage, "a", job["id"], error="cuda oom", now=11.0, recoverable=True)
    assert back["status"] == "queued"  # retry available
    avatar_jobs.claim_next(storage, "a", now=12.0)  # attempts 2
    final = avatar_jobs.fail_job(storage, "a", job["id"], error="cuda oom", now=13.0, recoverable=True)
    assert final["status"] == "failed" and final["error"] == "cuda oom"


def test_fail_non_recoverable_fails_immediately(storage):
    job = mk(storage, max_attempts=3)
    avatar_jobs.claim_next(storage, "a", now=10.0)
    final = avatar_jobs.fail_job(storage, "a", job["id"], error="bad image", now=11.0, recoverable=False)
    assert final["status"] == "failed"


def test_heartbeat_extends_lease_and_sets_progress(storage):
    job = mk(storage)
    avatar_jobs.claim_next(storage, "a", now=10.0)
    hb = avatar_jobs.heartbeat(storage, "a", job["id"], now=30.0, progress=0.5)
    assert hb["progress"] == 0.5
    assert hb["lease_until"] == 30.0 + avatar_jobs.LEASE_SECONDS


# --- cancel / delete ---

def test_cancel_queued_job(storage):
    job = mk(storage)
    cancelled = avatar_jobs.cancel_job(storage, "a", job["id"], now=5.0)
    assert cancelled["status"] == "cancelled"


def test_cancel_processing_requests_cancel(storage):
    job = mk(storage)
    avatar_jobs.claim_next(storage, "a", now=10.0)
    c = avatar_jobs.cancel_job(storage, "a", job["id"], now=11.0)
    assert c["status"] == "processing" and c["cancel_requested"] is True
    # The worker observes the request on its next claim/heartbeat path.
    assert avatar_jobs.is_cancel_requested(storage, "a", job["id"]) is True


def test_delete_removes_record_and_video(storage):
    job = mk(storage)
    avatar_jobs.claim_next(storage, "a", now=10.0)
    avatar_jobs.complete_job(storage, "a", job["id"], video_bytes=b"MP4", now=20.0)
    avatar_jobs.delete_job(storage, "a", job["id"])
    assert avatar_jobs.list_jobs(storage, "a") == []
    with pytest.raises(KeyError):
        avatar_jobs.get_video(storage, "a", job["id"])


# --- account isolation ---

def test_jobs_are_account_isolated(storage):
    job = mk(storage, account="a")
    assert avatar_jobs.list_jobs(storage, "b") == []
    with pytest.raises(KeyError):
        avatar_jobs.get_job(storage, "b", job["id"])


def test_claim_is_scoped_to_account(storage):
    mk(storage, account="a")
    assert avatar_jobs.claim_next(storage, "b", now=10.0) is None
