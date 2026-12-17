import io

import numpy as np
import soundfile

import audio
from audio import check_quality, convert_clip, noise_floor_rms, normalize


def tone(rate, seconds, amp, channels=None):
    t = np.arange(int(rate * seconds)) / rate
    x = (amp * np.sin(2 * np.pi * 440 * t)).astype(np.float32)
    if channels:
        x = np.stack([x] * channels, axis=1)
    return x


def test_convert_downmixes_and_resamples_to_24k_16bit():
    training, master = convert_clip(tone(48000, 1, 0.5, channels=2), 48000)
    data, sr = soundfile.read(io.BytesIO(training), dtype="int16")
    assert sr == 24000 and data.ndim == 1
    assert abs(len(data) - 24000) <= 2
    info = soundfile.info(io.BytesIO(training))
    assert info.subtype == "PCM_16" and info.channels == 1
    mdata, msr = soundfile.read(io.BytesIO(master), dtype="int16")
    assert msr == 48000 and mdata.ndim == 1 and len(mdata) == 48000
    assert soundfile.info(io.BytesIO(master)).subtype == "PCM_16"


def test_convert_uses_reported_rate_not_48k():
    training, master = convert_clip(tone(44100, 1, 0.5), 44100)
    data, sr = soundfile.read(io.BytesIO(training), dtype="int16")
    assert sr == 24000
    assert abs(len(data) - 24000) <= 2
    assert soundfile.read(io.BytesIO(master), dtype="int16")[1] == 44100


def test_guard_rejects_clipping():
    r = check_quality(tone(48000, 3, 1.0), 48000)
    assert r.hard_reject and not r.ok and r.reason


def test_guard_rejects_too_quiet():
    r = check_quality(tone(48000, 3, 0.001), 48000)
    assert r.hard_reject and not r.ok and r.reason


def test_guard_rejects_too_short():
    r = check_quality(tone(48000, 1.0, 0.5), 48000)
    assert r.hard_reject and r.reason


def test_guard_rejects_too_long():
    # A runaway recording past the 5-minute ceiling (tiny rate keeps the array small).
    r = check_quality(tone(100, 301, 0.5), 100)
    assert r.hard_reject and r.reason


def test_guard_accepts_good_clip():
    x = tone(48000, 3, 0.1)
    x[100] = 0.8
    r = check_quality(x, 48000)
    assert r.ok and not r.hard_reject and r.reason is None
    assert abs(r.peak - 0.8) < 1e-6 and abs(r.duration_s - 3.0) < 1e-6
    assert -25 < r.rms_dbfs < -15


def test_guard_boundaries():
    assert check_quality(tone(48000, 1.5, 0.5), 48000).ok
    assert check_quality(tone(1000, 65, 0.5), 1000).ok  # a full ~1-minute passage
    assert check_quality(tone(100, 301, 0.5), 100).hard_reject  # runaway
    assert check_quality(tone(48000, 3, 0.99), 48000).hard_reject  # clipping


def test_guard_noise_is_warning_not_reject():
    x = tone(48000, 3, 0.1)
    r = check_quality(x, 48000, noise_rms=float(np.sqrt(np.mean(x**2))) / 2)
    assert r.ok and not r.hard_reject and r.warning
    assert r.snr_db is not None and r.snr_db < 15


def test_guard_clean_snr_no_warning():
    x = tone(48000, 3, 0.1)
    r = check_quality(x, 48000, noise_rms=1e-4)
    assert r.ok and r.warning is None and r.snr_db > 15


def test_noise_floor_rms():
    x = np.full(1000, 0.01, dtype=np.float32)
    assert abs(noise_floor_rms(x) - 0.01) < 1e-6


def test_normalize_boosts_quiet_signal():
    y, gain = normalize(tone(48000, 1, 0.1))
    assert gain > 1.0
    assert abs(float(np.max(np.abs(y))) - 0.9) < 1e-3  # lifted to the target peak


def test_normalize_caps_gain_on_near_silence():
    y, gain = normalize(tone(48000, 1, 0.001))  # would need ~900x to hit target
    assert gain == 10.0  # capped, not 900x
    assert float(np.max(np.abs(y))) < 0.9


def test_normalize_does_not_attenuate_loud_clip():
    x = tone(48000, 1, 0.95)  # already hot - attenuating would hide ADC clipping
    y, gain = normalize(x)
    assert gain == 1.0
    assert np.array_equal(y, x)


def test_normalize_handles_silence():
    y, gain = normalize(np.zeros(1000, dtype=np.float32))
    assert gain == 1.0
    assert not np.any(y)


def test_normalized_quiet_clip_clears_quality_floor():
    # A quiet-but-audible read fails the floor raw, but passes once normalized.
    x = tone(48000, 2, 0.003)
    assert check_quality(x, 48000).hard_reject  # raw: too quiet
    y, _ = normalize(x)
    assert check_quality(y, 48000).ok  # normalized: accepted


# --- Task 3: validate_training_wav ---


def _wav(rate, seconds, channels=1):
    n = int(rate * seconds)
    data = np.zeros((n, channels), dtype=np.int16) if channels > 1 else np.zeros(n, dtype=np.int16)
    buf = io.BytesIO()
    soundfile.write(buf, data, rate, subtype="PCM_16", format="WAV")
    return buf.getvalue()


def mono_24k_pcm16_wav(seconds=3.0):
    return _wav(24000, seconds, channels=1)


def stereo_24k_wav():
    return _wav(24000, 3.0, channels=2)


def mono_48k_pcm16_wav():
    return _wav(48000, 3.0, channels=1)


def test_validate_accepts_mono_24k_pcm16():
    v = audio.validate_training_wav(mono_24k_pcm16_wav(seconds=3.0))
    assert v.ok and v.sample_rate == 24000 and v.channels == 1


def test_validate_rejects_stereo():
    assert audio.validate_training_wav(stereo_24k_wav()).ok is False


def test_validate_rejects_wrong_rate():
    assert audio.validate_training_wav(mono_48k_pcm16_wav()).ok is False


def test_validate_rejects_non_wav_bytes():
    v = audio.validate_training_wav(b"not audio at all")
    assert v.ok is False and v.reason


def test_validate_rejects_too_long():
    assert audio.validate_training_wav(mono_24k_pcm16_wav(seconds=20.0), max_seconds=12.0).ok is False
