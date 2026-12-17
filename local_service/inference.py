"""The synthesizer interface the service speaks to, plus timeout handling and
test doubles.

The REAL GPT-SoVITS wrapper (a class implementing Synthesizer that lazy-loads
the model and calls GPT-SoVITS inference - no reimplementation of it) is added
after Phase 1 tells us which mode to build for. This module stays free of heavy
imports so the service and its tests import instantly; torch is imported lazily
inside the real wrapper's methods only.
"""
import concurrent.futures as _cf
from typing import Protocol


class SynthError(Exception):
    """Generic synthesis failure -> 502 to the backend."""


class SynthTimeout(SynthError):
    """Synthesis exceeded the deadline -> 504."""


class SynthOOM(SynthError):
    """GPU ran out of memory -> 503 (visible limit, per requirement 12)."""


class Synthesizer(Protocol):
    def ready(self) -> bool: ...
    def voice_label(self) -> str | None: ...
    def synthesize(self, text: str, voice: str | None) -> bytes: ...


def run_with_timeout(fn, timeout: float):
    """Run fn() with a wall-clock timeout; raise SynthTimeout if it overruns.

    Note: a timed-out call's thread keeps running (we cannot force-kill a Python
    thread); the service serializes synthesis under a lock so the next request
    waits rather than piling onto the GPU. A hard kill would need a subprocess -
    a later hardening step if timeouts prove common.
    """
    ex = _cf.ThreadPoolExecutor(max_workers=1)
    fut = ex.submit(fn)
    try:
        return fut.result(timeout=timeout)
    except _cf.TimeoutError as e:
        raise SynthTimeout(f"synthesis exceeded {timeout}s") from e
    finally:
        ex.shutdown(wait=False)


class NotReadySynthesizer:
    """Placeholder until the GPT-SoVITS wrapper is wired (post-benchmark).

    /speak returns 503 "voice model not loaded" while this is installed, which is
    the honest state: the service runs, but inference is not connected yet.
    """

    def ready(self) -> bool:
        return False

    def voice_label(self) -> str | None:
        return None

    def synthesize(self, text: str, voice: str | None) -> bytes:
        raise SynthError("inference not wired yet")


class FakeSynthesizer:
    """Test double: returns fixed WAV bytes, or raises a chosen error."""

    def __init__(self, wav: bytes = b"RIFF\x00\x00\x00\x00WAVE", ready: bool = True,
                 raises: Exception | None = None, label: str | None = "fake",
                 delay: float = 0.0):
        self._wav = wav
        self._ready = ready
        self._raises = raises
        self._label = label
        self._delay = delay

    def ready(self) -> bool:
        return self._ready

    def voice_label(self) -> str | None:
        return self._label

    def synthesize(self, text: str, voice: str | None) -> bytes:
        if self._delay:
            import time
            time.sleep(self._delay)
        if self._raises is not None:
            raise self._raises
        return self._wav
