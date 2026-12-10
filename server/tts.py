"""Text-to-speech from the fine-tuned model stored in object storage.

Memory-safe for small hosts: the model is downloaded to disk once per version,
and only one synthesis runs at a time.
"""
import io
import json
import tempfile
import threading
import wave
from pathlib import Path

CURRENT_KEY = "training/current.json"
MAX_CHARS = 600
CACHE_ROOT = Path(tempfile.gettempdir()) / "voice-tool-tts"

_lock = threading.Lock()


class Busy(Exception):
    pass


class NotReady(Exception):
    pass


class TextError(Exception):
    pass


def _pointer(storage) -> dict:
    ptr = json.loads(storage.get(CURRENT_KEY))
    if not isinstance(ptr, dict):
        raise ValueError("bad pointer")
    return ptr


def voice_ready(storage) -> bool:
    try:
        if not storage.exists(CURRENT_KEY):
            return False
        model = _pointer(storage).get("model")
        return isinstance(model, str) and bool(model) and storage.exists(model)
    except Exception:
        return False


def _default_engine(text: str, model_path: str, config_path: str) -> bytes:
    from piper import PiperVoice  # lazy: not needed (or installed) for tests

    voice = PiperVoice.load(model_path, config_path=config_path)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        voice.synthesize(text, wav)
    return buf.getvalue()


def _ensure_cached(storage, ptr: dict) -> tuple[str, str]:
    version = str(ptr["version"])
    if not version or "/" in version or "\\" in version or version.startswith("."):
        raise NotReady("bad version")
    vdir = CACHE_ROOT / version
    model_path = vdir / "model.onnx"
    config_path = vdir / "model.onnx.json"
    if model_path.is_file() and config_path.is_file():
        return str(model_path), str(config_path)
    vdir.mkdir(parents=True, exist_ok=True)
    # Download to temp names then rename, so a partial download is never reused.
    tmp_model, tmp_config = vdir / "model.onnx.part", vdir / "model.onnx.json.part"
    storage.download_file(ptr["model"], str(tmp_model))
    storage.download_file(ptr["config"], str(tmp_config))
    tmp_config.replace(config_path)
    tmp_model.replace(model_path)
    return str(model_path), str(config_path)


def synthesize(storage, text: str, engine=None) -> bytes:
    text = (text or "").strip()
    if not text:
        raise TextError("text is empty")
    if len(text) > MAX_CHARS:
        raise TextError(f"text exceeds {MAX_CHARS} characters")
    if not voice_ready(storage):
        raise NotReady("no voice model available")
    if not _lock.acquire(blocking=False):
        raise Busy("a synthesis is already running")
    try:
        try:
            ptr = _pointer(storage)
            model_path, config_path = _ensure_cached(storage, ptr)
        except (KeyError, ValueError) as e:
            raise NotReady("voice model unavailable") from e
        run = engine if engine is not None else _default_engine
        return run(text, model_path, config_path)
    finally:
        _lock.release()
