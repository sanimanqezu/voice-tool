import json

import pytest

import training_status
from storage import LocalStorage


@pytest.fixture
def st(tmp_path):
    return LocalStorage(tmp_path)


def put(st, obj):
    st.put(training_status.STATUS_KEY, json.dumps(obj).encode())


def test_key():
    assert training_status.STATUS_KEY == "training/status.json"


def test_absent_is_idle(st):
    assert training_status.read_status(st) == {"status": "idle"}


@pytest.mark.parametrize("raw", [b"{not json", b"\xff\xfe", b"[1,2]", b"null"])
def test_corrupt_is_idle(st, raw):
    st.put(training_status.STATUS_KEY, raw)
    assert training_status.read_status(st) == {"status": "idle"}


def test_fresh_training_passes(st):
    d = {"status": "training", "updated_at": 1000.0, "step": 3}
    put(st, d)
    assert training_status.read_status(st, now=1100.0) == d


def test_old_training_is_stalled(st):
    put(st, {"status": "training", "updated_at": 1000.0, "step": 3})
    r = training_status.read_status(st, now=1000.0 + 660)
    assert r["status"] == "stalled" and r["step"] == 3


def test_training_without_updated_at_does_not_raise(st):
    put(st, {"status": "training"})
    assert training_status.read_status(st, now=5.0)["status"] in ("training", "stalled")


def test_done_unchanged(st):
    d = {"status": "done", "updated_at": 1.0}
    put(st, d)
    assert training_status.read_status(st, now=99999.0) == d
