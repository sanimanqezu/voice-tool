"""Settings for the local inference service, from environment only.

Never log or print these values: colab_token and passphrase are secrets. The
dataclass hides them from repr so an accidental print cannot leak them.
"""
import os
from dataclasses import dataclass, field


@dataclass(frozen=True)
class LocalSettings:
    # backend + auth (used by register.py)
    backend_url: str | None = None
    colab_token: str | None = field(default=None, repr=False)
    # the shared secret the backend sends as X-Voice-Passphrase on /speak.
    # If unset, register.resolve_passphrase fetches it from the backend.
    passphrase: str | None = field(default=None, repr=False)
    # how the service binds locally (cloudflared points the tunnel here)
    host: str = "127.0.0.1"
    port: int = 9900
    # request + generation limits
    max_chars: int = 1000
    gen_timeout_s: float = 180.0
    # re-register cadence (the backend treats >5 min old as offline)
    heartbeat_s: float = 120.0
    # read-only Backblaze B2 (S3-compatible) for downloading voice weights.
    # Not needed for local zero-shot; required only for fine-tuned weights.
    b2_key_id: str | None = field(default=None, repr=False)
    b2_app_key: str | None = field(default=None, repr=False)
    b2_bucket: str | None = None
    b2_endpoint: str | None = None
    b2_region: str | None = None
    # where downloaded weights are cached on local disk
    cache_root: str = "weights_cache"


def get_settings(env=None) -> LocalSettings:
    env = os.environ if env is None else env
    return LocalSettings(
        backend_url=env.get("VOICE_BACKEND_URL") or None,
        colab_token=env.get("VOICE_COLAB_TOKEN") or None,
        passphrase=env.get("VOICE_PASSPHRASE") or None,
        host=env.get("VOICE_SERVICE_HOST") or "127.0.0.1",
        port=int(env.get("VOICE_SERVICE_PORT") or 9900),
        max_chars=int(env.get("VOICE_MAX_CHARS") or 1000),
        gen_timeout_s=float(env.get("VOICE_GEN_TIMEOUT_S") or 180.0),
        heartbeat_s=float(env.get("VOICE_HEARTBEAT_S") or 120.0),
        b2_key_id=env.get("B2_KEY_ID") or None,
        b2_app_key=env.get("B2_APP_KEY") or None,
        b2_bucket=env.get("B2_BUCKET") or None,
        b2_endpoint=env.get("B2_ENDPOINT") or None,
        b2_region=env.get("B2_REGION") or None,
        cache_root=env.get("VOICE_WEIGHTS_CACHE") or "weights_cache",
    )
