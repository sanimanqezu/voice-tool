import io

import numpy as np
import pytest
import soundfile

import avatar_media

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64


def wav_bytes(seconds=1.0, rate=32000, channels=1):
    frames = int(seconds * rate)
    data = np.zeros((frames, channels) if channels > 1 else frames, dtype="int16")
    buf = io.BytesIO()
    soundfile.write(buf, data, rate, subtype="PCM_16", format="WAV")
    return buf.getvalue()


# --- portraits ---

def test_accepts_png_and_jpeg_by_content(tmp_path):
    p = avatar_media.validate_portrait_image(PNG, max_bytes=10_000)
    assert p.ok and p.ext == "png" and p.content_type == "image/png"
    j = avatar_media.validate_portrait_image(JPEG, max_bytes=10_000)
    assert j.ok and j.ext == "jpg" and j.content_type == "image/jpeg"


def test_rejects_non_image_bytes():
    r = avatar_media.validate_portrait_image(b"not an image at all", max_bytes=10_000)
    assert not r.ok and r.reason


def test_rejects_oversize_image():
    r = avatar_media.validate_portrait_image(PNG + b"\x00" * 10_000, max_bytes=1000)
    assert not r.ok and "large" in r.reason.lower()


def test_rejects_disguised_extension_mismatch():
    # A .png name but GIF bytes must still be rejected on content.
    gif = b"GIF89a" + b"\x00" * 64
    assert not avatar_media.validate_portrait_image(gif, max_bytes=10_000).ok


# --- driving audio ---

def test_accepts_readable_wav_mono_and_stereo():
    assert avatar_media.validate_driving_wav(wav_bytes(channels=1), max_seconds=30, max_bytes=10_000_000).ok
    assert avatar_media.validate_driving_wav(wav_bytes(channels=2), max_seconds=30, max_bytes=10_000_000).ok


def test_rejects_non_wav_audio():
    assert not avatar_media.validate_driving_wav(b"RIFF????WAVE junk", max_seconds=30, max_bytes=10_000_000).ok


def test_rejects_too_long_audio():
    r = avatar_media.validate_driving_wav(wav_bytes(seconds=40), max_seconds=30, max_bytes=10_000_000)
    assert not r.ok and "long" in r.reason.lower()


def test_rejects_oversize_audio():
    r = avatar_media.validate_driving_wav(wav_bytes(seconds=1), max_seconds=30, max_bytes=100)
    assert not r.ok and "large" in r.reason.lower()
