import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from auth import require_passphrase, verify_passphrase
from config import get_settings, make_storage
from storage import LocalStorage

ENV = ["VOICE_PASSPHRASE", "STORAGE_BACKEND", "LOCAL_STORAGE_ROOT",
       "S3_ACCESS_KEY_ID", "S3_SECRET_ACCESS_KEY", "S3_BUCKET", "S3_ENDPOINT", "S3_REGION",
       "CORS_ORIGIN", "PORT"]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in ENV:
        monkeypatch.delenv(k, raising=False)


def test_verify_true_on_exact_match(monkeypatch):
    monkeypatch.setenv("VOICE_PASSPHRASE", "s3cret")
    assert verify_passphrase("s3cret", get_settings()) is True


def test_verify_false_on_wrong_or_none(monkeypatch):
    monkeypatch.setenv("VOICE_PASSPHRASE", "s3cret")
    s = get_settings()
    assert verify_passphrase("nope", s) is False
    assert verify_passphrase("", s) is False
    assert verify_passphrase(None, s) is False


def test_make_storage_returns_local_by_default(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCAL_STORAGE_ROOT", str(tmp_path))
    s = get_settings()
    assert s.storage_backend == "local"
    assert s.port == 8000
    assert isinstance(make_storage(s), LocalStorage)


def test_settings_s3_mode_requires_passphrase(monkeypatch):
    monkeypatch.setenv("STORAGE_BACKEND", "s3")
    with pytest.raises(RuntimeError):
        get_settings()


def test_make_storage_s3_builds_s3(monkeypatch):
    from storage import S3Storage
    monkeypatch.setenv("STORAGE_BACKEND", "s3")
    monkeypatch.setenv("VOICE_PASSPHRASE", "p")
    monkeypatch.setenv("AUTH_TOKEN_SECRET", "ts")
    monkeypatch.setenv("S3_BUCKET", "b")
    monkeypatch.setenv("S3_ENDPOINT", "https://s3.us-west-004.backblazeb2.com")
    monkeypatch.setenv("S3_REGION", "us-west-004")
    monkeypatch.setenv("S3_ACCESS_KEY_ID", "k")
    monkeypatch.setenv("S3_SECRET_ACCESS_KEY", "v")
    assert isinstance(make_storage(get_settings()), S3Storage)


def _client(monkeypatch):
    monkeypatch.setenv("VOICE_PASSPHRASE", "s3cret")
    app = FastAPI()

    @app.get("/x", dependencies=[Depends(require_passphrase)])
    def x():
        return {"ok": True}

    return TestClient(app)


def test_require_passphrase_401_without_or_wrong_header(monkeypatch):
    c = _client(monkeypatch)
    assert c.get("/x").status_code == 401
    assert c.get("/x", headers={"X-Voice-Passphrase": "bad"}).status_code == 401


def test_require_passphrase_passes_with_correct_header(monkeypatch):
    c = _client(monkeypatch)
    assert c.get("/x", headers={"X-Voice-Passphrase": "s3cret"}).status_code == 200
