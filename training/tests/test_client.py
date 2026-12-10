"""Tests for backend_client HTTP helpers (no network - http is injected)."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import backend_client  # noqa: E402


def test_fetch_passphrase_uses_token_and_returns_value():
    seen = {}

    def fake_get(url, headers):
        seen["url"] = url
        seen["headers"] = headers
        return {"passphrase": "s3cret  "}

    pw = backend_client.fetch_passphrase("https://api.example.com/", "tok123", http_get=fake_get)
    assert pw == "s3cret"  # stripped
    assert seen["url"] == "https://api.example.com/api/voice/passphrase"
    assert seen["headers"]["Authorization"] == "Bearer tok123"


def test_fetch_passphrase_missing_key_returns_empty():
    pw = backend_client.fetch_passphrase("https://api.example.com", "tok", http_get=lambda u, h: {})
    assert pw == ""
