"""FastAPI app: prompts, clips, progress, download. Run: uvicorn serve:app"""
import json
import math
import os
import threading
import time
from collections import defaultdict, deque
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
import numpy as np
from fastapi import Body, Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

import accounts
import audio
import avatar_audio
import avatar_jobs
import avatar_media
import avatar_status
import dataset
import datasets as datasets_mod
import generations
import keepalive
import migrate
import portraits
import session
import voice_endpoint
from auth import verify_passphrase
from config import Settings, get_settings, make_storage
import promptstore

SESSION_TTL = 30 * 24 * 3600  # browser token: 30 days
COLAB_TTL = 180 * 24 * 3600  # Colab token: longer, pasted into a notebook

MAX_CHARS = 600  # per /api/speak request
MIN_CLIP_SECONDS = 60  # a usable voice sample must be at least this long
# Hard ceiling on the audio we buffer from the upstream Colab. 600 chars of speech
# is well under a megabyte; this caps a runaway/hostile tunnel from OOM-ing the
# small (512 MB) backend host.
MAX_AUDIO_BYTES = 8 * 1024 * 1024
_TUNNEL_SUFFIX = ".trycloudflare.com"

# Largest request body we will accept on the raw-audio upload endpoints
# (/api/noise, /api/clips). 60s of 48 kHz float32 PCM is ~11.5 MB, so 25 MB
# leaves headroom for a ~2-minute passage while still capping a hostile or
# runaway client from exhausting the small (512 MB) backend host's memory.
# Override with MAX_UPLOAD_BYTES (bytes).
MAX_UPLOAD_BYTES = int(os.environ.get("MAX_UPLOAD_BYTES") or 25 * 1024 * 1024)

# Per-IP rate limit on the expensive/upload endpoints. A sliding 60s window;
# set RATE_LIMIT_PER_MINUTE<=0 to disable (useful in tests/dev).
RATE_LIMIT_PER_MINUTE = int(os.environ.get("RATE_LIMIT_PER_MINUTE") or 60)
_RATE_WINDOW_SECONDS = 60.0

# Avatar (talking-head) input/output caps. A 256px clip is only a few MB; these
# bound a portrait, a driving-audio clip and a pushed-back video so a hostile or
# runaway client/worker cannot exhaust the small backend host. All env-overridable.
AVATAR_MAX_IMAGE_BYTES = int(os.environ.get("AVATAR_MAX_IMAGE_BYTES") or 10 * 1024 * 1024)
AVATAR_MAX_AUDIO_BYTES = int(os.environ.get("AVATAR_MAX_AUDIO_BYTES") or 25 * 1024 * 1024)
AVATAR_MAX_AUDIO_SECONDS = float(os.environ.get("AVATAR_MAX_AUDIO_SECONDS") or 120)
AVATAR_MAX_VIDEO_BYTES = int(os.environ.get("AVATAR_MAX_VIDEO_BYTES") or 100 * 1024 * 1024)


class UpstreamTooLarge(Exception):
    """The upstream voice response exceeded MAX_AUDIO_BYTES."""


class RequestTooLarge(Exception):
    """A request body exceeded MAX_UPLOAD_BYTES."""


# Indirections so tests can inject a clock and stub the upstream call.
_now = time.time


def _read_capped(chunks, cap: int = MAX_AUDIO_BYTES) -> bytes:
    """Accumulate byte chunks, aborting past `cap` instead of buffering unboundedly."""
    out = bytearray()
    for chunk in chunks:
        out += chunk
        if len(out) > cap:
            raise UpstreamTooLarge()
    return bytes(out)


def _post_speak(url: str, text: str, passphrase: str) -> bytes:
    """POST text to the live Colab endpoint; return WAV bytes. Raises on failure."""
    with httpx.stream(
        "POST",
        url.rstrip("/") + "/speak",
        json={"text": text},
        headers={"X-Voice-Passphrase": passphrase},
        timeout=httpx.Timeout(180.0, connect=10.0),
    ) as resp:
        resp.raise_for_status()
        return _read_capped(resp.iter_bytes())


def _valid_endpoint_url(url: str) -> bool:
    """Only https URLs on a cloudflared quick-tunnel host; keeps /api/speak from
    being turned into an open proxy."""
    try:
        p = urlparse(url)
    except Exception:
        return False
    return p.scheme == "https" and bool(p.hostname) and p.hostname.endswith(_TUNNEL_SUFFIX)


