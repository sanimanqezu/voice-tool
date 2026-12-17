import io
import zipfile

import pytest

import datasets
from storage import LocalStorage


def _zip_names(data):
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return zf.namelist()


def _read_in_zip(data, name):
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return zf.read(name)


@pytest.fixture
def storage(tmp_path):
    return LocalStorage(tmp_path)


def raising_delete_for(substr, storage):
    """Return a delete() that fails for keys containing substr, else delegates."""
    real = storage.delete

    def _delete(key):
        if substr in key:
            raise RuntimeError("simulated storage failure")
        return real(key)

    return _delete


def wav(seconds):
    """Deterministic opaque bytes whose content differs by duration (for checksums)."""
    return b"RIFF" + (b"\x01" * int(seconds * 100))


def clean_quality():
    return {"rms": 0.1, "peak": 0.5, "clipped_pct": 0.0, "silence_ratio": 0.1, "too_short": False}


def test_create_then_list_returns_dataset_with_empty_stats(storage):
    d = datasets.create_dataset(storage, "acc1", "My Voice v1", now=1000.0)
    assert d["name"] == "My Voice v1" and d["active"] is True
    got = datasets.list_datasets(storage, "acc1")
    assert [x["id"] for x in got] == [d["id"]]
    assert got[0]["stats"]["segment_count"] == 0


def test_set_active_makes_exactly_one_active(storage):
    a = datasets.create_dataset(storage, "acc1", "A", now=1.0)
    datasets.create_dataset(storage, "acc1", "B", now=2.0)
    datasets.set_active(storage, "acc1", a["id"])
    actives = [x["id"] for x in datasets.list_datasets(storage, "acc1") if x["active"]]
    assert actives == [a["id"]]


def test_get_manifest_missing_raises(storage):
    with pytest.raises(datasets.DatasetNotFound):
        datasets.get_manifest(storage, "acc1", "nope")


def test_get_manifest_corrupt_raises(storage):
    storage.put(datasets.manifest_key("acc1", "d1"), b"{not json")
    with pytest.raises(datasets.ManifestCorrupt):
        datasets.get_manifest(storage, "acc1", "d1")


def test_create_sets_segment_config_and_empty_stats_in_manifest(storage):
    d = datasets.create_dataset(storage, "acc1", "A", now=5.0)
    m = datasets.get_manifest(storage, "acc1", d["id"])
    assert m["segment_config"] == {"min_s": 3.0, "target_s": 8.0, "max_s": 12.0}
    assert m["stats"]["segment_count"] == 0


def test_create_rejects_blank_name(storage):
    with pytest.raises(datasets.InvalidInput):
        datasets.create_dataset(storage, "acc1", "   ", now=1.0)


def test_rename_changes_name_in_list_and_manifest(storage):
    d = datasets.create_dataset(storage, "acc1", "Old", now=1.0)
    datasets.rename_dataset(storage, "acc1", d["id"], "New")
    assert [x["name"] for x in datasets.list_datasets(storage, "acc1")] == ["New"]
    assert datasets.get_manifest(storage, "acc1", d["id"])["name"] == "New"


def test_delete_reports_failures_and_keeps_index_entry(storage, monkeypatch):
    d = datasets.create_dataset(storage, "acc1", "A", now=1.0)
    storage.put(datasets.dataset_prefix("acc1", d["id"]) + "segments/x.wav", b"RIFF")
    monkeypatch.setattr(storage, "delete", raising_delete_for("x.wav", storage))
    report = datasets.delete_dataset(storage, "acc1", d["id"])
    assert report["failed"]
    assert d["id"] in [x["id"] for x in datasets.list_datasets(storage, "acc1")]


def test_delete_clean_removes_index_entry_and_objects(storage):
    d = datasets.create_dataset(storage, "acc1", "A", now=1.0)
    storage.put(datasets.dataset_prefix("acc1", d["id"]) + "segments/x.wav", b"RIFF")
    report = datasets.delete_dataset(storage, "acc1", d["id"])
    assert report["failed"] == [] and report["deleted"] >= 2
    assert datasets.list_datasets(storage, "acc1") == []
    assert storage.list(datasets.dataset_prefix("acc1", d["id"])) == []


# --- Task 2: sessions + segments ---


