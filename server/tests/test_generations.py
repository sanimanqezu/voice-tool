import pytest

import generations
from storage import LocalStorage


@pytest.fixture
def storage(tmp_path):
    return LocalStorage(tmp_path)


def wav(seconds):
    return b"RIFF" + b"\x00" * int(seconds * 100)


class FailingStorage:
    def put(self, key, data):
        raise RuntimeError("boom")

    def get(self, key):
        raise KeyError(key)

    def exists(self, key):
        return False

    def list(self, prefix):
        return []

    def delete(self, key):
        pass

    def download_file(self, key, dest_path):
        raise KeyError(key)


@pytest.fixture
def failing_storage():
    return FailingStorage()


def test_save_and_list_generation(storage):
    rec = generations.save_generation(storage, "a", text="hi", wav_bytes=wav(1.0), now=1.0)
    assert rec and generations.list_generations(storage, "a")[0]["id"] == rec["id"]


def test_save_generation_prunes_to_cap(storage):
    for i in range(55):
        generations.save_generation(storage, "a", text=str(i), wav_bytes=wav(0.5), now=float(i), max_keep=50)
    assert len(generations.list_generations(storage, "a")) == 50


def test_save_generation_returns_none_on_storage_error(failing_storage):
    assert generations.save_generation(failing_storage, "a", text="x", wav_bytes=wav(1.0), now=1.0) is None


def test_get_and_delete_generation(storage):
    rec = generations.save_generation(storage, "a", text="hi", wav_bytes=wav(1.0), now=1.0)
    assert generations.get_generation_audio(storage, "a", rec["id"]) == wav(1.0)
    generations.delete_generation(storage, "a", rec["id"])
    assert generations.list_generations(storage, "a") == []
    with pytest.raises(KeyError):
        generations.get_generation_audio(storage, "a", rec["id"])