async def _read_body_capped(request: Request, cap: int | None = None) -> bytes:
    """Read the full request body, aborting with RequestTooLarge past `cap`.

    Rejects an honest oversized Content-Length before reading a byte, then
    streams with a running cap so a missing/lying length (e.g. chunked
    transfer) still cannot buffer unboundedly."""
    if cap is None:
        cap = MAX_UPLOAD_BYTES
    cl = request.headers.get("content-length")
    if cl is not None:
        try:
            if int(cl) > cap:
                raise RequestTooLarge()
        except ValueError:
            pass  # unparseable length: fall through to the streaming cap
    out = bytearray()
    async for chunk in request.stream():
        out += chunk
        if len(out) > cap:
            raise RequestTooLarge()
    return bytes(out)


def _too_large() -> JSONResponse:
    return JSONResponse(
        status_code=413,
        content={"reason": f"upload exceeds the {MAX_UPLOAD_BYTES}-byte limit"},
    )


# Lightweight in-memory per-IP rate limiter (no extra dependency). Maps client
# IP -> timestamps of recent hits within the sliding window; guarded by a lock
# since routes run in a threadpool.
_rate_lock = threading.Lock()
_rate_hits: dict[str, deque] = defaultdict(deque)


def _reset_rate_limits() -> None:
    """Clear all tracked hits (used by tests)."""
    with _rate_lock:
        _rate_hits.clear()


def _client_ip(request: Request) -> str:
    # Behind Render's proxy the real client is the first hop in X-Forwarded-For.
    xff = request.headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def rate_limit(request: Request) -> None:
    """FastAPI dependency: enforce RATE_LIMIT_PER_MINUTE per client IP."""
    if RATE_LIMIT_PER_MINUTE <= 0:
        return
    ip = _client_ip(request)
    now = _now()
    cutoff = now - _RATE_WINDOW_SECONDS
    with _rate_lock:
        hits = _rate_hits[ip]
        while hits and hits[0] < cutoff:
            hits.popleft()
        if len(hits) >= RATE_LIMIT_PER_MINUTE:
            raise HTTPException(status_code=429, detail="rate limit exceeded; slow down")
        hits.append(now)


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
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["X-Voice-Passphrase", "Authorization", "Content-Type"],
        expose_headers=["Content-Disposition", "X-Library-Saved"],
    )


@lru_cache(maxsize=4)
def _storage_for(settings: Settings):
    return make_storage(settings)


def get_storage(settings: Settings = Depends(get_settings)):
    return _storage_for(settings)


def require_account(
    authorization: str | None = Header(default=None),
    x_voice_passphrase: str | None = Header(default=None),
) -> str | None:
    """Resolve the caller. A valid Bearer token -> its account id. Otherwise the
    shared passphrase -> None (owner / global, Phase 1 transitional). Else 401.
    Never log the token or passphrase."""
    s = get_settings()
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
        if s.auth_token_secret:
            account_id = session.verify(token, _now(), s.auth_token_secret)
            if account_id is not None:
                return account_id
        raise HTTPException(status_code=401, detail="Invalid token")
    if verify_passphrase(x_voice_passphrase, s):
        return None
    raise HTTPException(status_code=401, detail="Not authenticated")


@app.post("/api/auth/signup")
def auth_signup(body: Any = Body(...), storage=Depends(get_storage)):
    s = get_settings()
    if not isinstance(body, dict):
        return JSONResponse(status_code=422, content={"reason": "invalid body"})
    try:
        # Serialize the index read-modify-write so concurrent sign-ups cannot
        # clobber each other or slip past the cap (runs in a threadpool).
        with _write_lock:
            acct = accounts.create(
                storage,
                body.get("email", ""),
                body.get("password", ""),
                body.get("name", ""),
                body.get("phone"),
                max_accounts=s.max_accounts,
                now=_now(),
            )
    except accounts.EmailTaken:
        return JSONResponse(status_code=409, content={"reason": "that email already has an account"})
    except accounts.CapReached:
        return JSONResponse(status_code=403, content={"reason": "sign-ups are closed"})
    except accounts.InvalidInput:
        return JSONResponse(status_code=422, content={"reason": "email, password and name are required"})
    token = session.issue(acct["id"], _now(), s.auth_token_secret or "", SESSION_TTL)
    return {"token": token, "account": acct}


@app.post("/api/auth/login")
def auth_login(body: Any = Body(...), storage=Depends(get_storage)):
    s = get_settings()
    email = body.get("email", "") if isinstance(body, dict) else ""
    password = body.get("password", "") if isinstance(body, dict) else ""
    acct = accounts.verify(storage, email, password)
    if acct is None:
        return JSONResponse(status_code=401, content={"reason": "wrong email or password"})
    token = session.issue(acct["id"], _now(), s.auth_token_secret or "", SESSION_TTL)
    return {"token": token, "account": acct}


