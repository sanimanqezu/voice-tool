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


def test_download_file_writes_bytes(tmp_path):
    s = LocalStorage(tmp_path / "root")
    s.put("a/b.bin", b"payload")
    dest = tmp_path / "out" / "b.bin"
    s.download_file("a/b.bin", str(dest))
    assert dest.read_bytes() == b"payload"


def test_download_file_missing_raises_keyerror(tmp_path):
    with pytest.raises(KeyError):
        LocalStorage(tmp_path / "root").download_file("missing", str(tmp_path / "x"))


def test_s3_download_file_delegates():
    from unittest.mock import MagicMock
    from storage import S3Storage
    client = MagicMock()
    S3Storage("bkt", client).download_file("k", "/tmp/x")
    client.download_file.assert_called_once_with("bkt", "k", "/tmp/x")


def test_s3_download_file_missing_raises_keyerror():
    from unittest.mock import MagicMock
    from storage import S3Storage

    class FakeClientError(Exception):
        def __init__(self, code):
            self.response = {"Error": {"Code": code}}

    client = MagicMock()
    client.exceptions.ClientError = FakeClientError
    client.download_file.side_effect = FakeClientError("404")
    with pytest.raises(KeyError):
        S3Storage("bkt", client).download_file("k", "/tmp/x")


def test_get_missing_raises_keyerror(tmp_path):
    with pytest.raises(KeyError):
        LocalStorage(tmp_path).get("missing")
