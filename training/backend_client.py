"""Colab-side client for the voice backend. Holds NO Backblaze key.

Talks only to the backend with a per-account Colab token (Bearer): downloads
that account's recorded reference clips (via the backend's /api/download zip)
and registers the live Colab tunnel URL so the site's /api/speak can proxy to it.

Get the token from the site: open the profile menu and choose "Copy Colab token".
"""
import json
import shutil
import urllib.request
from pathlib import Path


def build_reference(pairs, read_audio, ref_seconds=15.0):
    """Build a short F5-TTS reference from recorded clips.

    F5-TTS clones best from a SHORT reference (~10-15s); a longer one degrades
    the voice. The booth now records one ~1-minute passage, so concatenating
    everything would overshoot. This concatenates the clips in order, trims to
    the first `ref_seconds`, and keeps a proportional, word-boundary transcript
    prefix so `ref_text` still matches the (shortened) reference audio.

    pairs:      list of (clip_name, transcript) in record order.
    read_audio: read_audio(clip_name) -> (samples_1d_float32, sample_rate).
    Returns (reference_samples, sample_rate, ref_text).
    """
    import numpy as np

    if not pairs:
        raise ValueError("no clips found - record your passage in the booth first")

    audio_parts, texts, sr = [], [], None
    for name, text in pairs:
        data, rate = read_audio(name)
        data = np.asarray(data, dtype=np.float32)
        if data.ndim > 1:
            data = data.mean(axis=1)
        if sr is None:
            sr = rate
        elif rate != sr:
            raise RuntimeError("clip sample rates differ")
        audio_parts.append(data)
        if text:
            texts.append(text)

    reference = np.concatenate(audio_parts)
    full_text = " ".join(texts)

    limit = int(ref_seconds * sr)
    if len(reference) <= limit:
        return reference, sr, full_text

    words = full_text.split()
    frac = limit / len(reference)
    keep = max(1, round(len(words) * frac))
    return reference[:limit], sr, " ".join(words[:keep])


def _bearer(token):
    return {"Authorization": "Bearer " + token}


def _urllib_download(url, headers, dest_path):
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=300) as resp, open(dest_path, "wb") as out:
        shutil.copyfileobj(resp, out)


def _http_post_status(url, headers, data):
    req = urllib.request.Request(url, data=data, method="POST", headers=headers or {})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.status


def _http_get_json(url, headers):
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode())


def fetch_passphrase(base_url, token, http_get=_http_get_json):
    """Fetch the shared voice passphrase from the backend using the account's
    Colab token, so the notebook never needs it stored separately. Returns the
    passphrase string (empty if the backend has none). http_get is injectable.
    """
    url = base_url.rstrip("/") + "/api/voice/passphrase"
    data = http_get(url, dict(_bearer(token)))
    return (data.get("passphrase") or "").strip()


def register_endpoint(base_url, token, public_url, http_post=_http_post_status):
    """Tell the backend where the live Colab voice is reachable.

    POSTs {"url": public_url} to <base_url>/api/voice/endpoint with the account's
    Colab token and returns the HTTP status. http_post is injectable.
    """
    url = base_url.rstrip("/") + "/api/voice/endpoint"
    headers = dict(_bearer(token))
    headers["Content-Type"] = "application/json"
    data = json.dumps({"url": public_url}).encode()
    return http_post(url, headers, data)


class BackendClient:
    def __init__(self, base_url, token, _download=_urllib_download):
        self._base = base_url.rstrip("/")
        self._auth = _bearer(token)
        self._download = _download

    def download_dataset(self, dest_zip):
        self._download(self._base + "/api/download", dict(self._auth), str(Path(dest_zip)))