@app.get("/api/auth/me")
def auth_me(account_id: str | None = Depends(require_account), storage=Depends(get_storage)):
    if account_id is None:
        return JSONResponse(status_code=401, content={"reason": "no account"})
    acct = accounts.get(storage, account_id)
    if acct is None:
        return JSONResponse(status_code=401, content={"reason": "no account"})
    return {"account": acct}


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


def require_account_id(account_id: str | None = Depends(require_account)) -> str:
    """Like require_account, but rejects passphrase-only callers: a real account
    token is required because the response is scoped to one account's storage."""
    if account_id is None:
        raise HTTPException(status_code=401, detail="account token required")
    return account_id


def _dataset_prefix(account_id: str) -> str:
    return accounts.account_base(account_id) + "dataset/"


@app.get("/api/auth/colab-token")
def auth_colab_token(account_id: str = Depends(require_account_id)):
    s = get_settings()
    token = session.issue(account_id, _now(), s.auth_token_secret or "", COLAB_TTL)
    return {"token": token}


@app.get("/api/voice/passphrase")
def auth_voice_passphrase(account_id: str = Depends(require_account_id)):
    """Lets the account's Colab notebook fetch the shared voice passphrase with
    just its Colab token, so the user stores only COLAB_TOKEN (not the passphrase
    too). Account token required (require_account_id rejects passphrase-only
    callers). Never logged."""
    return {"passphrase": get_settings().passphrase or ""}


@app.get("/api/prompts")
def get_prompts(account_id: str = Depends(require_account_id), storage=Depends(get_storage)):
    prompts = promptstore.load(storage, str(PROMPTS_PATH), prefix=accounts.account_base(account_id))
    return {"prompts": prompts, "total": len(prompts)}


@app.put("/api/prompts")
def put_prompts(account_id: str = Depends(require_account_id), body: Any = Body(...), storage=Depends(get_storage)):
    lines = body.get("prompts") if isinstance(body, dict) else body
    if not isinstance(lines, list) or not all(isinstance(x, str) for x in lines):
        return JSONResponse(
            status_code=422, content={"reason": "body must be a list of strings"}
        )
    with _write_lock:
        prompts = promptstore.save(storage, lines, prefix=accounts.account_base(account_id))
    return {"prompts": prompts, "total": len(prompts)}


@app.get("/api/progress")
def get_progress(account_id: str = Depends(require_account_id), storage=Depends(get_storage)):
    prompts = promptstore.load(storage, str(PROMPTS_PATH), prefix=accounts.account_base(account_id))
    progress = dataset.load_progress(storage, prefix=_dataset_prefix(account_id))
    return {
        "next_index": dataset.resume_index(prompts, progress),
        "recorded": list(progress.keys()),
        "total": len(prompts),
    }


def _bad_rate() -> JSONResponse:
    return JSONResponse(
        status_code=422, content={"reason": "src_rate must be a positive integer"}
    )


@app.post("/api/noise")
async def post_noise(
    request: Request,
    src_rate: int,
    account_id: str = Depends(require_account_id),
    _rl: None = Depends(rate_limit),
):
    if src_rate <= 0:
        return _bad_rate()
    try:
        raw = await _read_body_capped(request)
    except RequestTooLarge:
        return _too_large()
    samples = _pcm(raw)
    with _write_lock:
        rms = audio.noise_floor_rms(samples)
    return {"noise_rms": _finite(rms)}


@app.post("/api/clips")
async def post_clip(
    request: Request,
    src_rate: int,
    prompt_text: str,
    noise_rms: float | None = None,
    account_id: str = Depends(require_account_id),
    storage=Depends(get_storage),
    _rl: None = Depends(rate_limit),
):
    if src_rate <= 0:
        return _bad_rate()
    try:
        raw = await _read_body_capped(request)
    except RequestTooLarge:
        return _too_large()
    samples = _pcm(raw)
    if len(samples) / src_rate < MIN_CLIP_SECONDS:
        return JSONResponse(
            status_code=422,
            content={"reason": f"recording must be at least {MIN_CLIP_SECONDS} seconds"},
        )
    with _write_lock:
        # Lift a quiet, low-gain capture to a healthy level before judging it, so
        # an audible-but-quiet read is not rejected as "too quiet". The noise
        # reference is scaled by the same gain to keep the SNR check honest.
        samples, gain = audio.normalize(samples)
        scaled_noise = noise_rms * gain if noise_rms else noise_rms
        q = audio.check_quality(samples, src_rate, scaled_noise)
        if q.hard_reject:
            return JSONResponse(
                status_code=422, content={"reason": q.reason, "metrics": _metrics(q)}
            )
        training, master = audio.convert_clip(samples, src_rate)
        rec = dataset.save_clip(
            storage, prompt_text, training, master, q.warning, prefix=_dataset_prefix(account_id)
        )
    return {
        "clip_id": rec.clip_id,
        "wav_path": rec.wav_path,
        "warning": q.warning,
        "metrics": _metrics(q),
    }


