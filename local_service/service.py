"""Pure request handlers for the local inference service.

These are transport-agnostic: each returns (status, headers, body_bytes) so they
can be unit-tested without a socket. app.py wraps them in an http.server shell.
The contract matches what the backend's /api/speak proxy sends: a POST with an
`X-Voice-Passphrase` header and a JSON `{text, voice?}` body, and a WAV response.
Error bodies use `{"reason": ...}` like the backend.
"""
import json

from inference import SynthError, SynthOOM, SynthTimeout, run_with_timeout

_JSON = {"Content-Type": "application/json"}


def _err(reason: str) -> bytes:
    return json.dumps({"reason": reason}).encode("utf-8")


def _header(headers, name: str):
    """Case-insensitive header lookup over an http.server Message or a dict."""
    low = name.lower()
    try:
        items = list(headers.items())
    except AttributeError:
        return None
    for k, v in items:
        if k.lower() == low:
            return v
    return None


def speak_response(headers, body_bytes, settings, synthesizer, *, timeout=None):
    if not settings.passphrase:
        return 503, _JSON, _err("voice service not configured")
    if _header(headers, "X-Voice-Passphrase") != settings.passphrase:
        return 401, _JSON, _err("unauthorized")

    try:
        body = json.loads((body_bytes or b"").decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return 400, _JSON, _err("invalid JSON body")

    text = body.get("text") if isinstance(body, dict) else None
    voice = body.get("voice") if isinstance(body, dict) else None
    if not isinstance(text, str):
        return 422, _JSON, _err("text is required")
    text = text.strip()
    if not text:
        return 422, _JSON, _err("text is empty")
    if len(text) > settings.max_chars:
        return 422, _JSON, _err(f"text exceeds {settings.max_chars} characters")

    if not synthesizer.ready():
        return 503, _JSON, _err("voice model not loaded")

    deadline = settings.gen_timeout_s if timeout is None else timeout
    try:
        wav = run_with_timeout(lambda: synthesizer.synthesize(text, voice), deadline)
    except SynthTimeout:
        return 504, _JSON, _err("synthesis timed out")
    except SynthOOM:
        return 503, _JSON, _err("gpu out of memory - try shorter text")
    except SynthError:
        return 502, _JSON, _err("synthesis failed")
    except Exception:  # noqa: BLE001 - never leak a stack trace to the caller
        return 502, _JSON, _err("synthesis failed")

    return 200, {"Content-Type": "audio/wav"}, wav


def health_response(synthesizer):
    body = json.dumps({
        "ok": True,
        "ready": synthesizer.ready(),
        "voice": synthesizer.voice_label(),
    }).encode("utf-8")
    return 200, _JSON, body
