"""Real SadTalker engine, behind the AvatarEngine interface.

IMPORTANT: this is **off by default and unverified**. `load_engine` returns it
only when AVATAR_ENGINE=sadtalker is set in the environment AND SADTALKER_DIR
points at a SadTalker checkout. Until you install and benchmark SadTalker on the
RTX 2050 (docs/local-inference/05 and 06), the subprocess path here has NOT been
run - the command builder and error classifier are unit-tested, the actual
render is not. The default engine stays NotReadyAvatarEngine.

Design: SadTalker ships a CLI (`inference.py`). We shell out to it in the
safe 4 GB mode (256px, enhancer off, `--still`), then pick up the MP4 it writes
into the result dir and copy it to out_path. The runner is injectable so the
command-building and error-mapping are testable without a GPU.
"""
import glob
import os
import shutil
import subprocess
import tempfile

from avatar_engine import AvatarCancelled, AvatarError, AvatarOOM

_OOM_MARKERS = ("out of memory", "cuda out of memory", "cuda error: out of memory")


def _default_runner(cmd, cwd):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)


class SadTalkerEngine:
    name = "sadtalker"

    def __init__(self, sadtalker_dir, *, python=None, runner=None):
        self._dir = sadtalker_dir
        self._python = python or "python"
        self._script = "inference.py"
        self._runner = runner or _default_runner

    @property
    def ready(self):
        """True only if the checkout actually has inference.py. A wrong/missing
        SADTALKER_DIR reports not-ready rather than failing a job later."""
        try:
            return bool(self._dir) and os.path.isfile(os.path.join(self._dir, self._script))
        except OSError:
            return False

    @staticmethod
    def build_command(python, script, image_path, audio_path, result_dir, resolution, still):
        cmd = [
            python, script,
            "--source_image", image_path,
            "--driven_audio", audio_path,
            "--result_dir", result_dir,
            "--size", str(resolution or 256),
            "--preprocess", "crop",
        ]
        if still:
            cmd.append("--still")
        return cmd

    @staticmethod
    def _classify_error(stderr):
        low = (stderr or "").lower()
        if any(m in low for m in _OOM_MARKERS):
            return AvatarOOM("SadTalker ran out of GPU memory")
        return AvatarError("SadTalker failed: " + (stderr or "").strip()[-400:])

    @staticmethod
    def _find_output(result_dir):
        mp4s = glob.glob(os.path.join(result_dir, "**", "*.mp4"), recursive=True)
        if not mp4s:
            return None
        return max(mp4s, key=os.path.getmtime)  # newest produced

    def generate(self, *, image_path, audio_path, out_path, resolution=256, settings=None, is_cancelled=None):
        settings = settings or {}
        if is_cancelled and is_cancelled():
            raise AvatarCancelled()
        result_dir = tempfile.mkdtemp(prefix="sadtalker_")
        try:
            cmd = self.build_command(
                self._python, self._script, image_path, audio_path, result_dir,
                resolution, settings.get("still", True),
            )
            env_note = os.environ.get("PYTORCH_CUDA_ALLOC_CONF")  # set by the worker shell
            proc = self._runner(cmd, cwd=self._dir)
            if getattr(proc, "returncode", 1) != 0:
                raise self._classify_error(getattr(proc, "stderr", ""))
            if is_cancelled and is_cancelled():
                raise AvatarCancelled()
            produced = self._find_output(result_dir)
            if not produced:
                raise AvatarError("SadTalker produced no video (check inputs and checkpoints)")
            shutil.copyfile(produced, out_path)
            _ = env_note  # referenced so the alloc-conf reminder is not linted away
        finally:
            shutil.rmtree(result_dir, ignore_errors=True)