@app.get("/api/download")
def download(account_id: str = Depends(require_account_id), storage=Depends(get_storage)):
    return StreamingResponse(
        dataset.build_zip_stream(storage, prefix=_dataset_prefix(account_id)),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="voice-dataset.zip"'},
    )


@app.post("/api/voice/endpoint")
def register_voice_endpoint(account_id: str = Depends(require_account_id), body: Any = Body(...), storage=Depends(get_storage)):
    url = body.get("url") if isinstance(body, dict) else None
    if not isinstance(url, str) or not _valid_endpoint_url(url):
        return JSONResponse(
            status_code=422,
            content={"reason": "url must be https on a *.trycloudflare.com host"},
        )
    voice_endpoint.register(storage, url, _now(), prefix=accounts.account_base(account_id))
    return {"ok": True}


@app.get("/api/voice/status")
def voice_status(account_id: str = Depends(require_account_id), storage=Depends(get_storage)):
    live = voice_endpoint.live_url(storage, _now(), prefix=accounts.account_base(account_id))
    return {"ready": live is not None}


@app.post("/api/speak")
async def speak(
    account_id: str = Depends(require_account_id),
    body: Any = Body(...),
    storage=Depends(get_storage),
    _rl: None = Depends(rate_limit),
):
    text = body.get("text") if isinstance(body, dict) else None
    if not isinstance(text, str):
        return JSONResponse(status_code=422, content={"reason": "text is required"})
    text = text.strip()
    if not text:
        return JSONResponse(status_code=422, content={"reason": "text is empty"})
    if len(text) > MAX_CHARS:
        return JSONResponse(status_code=422, content={"reason": f"text exceeds {MAX_CHARS} characters"})
    url = voice_endpoint.live_url(storage, _now(), prefix=accounts.account_base(account_id))
    if not url:
        return JSONResponse(status_code=503, content={"reason": "voice offline - start your Colab session"})
    passphrase = get_settings().passphrase or ""
    try:
        wav = await run_in_threadpool(_post_speak, url, text, passphrase)
    except httpx.TimeoutException:
        return JSONResponse(
            status_code=504,
            content={"reason": "voice timed out - the model was slow to start; try a shorter script, then try again"},
        )
    except httpx.HTTPStatusError as e:
        return JSONResponse(status_code=502, content={"reason": f"voice upstream returned {e.response.status_code}"})
    except httpx.RequestError:
        return JSONResponse(status_code=502, content={"reason": "voice unreachable - is the Colab tab still open?"})
    except Exception:
        return JSONResponse(status_code=502, content={"reason": "voice upstream error"})
    # Persist to the account's audio library, best-effort: a save failure must not
    # change the 200 audio response. The header tells the browser whether it saved.
    # Held under _write_lock like every other index write (the index is a
    # read-modify-write + prune, so concurrent saves would otherwise lost-update).
    with _write_lock:
        saved = generations.save_generation(storage, account_id, text=text, wav_bytes=wav, now=_now())
    return Response(
        content=wav, media_type="audio/wav",
        headers={"X-Library-Saved": "true" if saved else "false"},
    )


@app.get("/api/generations")
def list_generations(account_id: str = Depends(require_account_id), storage=Depends(get_storage)):
    return {"generations": generations.list_generations(storage, account_id)}


@app.get("/api/generations/{gid}/audio")
def get_generation_audio(gid: str, account_id: str = Depends(require_account_id), storage=Depends(get_storage)):
    try:
        wav = generations.get_generation_audio(storage, account_id, gid)
    except KeyError:
        return JSONResponse(status_code=404, content={"reason": "generation not found"})
    return Response(content=wav, media_type="audio/wav")


@app.delete("/api/generations/{gid}")
def delete_generation(gid: str, account_id: str = Depends(require_account_id), storage=Depends(get_storage)):
    with _write_lock:
        generations.delete_generation(storage, account_id, gid)
    return Response(status_code=204)


