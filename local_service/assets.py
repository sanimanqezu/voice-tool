"""Resolve a voice to local asset files, lazily downloaded from B2 and cached.

Same voice today (zero-shot from a reference clip) and tomorrow (fine-tuned GPT
+ SoVITS weights) through one interface - the inference wrapper just reads
whatever VoiceAssets carries. Enforces per-account access control: a request can
only reach assets under its own `accounts/<id>/voices/<voice>/` prefix, and the
identifiers are validated so nothing can traverse out of it.
"""
import re
from dataclasses import dataclass
from pathlib import Path

from b2 import download_cached

# Conventional object names within a voice's prefix.
GPT_NAME = "gpt.ckpt"
SOVITS_NAME = "sovits.pth"
REF_WAV = "reference.wav"
REF_TXT = "reference.txt"

_SAFE = re.compile(r"^[A-Za-z0-9_-]+$")


class AccessError(Exception):
    """Invalid or out-of-scope account/voice identifier."""


class AssetError(Exception):
    """No usable assets found for the voice."""


@dataclass(frozen=True)
class VoiceAssets:
    mode: str  # "zero-shot" | "fine-tuned"
    reference_wav: Path | None = None
    reference_text: str | None = None
    gpt_weights: Path | None = None
    sovits_weights: Path | None = None


def voice_prefix(account_id: str, voice: str) -> str:
    """Safe B2 prefix for a voice. Rejects anything that could escape the
    account's namespace (slashes, '..', empties)."""
    if not (isinstance(account_id, str) and _SAFE.match(account_id)):
        raise AccessError(f"invalid account id: {account_id!r}")
    if not (isinstance(voice, str) and _SAFE.match(voice)):
        raise AccessError(f"invalid voice id: {voice!r}")
    return f"accounts/{account_id}/voices/{voice}/"


class AssetResolver:
    def __init__(self, cache_root, downloader, lister):
        self._cache_root = Path(cache_root)
        self._downloader = downloader
        self._lister = lister
        self._resolved = {}

    def resolve(self, account_id: str, voice: str, force: bool = False) -> VoiceAssets:
        cache_key = (account_id, voice)
        if not force and cache_key in self._resolved:
            return self._resolved[cache_key]

        prefix = voice_prefix(account_id, voice)  # raises AccessError if unsafe
        by_name = {k.rsplit("/", 1)[-1]: k for k in self._lister(prefix)}
        dest_dir = self._cache_root / account_id / voice

        def fetch(name):
            return download_cached(by_name[name], dest_dir / name, self._downloader)

        def text(name):
            return fetch(name).read_text(encoding="utf-8").strip() if name in by_name else None

        if GPT_NAME in by_name and SOVITS_NAME in by_name:
            assets = VoiceAssets(
                mode="fine-tuned",
                gpt_weights=fetch(GPT_NAME),
                sovits_weights=fetch(SOVITS_NAME),
                reference_wav=fetch(REF_WAV) if REF_WAV in by_name else None,
                reference_text=text(REF_TXT),
            )
        elif REF_WAV in by_name:
            assets = VoiceAssets(
                mode="zero-shot",
                reference_wav=fetch(REF_WAV),
                reference_text=text(REF_TXT),
            )
        else:
            raise AssetError(f"no voice assets under {prefix}")

        self._resolved[cache_key] = assets
        return assets


def make_resolver(settings):
    """Build an AssetResolver from B2 settings (needs boto3 + B2 env)."""
    from b2 import make_downloader, make_lister
    return AssetResolver(settings.cache_root, make_downloader(settings), make_lister(settings))
