import pytest

import datasets
from storage import LocalStorage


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
