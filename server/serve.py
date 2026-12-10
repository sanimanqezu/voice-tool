"""FastAPI app: prompts, clips, progress, download. Run: uvicorn serve:app"""
import math
import os
import re
import threading
import time
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
import numpy as np
from fastapi import Body, Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

import audio
import dataset
import keepalive
import presign
import training_status
import tts
import voice_endpoint
from auth import require_passphrase
from config import Settings, get_settings, make_storage
import promptstore

MAX_CHARS = 600  # per /api/speak request
_TUNNEL_SUFFIX = ".trycloudflare.com"

# Indirections so tests can inject a clock and stub the upstream call.
_now = time.time


def _post_speak(url: str, text: str, passphrase: str) -> bytes:
    """POST text to the live Colab endpoint; return WAV bytes. Raises on failure."""
    resp = httpx.post(
        url.rstrip("/") + "/speak",
        json={"text": text},
        headers={"X-Voice-Passphrase": passphrase},
        timeout=httpx.Timeout(60.0, connect=10.0),
    )
    resp.raise_for_status()
    return resp.content


def _valid_endpoint_url(url: str) -> bool:
    """Only https URLs on a cloudflared quick-tunnel host; keeps /api/speak from
    being turned into an open proxy."""
    try:
        p = urlparse(url)
    except Exception:
        return False
    return p.scheme == "https" and bool(p.hostname) and p.hostname.endswith(_TUNNEL_SUFFIX)

HERE = Path(__file__).resolve().parent
PROMPTS_PATH = HERE / "prompts.txt"
WEB_DIR = HERE.parent / "web"

# dataset.save_clip is an unlocked read-modify-write; serialize writers so
# concurrent Accepts can never collide on a clip id.
_write_lock = threading.Lock()

app = FastAPI(title="voice-tool recording app")

# CORS_ORIGIN may list one or more origins (comma-separated). Trailing slashes are
# stripped so "https://site.app/" and "https://site.app" both match the browser's
# slash-less Origin header.
_cors_origins = [
    o.strip().rstrip("/")
    for o in (get_settings().cors_origin or "").split(",")
    if o.strip()
]
if _cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins,
        allow_methods=["GET", "POST", "PUT"],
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


keepalive.install(app, get_settings())


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/version")
def version():
    # Non-secret deploy diagnostics: which commit is live and which CORS origins
    # it accepts. RENDER_GIT_COMMIT is injected by Render.
    return {
        "commit": os.environ.get("RENDER_GIT_COMMIT", "")[:7],
        "cors_origins": _cors_origins,
    }


@app.get("/api/prompts", dependencies=[Depends(require_passphrase)])
def get_prompts(storage=Depends(get_storage)):
    prompts = promptstore.load(storage, str(PROMPTS_PATH))
    return {"prompts": prompts, "total": len(prompts)}


@app.put("/api/prompts", dependencies=[Depends(require_passphrase)])
def put_prompts(body: Any = Body(...), storage=Depends(get_storage)):
    lines = body.get("prompts") if isinstance(body, dict) else body
    if not isinstance(lines, list) or not all(isinstance(x, str) for x in lines):
        return JSONResponse(
            status_code=422, content={"reason": "body must be a list of strings"}
        )
    with _write_lock:
        prompts = promptstore.save(storage, lines)
    return {"prompts": prompts, "total": len(prompts)}


@app.get("/api/progress", dependencies=[Depends(require_passphrase)])
def get_progress(storage=Depends(get_storage)):
    prompts = promptstore.load(storage, str(PROMPTS_PATH))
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


_SAMPLE_RE = re.compile(r"sample_step_\d+\.wav")


@app.get("/api/train/status")
def train_status(storage=Depends(get_storage)):
    return training_status.read_status(storage)


@app.get("/api/train/sample/{name}", dependencies=[Depends(require_passphrase)])
def train_sample(name: str, storage=Depends(get_storage)):
    if not _SAMPLE_RE.fullmatch(name):
        return JSONResponse(status_code=422, content={"reason": "invalid sample name"})
    try:
        data = storage.get("training/samples/" + name)
    except KeyError:
        return JSONResponse(status_code=404, content={"reason": "sample not found"})
    return StreamingResponse(iter([data]), media_type="audio/wav")


@app.post("/api/train/upload-url", dependencies=[Depends(require_passphrase)])
def train_upload_url(key: str = Body(..., embed=True), storage=Depends(get_storage)):
    if not presign.is_allowed_upload_key(key):
        return JSONResponse(status_code=422, content={"reason": "key not allowed"})
    return {"url": presign.generate_put_url(storage, key)}


@app.post("/api/voice/endpoint", dependencies=[Depends(require_passphrase)])
def register_voice_endpoint(body: Any = Body(...), storage=Depends(get_storage)):
    url = body.get("url") if isinstance(body, dict) else None
    if not isinstance(url, str) or not _valid_endpoint_url(url):
        return JSONResponse(
            status_code=422,
            content={"reason": "url must be https on a *.trycloudflare.com host"},
        )
    voice_endpoint.register(storage, url, _now())
    return {"ok": True}


@app.get("/api/voice/status")
def voice_status(storage=Depends(get_storage)):
    return {"ready": voice_endpoint.live_url(storage, _now()) is not None}


@app.post("/api/speak", dependencies=[Depends(require_passphrase)])
async def speak(body: Any = Body(...), storage=Depends(get_storage)):
    text = body.get("text") if isinstance(body, dict) else None
    if not isinstance(text, str):
        return JSONResponse(status_code=422, content={"reason": "text is required"})
    text = text.strip()
    if not text:
        return JSONResponse(status_code=422, content={"reason": "text is empty"})
    if len(text) > MAX_CHARS:
        return JSONResponse(status_code=422, content={"reason": f"text exceeds {MAX_CHARS} characters"})
    url = voice_endpoint.live_url(storage, _now())
    if not url:
        return JSONResponse(status_code=503, content={"reason": "voice offline - start your Colab session"})
    passphrase = get_settings().passphrase or ""
    try:
        wav = await run_in_threadpool(_post_speak, url, text, passphrase)
    except Exception:
        return JSONResponse(status_code=502, content={"reason": "voice upstream error"})
    return Response(content=wav, media_type="audio/wav")


# Local-dev convenience: serve the frontend. Mounted last so /api/* wins.
if WEB_DIR.is_dir():
    app.mount("/", StaticFiles(directory=str(WEB_DIR), html=True), name="web")
