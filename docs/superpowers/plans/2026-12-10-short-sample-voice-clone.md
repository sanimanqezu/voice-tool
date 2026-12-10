# Short-Sample Voice Clone Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the 209-prompt Piper-training flow with a short guided-read reference capture plus an ElevenLabs-style "speak as me" page backed by an F5-TTS model running in Colab, proxied through the Render backend.

**Architecture:** The always-on site records a ~40s reference (5 sentences) and stores the clips (unchanged booth + `/api/clips` + `/api/download`). A Colab GPU notebook downloads those clips, builds a reference, runs F5-TTS behind a cloudflared tunnel, and registers its public URL with the Render backend. The backend's `/api/speak` proxies text to the live Colab URL; `/api/voice/status` reports online/offline. Piper and its heavy deps are removed from the backend.

**Tech Stack:** FastAPI (Python 3.11, CPU) + httpx proxy; vanilla JS frontend (Vercel); Backblaze B2 storage; Colab GPU + F5-TTS + cloudflared.

**Spec:** `docs/superpowers/specs/2026-12-10-short-sample-voice-clone-design.md`

## Global Constraints

- User-visible text (UI copy, prompts, messages): plain hyphen `-` only, never em/en dashes.
- Git commits authored as `Sanele Khanyile <sanimanqezu@gmail.com>`; NO `Co-Authored-By` trailer and NO "Generated with" line.
- The backend stays CPU-only and light: no GPU/ML inference deps (no piper-tts, no onnxruntime). F5-TTS runs only in Colab.
- `VOICE_PASSPHRASE` is the shared secret for Colab<->backend calls; never commit it or any secret.
- The backend must never become an open proxy: `/api/speak` only forwards to a registered URL that is `https://` and whose host ends in `.trycloudflare.com`.
- Keep the free stack: Vercel (site), Render free CPU (API/proxy), Backblaze (storage), Colab free GPU (model).
- Text limit for `/api/speak` stays `MAX_CHARS = 600`.
- Endpoint freshness window: 300 seconds.

## Review Focus

- Stale/absent Colab endpoint: `/api/speak` returns 503 (not a hang or 500) when no fresh endpoint is registered. -> Task 3.
- Malformed/hostile register URL: `/api/voice/endpoint` rejects a non-`https` URL or a host outside `.trycloudflare.com` with 422, storing nothing. -> Task 3.
- Missing passphrase on register: `/api/voice/endpoint` returns 401 and stores nothing. -> Task 3.
- Upstream Colab error/timeout mid-synthesis: `/api/speak` returns 502/503 cleanly, never hangs. -> Task 3.
- Empty or oversized speak text: `/api/speak` returns 422 (preserve `MAX_CHARS`). -> Task 3.

---

### Task 1: Guided-read script

**Files:**
- Modify: `server/prompts.txt` (replace all 209 lines with the 5 below)
- Modify: `web/index.html` (booth intro copy: explain this is a quick ~40s voice capture, not a dataset)
- Test: `server/tests/test_promptstore.py` (add a test; create file if absent)

**Interfaces:**
- Produces: `server/prompts.txt` with exactly 5 non-empty lines, consumed by the existing `promptstore.load` / `/api/prompts`.

- [ ] **Step 1: Write the failing test** `test_shipped_prompts_are_the_short_guided_read` - load `server/prompts.txt`, assert it has exactly 5 non-empty lines and no line is blank.
- [ ] **Step 2: Run it, verify it fails** (`pytest server/tests/test_promptstore.py -v`), expected FAIL (currently 209 lines).
- [ ] **Step 3: Replace `server/prompts.txt`** with exactly these five lines:
  ```
  The quick brown fox jumps over the lazy dog near the riverbank.
  She sells seashells by the seashore on a bright summer morning.
  Our voices carry warmth, rhythm, and a little bit of weather.
  Please read naturally, as if you were talking to an old friend.
  Numbers like one, seven, and twenty-three should sound clear too.
  ```
- [ ] **Step 4: Update `web/index.html`** booth intro copy to describe a quick ~40-second voice capture (read 5 sentences). Plain-hyphen copy only.
- [ ] **Step 5: Run the test, verify it passes.**
- [ ] **Step 6: Commit.**

---

### Task 2: Voice-endpoint registry

**Files:**
- Create: `server/voice_endpoint.py`
- Test: `server/tests/test_voice_endpoint.py`