def test_add_segment_updates_rollup(storage):
    d = datasets.create_dataset(storage, "a", "A", now=1.0)
    s = datasets.create_session(storage, "a", d["id"], "upload", "memo.m4a", now=1.0)
    datasets.add_segment(
        storage, "a", d["id"], wav_bytes=wav(3.0), transcript="hello there",
        transcript_source="typed", duration_s=3.0, quality=clean_quality(),
        session_id=s["id"], idempotency_key="k1", now=2.0,
    )
    m = datasets.get_manifest(storage, "a", d["id"])
    assert m["stats"]["segment_count"] == 1
    assert abs(m["stats"]["total_seconds"] - 3.0) < 1e-6
    assert m["stats"]["usable_seconds"] == pytest.approx(3.0)


def test_same_idempotency_key_same_payload_returns_existing(storage):
    d = datasets.create_dataset(storage, "a", "A", now=1.0)
    s = datasets.create_session(storage, "a", d["id"], "record", None, now=1.0)
    body = dict(
        wav_bytes=wav(3.0), transcript="x", transcript_source="typed",
        duration_s=3.0, quality=clean_quality(), session_id=s["id"],
        idempotency_key="dup", now=2.0,
    )
    first = datasets.add_segment(storage, "a", d["id"], **body)
    second = datasets.add_segment(storage, "a", d["id"], **body)
    assert second["id"] == first["id"] and second["duplicate"] is True
    assert len(datasets.list_segments(storage, "a", d["id"])) == 1


def test_same_key_different_payload_conflicts(storage):
    d = datasets.create_dataset(storage, "a", "A", now=1.0)
    s = datasets.create_session(storage, "a", d["id"], "record", None, now=1.0)
    datasets.add_segment(
        storage, "a", d["id"], wav_bytes=wav(3.0), transcript="x",
        transcript_source="typed", duration_s=3.0, quality=clean_quality(),
        session_id=s["id"], idempotency_key="k", now=2.0,
    )
    with pytest.raises(datasets.IdempotencyConflict):
        datasets.add_segment(
            storage, "a", d["id"], wav_bytes=wav(4.0), transcript="y",
            transcript_source="typed", duration_s=4.0, quality=clean_quality(),
            session_id=s["id"], idempotency_key="k", now=3.0,
        )


def test_update_transcript_marks_reviewed(storage):
    d = datasets.create_dataset(storage, "a", "A", now=1.0)
    s = datasets.create_session(storage, "a", d["id"], "record", None, now=1.0)
    seg = datasets.add_segment(
        storage, "a", d["id"], wav_bytes=wav(3.0), transcript="draft",
        transcript_source="whisper", duration_s=3.0, quality=clean_quality(),
        session_id=s["id"], idempotency_key="k1", now=2.0,
    )
    updated = datasets.update_transcript(storage, "a", d["id"], seg["id"], "corrected text", now=5.0)
    assert updated["reviewed"] is True and updated["transcript_source"] == "typed"
    assert datasets.get_segment(storage, "a", d["id"], seg["id"])["transcript"] == "corrected text"


def test_delete_segment_refreshes_rollup(storage):
    d = datasets.create_dataset(storage, "a", "A", now=1.0)
    s = datasets.create_session(storage, "a", d["id"], "record", None, now=1.0)
    seg = datasets.add_segment(
        storage, "a", d["id"], wav_bytes=wav(3.0), transcript="hi there",
        transcript_source="typed", duration_s=3.0, quality=clean_quality(),
        session_id=s["id"], idempotency_key="k1", now=2.0,
    )
    datasets.delete_segment(storage, "a", d["id"], seg["id"])
    assert datasets.list_segments(storage, "a", d["id"]) == []
    assert datasets.get_manifest(storage, "a", d["id"])["stats"]["segment_count"] == 0
    with pytest.raises(datasets.SegmentNotFound):
        datasets.get_segment_audio(storage, "a", d["id"], seg["id"])


def test_delete_segment_clears_idempotency_so_same_key_recreates(storage):
    # After a segment is deleted, re-uploading with the SAME key + payload must
    # create a real, fetchable segment -- not report duplicate:True at a dead id.
    d = datasets.create_dataset(storage, "a", "A", now=1.0)
    s = datasets.create_session(storage, "a", d["id"], "record", None, now=1.0)
    body = dict(
        wav_bytes=wav(3.0), transcript="hi there", transcript_source="typed",
        duration_s=3.0, quality=clean_quality(), session_id=s["id"],
        idempotency_key="k1", now=2.0,
    )
    first = datasets.add_segment(storage, "a", d["id"], **body)
    datasets.delete_segment(storage, "a", d["id"], first["id"])
    again = datasets.add_segment(storage, "a", d["id"], **body)
    assert again["duplicate"] is False
    assert again["id"] != first["id"]
    assert datasets.get_segment_audio(storage, "a", d["id"], again["id"]) == wav(3.0)
    assert len(datasets.list_segments(storage, "a", d["id"])) == 1


