"""Validation for avatar inputs: portrait images and driving audio.

Content-based, not name-based: a portrait is accepted on its magic bytes (so a
``.png`` that is really a GIF is rejected), and driving audio must parse as a
real WAV container. Driving audio is checked laxer than training segments
(``audio.validate_training_wav``) - generated speech is commonly 32 kHz and may
run longer than a 12 s training clip - but still capped on duration and size so
a hostile upload cannot exhaust the host.
"""
import io
from dataclasses import dataclass

import soundfile


@dataclass
class PortraitCheck:
    ok: bool
    reason: str | None = None
    ext: str | None = None
    content_type: str | None = None


@dataclass
class WavCheck:
    ok: bool
    reason: str | None = None
    duration_s: float = 0.0
    sample_rate: int = 0
    channels: int = 0


# (magic-byte prefix, extension, content type). Checked in order.
_IMAGE_SIGNATURES = (
    (b"\x89PNG\r\n\x1a\n", "png", "image/png"),
    (b"\xff\xd8\xff", "jpg", "image/jpeg"),
)
_MIN_IMAGE_BYTES = 16


def validate_portrait_image(data: bytes, *, max_bytes: int) -> PortraitCheck:
    """Accept only a PNG or JPEG, identified by content. Never raises."""
    if not data or len(data) < _MIN_IMAGE_BYTES:
        return PortraitCheck(False, "Image is empty or too small.")
    if len(data) > max_bytes:
        return PortraitCheck(False, f"Image too large (max {max_bytes} bytes).")
    for sig, ext, ctype in _IMAGE_SIGNATURES:
        if data.startswith(sig):
            return PortraitCheck(True, None, ext, ctype)
    return PortraitCheck(False, "Portrait must be a PNG or JPEG image.")


def validate_driving_wav(data: bytes, *, max_seconds: float, max_bytes: int) -> WavCheck:
    """Confirm bytes are a readable WAV within the duration and size caps. Mono or
    stereo, any sane sample rate. Never raises."""
    if not data:
        return WavCheck(False, "Audio is empty.")
    if len(data) > max_bytes:
        return WavCheck(False, f"Audio too large (max {max_bytes} bytes).")
    try:
        info = soundfile.info(io.BytesIO(data))
    except Exception as e:
        return WavCheck(False, f"Not a readable WAV: {e}")
    if (info.format or "").upper() != "WAV":
        return WavCheck(False, f"Not a WAV container (got {info.format}).")
    duration_s = (info.frames / info.samplerate) if info.samplerate else 0.0
    if duration_s <= 0:
        return WavCheck(False, "Audio has no duration.")
    if duration_s > max_seconds:
        return WavCheck(False, f"Audio longer than {max_seconds:g}s.")
    return WavCheck(True, None, duration_s, info.samplerate, info.channels)