**Interfaces:**
- Consumes: the `Storage` protocol (`put`/`get`/`exists`; `get` raises `KeyError` when missing).
- Produces:
  - `KEY = "voice/endpoint.json"`
  - `register(storage, url: str, now: float) -> None` - writes `{"url": url, "ts": now}` JSON to `KEY`.
  - `read(storage) -> dict | None` - returns the parsed record, or `None` if absent/corrupt.
  - `is_fresh(record: dict | None, now: float, ttl: float = 300.0) -> bool` - True iff record present and `now - record["ts"] <= ttl`.
  - `live_url(storage, now: float, ttl: float = 300.0) -> str | None` - the URL iff fresh, else `None`.

- [ ] **Step 1: Write failing tests** in `test_voice_endpoint.py`:
  - `test_register_then_read_roundtrips` - register url at ts, `read` returns `{"url":..., "ts":...}`.
  - `test_read_missing_is_none` - fresh storage, `read` returns `None`.
  - `test_is_fresh_within_and_past_ttl` - fresh at `now==ts`, fresh at `ts+299`, not fresh at `ts+301`.
  - `test_live_url_none_when_stale` - stale record -> `live_url` is `None`; fresh -> returns the url.
- [ ] **Step 2: Run them, verify they fail** (module not found).
- [ ] **Step 3: Implement `server/voice_endpoint.py`** with the signatures above; `read` swallows `KeyError`/`json` errors and returns `None`.
- [ ] **Step 4: Run tests, verify pass.**
- [ ] **Step 5: Commit.**

---

### Task 3: Backend API - register, status, speak-proxy

**Files:**
- Modify: `server/serve.py` (replace the `tts`-backed `/api/speak` and `/api/voice/status`; add `/api/voice/endpoint`)
- Modify: `web/speak.js:61,86` (offline copy: "Voice offline - start your Colab session to speak.")
- Test: `server/tests/test_api.py` (add tests; update the old Piper-based speak/status tests)

**Interfaces:**
- Consumes: `voice_endpoint.register / live_url / read / is_fresh` (Task 2); `get_settings().passphrase`; `require_passphrase`; `httpx`.
- Produces:
  - `POST /api/voice/endpoint` (passphrase-gated), body `{"url": str}` -> `{"ok": true}`; validates `https://` + host endswith `.trycloudflare.com` (else 422).
  - `GET /api/voice/status` -> `{"ready": bool}` where ready == a fresh endpoint exists.
  - `POST /api/speak` (passphrase-gated), body `{"text": str}` -> streams `audio/wav` from the live Colab URL. 422 empty/`>MAX_CHARS`; 503 no fresh endpoint; 502 upstream error/timeout.

- [ ] **Step 1: Write failing tests** in `test_api.py` (monkeypatch an injectable HTTP caller and a clock so no real network/time is used):
  - `test_register_endpoint_requires_passphrase` - POST without header -> 401; storage has no `voice/endpoint.json`.
  - `test_register_endpoint_rejects_bad_url` - `http://x`, and `https://evil.example` -> 422, nothing stored.
  - `test_register_endpoint_accepts_trycloudflare` - `https://abc.trycloudflare.com` -> 200 `{"ok":true}`.
  - `test_status_reflects_freshness` - no endpoint -> `{"ready":false}`; after register with a frozen clock -> `{"ready":true}`; advance clock past 300s -> `{"ready":false}`.
  - `test_speak_503_when_no_endpoint` - POST valid text, no endpoint -> 503.
  - `test_speak_proxies_and_streams_wav` - register endpoint; stub HTTP caller returns wav bytes; POST text -> 200, body == the bytes, `content-type: audio/wav`, and the caller was invoked with the registered URL + `X-Voice-Passphrase`.
  - `test_speak_422_empty_and_too_long` - `""` -> 422; `"x"*601` -> 422.
  - `test_speak_502_on_upstream_error` - stub caller raises a timeout -> 502.
- [ ] **Step 2: Run them, verify they fail.**
- [ ] **Step 3: Implement in `serve.py`.** Add the three handlers; the HTTP call and `now()` are module-level indirections (e.g. `_now = time.time`, a small `_post_speak(url, text, passphrase)` wrapper over `httpx`) so tests inject stubs. `/api/speak` keeps the empty/`MAX_CHARS` checks, looks up `voice_endpoint.live_url`, posts to `url + "/speak"` with the passphrase header and a read timeout, returns the bytes as `Response(media_type="audio/wav")`. Remove `tts` use from these two handlers.
- [ ] **Step 4: Update `web/speak.js`** offline/notice copy (lines ~61 and ~86) to the Colab-session wording. Plain hyphens.
- [ ] **Step 5: Delete/replace the obsolete Piper speak/status tests** in `test_api.py` that assumed a trained model.
- [ ] **Step 6: Run the full `server/tests` suite, verify pass.**
- [ ] **Step 7: Commit.**