# --- Avatar (talking-head) jobs: portraits, async generation, worker pull ---
#
# Avatar rendering takes minutes on a 4 GB GPU, so it is a job queue, not a
# synchronous proxy like /api/speak. The local worker authenticates with the
# SAME account token as everything else - there is no separate worker credential
# to leak to the frontend - and pulls jobs, uploads the finished MP4, and reports
# status. The existing /api/speak path and voice tunnel are untouched.


def _resolve_driving_audio(storage, account_id: str, audio_ref: dict) -> bytes:
    """Fetch the WAV a job is driven by. Raises KeyError if the reference is dead."""
    if isinstance(audio_ref, dict) and audio_ref.get("type") == "generation":
        return generations.get_generation_audio(storage, account_id, audio_ref["id"])
    return avatar_audio.get_upload(storage, account_id, audio_ref["id"])


@app.post("/api/avatar/portraits")
async def upload_portrait(
    image: UploadFile = File(...),
    account_id: str = Depends(require_account_id),
    storage=Depends(get_storage),
    _rl: None = Depends(rate_limit),
):
    data = await image.read(AVATAR_MAX_IMAGE_BYTES + 1)
    if len(data) > AVATAR_MAX_IMAGE_BYTES:
        return _too_large()
    check = avatar_media.validate_portrait_image(data, max_bytes=AVATAR_MAX_IMAGE_BYTES)
    if not check.ok:
        return JSONResponse(status_code=400, content={"reason": check.reason})
    with _write_lock:
        rec = portraits.save_portrait(
            storage, account_id, data=data, ext=check.ext,
            content_type=check.content_type, now=_now(),
        )
    return JSONResponse(status_code=201, content=rec)


@app.get("/api/avatar/portraits")
def list_portraits_route(account_id: str = Depends(require_account_id), storage=Depends(get_storage)):
    return {"portraits": portraits.list_portraits(storage, account_id)}


@app.get("/api/avatar/portraits/{pid}")
def get_portrait_route(pid: str, account_id: str = Depends(require_account_id), storage=Depends(get_storage)):
    try:
        data, ctype = portraits.get_portrait(storage, account_id, pid)
    except KeyError:
        return JSONResponse(status_code=404, content={"reason": "portrait not found"})
    return Response(content=data, media_type=ctype)


@app.delete("/api/avatar/portraits/{pid}")
def delete_portrait_route(pid: str, account_id: str = Depends(require_account_id), storage=Depends(get_storage)):
    with _write_lock:
        portraits.delete_portrait(storage, account_id, pid)
    return Response(status_code=204)


@app.post("/api/avatar/audio")
async def upload_driving_audio(
    audio_file: UploadFile = File(..., alias="audio"),
    account_id: str = Depends(require_account_id),
    storage=Depends(get_storage),
    _rl: None = Depends(rate_limit),
):
    data = await audio_file.read(AVATAR_MAX_AUDIO_BYTES + 1)
    if len(data) > AVATAR_MAX_AUDIO_BYTES:
        return _too_large()
    check = avatar_media.validate_driving_wav(
        data, max_seconds=AVATAR_MAX_AUDIO_SECONDS, max_bytes=AVATAR_MAX_AUDIO_BYTES
    )
    if not check.ok:
        return JSONResponse(status_code=400, content={"reason": check.reason})
    with _write_lock:
        aid = avatar_audio.save_upload(storage, account_id, data, _now())
    return JSONResponse(status_code=201, content={"id": aid, "type": "upload"})


@app.post("/api/avatar/generate")
def avatar_generate(account_id: str = Depends(require_account_id), body: Any = Body(...), storage=Depends(get_storage)):
    if not isinstance(body, dict):
        return JSONResponse(status_code=422, content={"reason": "invalid body"})
    audio_ref = body.get("audio")
    portrait_id = body.get("portrait_id")
    try:
        avatar_jobs._validate_audio(audio_ref)
    except avatar_jobs.InvalidJob as e:
        return JSONResponse(status_code=422, content={"reason": str(e)})
    # Fail fast if the referenced inputs are not this account's.
    try:
        _resolve_driving_audio(storage, account_id, audio_ref)
    except KeyError:
        return JSONResponse(status_code=404, content={"reason": "audio not found"})
    try:
        portraits.get_portrait(storage, account_id, portrait_id)
    except KeyError:
        return JSONResponse(status_code=404, content={"reason": "portrait not found"})
    try:
        with _write_lock:
            job = avatar_jobs.create_job(
                storage, account_id, audio=audio_ref, portrait_id=portrait_id,
                resolution=body.get("resolution", 256), settings=body.get("settings"), now=_now(),
            )
    except avatar_jobs.InvalidJob as e:
        return JSONResponse(status_code=422, content={"reason": str(e)})
    return JSONResponse(status_code=201, content=avatar_jobs.public_job(job))


