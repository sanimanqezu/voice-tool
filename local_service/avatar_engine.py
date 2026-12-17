"""The avatar engine seam.

Everything above this interface (the worker, the backend, the frontend) is engine
agnostic, so SadTalker can be swapped for Wav2Lip or a hosted provider later
without touching the public API. Until SadTalker is installed and benchmarked on
the real GPU, ``load_engine`` returns the NotReady stub: the system reports the
engine unavailable rather than faking a video. The real SadTalker engine is added
here once the benchmark passes.
"""
from typing import Protocol


class AvatarError(Exception):
    """Avatar generation failed."""


class AvatarOOM(AvatarError):
    """The GPU ran out of memory (recoverable - retry smaller / on CPU)."""


class AvatarCancelled(AvatarError):
    """Generation was cancelled by the user."""


class AvatarEngine(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def ready(self) -> bool: ...

    def generate(self, *, image_path: str, audio_path: str, out_path: str,
                 resolution: int, settings: dict, is_cancelled) -> None:
        """Render a talking-head MP4 to ``out_path``. Raise AvatarOOM on CUDA
        OOM, AvatarCancelled if ``is_cancelled()`` turns true, AvatarError for
        anything else."""
        ...


class NotReadyAvatarEngine:
    """Placeholder until SadTalker is set up. Honest: never produces a video."""

    name = "unavailable"
    ready = False

    def generate(self, **kwargs) -> None:
        raise AvatarError(
            "avatar engine not installed - SadTalker has not been set up and "
            "benchmarked on this machine yet"
        )


class FakeAvatarEngine:
    """Test double. Writes fixed bytes, or raises a supplied error, or honours a
    cancellation signal - so the worker can be tested without a real GPU."""

    def __init__(self, *, ready: bool = True, raises: Exception | None = None,
                 out_bytes: bytes = b"MP4", name: str = "fake"):
        self._ready = ready
        self._raises = raises
        self._out_bytes = out_bytes
        self.name = name

    @property
    def ready(self) -> bool:
        return self._ready

    def generate(self, *, image_path, audio_path, out_path, resolution, settings, is_cancelled) -> None:
        if self._raises is not None:
            raise self._raises
        if is_cancelled():
            raise AvatarCancelled("cancelled")
        with open(out_path, "wb") as f:
            f.write(self._out_bytes)


def load_engine(settings):
    """Return the configured avatar engine. Deferred: the real SadTalker engine
    lands here after the benchmark; for now the system stays honestly unavailable."""
    return NotReadyAvatarEngine()
