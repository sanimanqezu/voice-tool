"""Account store backed by object storage. Passwords hashed with stdlib scrypt.

Never log an account record (it carries the password hash and salt) or a password.
"""
import hashlib
import hmac
import json
import os
import secrets

INDEX_KEY = "accounts/index.json"
_SCRYPT_N = 16384
_SCRYPT_R = 8
_SCRYPT_P = 1
_SALT_BYTES = 16

_SECRET_FIELDS = ("pw_salt", "pw_hash", "scrypt_n", "scrypt_r", "scrypt_p")


class InvalidInput(Exception):
    pass


class EmailTaken(Exception):
    pass


class CapReached(Exception):
    pass


def account_base(account_id: str) -> str:
    """Storage prefix that namespaces everything an account owns."""
    return "accounts/" + account_id + "/"


def _norm_email(email: str) -> str:
    return (email or "").strip().lower()


def _hash(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P
    )


def load(storage) -> list[dict]:
    try:
        raw = storage.get(INDEX_KEY)
    except KeyError:
        return []
    return json.loads(raw).get("accounts", [])


def _save(storage, records: list[dict]) -> None:
    storage.put(INDEX_KEY, json.dumps({"accounts": records}, ensure_ascii=False).encode("utf-8"))


def public(account: dict) -> dict:
    return {k: v for k, v in account.items() if k not in _SECRET_FIELDS}


def create(storage, email: str, password: str, name: str, phone, max_accounts: int, now: float) -> dict:
    email_n = _norm_email(email)
    name = (name or "").strip()
    if not email_n or not password or not name:
        raise InvalidInput("email, password and name are required")
    records = load(storage)
    if any(r["email"] == email_n for r in records):
        raise EmailTaken(email_n)
    if len(records) >= max_accounts:
        raise CapReached()
    salt = os.urandom(_SALT_BYTES)
    record = {
        "id": secrets.token_hex(8),
        "email": email_n,
        "name": name,
        "phone": (phone or "").strip() or None,
        "created_at": now,
        "pw_salt": salt.hex(),
        "pw_hash": _hash(password, salt).hex(),
        "scrypt_n": _SCRYPT_N,
        "scrypt_r": _SCRYPT_R,
        "scrypt_p": _SCRYPT_P,
    }
    records.append(record)
    _save(storage, records)
    return public(record)


def verify(storage, email: str, password: str) -> dict | None:
    email_n = _norm_email(email)
    for r in load(storage):
        if r["email"] == email_n:
            salt = bytes.fromhex(r["pw_salt"])
            calc = hashlib.scrypt(
                password.encode("utf-8"), salt=salt,
                n=r["scrypt_n"], r=r["scrypt_r"], p=r["scrypt_p"],
            )
            if hmac.compare_digest(calc.hex(), r["pw_hash"]):
                return public(r)
            return None
    # Unknown email: still run scrypt against a throwaway salt so login timing
    # does not reveal which emails are registered (user enumeration).
    _hash(password, b"\x00" * _SALT_BYTES)
    return None


def get(storage, account_id: str) -> dict | None:
    for r in load(storage):
        if r["id"] == account_id:
            return public(r)
    return None
