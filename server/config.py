"""Settings loaded from environment, plus the storage factory.

Never log or print values from Settings: they include secrets.
"""
import os
from dataclasses import dataclass, field
from pathlib import Path

from storage import LocalStorage, S3Storage, Storage


@dataclass(frozen=True)
class Settings:
    passphrase: str | None = field(default=None, repr=False)
    storage_backend: str = "local"
    local_storage_root: str = "./data"
    r2_account_id: str | None = None
    r2_access_key_id: str | None = field(default=None, repr=False)
    r2_secret_access_key: str | None = field(default=None, repr=False)
    r2_bucket: str | None = None
    r2_endpoint: str | None = None
    cors_origin: str | None = None
    port: int = 8000


def get_settings() -> Settings:
    env = os.environ
    backend = (env.get("STORAGE_BACKEND") or "local").strip().lower()
    if backend not in ("local", "r2"):
        raise RuntimeError("STORAGE_BACKEND must be 'local' or 'r2'")
    passphrase = env.get("VOICE_PASSPHRASE") or None
    if backend == "r2" and not passphrase:
        raise RuntimeError("VOICE_PASSPHRASE must be set when STORAGE_BACKEND=r2")
    if backend == "r2":
        required = {
            "R2_BUCKET": env.get("R2_BUCKET"),
            "R2_ENDPOINT": env.get("R2_ENDPOINT"),
            "R2_ACCESS_KEY_ID": env.get("R2_ACCESS_KEY_ID"),
            "R2_SECRET_ACCESS_KEY": env.get("R2_SECRET_ACCESS_KEY"),
        }
        missing = [k for k, v in required.items() if not v]
        if missing:
            raise RuntimeError(
                "Missing required env var(s) when STORAGE_BACKEND=r2: " + ", ".join(missing)
            )
    return Settings(
        passphrase=passphrase,
        storage_backend=backend,
        local_storage_root=env.get("LOCAL_STORAGE_ROOT") or "./data",
        r2_account_id=env.get("R2_ACCOUNT_ID") or None,
        r2_access_key_id=env.get("R2_ACCESS_KEY_ID") or None,
        r2_secret_access_key=env.get("R2_SECRET_ACCESS_KEY") or None,
        r2_bucket=env.get("R2_BUCKET") or None,
        r2_endpoint=env.get("R2_ENDPOINT") or None,
        cors_origin=env.get("CORS_ORIGIN") or None,
        port=int(env.get("PORT") or 8000),
    )


def make_storage(settings: Settings) -> Storage:
    if settings.storage_backend == "r2":
        import boto3  # imported lazily so local mode needs no boto3

        client = boto3.client(
            "s3",
            endpoint_url=settings.r2_endpoint,
            aws_access_key_id=settings.r2_access_key_id,
            aws_secret_access_key=settings.r2_secret_access_key,
            region_name="auto",
        )
        return S3Storage(settings.r2_bucket, client)
    return LocalStorage(Path(settings.local_storage_root))
