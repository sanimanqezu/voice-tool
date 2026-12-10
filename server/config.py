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
    s3_bucket: str | None = None
    s3_endpoint: str | None = None
    s3_region: str | None = None
    s3_access_key_id: str | None = field(default=None, repr=False)
    s3_secret_access_key: str | None = field(default=None, repr=False)
    cors_origin: str | None = None
    auth_token_secret: str | None = field(default=None, repr=False)
    max_accounts: int = 5
    port: int = 8000
    keepalive_peers: tuple[str, ...] = ()
    keepalive_window: str = "09:00-17:00"
    keepalive_tz: str = "Africa/Johannesburg"


def get_settings() -> Settings:
    env = os.environ
    backend = (env.get("STORAGE_BACKEND") or "local").strip().lower()
    if backend not in ("local", "s3"):
        raise RuntimeError("STORAGE_BACKEND must be 'local' or 's3'")
    passphrase = env.get("VOICE_PASSPHRASE") or None
    if backend == "s3" and not passphrase:
        raise RuntimeError("VOICE_PASSPHRASE must be set when STORAGE_BACKEND=s3")
    if backend == "s3" and not (env.get("AUTH_TOKEN_SECRET") or None):
        raise RuntimeError("AUTH_TOKEN_SECRET must be set when STORAGE_BACKEND=s3")
    if backend == "s3":
        required = {
            "S3_BUCKET": env.get("S3_BUCKET"),
            "S3_ENDPOINT": env.get("S3_ENDPOINT"),
            "S3_REGION": env.get("S3_REGION"),
            "S3_ACCESS_KEY_ID": env.get("S3_ACCESS_KEY_ID"),
            "S3_SECRET_ACCESS_KEY": env.get("S3_SECRET_ACCESS_KEY"),
        }
        missing = [k for k, v in required.items() if not v]
        if missing:
            raise RuntimeError(
                "Missing required env var(s) when STORAGE_BACKEND=s3: " + ", ".join(missing)
            )
    return Settings(
        passphrase=passphrase,
        storage_backend=backend,
        local_storage_root=env.get("LOCAL_STORAGE_ROOT") or "./data",
        s3_bucket=env.get("S3_BUCKET") or None,
        s3_endpoint=env.get("S3_ENDPOINT") or None,
        s3_region=env.get("S3_REGION") or None,
        s3_access_key_id=env.get("S3_ACCESS_KEY_ID") or None,
        s3_secret_access_key=env.get("S3_SECRET_ACCESS_KEY") or None,
        cors_origin=env.get("CORS_ORIGIN") or None,
        auth_token_secret=env.get("AUTH_TOKEN_SECRET") or None,
        max_accounts=int(env.get("MAX_ACCOUNTS") or 5),
        port=int(env.get("PORT") or 8000),
        keepalive_peers=tuple(
            p.strip() for p in (env.get("KEEPALIVE_PEERS") or "").split(",") if p.strip()
        ),
        keepalive_window=env.get("KEEPALIVE_WINDOW") or "09:00-17:00",
        keepalive_tz=env.get("KEEPALIVE_TZ") or "Africa/Johannesburg",
    )


def make_storage(settings: Settings) -> Storage:
    if settings.storage_backend == "s3":
        import boto3  # imported lazily so local mode needs no boto3

        client = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint,
            aws_access_key_id=settings.s3_access_key_id,
            aws_secret_access_key=settings.s3_secret_access_key,
            region_name=settings.s3_region,
        )
        return S3Storage(settings.s3_bucket, client)
    return LocalStorage(Path(settings.local_storage_root))