---

### Task 4: Remove Piper and the training surface

**Files:**
- Delete: `server/tts.py`, `web/train.html`, `web/train.js`
- Modify: `server/serve.py` (remove `import tts`, `import training_status`, the `/api/train/*` routes, and the train-page nav/mount references); `server/requirements.txt` (drop `piper-tts`, `onnxruntime`); `web/index.html` (remove the "train" nav link)
- Delete if now unreferenced: `server/training_status.py`, `server/presign.py` and their tests (confirm no remaining importers first)
- Test: `server/tests/test_api.py` (assert the removed routes 404; remove tests of deleted modules)

**Interfaces:**
- Consumes: Task 3's new `/api/speak` and `/api/voice/status` (so removing `tts` breaks nothing).
- Produces: a backend whose only voice routes are `/api/speak`, `/api/voice/status`, `/api/voice/endpoint`; `/api/download` and the booth routes (`/api/prompts`, `/api/progress`, `/api/clips`, `/api/noise`) stay.

- [ ] **Step 1: Write/adjust failing tests** - `test_train_routes_removed`: `GET /api/train/status`, `POST /api/train/upload-url`, `GET /api/train/sample/x` all return 404.
- [ ] **Step 2: Run, verify it fails** (routes still exist).
- [ ] **Step 3: Grep for importers** of `tts`, `training_status`, `presign` (`git grep`); remove the routes and imports only once nothing else references them; delete the now-dead modules and their tests.
- [ ] **Step 4: Remove `piper-tts` and `onnxruntime`** from `server/requirements.txt`; delete `web/train.html`/`web/train.js` and the nav link.
- [ ] **Step 5: Run the full suite, verify pass** (no import errors; removed routes 404).
- [ ] **Step 6: Commit.**

---

### Task 5: Colab notebook + backend_client registration

**Files:**
- Create: `training/voice_clone.ipynb` (replaces the Piper `training/finetune.ipynb`; delete the old one)
- Modify: `training/backend_client.py` (add endpoint registration)
- Modify: `training/README.md` (new short-sample workflow); `README.md` (voice section: Colab-session model, remove Piper-training instructions)
- Test: `training/tests/test_backend_client.py` (create if absent)

**Interfaces:**
- Consumes: `POST /api/voice/endpoint` from Task 3.
- Produces: `register_endpoint(base_url: str, passphrase: str, public_url: str, http_post=...) -> int` in `backend_client.py` - POSTs `{"url": public_url}` with `X-Voice-Passphrase`, returns the HTTP status; `http_post` is injectable for tests.

- [ ] **Step 1: Write failing test** `test_register_endpoint_posts_url_and_passphrase` - stub `http_post`, assert it is called with `base + "/api/voice/endpoint"`, header `X-Voice-Passphrase`, JSON `{"url": public_url}`, and the stub's status is returned.
- [ ] **Step 2: Run, verify it fails.**
- [ ] **Step 3: Implement `register_endpoint`** in `backend_client.py` over the existing HTTP helper.
- [ ] **Step 4: Run test, verify pass. Commit.**
- [ ] **Step 5: Author `training/voice_clone.ipynb`** with ordered cells: install F5-TTS + cloudflared; config (backend base URL + passphrase prompt); download clips via the existing `/api/download` zip and concatenate to one `reference.wav`; load F5-TTS; define a FastAPI app with passphrase-gated `POST /speak {text} -> audio/wav` using the reference; launch uvicorn in a thread; start a cloudflared quick tunnel; call `register_endpoint` with the tunnel URL and re-register every ~120s (heartbeat). This cell sequence is the deliverable; it has no unit test.
- [ ] **Step 6: Manual verification** (document in the notebook + `training/README.md`): "Run all" -> notebook prints the tunnel URL and a 200 from register; the site's `/api/voice/status` flips to ready; typing on the speak page returns audio. Delete `training/finetune.ipynb`.
- [ ] **Step 7: Update `README.md` + `training/README.md`; commit.**

---

## Notes for the executor

- `render.yaml` keeps `PYTHON_VERSION=3.11.9`; removing onnxruntime no longer requires it, but leave it (out of scope to change the runtime).
- `/api/download` and `training/backend_client.py`'s download path are reused as-is - do not remove them.
- After Task 5, the deploy redeploys automatically on push; confirm the backend boots without piper/onnxruntime in the build log.