def test_list_datasets_reflects_updated_stats(storage):
    d = datasets.create_dataset(storage, "a", "A", now=1.0)
    s = datasets.create_session(storage, "a", d["id"], "record", None, now=1.0)
    datasets.add_segment(
        storage, "a", d["id"], wav_bytes=wav(3.0), transcript="hi there",
        transcript_source="typed", duration_s=3.0, quality=clean_quality(),
        session_id=s["id"], idempotency_key="k1", now=2.0,
    )
    entry = datasets.list_datasets(storage, "a")[0]
    assert entry["stats"]["segment_count"] == 1


def test_is_usable_rules():
    q = clean_quality()
    assert datasets.is_usable({"transcript": "hi", "duration_s": 5.0, "quality": q}, min_s=3.0, max_s=12.0)
    assert not datasets.is_usable({"transcript": "", "duration_s": 5.0, "quality": q}, min_s=3.0, max_s=12.0)
    assert not datasets.is_usable({"transcript": "hi", "duration_s": 2.0, "quality": q}, min_s=3.0, max_s=12.0)
    clipped = {**q, "clipped_pct": 5.0}
    assert not datasets.is_usable({"transcript": "hi", "duration_s": 5.0, "quality": clipped}, min_s=3.0, max_s=12.0)


def test_put_session_original_stored_under_session(storage):
    d = datasets.create_dataset(storage, "a", "A", now=1.0)
    s = datasets.create_session(storage, "a", d["id"], "upload", "memo.m4a", now=1.0)
    key = datasets.put_session_original(storage, "a", d["id"], s["id"], b"rawbytes", "m4a")
    assert key.endswith("/original.m4a") and storage.get(key) == b"rawbytes"


# --- Task 5: Colab-compatible export ---


def _usable_dataset_with(storage, n=2, extra_untranscribed=False):
    d = datasets.create_dataset(storage, "a", "A", now=1.0)
    s = datasets.create_session(storage, "a", d["id"], "record", None, now=1.0)
    for i in range(n):
        datasets.add_segment(
            storage, "a", d["id"], wav_bytes=wav(3.0 + i), transcript=f"line {i}",
            transcript_source="typed", duration_s=3.0, quality=clean_quality(),
            session_id=s["id"], idempotency_key=f"k{i}", now=2.0 + i,
        )
    if extra_untranscribed:
        datasets.add_segment(
            storage, "a", d["id"], wav_bytes=wav(9.0), transcript="",
            transcript_source="whisper", duration_s=3.0, quality=clean_quality(),
            session_id=s["id"], idempotency_key="k9", now=9.0,
        )
    return d["id"]


def test_export_has_metadata_wavs_and_masters(storage):
    dsid = _usable_dataset_with(storage, n=2, extra_untranscribed=True)
    names = _zip_names(b"".join(datasets.build_export_stream(storage, "a", dsid)))
    assert "dataset/metadata.csv" in names
    assert sum(n.startswith("dataset/wavs/") for n in names) == 2
    assert sum(n.startswith("dataset/masters/") for n in names) == 2


def test_export_metadata_lines_match_masters(storage):
    dsid = _usable_dataset_with(storage, n=2)
    data = b"".join(datasets.build_export_stream(storage, "a", dsid))
    names = _zip_names(data)
    meta = _read_in_zip(data, "dataset/metadata.csv").decode().splitlines()
    assert len(meta) == 2
    for line in meta:
        name = line.split("|")[0].split("/")[-1]
        assert f"dataset/masters/{name}" in names


def test_export_is_deterministic_and_renumbered(storage):
    dsid = _usable_dataset_with(storage, n=2)
    names = sorted(_zip_names(b"".join(datasets.build_export_stream(storage, "a", dsid))))
    assert "dataset/wavs/clip_0001.wav" in names and "dataset/wavs/clip_0002.wav" in names
