import inspect
import io
import json
import zipfile

import pytest

from dataset import (
    build_zip_stream,
    load_progress,
    resume_index,
    save_clip,
)
from storage import LocalStorage


@pytest.fixture
def s(tmp_path):
    return LocalStorage(tmp_path)


def metadata_text(s):
    return s.get("dataset/metadata.csv").decode("utf-8")


def test_save_clip_writes_wav_master_and_metadata_line(s):
    rec = save_clip(s, "the cat sat", b"train", b"master", None)
    assert rec.clip_id == 1
    assert rec.wav_path == "wavs/clip_0001.wav"
    assert s.get("dataset/wavs/clip_0001.wav") == b"train"
    assert s.get("dataset/masters/clip_0001.wav") == b"master"
    assert s.exists("dataset/progress.json")


def test_metadata_line_format_is_pipe_path_transcript(s):
    save_clip(s, "the cat sat", b"a", b"b", None)
    save_clip(s, "dogs bark", b"a", b"b", "clipping")
    assert metadata_text(s) == "wavs/clip_0001.wav|the cat sat\nwavs/clip_0002.wav|dogs bark\n"


def test_rerecord_same_prompt_reuses_id_and_rewrites_one_line(s):
    r1 = save_clip(s, "the cat sat", b"wav_a", b"m_a", None)
    r2 = save_clip(s, "the cat sat", b"wav_b", b"m_b", "quiet")
    assert r1.clip_id == r2.clip_id
    text = metadata_text(s)
    assert text.count("the cat sat") == 1
    assert len(text.splitlines()) == 1
    assert s.get("dataset/wavs/clip_0001.wav") == b"wav_b"
    assert s.get("dataset/masters/clip_0001.wav") == b"m_b"
    assert load_progress(s)["the cat sat"]["warned"] == "quiet"
    assert len(s.list("dataset/wavs/")) == 1


def test_progress_json_shape_and_next_id(s):
    save_clip(s, "a", b"x", b"y", None)
    save_clip(s, "b", b"x", b"y", "w")
    raw = json.loads(s.get("dataset/progress.json"))
    assert raw["next_id"] == 3
    assert raw["clips"]["b"] == {"clip_id": 2, "warned": "w"}


def test_keys_never_derive_from_prompt_text(s):
    save_clip(s, "../../evil\n|x", b"x", b"y", None)
    assert all(k.startswith("dataset/") and ".." not in k for k in s.list(""))
    assert metadata_text(s).count("\n") == 1  # newline in transcript can't split a line


def test_resume_index_skips_recorded_by_text_after_insert(s):
    prompts = ["one", "two", "three"]
    save_clip(s, "two", b"x", b"y", None)
    assert resume_index(prompts, load_progress(s)) == 0
    save_clip(s, "one", b"x", b"y", None)
    assert resume_index(prompts, load_progress(s)) == 2
    # prepend a new, unrecorded line: resume must land on it, not mis-pair by index
    edited = ["zero"] + prompts
    assert resume_index(edited, load_progress(s)) == 0
    save_clip(s, "zero", b"x", b"y", None)
    assert resume_index(edited, load_progress(s)) == 3  # "three" is first unrecorded


def test_resume_index_is_total_when_all_recorded(s):
    prompts = ["a", "b"]
    for p in prompts:
        save_clip(s, p, b"x", b"y", None)
    assert resume_index(prompts, load_progress(s)) == 2


def test_load_progress_empty_storage(s):
    assert load_progress(s) == {}
    assert resume_index(["a"], {}) == 0


def test_zip_stream_reproduces_tree_and_is_lazy_generator(s):
    save_clip(s, "one", b"t1", b"m1", None)
    save_clip(s, "two", b"t2", b"m2", None)
    stream = build_zip_stream(s)
    assert inspect.isgenerator(stream)
    data = b"".join(stream)
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        assert zf.testzip() is None
        assert sorted(zf.namelist()) == sorted(s.list("dataset/"))
        assert zf.read("dataset/wavs/clip_0001.wav") == b"t1"
        assert zf.read("dataset/masters/clip_0002.wav") == b"m2"
        assert zf.read("dataset/metadata.csv") == s.get("dataset/metadata.csv")


def test_zip_stream_reads_one_object_at_a_time(s):
    for i in range(3):
        save_clip(s, f"p{i}", b"x" * 10, b"y" * 10, None)
    reads = []
    real_get = s.get
    s.get = lambda k: (reads.append(k), real_get(k))[1]
    stream = build_zip_stream(s)
    next(stream)
    assert len(reads) <= 1
    list(stream)
    assert len(reads) == len(s.list("dataset/"))


def test_zip_stream_of_empty_dataset_is_valid_zip(s):
    data = b"".join(build_zip_stream(s))
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        assert zf.namelist() == []


@pytest.mark.parametrize("payload", [b"{not json", b"{}", b'{"next_id": 3}', b"[1, 2]", b"\xff\xfe"])
def test_corrupt_progress_loads_as_empty(s, payload):
    s.put("dataset/progress.json", payload)
    assert load_progress(s) == {}


def test_prefix_isolates_datasets(s):
    import io
    import zipfile
    save_clip(s, "shared text", b"A", b"mA", None, prefix="accounts/a/dataset/")
    save_clip(s, "shared text", b"B", b"mB", None, prefix="accounts/b/dataset/")
    assert load_progress(s, prefix="accounts/a/dataset/")["shared text"]["clip_id"] == 1
    assert load_progress(s, prefix="accounts/b/dataset/")["shared text"]["clip_id"] == 1
    za = b"".join(build_zip_stream(s, prefix="accounts/a/dataset/"))
    with zipfile.ZipFile(io.BytesIO(za)) as zf:
        names = zf.namelist()
        # Account base is stripped: the zip is rooted at dataset/ so the Colab
        # notebook finds dataset/metadata.csv, and the account id never leaks.
        assert names and all(n.startswith("dataset/") for n in names)
        assert not any("accounts/" in n for n in names)
        assert zf.read("dataset/metadata.csv") == s.get("accounts/a/dataset/metadata.csv")
        wav = [n for n in names if n.endswith("clip_0001.wav") and "wavs" in n][0]
        assert zf.read(wav) == b"A"
    assert load_progress(s) == {}  # global default untouched
