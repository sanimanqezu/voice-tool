import pytest

from storage import LocalStorage


def test_put_then_get_roundtrips(tmp_path):
    s = LocalStorage(tmp_path)
    s.put("a/b/c.bin", b"hello")
    assert s.get("a/b/c.bin") == b"hello"


def test_exists_true_after_put_false_before(tmp_path):
    s = LocalStorage(tmp_path)
    assert not s.exists("k.txt")
    s.put("k.txt", b"x")
    assert s.exists("k.txt")


def test_list_returns_keys_under_prefix_only(tmp_path):
    s = LocalStorage(tmp_path)
    s.put("rec/1/a.wav", b"1")
    s.put("rec/2/b.wav", b"2")
    s.put("other/c.wav", b"3")
    assert sorted(s.list("rec/")) == ["rec/1/a.wav", "rec/2/b.wav"]
    assert s.list("nothing/") == []


def test_delete_removes_key(tmp_path):
    s = LocalStorage(tmp_path)
    s.put("k", b"x")
    s.delete("k")
    assert not s.exists("k")


def test_get_missing_raises_keyerror(tmp_path):
    with pytest.raises(KeyError):
        LocalStorage(tmp_path).get("missing")
