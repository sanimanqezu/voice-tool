"""Shared-passphrase gate. Never log the passphrase."""
import hmac

from fastapi import Header, HTTPException

from config import Settings, get_settings


def verify_passphrase(provided: str | None, settings: Settings) -> bool:
    if provided is None or not settings.passphrase:
        return False
    return hmac.compare_digest(provided.encode("utf-8"), settings.passphrase.encode("utf-8"))


def require_passphrase(x_voice_passphrase: str | None = Header(default=None)) -> None:
    if not verify_passphrase(x_voice_passphrase, get_settings()):
        raise HTTPException(status_code=401, detail="Invalid passphrase")
