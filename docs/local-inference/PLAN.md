# Local Windows GPT-SoVITS Inference - Design & Plan

**Status:** approved (prose plan, 2026-12-17). Zero-cost architecture; no paid
infrastructure, no subscription.

**Goal:** run GPT-SoVITS inference on the operator's own Windows PC (NVIDIA
RTX 2050, 4 GB VRAM) and expose it to the existing cloud backend over a free
Cloudflare quick tunnel, so the Voice Tool can speak in a cloned voice without
paying for GPU hosting. Backblaze B2 stores fine-tuned weights for later; the
system starts in zero-shot mode from a reference clip.

## Hard constraints

- **Preserve** the existing F5-TTS Colab path and every working feature. The
  local service is an *additional* upstream, selected the same way the Colab
  notebook is (per-account endpoint registry). Nothing in the F5-TTS flow
  changes.
- **Zero cost:** no paid services, no subscriptions. Cloudflare quick tunnel
  (no account, no domain), free B2 tier, the operator's own PC.
- **The PC must be on and online** for the voice to be available - same
  availability model as the Colab tab today.
- **No secrets exposed:** B2 keys, the voice passphrase, and tokens live only
  in local environment variables on the PC and in the backend's env. Never in
  the frontend, logs, or git. `samples/`, `*.wav`, weights, and venvs stay
  gitignored.
- **No readiness claim until benchmarked.** GPU FP16 on 4 GB is treated as
  *unproven* until Phase 1 measures it on the actual card.

## Architecture

```
web/ (Vercel)
  -> FastAPI /api/speak  (Render, CPU, UNCHANGED proxy seam)
       -> per-account live upstream URL from the endpoint registry
            -> Cloudflare quick tunnel  (https://<random>.trycloudflare.com)
                 -> local inference service  (Windows PC, uvicorn)
                      -> GPT-SoVITS v2 inference (FP16 GPU, CPU fallback)
                      -> voice assets, lazy-loaded + cached:
                           - zero-shot: reference clip (now)
                           - fine-tuned: GPT + SoVITS weights from B2 (later)
registry: the local service POSTs its tunnel URL to /api/voice/endpoint
          every ~120s (heartbeat), exactly like training/voice_clone.ipynb.
```

The backend stays agnostic to what answers behind the registered URL. Swapping
the local PC for a hosted GPU later (Modal, RunPod, etc.) means standing up a
service that answers the **same passphrase-gated `POST /speak`** and registers
itself - no application change. That is the provider-swap seam (requirement 11).

### Why this reuses the existing seam

`server/serve.py:/api/speak` already: resolves a per-account fresh URL from
`voice_endpoint.live_url` (5-min TTL), proxies `POST {text}` with an
`X-Voice-Passphrase` header via `_post_speak`, streams the WAV back, and saves
it to the generations library. `training/backend_client.py` already implements
`register_endpoint`, `fetch_passphrase`, and `download_dataset` against the
backend using a per-account Colab token and **no B2 key**. The local service is
a Windows re-host of that same client contract with GPT-SoVITS behind it.

Because we start with a Cloudflare **quick** tunnel (`*.trycloudflare.com`), the
backend's `_valid_endpoint_url` allowlist (serve.py:93) already accepts it, so
**no backend change is required** to start. A named tunnel (custom hostname)
would need that allowlist relaxed - deferred until a domain is configured.

## Voice asset resolution (zero-shot now, fine-tuned later)

A single resolver maps a voice identifier -> local asset paths, lazy-loading
and caching so nothing is downloaded per request:

- **Zero-shot (now):** reference clip + its transcript. Source via the backend's
  existing `/api/download` zip (no B2 key needed), matching the Colab pattern.
- **Fine-tuned (later):** GPT (`*.ckpt`) + SoVITS (`*.pth`) checkpoints from a
  **private B2 prefix** per voice, using a dedicated **read-only** B2 key held
  as a local env secret. Downloaded once, cached on local disk, reused.