@app.get("/api/avatar/jobs")
def list_avatar_jobs(account_id: str = Depends(require_account_id), storage=Depends(get_storage)):
    return {"jobs": [avatar_jobs.public_job(j) for j in avatar_jobs.list_jobs(storage, account_id)]}


@app.get("/api/avatar/jobs/{jid}")
def get_avatar_job(jid: str, account_id: str = Depends(require_account_id), storage=Depends(get_storage)):
    try:
        job = avatar_jobs.get_job(storage, account_id, jid)
    except KeyError:
        return JSONResponse(status_code=404, content={"reason": "job not found"})
    return avatar_jobs.public_job(job)


@app.get("/api/avatar/jobs/{jid}/audio")
def get_avatar_job_audio(jid: str, account_id: str = Depends(require_account_id), storage=Depends(get_storage)):
    try:
        job = avatar_jobs.get_job(storage, account_id, jid)
        wav = _resolve_driving_audio(storage, account_id, job["audio"])
    except KeyError:
        return JSONResponse(status_code=404, content={"reason": "audio not found"})
    return Response(content=wav, media_type="audio/wav")


@app.get("/api/avatar/jobs/{jid}/video")
def get_avatar_video(jid: str, account_id: str = Depends(require_account_id), storage=Depends(get_storage)):
    try:
        mp4 = avatar_jobs.get_video(storage, account_id, jid)
    except KeyError:
        return JSONResponse(status_code=404, content={"reason": "video not ready"})
    return Response(
        content=mp4, media_type="video/mp4",
        headers={"Content-Disposition": f'inline; filename="avatar-{jid}.mp4"'},
    )


@app.delete("/api/avatar/jobs/{jid}")
def delete_avatar_job(jid: str, account_id: str = Depends(require_account_id), storage=Depends(get_storage)):
    try:
        job = avatar_jobs.get_job(storage, account_id, jid)
    except KeyError:
        return JSONResponse(status_code=404, content={"reason": "job not found"})
    with _write_lock:
        if job["status"] in avatar_jobs.ACTIVE:
            job = avatar_jobs.cancel_job(storage, account_id, jid, _now())
            return avatar_jobs.public_job(job)
        avatar_jobs.delete_job(storage, account_id, jid)
    return Response(status_code=204)


@app.get("/api/avatar/status")
def avatar_status_route(account_id: str = Depends(require_account_id), storage=Depends(get_storage)):
    """Whether this account's local avatar worker is online with a ready engine.
    The UI gates talking-video generation on this so it never pretends to render
    while the engine is unavailable."""
    return avatar_status.status(storage, account_id, _now())


@app.post("/api/avatar/worker/heartbeat")
def worker_announce(account_id: str = Depends(require_account_id), body: Any = Body(default=None), storage=Depends(get_storage)):
    engine_ready = bool(body.get("engine_ready")) if isinstance(body, dict) else False
    with _write_lock:
        avatar_status.register(storage, account_id, _now(), engine_ready)
    return {"ok": True}


@app.post("/api/avatar/worker/claim")
def worker_claim(account_id: str = Depends(require_account_id), storage=Depends(get_storage)):
    with _write_lock:
        job = avatar_jobs.claim_next(storage, account_id, _now())
    if job is None:
        return Response(status_code=204)
    return job  # full record: the worker needs the audio/portrait references


@app.post("/api/avatar/worker/jobs/{jid}/heartbeat")
def worker_heartbeat(jid: str, account_id: str = Depends(require_account_id), body: Any = Body(default=None), storage=Depends(get_storage)):
    progress = body.get("progress") if isinstance(body, dict) else None
    try:
        with _write_lock:
            job = avatar_jobs.heartbeat(storage, account_id, jid, _now(), progress=progress)
    except KeyError:
        return JSONResponse(status_code=404, content={"reason": "job not found"})
    return {"cancel_requested": bool(job.get("cancel_requested")), "status": job["status"]}


@app.post("/api/avatar/worker/jobs/{jid}/complete")
async def worker_complete(
    jid: str,
    video: UploadFile = File(...),
    account_id: str = Depends(require_account_id),
    storage=Depends(get_storage),
):
    data = await video.read(AVATAR_MAX_VIDEO_BYTES + 1)
    if len(data) > AVATAR_MAX_VIDEO_BYTES:
        return _too_large()
    try:
        with _write_lock:
            job = avatar_jobs.complete_job(storage, account_id, jid, video_bytes=data, now=_now())
    except KeyError:
        return JSONResponse(status_code=404, content={"reason": "job not found"})
    return avatar_jobs.public_job(job)


