"""Uploaded driving audio for avatar jobs.

When the user drives an avatar with an existing speech generation, the job
references it by generation id and nothing is stored here. This module only
holds audio the user *uploads* directly (the "upload" audio source), under
``accounts/<id>/avatars/uploads/``. No index is needed - an upload is reached
only through the job that references it.
"""
import secrets

from accounts import account_base


def _upload_key(account_id: str, audio_id: str) -> str:
    return account_base(account_id) + "avatars/uploads/" + audio_id + ".wav"


def save_upload(storage, account_id: str, data: bytes, now: float) -> str:
    audio_id = secrets.token_hex(8)
    storage.put(_upload_key(account_id, audio_id), data)
    return audio_id


def get_upload(storage, account_id: str, audio_id: str) -> bytes:
    return storage.get(_upload_key(account_id, audio_id))  # KeyError if missing