The `POST /speak` contract carries an optional voice identifier so the resolver
can pick the right assets and enforce **per-account access control**
(requirement 9): a request may only use assets belonging to its own account.
One-voice-per-account today (the operator's own account); the identifier keeps
multi-voice open without an API change.

## Component / file structure (all new, additive)

```
local_service/                 # the Windows inference service (new)
  app.py                       # uvicorn/FastAPI: /speak, /health; passphrase auth
  inference.py                 # thin wrapper over GPT-SoVITS inference (NO reimpl)
  assets.py                    # voice asset resolver: zero-shot + B2, lazy + cache
  b2.py                        # read-only B2 download (boto3), cache to disk
  register.py                  # tunnel-URL registration + 120s heartbeat (reuses
                               #   the backend_client contract)
  config.py                    # env-only settings; never logs secrets
  benchmark.py                 # Phase 1 CPU-vs-GPU benchmark harness
  tests/                       # pytest: pure logic (resolver, config, register)
docs/local-inference/
  PLAN.md                      # this file
  01-install-windows.md        # Phase 0: install GPT-SoVITS on Windows
  02-run-benchmark.md          # Phase 1: how to run benchmark.py (added in P1)
  03-cloudflare-tunnel.md      # Phase 3: quick tunnel + autostart (added in P3)
  04-env-and-secrets.md        # all env vars, where each lives (added in P2/P5)
```

Backend (`server/`) stays **unchanged** while we use a quick tunnel. The F5-TTS
Colab notebook and `training/` stay unchanged.

## Phases (each ends with a report of changed files + tests)

- **Phase 0 - Install (docs).** Install GPT-SoVITS v2 on Windows, get base
  pretrained models, confirm one zero-shot synthesis works from a reference
  clip. Deliverable: `01-install-windows.md`. (You run it; I can't reach the GPU.)
- **Phase 1 - Benchmark gate.** `local_service/benchmark.py` + `02-run-benchmark.md`.
  You run it on the RTX 2050: CPU vs GPU FP16, short vs long text, recording
  real-time factor, peak VRAM, generation time, and OOM behaviour. Output: the
  mode we ship, and whether BERT/feature-extractor move to CPU to fit 4 GB.
  **No readiness claim before this passes.**
- **Phase 2 - Local inference adapter.** `local_service/app.py` + `inference.py`
  + `config.py` + tests. Passphrase-gated `POST /speak {text, voice} -> WAV`,
  wraps GPT-SoVITS (no reimplementation), request validation, generation
  timeout, request cap, `/health`, WAV output matching the app.
- **Phase 3 - Tunnel + autostart.** `register.py` + heartbeat, `03-cloudflare-tunnel.md`
  (quick tunnel + Task Scheduler/NSSM autostart so service + tunnel start with
  Windows).
- **Phase 4 - B2 asset layer.** `assets.py` + `b2.py`: zero-shot resolution now,
  fine-tuned weight download + cache from a read-only B2 prefix, per-account
  access control. `04-env-and-secrets.md`.
- **Phase 5 - End-to-end + report.** Full web -> speak -> WAV-in-library test
  with the tunnel live; the benchmark report; readiness statement (only if the
  benchmark passed).

## Secrets / env (never in frontend, logs, or git)

**Local PC (environment variables or a gitignored `.env` the service reads):**
- `VOICE_BACKEND_URL` - the Render backend base URL.
- `VOICE_COLAB_TOKEN` - the per-account token (profile menu -> Copy Colab token);
  used to register and to fetch the passphrase, exactly like the notebook.
- `B2_KEY_ID`, `B2_APP_KEY`, `B2_BUCKET`, `B2_ENDPOINT` - **read-only** B2 key,
  used only when loading fine-tuned weights (Phase 4). Not needed for zero-shot.

**Backend (Render) - unchanged for the quick-tunnel path.** `VOICE_PASSPHRASE`
already gates `/speak`; the local service fetches it via `/api/voice/passphrase`.

## Open risks (carried into the benchmark)

1. **4 GB VRAM is borderline** for GPT-SoVITS v2. FP16 (`is_half=True`) and
   short inputs likely fit; long inputs may OOM. Mitigation: keep BERT +
   feature-extractor on CPU if needed; cap input length. Proven in Phase 1.
2. **TorchCodec:** `torchaudio.load` needs TorchCodec on torchaudio >= 2.9. The
   official Windows integrated package pins a compatible torch that avoids this;
   if installing from source, this must be handled. Checked in Phase 0/1.
3. **Cold start:** first synthesis after boot pays model load (+ weight download
   when fine-tuned). Cached afterward. Surfaced to the backend as a timeout, not
   hidden.
4. **Availability:** voice is offline whenever the PC is off/asleep - same model
   as the Colab tab. `/api/voice/status` already reports this.

---

# Addendum - Talking-avatar (SadTalker) integration

**Status:** approved (2026-12-17). Benchmark-independent components built and
tested; the real SadTalker engine is gated on the RTX 2050 benchmark. Same
zero-cost, preserve-everything constraints as above.

**Goal:** one unified "Voice Studio" - text -> cloned voice (GPT-SoVITS) ->
portrait + that audio -> talking-head MP4 (SadTalker) -> preview/download, all on
the operator's own PC, nothing paid, no existing feature broken.

## Why async + pull-based (approved decisions)

SadTalker takes minutes - far longer than the `/api/speak` sync proxy or the
Render/tunnel timeouts allow. So avatar work is **async job-based** with polling,
and a **pull-based local worker** claims jobs (it authenticates with the account
token - no separate worker credential, no held-open HTTP across the tunnel). One
**shared GPU process** with a single lock means GPT-SoVITS and SadTalker never do
GPU inference at the same time on 4 GB.

## Component / file structure (all additive)

```
server/                          # backend, additive only
  avatar_jobs.py                 # account-isolated job store (lease-based claim)
  portraits.py                   # portrait face library
  avatar_audio.py                # uploaded driving-audio store
  avatar_media.py                # content-based image/WAV validation
  avatar_status.py               # worker availability signal (gates the UI)
  serve.py                       # + /api/avatar/* routes (no existing route changed)
local_service/
  gpu.py                         # the one shared GPU_LOCK + single-slot ModelManager
  avatar_engine.py               # engine seam: NotReady stub now, SadTalker later
  avatar_worker.py               # claim -> fetch -> render -> upload loop
  avatar_client.py               # urllib client for the worker endpoints
web/
  avatar.html / avatar.js        # the Studio page (vanilla ES modules, no React)
  avatar-api.js                  # client for /api/avatar/*
docs/local-inference/
  05-install-sadtalker-windows.md  # Phase 2: install SadTalker on Windows
  06-benchmark-sadtalker.md        # Phase 3: benchmark + combined voice+avatar test
  07-run-avatar-worker.md          # Phase 4: env, autostart, availability
```

## Phases

- **P1 Assessment** (done): repo matches FastAPI `server/` + vanilla-JS `web/`;
  async + pull-worker + shared-lock design approved.
- **P2 Install SadTalker** (docs, you run): `05-install-sadtalker-windows.md`.
- **P3 Benchmark** (you run, RTX 2050): `06-benchmark-sadtalker.md`. Decides the
  engine's default mode and confirms the shared-GPU rule. **No readiness claim
  before this.**
- **P4 Avatar service** (built): `gpu.py`, `avatar_engine.py` (NotReady stub),
  `avatar_worker.py`, `avatar_client.py` + tests.
- **P5 Backend APIs** (built): jobs, portraits, uploads, validation, status, and
  worker claim/heartbeat/complete/fail routes + tests.
- **P6 Studio frontend** (built): `avatar.html`/`avatar.js`/`avatar-api.js`,
  gated on `/api/avatar/status` so it never fakes a render.
- **P7 Storage** (built): all under `accounts/<id>/` via the existing `Storage`
  protocol; portraits/audio/videos private.
- **P8 Tests** (built): backend + local_service + web suites green.
- **P9 Docs** (this addendum + docs 05-07).

## Benchmark-gated (deferred until P3 numbers)

- Real `SadTalkerEngine` replacing `NotReadyAvatarEngine` in `avatar_engine.py`.
- Real GPT-SoVITS wrapper (voice side) through the same `ModelManager`/`GPU_LOCK`.
- The runnable worker entrypoint (`python -m local_service.avatar_worker`).
- End-to-end MP4 test with a live worker.

## Avatar secrets / env

Worker (PC): `VOICE_BACKEND_URL`, `VOICE_ACCOUNT_TOKEN` (= the Colab token),
`SADTALKER_DIR`, `PYTORCH_CUDA_ALLOC_CONF`. Backend caps (defaults safe):
`AVATAR_MAX_IMAGE_BYTES`, `AVATAR_MAX_AUDIO_BYTES`, `AVATAR_MAX_AUDIO_SECONDS`,
`AVATAR_MAX_VIDEO_BYTES`. See `07-run-avatar-worker.md`.

## License caveat (carried)

SadTalker code is Apache-2.0, but bundled deps (Wav2Lip commit, GFPGAN, 3DMM/BFM,
checkpoints) have unresolved commercial-use terms (issues #583, #1056). Fine for
personal use of your own face/voice; verify per-dependency before any commercial
distribution.
