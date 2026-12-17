import io

import numpy as np
import pytest
import soundfile

import accounts
import dataset
import datasets
import migrate
from storage import LocalStorage


@pytest.fixture
def storage(tmp_path):
    return LocalStorage(tmp_path)


def real_wav(seconds, rate):
    buf = io.BytesIO()
    soundfile.write(buf, np.zeros(int(rate * seconds), dtype=np.int16), rate, subtype="PCM_16", format="WAV")
    return buf.getvalue()


def seed_legacy_clips(storage, account_id, n):
    prefix = accounts.account_base(account_id) + "dataset/"
    for i in range(n):
        dataset.save_clip(storage, f"prompt {i}", real_wav(2.0, 24000), real_wav(2.0, 48000), None, prefix=prefix)


def count_all_segments(storage, account_id):
    return sum(
        len(datasets.list_segments(storage, account_id, d["id"]))
        for d in datasets.list_datasets(storage, account_id)
    )


def test_migrate_copies_without_touching_old_tree(storage):
    seed_legacy_clips(storage, "a", n=2)
    before = set(storage.list(accounts.account_base("a") + "dataset/"))
    report = migrate.migrate_legacy(storage, "a", now=1.0)
    assert report["status"] == "completed" and report["imported"] == 2
    assert set(storage.list(accounts.account_base("a") + "dataset/")) == before


def test_migrate_creates_imported_dataset_with_prompt_transcripts(storage):
    seed_legacy_clips(storage, "a", n=1)
    migrate.migrate_legacy(storage, "a", now=1.0)
    ds = datasets.list_datasets(storage, "a")
    assert [d["name"] for d in ds] == ["Imported voice"]
    seg = datasets.list_segments(storage, "a", ds[0]["id"])[0]
    assert seg["transcript"] == "prompt 0" and seg["transcript_source"] == "prompt" and seg["reviewed"] is False


def test_migrate_is_idempotent(storage):
    seed_legacy_clips(storage, "a", n=2)
    migrate.migrate_legacy(storage, "a", now=1.0)
    ds = datasets.list_datasets(storage, "a")
    segs_before = count_all_segments(storage, "a")
    migrate.migrate_legacy(storage, "a", now=2.0)
    assert datasets.list_datasets(storage, "a") == ds
    assert count_all_segments(storage, "a") == segs_before


def _fail_after_n_segment_writes(monkeypatch, storage, n):
    real = storage.put
    state = {"count": 0}

    def _put(key, data):
        if "/segments/" in key and key.endswith(".wav"):
            state["count"] += 1
            if state["count"] > n:
                raise RuntimeError("disk full")
        return real(key, data)

    monkeypatch.setattr(storage, "put", _put)


def test_migrate_resumes_after_interruption(storage, monkeypatch):
    seed_legacy_clips(storage, "a", n=3)
    _fail_after_n_segment_writes(monkeypatch, storage, n=1)
    with pytest.raises(Exception):
        migrate.migrate_legacy(storage, "a", now=1.0)
    monkeypatch.undo()
    report = migrate.migrate_legacy(storage, "a", now=2.0)
    assert report["status"] == "completed" and report["imported"] == 3
    assert count_all_segments(storage, "a") == 3  # no duplicates
