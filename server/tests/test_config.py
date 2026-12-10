import pytest

from config import get_settings

S3 = {
    "STORAGE_BACKEND": "s3",
    "VOICE_PASSPHRASE": "p",
    "S3_BUCKET": "b",
    "S3_ENDPOINT": "https://s3.us-west-004.backblazeb2.com",
    "S3_REGION": "us-west-004",
    "S3_ACCESS_KEY_ID": "id",
    "S3_SECRET_ACCESS_KEY": "secret",
}


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in S3:
        monkeypatch.delenv(k, raising=False)


def test_s3_with_all_vars_builds(monkeypatch):
    for k, v in S3.items():
        monkeypatch.setenv(k, v)
    s = get_settings()
    assert s.storage_backend == "s3" and s.s3_bucket == "b"
    assert s.s3_region == "us-west-004"


@pytest.mark.parametrize(
    "missing",
    ["S3_BUCKET", "S3_ENDPOINT", "S3_REGION", "S3_ACCESS_KEY_ID", "S3_SECRET_ACCESS_KEY"],
)
def test_s3_missing_var_raises_naming_it(monkeypatch, missing):
    for k, v in S3.items():
        if k != missing:
            monkeypatch.setenv(k, v)
    with pytest.raises(RuntimeError, match=missing):
        get_settings()


def test_local_does_not_require_s3_vars(monkeypatch):
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    assert get_settings().storage_backend == "local"
