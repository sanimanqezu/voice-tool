"""HMAC-signed session tokens. Stdlib only. Never log the secret or a token."""
import base64
import hashlib
import hmac
import json


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64d(s: str) -> bytes:
    pad = "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode(s + pad)


def _sign(payload_b64: str, secret: str) -> str:
    mac = hmac.new(secret.encode("utf-8"), payload_b64.encode("ascii"), hashlib.sha256)
    return _b64e(mac.digest())


def issue(account_id: str, now: float, secret: str, ttl: float) -> str:
    payload = {"sub": account_id, "exp": now + ttl}
    payload_b64 = _b64e(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    return payload_b64 + "." + _sign(payload_b64, secret)


def verify(token: str, now: float, secret: str) -> str | None:
    """Return the account id if the token is well-formed, authentic and unexpired; else None."""
    if not token or "." not in token:
        return None
    payload_b64, sig = token.split(".", 1)
    expected = _sign(payload_b64, secret)
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        payload = json.loads(_b64d(payload_b64))
    except Exception:
        return None
    exp = payload.get("exp")
    sub = payload.get("sub")
    if not isinstance(sub, str) or not isinstance(exp, (int, float)):
        return None
    if now > exp:
        return None
    return sub
