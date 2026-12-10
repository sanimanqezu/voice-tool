import pytest

from config import get_settings

S3 = {
    "STORAGE_BACKEND": "s3",
    "VOICE_PASSPHRASE": "p",
    "AUTH_TOKEN_SECRET": "ts",
    "S3_BUCKET": "b",
    "S3_ENDPOINT": "https://s3.us-west-004.backblazeb2.com",
    "S3_REGION": "us-west-004",
    "S3_ACCESS_KEY_ID": "id",
    "S3_SECRET_ACCESS_KEY": "secret",
}


KEEPALIVE = ["KEEPALIVE_PEERS", "KEEPALIVE_WINDOW", "KEEPALIVE_TZ"]
AUTH = ["AUTH_TOKEN_SECRET", "MAX_ACCOUNTS"]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in [*S3, *KEEPALIVE, *AUTH]:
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


def test_s3_requires_auth_token_secret(monkeypatch):
    for k, v in S3.items():
        if k != "AUTH_TOKEN_SECRET":
            monkeypatch.setenv(k, v)
    with pytest.raises(RuntimeError, match="AUTH_TOKEN_SECRET"):
        get_settings()


def test_local_does_not_require_s3_vars(monkeypatch):
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    assert get_settings().storage_backend == "local"


def test_keepalive_peers_parses_comma_list(monkeypatch):
    monkeypatch.setenv("KEEPALIVE_PEERS", "https://a,https://b")
    assert get_settings().keepalive_peers == ("https://a", "https://b")


def test_keepalive_peers_trims_and_drops_empties(monkeypatch):
    monkeypatch.setenv("KEEPALIVE_PEERS", " https://a , ,https://b, ,")
    assert get_settings().keepalive_peers == ("https://a", "https://b")


@pytest.mark.parametrize("value", [None, "", " , ,"])
def test_keepalive_peers_defaults_to_empty_tuple(monkeypatch, value):
    if value is not None:
        monkeypatch.setenv("KEEPALIVE_PEERS", value)
    assert get_settings().keepalive_peers == ()


def test_keepalive_window_and_tz_default_when_unset():
    s = get_settings()
    assert s.keepalive_window == "09:00-17:00"
    assert s.keepalive_tz == "Africa/Johannesburg"


def test_keepalive_window_and_tz_read_from_env(monkeypatch):
    monkeypatch.setenv("KEEPALIVE_WINDOW", "08:30-18:00")
    monkeypatch.setenv("KEEPALIVE_TZ", "UTC")
    s = get_settings()
    assert s.keepalive_window == "08:30-18:00"
    assert s.keepalive_tz == "UTC"


def test_max_accounts_defaults_to_5():
    assert get_settings().max_accounts == 5


def test_max_accounts_parsed_from_env(monkeypatch):
    monkeypatch.setenv("MAX_ACCOUNTS", "3")
    assert get_settings().max_accounts == 3


def test_auth_token_secret_read_from_env(monkeypatch):
    monkeypatch.setenv("AUTH_TOKEN_SECRET", "xyz")
    assert get_settings().auth_token_secret == "xyz"


def test_auth_token_secret_defaults_to_none():
    assert get_settings().auth_token_secret is None


def test_keepalive_settings_never_raise_and_do_not_need_s3(monkeypatch):
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("KEEPALIVE_PEERS", "not-a-url,,")
    monkeypatch.setenv("KEEPALIVE_WINDOW", "")
    monkeypatch.setenv("KEEPALIVE_TZ", "")
    s = get_settings()
    assert s.keepalive_peers == ("not-a-url",)
    assert s.keepalive_window == "09:00-17:00"
    assert s.keepalive_tz == "Africa/Johannesburg"
