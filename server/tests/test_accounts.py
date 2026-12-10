import json
from pathlib import Path

import pytest

import accounts
from storage import LocalStorage

INDEX = "accounts/index.json"


@pytest.fixture
def storage(tmp_path):
    return LocalStorage(Path(tmp_path))


def test_create_then_verify_roundtrips(storage):
    acct = accounts.create(storage, "A@Ex.com", "hunter2", "Ada", "123", max_accounts=5, now=1.0)
    assert acct["email"] == "a@ex.com" and acct["name"] == "Ada"
    assert accounts.verify(storage, "a@ex.com", "hunter2")["id"] == acct["id"]


def test_verify_wrong_password_is_none(storage):
    accounts.create(storage, "a@ex.com", "hunter2", "Ada", None, max_accounts=5, now=1.0)
    assert accounts.verify(storage, "a@ex.com", "nope") is None


def test_verify_unknown_email_is_none(storage):
    assert accounts.verify(storage, "ghost@ex.com", "x") is None


def test_duplicate_email_case_insensitive_raises(storage):
    accounts.create(storage, "a@ex.com", "pw", "Ada", None, max_accounts=5, now=1.0)
    with pytest.raises(accounts.EmailTaken):
        accounts.create(storage, "A@EX.COM", "pw2", "Al", None, max_accounts=5, now=2.0)


def test_cap_reached_raises_and_index_unchanged(storage):
    for i in range(2):
        accounts.create(storage, f"u{i}@ex.com", "pw", f"U{i}", None, max_accounts=2, now=float(i))
    before = storage.get(INDEX)
    with pytest.raises(accounts.CapReached):
        accounts.create(storage, "u2@ex.com", "pw", "U2", None, max_accounts=2, now=9.0)
    assert storage.get(INDEX) == before


def test_invalid_input_raises(storage):
    for email, pw, name in [("", "pw", "N"), ("a@ex.com", "", "N"), ("a@ex.com", "pw", "")]:
        with pytest.raises(accounts.InvalidInput):
            accounts.create(storage, email, pw, name, None, max_accounts=5, now=1.0)


def test_stored_record_has_no_plaintext_password(storage):
    accounts.create(storage, "a@ex.com", "s3cr3t-raw", "Ada", None, max_accounts=5, now=1.0)
    raw = storage.get(INDEX)
    assert b"s3cr3t-raw" not in raw


def test_public_strips_secrets(storage):
    acct = accounts.create(storage, "a@ex.com", "pw", "Ada", None, max_accounts=5, now=1.0)
    assert not any(k.startswith("pw_") for k in acct)
    assert "scrypt_n" not in acct
    full = accounts.load(storage)[0]
    assert "pw_hash" in full and "pw_salt" in full  # stored record keeps the secret fields


def test_verify_unknown_email_still_hashes(storage, monkeypatch):
    # Constant-time login: an unknown email must still run scrypt, so timing
    # does not reveal which emails are registered.
    accounts.create(storage, "real@ex.com", "pw", "Real", None, max_accounts=5, now=1.0)
    calls = {"n": 0}
    real = accounts.hashlib.scrypt

    def counting(*a, **k):
        calls["n"] += 1
        return real(*a, **k)

    monkeypatch.setattr(accounts.hashlib, "scrypt", counting)
    assert accounts.verify(storage, "nobody@ex.com", "whatever") is None
    assert calls["n"] >= 1
