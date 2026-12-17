"""Audio pipeline and quality guards (pure numpy/scipy/soundfile, no ffmpeg)."""
import io
from dataclasses import dataclass

import numpy as np
import soundfile
from scipy.signal import resample_poly

TRAINING_RATE = 24000
CLIP_PEAK = 0.99
# A low-gain mic can record audibly yet sit well under the old -40 floor. We now
# normalize each clip up to a healthy level before this check (see normalize()),
# so the floor only has to catch a clip that is essentially silent.
MIN_RMS_DBFS = -50.0
# Capture-gain normalization: lift a quiet clip toward this peak, but never above
# +20 dB, so a near-silent room is not blown up into loud hiss.
TARGET_PEAK = 0.9
MAX_GAIN = 10.0
MIN_DURATION_S = 1.5
# The booth records one ~1-minute passage (serve.py enforces a 60s floor). This
# ceiling only guards against a runaway/stuck recording, so it sits well above a
# slow full read.
MAX_DURATION_S = 300.0
MIN_SNR_DB = 15.0


@dataclass
class ValidatedWav:
    ok: bool
    reason: str | None
    duration_s: float
    sample_rate: int
    channels: int
    subtype: str


# PCM16 is what the browser exporter and the training pipeline use. soundfile
# reports plain PCM as "PCM_16"; accept that only.
_ALLOWED_SUBTYPES = {"PCM_16"}


def validate_training_wav(data: bytes, *, max_seconds: float = 12.0) -> ValidatedWav:
    """Header-only check that uploaded bytes are a mono 24 kHz PCM16 WAV within
    the length cap. Never raises on bad input - returns ok=False with a reason."""
    try:
        info = soundfile.info(io.BytesIO(data))
    except Exception as e:
        return ValidatedWav(False, f"Not a readable WAV: {e}", 0.0, 0, 0, "")
    duration_s = (info.frames / info.samplerate) if info.samplerate else 0.0
    base = ValidatedWav(
        ok=True, reason=None, duration_s=duration_s,
        sample_rate=info.samplerate, channels=info.channels, subtype=info.subtype,
    )
    if (info.format or "").upper() != "WAV":
        return _rejected(base, f"Not a WAV container (got {info.format}).")
    if info.channels != 1:
        return _rejected(base, "Audio must be mono.")
    if info.samplerate != TRAINING_RATE:
        return _rejected(base, f"Sample rate must be {TRAINING_RATE} Hz.")
    if info.subtype not in _ALLOWED_SUBTYPES:
        return _rejected(base, f"Audio must be 16-bit PCM (got {info.subtype}).")
    if duration_s > max_seconds:
        return _rejected(base, f"Segment longer than {max_seconds:g}s.")
    return base


def _rejected(base: ValidatedWav, reason: str) -> ValidatedWav:
    base.ok = False
    base.reason = reason
    return base


@dataclass
class QualityResult:
    ok: bool
    hard_reject: bool
    reason: str | None
    warning: str | None
    peak: float
    rms_dbfs: float
    duration_s: float
    snr_db: float | None


def _to_mono(samples: np.ndarray) -> np.ndarray:
    x = np.asarray(samples, dtype=np.float32)
    return x.mean(axis=1) if x.ndim == 2 else x


def _rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(x, dtype=np.float64)))) if len(x) else 0.0


def _dbfs(linear: float) -> float:
    return 20.0 * np.log10(linear) if linear > 0 else float("-inf")


def _wav_bytes(mono: np.ndarray, rate: int) -> bytes:
    pcm = (np.clip(mono, -1.0, 1.0) * 32767.0).round().astype(np.int16)
    buf = io.BytesIO()
    soundfile.write(buf, pcm, rate, subtype="PCM_16", format="WAV")
    return buf.getvalue()


def convert_clip(samples: np.ndarray, src_rate: int) -> tuple[bytes, bytes]:
    """Return (training_wav 24 kHz mono, master_wav at src_rate mono), both 16-bit."""
    mono = _to_mono(samples)
    training = resample_poly(mono, TRAINING_RATE, src_rate)
    return _wav_bytes(training, TRAINING_RATE), _wav_bytes(mono, src_rate)


def normalize(samples: np.ndarray) -> tuple[np.ndarray, float]:
    """Boost a quiet capture by a single, non-pumping gain so a low-gain mic still
    clears the quality floor. Unlike browser auto-gain this is applied once to the
    whole clip, so it does not pump the level and keeps the voice consistent for
    cloning. Boost only, never attenuate, so genuine ADC clipping is still caught
    downstream. Returns (scaled_samples, gain_applied); gain is 1.0 when unchanged.
    """
    x = np.asarray(samples, dtype=np.float32)
    peak = float(np.max(np.abs(x))) if x.size else 0.0
    if peak <= 0.0:
        return x, 1.0
    gain = min(MAX_GAIN, TARGET_PEAK / peak)
    if gain <= 1.0:
        return x, 1.0
    return (x * gain).astype(np.float32), gain


def noise_floor_rms(samples: np.ndarray) -> float:
    """Linear RMS of a silence sample, used to calibrate SNR."""
    return _rms(_to_mono(samples))


def check_quality(
    samples: np.ndarray, src_rate: int, noise_rms: float | None = None
) -> QualityResult:
    mono = _to_mono(samples)
    peak = float(np.max(np.abs(mono))) if len(mono) else 0.0
    rms = _rms(mono)
    rms_dbfs = _dbfs(rms)
    duration_s = len(mono) / src_rate
    snr_db = _dbfs(rms / noise_rms) if noise_rms else None

    reason = None
    if duration_s < MIN_DURATION_S:
        reason = "Too short - record at least 1.5 seconds."
    elif duration_s > MAX_DURATION_S:
        reason = "Too long - keep the recording under 5 minutes."
    elif peak >= CLIP_PEAK:
        reason = "Clipping - you were too loud. Move back from the mic and retry."
    elif rms_dbfs < MIN_RMS_DBFS:
        reason = "Too quiet - speak louder or move closer to the mic."

    warning = None
    if reason is None and snr_db is not None and snr_db < MIN_SNR_DB:
        warning = "Background noise is high - try a quieter spot."

    return QualityResult(
        ok=reason is None,
        hard_reject=reason is not None,
        reason=reason,
        warning=warning,
        peak=peak,
        rms_dbfs=rms_dbfs,
        duration_s=duration_s,
        snr_db=snr_db,
    )
