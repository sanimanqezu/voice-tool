import pytest

from config import get_settings

R2 = {
    "STORAGE_BACKEND": "r2",
    "VOICE_PASSPHRASE": "p",
    "R2_BUCKET": "b",
    "R2_ENDPOINT": "https://x.r2.cloudflarestorage.com",
    "R2_ACCESS_KEY_ID": "id",
    "R2_SECRET_ACCESS_KEY": "secret",
}
ALL = list(R2) + ["R2_ACCOUNT_ID"]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in ALL:
        monkeypatch.delenv(k, raising=False)


def test_r2_with_all_vars_builds(monkeypatch):
    for k, v in R2.items():
        monkeypatch.setenv(k, v)
    s = get_settings()
    assert s.storage_backend == "r2" and s.r2_bucket == "b"


@pytest.mark.parametrize(
    "missing", ["R2_BUCKET", "R2_ENDPOINT", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY"]
)
def test_r2_missing_var_raises_naming_it(monkeypatch, missing):
    for k, v in R2.items():
        if k != missing:
            monkeypatch.setenv(k, v)
    with pytest.raises(RuntimeError, match=missing):
        get_settings()


def test_local_does_not_require_r2_vars(monkeypatch):
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    assert get_settings().storage_backend == "local"
