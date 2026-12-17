"""One shared GPU, serialized.

A 4 GB card cannot hold GPT-SoVITS and SadTalker at once, so both the speak path
and the avatar worker acquire the SAME lock and go through ONE single-slot model
manager: loading a different model unloads the resident one first (frees VRAM),
and the lock is held for the whole inference so the two never run GPU work
simultaneously. The lock is always released, even when inference raises.

Pure stdlib (threading only) - no torch here. The real loaders/unloaders that
move a model on and off the GPU are injected by the caller once the models are
installed and benchmarked.
"""
import threading
from contextlib import contextmanager

# The one shared GPU lock for the whole process. The speak synthesizer and the
# avatar worker both serialize on it (directly or via a ModelManager).
GPU_LOCK = threading.RLock()


class ModelManager:
    """Keeps at most one model resident on the GPU. ``use`` loads on demand,
    unloading whatever else was resident first, and holds the lock across the
    whole guarded body. ``release`` frees the resident model (call it after a
    heavy job to hand VRAM back)."""

    def __init__(self, lock=None):
        self._lock = lock or GPU_LOCK
        self._name = None
        self._model = None
        self._unloader = None

    @property
    def resident(self):
        return self._name

    @contextmanager
    def use(self, name, loader, unloader):
        self._lock.acquire()
        try:
            if self._name != name:
                self._unload_current()
                self._model = loader()
                self._name = name
                self._unloader = unloader
            yield self._model
        finally:
            self._lock.release()

    def _unload_current(self):
        if self._model is not None and self._unloader is not None:
            try:
                self._unloader(self._model)
            except Exception:
                pass
        self._model = None
        self._name = None
        self._unloader = None

    def release(self):
        """Unload the resident model and free its VRAM."""
        with self._lock:
            self._unload_current()
