"""FastAPI app: prompts, clips, progress, download. Run: uvicorn serve:app"""
import math
import threading
from functools import lru_cache
from pathlib import Path

import numpy as np
from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

import audio
import dataset
from auth import require_passphrase
from config import Settings, get_settings, make_storage
from prompts import load_prompts

HERE = Path(__file__).resolve().parent
PROMPTS_PATH = HERE / "prompts.txt"
WEB_DIR = HERE.parent / "web"

# dataset.save_clip is an unlocked read-modify-write; serialize writers so
# concurrent Accepts can never collide on a clip id.
_write_lock = threading.Lock()

app = FastAPI(title="voice-tool recording app")

_cors_origin = get_settings().cors_origin
if _cors_origin:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[_cors_origin],
        allow_methods=["GET", "POST"],
        allow_headers=["X-Voice-Passphrase", "Content-Type"],
        expose_headers=["Content-Disposition"],
    )


@lru_cache(maxsize=4)
def _storage_for(settings: Settings):
    return make_storage(settings)


def get_storage(settings: Settings = Depends(get_settings)):
    return _storage_for(settings)


def _finite(x):
    """JSON-safe number: None for None/NaN/+-inf."""
    if x is None:
        return None
    x = float(x)
    return x if math.isfinite(x) else None


def _metrics(q: audio.QualityResult) -> dict:
    return {
        "peak": _finite(q.peak),
        "rms_dbfs": _finite(q.rms_dbfs),
        "duration_s": _finite(q.duration_s),
        "snr_db": _finite(q.snr_db),
    }


def _pcm(body: bytes) -> np.ndarray:
    return np.frombuffer(body[: len(body) - len(body) % 4], dtype="<f4")


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/prompts", dependencies=[Depends(require_passphrase)])
def get_prompts():
    prompts = load_prompts(str(PROMPTS_PATH))
    return {"prompts": prompts, "total": len(prompts)}


@app.get("/api/progress", dependencies=[Depends(require_passphrase)])
def get_progress(storage=Depends(get_storage)):
    prompts = load_prompts(str(PROMPTS_PATH))
    progress = dataset.load_progress(storage)
    return {
        "next_index": dataset.resume_index(prompts, progress),
        "recorded": list(progress.keys()),
        "total": len(prompts),
    }


def _bad_rate() -> JSONResponse:
    return JSONResponse(
        status_code=422, content={"reason": "src_rate must be a positive integer"}
    )


@app.post("/api/noise", dependencies=[Depends(require_passphrase)])
async def post_noise(request: Request, src_rate: int):
    if src_rate <= 0:
        return _bad_rate()
    samples = _pcm(await request.body())
    with _write_lock:
        rms = audio.noise_floor_rms(samples)
    return {"noise_rms": _finite(rms)}


@app.post("/api/clips", dependencies=[Depends(require_passphrase)])
async def post_clip(
    request: Request,
    src_rate: int,
    prompt_text: str,
    noise_rms: float | None = None,
    storage=Depends(get_storage),
):
    if src_rate <= 0:
        return _bad_rate()
    samples = _pcm(await request.body())
    with _write_lock:
        q = audio.check_quality(samples, src_rate, noise_rms)
        if q.hard_reject:
            return JSONResponse(
                status_code=422, content={"reason": q.reason, "metrics": _metrics(q)}
            )
        training, master = audio.convert_clip(samples, src_rate)
        rec = dataset.save_clip(storage, prompt_text, training, master, q.warning)
    return {
        "clip_id": rec.clip_id,
        "wav_path": rec.wav_path,
        "warning": q.warning,
        "metrics": _metrics(q),
    }


@app.get("/api/download", dependencies=[Depends(require_passphrase)])
def download(storage=Depends(get_storage)):
    return StreamingResponse(
        dataset.build_zip_stream(storage),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="voice-dataset.zip"'},
    )


# Local-dev convenience: serve the frontend. Mounted last so /api/* wins.
if WEB_DIR.is_dir():
    app.mount("/", StaticFiles(directory=str(WEB_DIR), html=True), name="web")
