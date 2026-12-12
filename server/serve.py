"""FastAPI app: prompts, clips, progress, download. Run: uvicorn serve:app"""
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
from fastapi import Body, Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

import accounts
import audio
import dataset
import keepalive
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
        allow_methods=["GET", "POST", "PUT"],
        allow_headers=["X-Voice-Passphrase", "Authorization", "Content-Type"],
        expose_headers=["Content-Disposition"],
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
    return Response(content=wav, media_type="audio/wav")


# Local-dev convenience: serve the frontend. Mounted last so /api/* wins.
if WEB_DIR.is_dir():
    app.mount("/", StaticFiles(directory=str(WEB_DIR), html=True), name="web")