@app.post("/api/avatar/worker/jobs/{jid}/fail")
def worker_fail(jid: str, account_id: str = Depends(require_account_id), body: Any = Body(...), storage=Depends(get_storage)):
    error = body.get("error") if isinstance(body, dict) else None
    recoverable = bool(body.get("recoverable")) if isinstance(body, dict) else False
    if not isinstance(error, str) or not error:
        return JSONResponse(status_code=422, content={"reason": "error is required"})
    try:
        with _write_lock:
            job = avatar_jobs.fail_job(storage, account_id, jid, error=error, now=_now(), recoverable=recoverable)
    except KeyError:
        return JSONResponse(status_code=404, content={"reason": "job not found"})
    return avatar_jobs.public_job(job)


# --- Dataset manager (Phase 3): datasets -> sessions -> segments ---


@app.get("/api/datasets")
def list_datasets(account_id: str = Depends(require_account_id), storage=Depends(get_storage)):
    return {"datasets": datasets_mod.list_datasets(storage, account_id)}


@app.post("/api/migrate")
def run_migration(account_id: str = Depends(require_account_id), storage=Depends(get_storage)):
    with _write_lock:
        report = migrate.migrate_legacy(storage, account_id, _now())
    return {"report": report}


@app.post("/api/datasets")
def create_dataset(account_id: str = Depends(require_account_id), body: Any = Body(...), storage=Depends(get_storage)):
    name = body.get("name") if isinstance(body, dict) else None
    try:
        with _write_lock:
            entry = datasets_mod.create_dataset(storage, account_id, name or "", _now())
    except datasets_mod.InvalidInput as e:
        return JSONResponse(status_code=422, content={"reason": str(e)})
    return JSONResponse(status_code=201, content=entry)


@app.patch("/api/datasets/{dsid}")
def patch_dataset(dsid: str, account_id: str = Depends(require_account_id), body: Any = Body(...), storage=Depends(get_storage)):
    if not isinstance(body, dict):
        return JSONResponse(status_code=422, content={"reason": "invalid body"})
    try:
        with _write_lock:
            if "name" in body:
                datasets_mod.rename_dataset(storage, account_id, dsid, body.get("name") or "")
            if body.get("active") is True:
                datasets_mod.set_active(storage, account_id, dsid)
            if "segment_config" in body:
                cfg = body.get("segment_config")
                if not isinstance(cfg, dict):
                    return JSONResponse(status_code=422, content={"reason": "segment_config must be an object"})
                datasets_mod.update_segment_config(storage, account_id, dsid, cfg)
            manifest = datasets_mod.get_manifest(storage, account_id, dsid)
            entry = next((e for e in datasets_mod.list_datasets(storage, account_id) if e["id"] == dsid), None)
    except datasets_mod.DatasetNotFound:
        return JSONResponse(status_code=404, content={"reason": "dataset not found"})
    except datasets_mod.InvalidInput as e:
        return JSONResponse(status_code=422, content={"reason": str(e)})
    return {**(entry or {}), "segment_config": manifest["segment_config"]}


@app.delete("/api/datasets/{dsid}")
def delete_dataset(dsid: str, account_id: str = Depends(require_account_id), storage=Depends(get_storage)):
    try:
        with _write_lock:
            datasets_mod.get_manifest(storage, account_id, dsid)  # 404 if not this account's
            report = datasets_mod.delete_dataset(storage, account_id, dsid)
    except datasets_mod.DatasetNotFound:
        return JSONResponse(status_code=404, content={"reason": "dataset not found"})
    if report["failed"]:
        # Some objects could not be removed; the dataset is kept so the caller can retry.
        return JSONResponse(status_code=409, content=report)
    return report


@app.post("/api/datasets/{dsid}/sessions")
def create_session(dsid: str, account_id: str = Depends(require_account_id), body: Any = Body(...), storage=Depends(get_storage)):
    if not isinstance(body, dict):
        return JSONResponse(status_code=422, content={"reason": "invalid body"})
    try:
        with _write_lock:
            s = datasets_mod.create_session(
                storage, account_id, dsid, body.get("source", ""), body.get("original_name"), _now()
            )
    except datasets_mod.DatasetNotFound:
        return JSONResponse(status_code=404, content={"reason": "dataset not found"})
    except datasets_mod.InvalidInput as e:
        return JSONResponse(status_code=422, content={"reason": str(e)})
    return JSONResponse(status_code=201, content=s)


