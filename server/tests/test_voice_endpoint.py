import pytest

import voice_endpoint
from storage import LocalStorage


@pytest.fixture
def storage(tmp_path):
    return LocalStorage(str(tmp_path / "store"))


def test_register_then_read_roundtrips(storage):
    voice_endpoint.register(storage, "https://abc.trycloudflare.com", 1000.0)
    assert voice_endpoint.read(storage) == {"url": "https://abc.trycloudflare.com", "ts": 1000.0}


def test_read_missing_is_none(storage):
    assert voice_endpoint.read(storage) is None


def test_is_fresh_within_and_past_ttl():
    rec = {"url": "https://abc.trycloudflare.com", "ts": 1000.0}
    assert voice_endpoint.is_fresh(rec, 1000.0) is True
    assert voice_endpoint.is_fresh(rec, 1299.0) is True
    assert voice_endpoint.is_fresh(rec, 1301.0) is False
    assert voice_endpoint.is_fresh(None, 1000.0) is False


def test_live_url_none_when_stale(storage):
    voice_endpoint.register(storage, "https://abc.trycloudflare.com", 1000.0)
    assert voice_endpoint.live_url(storage, 1100.0) == "https://abc.trycloudflare.com"
    assert voice_endpoint.live_url(storage, 1400.0) is None


def test_prefix_isolates_endpoint(storage):
    voice_endpoint.register(storage, "https://a.trycloudflare.com", 1000.0, prefix="accounts/a/")
    assert voice_endpoint.live_url(storage, 1100.0, prefix="accounts/a/") == "https://a.trycloudflare.com"
    assert voice_endpoint.live_url(storage, 1100.0, prefix="accounts/b/") is None
    assert voice_endpoint.live_url(storage, 1100.0) is None  # global untouched
