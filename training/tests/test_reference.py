import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parents[1]))
import backend_client  # noqa: E402


def reader_from(table):
    """table: {clip_name: (samples, rate)} -> a read_audio(name) callable."""
    return lambda name: table[name]


def test_long_passage_trimmed_to_ref_seconds():
    sr = 1000
    audio = np.ones(30 * sr, dtype=np.float32)  # 30s single passage
    text = " ".join(f"w{i}" for i in range(30))  # 30 words
    pairs = [("clip_0001.wav", text)]
    ref, rate, ref_text = backend_client.build_reference(
        pairs, reader_from({"clip_0001.wav": (audio, sr)}), ref_seconds=15.0
    )
    assert rate == sr
    assert len(ref) == 15 * sr  # trimmed to 15s
    # transcript cut proportionally (~half the words), never the whole passage
    assert 0 < len(ref_text.split()) < 30
    assert ref_text.split() == text.split()[: len(ref_text.split())]  # a prefix


def test_short_clip_kept_whole():
    sr = 1000
    audio = np.ones(5 * sr, dtype=np.float32)  # 5s < 15s floor
    pairs = [("c.wav", "hello there friend")]
    ref, rate, ref_text = backend_client.build_reference(
        pairs, reader_from({"c.wav": (audio, sr)}), ref_seconds=15.0
    )
    assert len(ref) == 5 * sr
    assert ref_text == "hello there friend"


def test_multiple_clips_concatenated_in_order():
    sr = 1000
    a = np.full(2 * sr, 0.1, dtype=np.float32)
    b = np.full(3 * sr, 0.2, dtype=np.float32)
    pairs = [("a.wav", "first part"), ("b.wav", "second part")]
    ref, rate, ref_text = backend_client.build_reference(
        pairs, reader_from({"a.wav": (a, sr), "b.wav": (b, sr)}), ref_seconds=15.0
    )
    assert len(ref) == 5 * sr  # 2s + 3s, both under the floor
    assert ref_text == "first part second part"
    assert ref[0] == np.float32(0.1) and ref[-1] == np.float32(0.2)  # order preserved


def test_empty_pairs_raises():
    try:
        backend_client.build_reference([], reader_from({}))
    except ValueError:
        return
    raise AssertionError("expected ValueError on empty pairs")


def test_sample_rate_mismatch_raises():
    a = np.ones(1000, dtype=np.float32)
    b = np.ones(2000, dtype=np.float32)
    pairs = [("a.wav", "x"), ("b.wav", "y")]
    try:
        backend_client.build_reference(pairs, reader_from({"a.wav": (a, 1000), "b.wav": (b, 2000)}))
    except RuntimeError:
        return
    raise AssertionError("expected RuntimeError on sample-rate mismatch")