@app.post("/api/datasets/{dsid}/segments")
async def add_segment(
    dsid: str,
    audio_file: UploadFile = File(..., alias="audio"),
    transcript: str = Form(""),
    transcript_source: str = Form("typed"),
    duration_s: float = Form(...),
    quality: str = Form(...),
    session_id: str = Form(...),
    idempotency_key: str = Form(...),
    account_id: str = Depends(require_account_id),
    storage=Depends(get_storage),
    _rl: None = Depends(rate_limit),
):
    data = await audio_file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        return _too_large()
    try:
        quality_obj = json.loads(quality)
        if not isinstance(quality_obj, dict):
            raise ValueError
    except ValueError:
        return JSONResponse(status_code=422, content={"reason": "quality must be a JSON object"})
    try:
        manifest = datasets_mod.get_manifest(storage, account_id, dsid)
    except datasets_mod.DatasetNotFound:
        return JSONResponse(status_code=404, content={"reason": "dataset not found"})
    except datasets_mod.ManifestCorrupt:
        return JSONResponse(status_code=409, content={"reason": "dataset manifest is unreadable"})
    check = audio.validate_training_wav(data, max_seconds=manifest["segment_config"]["max_s"])
    if not check.ok:
        return JSONResponse(status_code=400, content={"reason": check.reason})
    try:
        with _write_lock:
            result = datasets_mod.add_segment(
                storage, account_id, dsid,
                wav_bytes=data, transcript=transcript, transcript_source=transcript_source,
                duration_s=duration_s, quality=quality_obj, session_id=session_id,
                idempotency_key=idempotency_key, now=_now(),
            )
    except datasets_mod.IdempotencyConflict:
        return JSONResponse(status_code=409, content={"reason": "idempotency key reused with different audio"})
    return JSONResponse(status_code=201, content=result)


@app.get("/api/datasets/{dsid}/export")
def export_dataset(dsid: str, account_id: str = Depends(require_account_id), storage=Depends(get_storage)):
    try:
        datasets_mod.get_manifest(storage, account_id, dsid)
    except datasets_mod.DatasetNotFound:
        return JSONResponse(status_code=404, content={"reason": "dataset not found"})
    return StreamingResponse(
        datasets_mod.build_export_stream(storage, account_id, dsid),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="voice-dataset.zip"'},
    )


@app.get("/api/datasets/{dsid}/segments")
def list_segments(dsid: str, account_id: str = Depends(require_account_id), storage=Depends(get_storage)):
    try:
        datasets_mod.get_manifest(storage, account_id, dsid)
    except datasets_mod.DatasetNotFound:
        return JSONResponse(status_code=404, content={"reason": "dataset not found"})
    return {"segments": datasets_mod.list_segments(storage, account_id, dsid)}


@app.get("/api/datasets/{dsid}/segments/{sid}/audio")
def get_segment_audio(dsid: str, sid: str, account_id: str = Depends(require_account_id), storage=Depends(get_storage)):
    try:
        wav = datasets_mod.get_segment_audio(storage, account_id, dsid, sid)
    except datasets_mod.SegmentNotFound:
        return JSONResponse(status_code=404, content={"reason": "segment not found"})
    return Response(content=wav, media_type="audio/wav")


@app.patch("/api/datasets/{dsid}/segments/{sid}")
def patch_segment(dsid: str, sid: str, account_id: str = Depends(require_account_id), body: Any = Body(...), storage=Depends(get_storage)):
    if not isinstance(body, dict) or not isinstance(body.get("transcript"), str):
        return JSONResponse(status_code=422, content={"reason": "transcript is required"})
    try:
        with _write_lock:
            seg = datasets_mod.update_transcript(storage, account_id, dsid, sid, body["transcript"], _now())
    except datasets_mod.SegmentNotFound:
        return JSONResponse(status_code=404, content={"reason": "segment not found"})
    return seg


@app.delete("/api/datasets/{dsid}/segments/{sid}")
def delete_segment(dsid: str, sid: str, account_id: str = Depends(require_account_id), storage=Depends(get_storage)):
    try:
        with _write_lock:
            datasets_mod.delete_segment(storage, account_id, dsid, sid)
    except datasets_mod.SegmentNotFound:
        return JSONResponse(status_code=404, content={"reason": "segment not found"})
    return Response(status_code=204)


# Local-dev convenience: serve the frontend. Mounted last so /api/* wins.
if WEB_DIR.is_dir():
    app.mount("/", StaticFiles(directory=str(WEB_DIR), html=True), name="web")
