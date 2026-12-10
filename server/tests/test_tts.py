import json
import threading

import pytest

import tts
from storage import LocalStorage

VERSION = "v1"
MODEL_KEY = f"training/models/{VERSION}/model.onnx"
CONFIG_KEY = MODEL_KEY + ".json"


class CountingStorage(LocalStorage):
    def __init__(self, root):
        super().__init__(root)
        self.downloads = []

    def download_file(self, key, dest_path):
        self.downloads.append(key)
        super().download_file(key, dest_path)


def publish(storage, version=VERSION):
    mk = f"training/models/{version}/model.onnx"
    storage.put(mk, b"onnx")
    storage.put(mk + ".json", b"{}")
    storage.put(
        tts.CURRENT_KEY,
        json.dumps({"version": version, "model": mk, "config": mk + ".json"}).encode(),
    )


@pytest.fixture
def storage(tmp_path):
    return CountingStorage(tmp_path / "store")


@pytest.fixture(autouse=True)
def cache_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(tts, "CACHE_ROOT", tmp_path / "cache")


def test_voice_ready_false_without_pointer(storage):
    assert tts.voice_ready(storage) is False


def test_voice_ready_false_when_model_missing(storage):
    storage.put(
        tts.CURRENT_KEY,
        json.dumps({"version": "v1", "model": MODEL_KEY, "config": CONFIG_KEY}).encode(),
    )
    assert tts.voice_ready(storage) is False


def test_voice_ready_false_on_garbage_pointer(storage):
    storage.put(tts.CURRENT_KEY, b"not json")
    assert tts.voice_ready(storage) is False


def test_voice_ready_true(storage):
    publish(storage)
    assert tts.voice_ready(storage) is True


def test_empty_text_is_text_error(storage):
    publish(storage)
    with pytest.raises(tts.TextError):
        tts.synthesize(storage, "   ", engine=lambda *a: b"x")


def test_oversized_text_is_text_error(storage):
    publish(storage)
    with pytest.raises(tts.TextError):
        tts.synthesize(storage, "a" * 601, engine=lambda *a: b"x")


def test_not_ready(storage):
    with pytest.raises(tts.NotReady):
        tts.synthesize(storage, "hello", engine=lambda *a: b"x")


def test_happy_path_downloads_once(storage):
    publish(storage)
    seen = []

    def engine(text, model_path, config_path):
        seen.append((text, model_path, config_path))
        return b"RIFFwav"

    assert tts.synthesize(storage, " hello ", engine=engine) == b"RIFFwav"
    assert tts.synthesize(storage, "again", engine=engine) == b"RIFFwav"
    assert sorted(storage.downloads) == sorted([MODEL_KEY, CONFIG_KEY])
    assert seen[0][0] == "hello"
    assert seen[0][1] == seen[1][1]


def test_busy_when_lock_held(storage):
    publish(storage)
    entered, release = threading.Event(), threading.Event()

    def blocking(text, m, c):
        entered.set()
        release.wait(5)
        return b"w"

    t = threading.Thread(target=tts.synthesize, args=(storage, "one"), kwargs={"engine": blocking})
    t.start()
    try:
        assert entered.wait(5)
        with pytest.raises(tts.Busy):
            tts.synthesize(storage, "two", engine=lambda *a: b"x")
    finally:
        release.set()
        t.join()
    assert tts.synthesize(storage, "three", engine=lambda *a: b"ok") == b"ok"
