"""Dataset layer: save clips, resume by prompt text, stream the whole dataset as a zip.

Object keys are built ONLY from integer clip ids. prompt_text is a stored value
(in progress.json / metadata.csv), never part of a key.
"""
import io
import json
import zipfile
from dataclasses import dataclass
from typing import Iterator

from storage import Storage

PREFIX = "dataset/"
METADATA_KEY = PREFIX + "metadata.csv"
PROGRESS_KEY = PREFIX + "progress.json"


@dataclass(frozen=True)
class ClipRecord:
    clip_id: int
    wav_path: str


def _name(clip_id: int) -> str:
    return "clip_%04d.wav" % clip_id


def _wav_key(prefix: str, clip_id: int) -> str:
    return prefix + "wavs/" + _name(clip_id)


def _master_key(prefix: str, clip_id: int) -> str:
    return prefix + "masters/" + _name(clip_id)


def _read_progress(storage: Storage, prefix: str = PREFIX) -> dict:
    try:
        raw = json.loads(storage.get(prefix + "progress.json").decode("utf-8"))
        return {"next_id": raw["next_id"], "clips": raw["clips"]}
    except (KeyError, ValueError, TypeError):
        # Absent file, corrupt JSON (JSONDecodeError/UnicodeDecodeError are ValueErrors),
        # or wrong shape: fall back to empty progress.
        return {"next_id": 1, "clips": {}}


def load_progress(storage: Storage, prefix: str = PREFIX) -> dict[str, dict]:
    """{prompt_text: {"clip_id": int, "warned": str | None}} for every recorded prompt."""
    return _read_progress(storage, prefix)["clips"]


def _metadata_bytes(clips: dict[str, dict]) -> bytes:
    lines = []
    for text, info in sorted(clips.items(), key=lambda kv: kv[1]["clip_id"]):
        # A newline in a transcript would split the record; flatten it in this derived file
        # only (progress.json keeps the exact text used for matching).
        flat = " ".join(text.splitlines()) if text.splitlines() else text
        lines.append("wavs/%s|%s\n" % (_name(info["clip_id"]), flat))
    return "".join(lines).encode("utf-8")


def save_clip(
    storage: Storage,
    prompt_text: str,
    training_wav: bytes,
    master_wav: bytes,
    warning: str | None,
    prefix: str = PREFIX,
) -> ClipRecord:
    progress = _read_progress(storage, prefix)
    clips = progress["clips"]
    if prompt_text in clips:
        clip_id = clips[prompt_text]["clip_id"]
    else:
        clip_id = progress["next_id"]
        progress["next_id"] = clip_id + 1
    clips[prompt_text] = {"clip_id": clip_id, "warned": warning}

    # Audio first, then the index files, so an interrupted save never references a missing clip.
    storage.put(_wav_key(prefix, clip_id), training_wav)
    storage.put(_master_key(prefix, clip_id), master_wav)
    storage.put(prefix + "metadata.csv", _metadata_bytes(clips))
    storage.put(prefix + "progress.json", json.dumps(progress, ensure_ascii=False).encode("utf-8"))
    return ClipRecord(clip_id=clip_id, wav_path="wavs/" + _name(clip_id))


def resume_index(prompts: list[str], progress: dict) -> int:
    for i, text in enumerate(prompts):
        if text not in progress:
            return i
    return len(prompts)


class _Sink:
    """Unseekable write target: zipfile appends here, the generator drains it."""

    def __init__(self):
        self.buf = io.BytesIO()

    def write(self, data: bytes) -> int:
        return self.buf.write(data)

    def flush(self) -> None:
        pass

    def drain(self) -> bytes:
        data = self.buf.getvalue()
        self.buf.seek(0)
        self.buf.truncate()
        return data


def build_zip_stream(storage: Storage, prefix: str = PREFIX) -> Iterator[bytes]:
    """Yield a zip of the whole dataset/ tree, holding one object in memory at a time.

    Entries are rooted at ``dataset/`` regardless of the account the data lives
    under: the account base (e.g. ``accounts/<id>/``) is stripped so the Colab
    notebook finds ``dataset/metadata.csv`` after extraction and the zip never
    leaks the account id.
    """
    sink = _Sink()
    keys = storage.list(prefix)
    base = prefix[: -len(PREFIX)] if prefix.endswith(PREFIX) else ""
    with zipfile.ZipFile(sink, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for key in keys:
            arcname = key[len(base):] if base and key.startswith(base) else key
            zf.writestr(arcname, storage.get(key))
            chunk = sink.drain()
            if chunk:
                yield chunk
    tail = sink.drain()
    if tail:
        yield tail
