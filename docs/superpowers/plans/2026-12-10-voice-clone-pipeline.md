# Voice Clone Pipeline Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Extend the deployed recording app into a full, live, browser-driven voice-clone pipeline (record with live waveform, fine-tune on a free Colab GPU with progress streamed into the frontend, then speak arbitrary text in the cloned voice), plus a reusable keep-alive module and a service-hours notice for Sanele's frontends.

**Architecture:** One FastAPI backend (extends the existing one) on Render free; static frontend on Vercel; Backblaze B2 (S3-compatible) storage; a Colab notebook fine-tunes Piper from a commercial-safe base and uploads results via backend-issued presigned URLs; the frontend polls status and plays checkpoint samples live.

**Tech Stack:** Python 3.11, FastAPI, numpy/soundfile/scipy (existing), boto3, piper-tts + onnxruntime (new), vanilla JS/HTML/CSS frontend, Google Colab (training).

**Spec:** `docs/superpowers/specs/2026-12-10-voice-clone-pipeline-design.md`

## Global Constraints

- Free, no-card stack only (Vercel, Render free, Backblaze B2, Colab, cron-job.org). No paid tiers.
- Commercial licensing: fine-tune only from a commercial-safe base (`en_US-hifi_tts_92-medium`, CC BY 4.0); ship a `NOTICE` with its license text. Piper engine used unmodified.
- Secrets never committed. Real values live only in the gitignored vault env / Render / Colab. Repo holds REPLACE_ME templates.
- Passphrase gating via existing `require_passphrase` (`X-Voice-Passphrase` header) on every write and on voice/sample reads. Ungated: `/api/health`, `/api/ping`, `/api/train/status`, `/api/voice/status`.
- Stored prompts stay clean: every prompt written through `PUT /api/prompts` is normalized with the existing `prompts.to_spoken` and pipe-stripped (metadata.csv is pipe-delimited). No digits/symbols reach storage.
- Render free instance has 512 MB RAM: download the model to disk (never hold it plus onnxruntime fully in RAM via `get`), run `--workers 1`, one synthesis in flight.
- User-visible text uses plain hyphens only (no em/en dashes).
- Git authorship: `Sanele Khanyile <sanimanqezu@gmail.com>`, no co-author or generated-by trailers.
- No ffmpeg; audio stays numpy/soundfile/scipy as in the existing code.
- The frontend has no JS test runner (the existing app is verified by running it). Frontend tasks (7-11) verify by running the app with explicit acceptance checks; a reviewer inspects the diff. Backend tasks are TDD with pytest.

## Review Focus

- Presigned upload with a key outside `training/` or with traversal (`..`, absolute, other prefixes) must be rejected - Task 1 tests `is_allowed_upload_key`.
- `GET /api/train/sample/{name}` with a traversal or non-sample name must 404/422, never read an arbitrary key - Task 3.
- `POST /api/speak` before any model exists must return 503 with a clear message, not 500 - Task 5.
- Concurrent `POST /api/speak` must return 429 for the second caller, never run two synths or OOM - Task 5.
- Corrupt or stale `training/status.json` must surface as `error`/`stalled`/empty default, never 500 - Task 3.
- Missing `prompts.json` must seed from the shipped `prompts.txt` default, never 500 - Task 4.
- Empty or oversized speak text must return 422 before any synthesis - Task 5.
- A half-written model (pointer present but object missing, or pointer absent) must leave `voice_ready` false and `/api/speak` at 503 - Task 5.
- Keep-alive window parsing of a malformed value, and a window that is entirely outside now, must disable pinging rather than throw - Task 6.

---

## File Structure

New backend modules in `server/`: `presign.py`, `training_status.py`, `tts.py`, `keepalive.py`, and `promptstore.py` (B2-backed prompt list). Extend `storage.py`, `config.py`, `serve.py`, `requirements.txt`. New `NOTICE`, `render.yaml` env, `.github/workflows/keepalive.yml`.

New frontend in `web/`: extend `recorder.js`/`pcm-worklet.js`/`app.js`/`styles.css`/`index.html`; new `script-editor.js`, `train.html`+`train.js`, `speak.html`+`speak.js`, `service-notice.js`+`service-notice.css`.

New training in `training/`: `backend_client.py` (unit-tested), `finetune.ipynb`, `README.md`.

---

## Task 1: Storage.download_file + presigned-upload key rules

**Files:**
- Modify: `server/storage.py` (add `download_file` to protocol, LocalStorage, S3Storage)
- Create: `server/presign.py`
- Test: `server/tests/test_presign.py`, extend `server/tests/test_storage.py`

**Interfaces:**
- Produces: `Storage.download_file(key: str, dest_path: str) -> None` (streams object to a local path; raises `KeyError` if absent). `presign.is_allowed_upload_key(key: str) -> bool`. `presign.generate_put_url(storage, key: str, expires: int = 900) -> str` (S3Storage only; raises `TypeError`/`ValueError` on LocalStorage).

- [ ] **Step 1: Write failing tests for `is_allowed_upload_key`** in `test_presign.py`: accepts `training/status.json`, `training/current.json`, `training/samples/sample_step_0001.wav`, `training/models/v3/model.onnx`, `training/models/v3/model.onnx.json`; rejects `dataset/x`, `training/../secret`, `../x`, `/etc/passwd`, `training/evil.sh`, `""`, a key with a pipe or backslash.
- [ ] **Step 2: Run tests, verify fail** (`pytest server/tests/test_presign.py -v`).
- [ ] **Step 3: Implement `is_allowed_upload_key`** in `server/presign.py` using an allowlist of exact names/patterns under `training/`, rejecting any `..`, leading `/`, backslash, or pipe.
- [ ] **Step 4: Write failing test for `download_file`** (LocalStorage writes object bytes to dest path; missing key raises `KeyError`).
- [ ] **Step 5: Implement `download_file`** on the protocol, LocalStorage (copy bytes), S3Storage (`client.download_file`); `generate_put_url` via `client.generate_presigned_url("put_object", ...)`, guarded to S3Storage.
- [ ] **Step 6: Run all Task 1 tests, verify pass. Commit.**

## Task 2: Config - keep-alive and training-key settings

**Files:**
- Modify: `server/config.py`
- Test: extend `server/tests/test_config.py`

**Interfaces:**
- Produces: `Settings` gains `keepalive_peers: tuple[str, ...]`, `keepalive_window: str` (default `"09:00-17:00"`), `keepalive_tz: str` (default `"Africa/Johannesburg"`). Training/model keys live as constants in `training_status.py`/`tts.py`, not settings.

- [ ] **Step 1: Write failing tests**: `get_settings` parses `KEEPALIVE_PEERS="https://a,https://b"` to a 2-tuple, trims blanks/empties, defaults to `()`; window/tz default when unset; these are optional and never raise.
- [ ] **Step 2: Run, verify fail.**
- [ ] **Step 3: Add the three fields and their env parsing**, following the existing non-fatal pattern (no RuntimeError for keep-alive).
- [ ] **Step 4: Run, verify pass. Commit.**

## Task 3: Training status + training endpoints

**Files:**
- Create: `server/training_status.py`
- Modify: `server/serve.py`
- Test: `server/tests/test_training_status.py`, extend `server/tests/test_serve.py`

**Interfaces:**
- Consumes: `get_storage`, `require_passphrase`, `presign` (Task 1).
- Produces: `training_status.STATUS_KEY = "training/status.json"`; `read_status(storage, now: float | None = None) -> dict` (returns a normalized dict; if `status == "training"` and `now - updated_at > 600`, returns `status="stalled"`; absent/corrupt -> `{"status":"idle"}`); endpoints `GET /api/train/status`, `GET /api/train/sample/{name}`, `POST /api/train/upload-url`.

- [ ] **Step 1: Write failing tests for `read_status`**: absent key -> `{"status":"idle",...}`; corrupt JSON -> `idle`; fresh `training` status passes through; `training` with `updated_at` 11 min old -> `status=="stalled"`; `done` passes through unchanged.
- [ ] **Step 2: Run, verify fail.**
- [ ] **Step 3: Implement `read_status`** with injectable `now` and guarded JSON parse (mirror `dataset._read_progress`).
- [ ] **Step 4: Write failing endpoint tests** (FastAPI TestClient): `GET /api/train/status` ungated returns the normalized dict; `GET /api/train/sample/bad..name` -> 422/404 and never calls `storage.get` with that raw name; `GET /api/train/sample/sample_step_0001.wav` gated (401 without header; streams bytes with header); `POST /api/train/upload-url` gated, body `{"key":"training/status.json"}` -> `{url}`, body `{"key":"dataset/x"}` -> 422.
- [ ] **Step 5: Implement the three endpoints** in `serve.py` (sample name validated by `^sample_step_\d+\.wav$`; upload-url validates with `presign.is_allowed_upload_key` then `presign.generate_put_url`).
- [ ] **Step 6: Run all Task 3 tests, verify pass. Commit.**

## Task 4: B2-backed prompt list + editor endpoints + CORS PUT

**Files:**
- Create: `server/promptstore.py`
- Modify: `server/serve.py` (rewrite `/api/prompts`, `/api/progress`; add `PUT /api/prompts`; add `PUT` to CORS)
- Test: `server/tests/test_promptstore.py`, extend `server/tests/test_serve.py`

**Interfaces:**
- Consumes: `get_storage`, `require_passphrase`, `prompts.to_spoken`, `prompts.load_prompts` (seed default).
- Produces: `promptstore.PROMPTS_KEY = "config/prompts.json"`; `load(storage, default_path: str) -> list[str]` (reads `prompts.json`; if absent, seeds it from `default_path` via `load_prompts`, writes it back, returns it); `save(storage, lines: list[str]) -> list[str]` (normalizes each line via `to_spoken`, strips pipes, drops blanks, persists, returns the cleaned list).

- [ ] **Step 1: Write failing tests for `load`/`save`**: absent -> seeds from a temp default file and persists; `save(["Call R50 now!", "a|b"])` stores `["Call fifty rand now!", "a b"]`; `load` after `save` returns the cleaned list; empty/blank lines dropped.
- [ ] **Step 2: Run, verify fail.**
- [ ] **Step 3: Implement `promptstore`.**
- [ ] **Step 4: Write failing endpoint tests**: `GET /api/prompts` returns stored list and total; `PUT /api/prompts` gated, returns cleaned list and re-`GET` matches; `/api/progress` uses the stored loader (record-free call returns `next_index=0`); an `OPTIONS` preflight for `PUT /api/prompts` is allowed when CORS is configured.
- [ ] **Step 5: Rewrite the prompt endpoints** to use `promptstore` (seed default = existing `PROMPTS_PATH`); add `"PUT"` to `allow_methods`.
- [ ] **Step 6: Run all Task 4 tests, verify pass. Commit.**

## Task 5: TTS engine, speak + voice-status endpoints, model pointer

**Files:**
- Create: `server/tts.py`
- Modify: `server/serve.py`, `server/requirements.txt`
- Test: `server/tests/test_tts.py`, extend `server/tests/test_serve.py`

**Interfaces:**
- Consumes: `get_storage`, `require_passphrase`, `Storage.download_file` (Task 1).
- Produces: `tts.CURRENT_KEY = "training/current.json"`; `tts.voice_ready(storage) -> bool` (true only if `current.json` names a model whose object `exists`); `tts.synthesize(storage, text: str, engine=None) -> bytes` (resolves current version, downloads model to a per-version disk cache once, calls the engine, returns WAV bytes; raises `tts.Busy` if a synth is already running, `tts.NotReady` if no model, `tts.TextError` if text empty or > `MAX_CHARS` = 600). The engine is injectable so tests use a fake; production default wraps `piper-tts`/`onnxruntime`.

- [ ] **Step 1: Write failing tests** (fake engine): `voice_ready` false when `current.json` absent, false when pointer names a missing object, true when both present; `synthesize` with empty text -> `TextError`; text over 600 chars -> `TextError`; happy path returns the fake WAV and downloads the model exactly once across two calls (cache); a second concurrent call (engine blocked on an event) -> `Busy`.
- [ ] **Step 2: Run, verify fail.**
- [ ] **Step 3: Implement `tts.py`** with a module-level single-flight lock, per-version disk cache under a temp dir, and a thin default engine wrapper (imported lazily so tests need no piper).
- [ ] **Step 4: Write failing endpoint tests**: `GET /api/voice/status` ungated `{ready: false}` with no model; `POST /api/speak` 401 without header; 503 when not ready; 422 on empty/oversized text; 200 `audio/wav` on the happy path (patched engine); 429 when `Busy` raised.
- [ ] **Step 5: Implement `/api/speak`** (gated; `run_in_threadpool(tts.synthesize, ...)`; map `NotReady`->503, `TextError`->422, `Busy`->429) and `/api/voice/status` (ungated). Pin `piper-tts` and `onnxruntime` versions in `requirements.txt`.
- [ ] **Step 6: Run all Task 5 tests, verify pass. Commit.**

## Task 6: Keep-alive module, /api/ping, scheduler

**Files:**
- Create: `server/keepalive.py`
- Modify: `server/serve.py`
- Test: `server/tests/test_keepalive.py`

**Interfaces:**
- Consumes: `Settings` keep-alive fields (Task 2).
- Produces: `keepalive.in_window(now_local, window: str) -> bool` (pure; parses `HH:MM-HH:MM`, handles start<end; malformed -> `False`); `keepalive.install(app, settings)` registers `GET /api/ping` and, when peers are set, a startup background task pinging each peer's `/api/ping` every ~13 min only while `in_window` (tz-aware via `keepalive_tz`).

- [ ] **Step 1: Write failing tests for `in_window`**: inside `09:00-17:00` at 12:00 true; at 08:00 and 18:00 false; malformed `"nonsense"` and `"25:00-26:00"` -> false; boundary 09:00 true, 17:00 false.
- [ ] **Step 2: Run, verify fail.**
- [ ] **Step 3: Implement `in_window`** and the `install` wiring (`/api/ping` returns `{"ok": true}`; background task guarded so no peers = no task; exceptions in a ping are swallowed and logged without the URL's secrets).
- [ ] **Step 4: Write a route test** that `GET /api/ping` returns `{"ok": true}` ungated.
- [ ] **Step 5: Wire `keepalive.install(app, get_settings())`** into `serve.py`.
- [ ] **Step 6: Run all Task 6 tests, verify pass. Commit.**

## Task 7: Record page - live waveform

**Files:**
- Modify: `web/pcm-worklet.js`, `web/recorder.js`, `web/app.js`, `web/styles.css`, `web/index.html`

**Interfaces:**
- Consumes: existing `Recorder.onlevel`; the worklet already posts `{type:'frame',samples}`.
- Produces: `Recorder.onframe(cb)` delivering recent samples for drawing.

- [ ] **Step 1: Add `onframe` to `recorder.js`** forwarding worklet frames; add a `<canvas>` to the recording UI in `index.html`.
- [ ] **Step 2: Draw a scrolling waveform** in `app.js` from frames (requestAnimationFrame; honor `prefers-reduced-motion` by drawing a static level bar instead); style in `styles.css` using the existing palette.
- [ ] **Step 3: Verify by running the app** (`cd server && ./.venv/Scripts/python.exe -m uvicorn serve:app`): open the page, start recording, confirm a live moving waveform that stops on stop and respects reduced-motion. Note the check in the report.
- [ ] **Step 4: Commit.**

## Task 8: Record page - script editor

**Files:**
- Create: `web/script-editor.js`
- Modify: `web/index.html`, `web/app.js`, `web/styles.css`

**Interfaces:**
- Consumes: `GET /api/prompts`, `PUT /api/prompts` (Task 4), existing passphrase handling.

- [ ] **Step 1: Build an editor panel**: list current prompts, add a line, remove a line, Save (PUT with the passphrase header), showing the cleaned list the server returns. Plain copy, sentence case.
- [ ] **Step 2: Reconcile with recording flow**: after save, reload prompts/progress so the teleprompter uses the new list; a removed line already recorded is simply skipped (clips keyed by text).
- [ ] **Step 3: Verify by running the app**: edit the script, save, confirm persistence across reload and that a line with `R50`/`&` is stored in spoken form. Note in report.
- [ ] **Step 4: Commit.**

## Task 9: Train page

**Files:**
- Create: `web/train.html`, `web/train.js`
- Modify: `web/styles.css`, `web/index.html` (nav link), `web/vercel.json` if routing needs it

**Interfaces:**
- Consumes: `GET /api/train/status`, `GET /api/train/sample/{name}` (Task 3), passphrase handling, `service-notice.js` (Task 11).

- [ ] **Step 1: Build the page**: a short "how to start training" panel with the one Colab step and the notebook link; a live panel polling `/api/train/status` every 5-10 s only while visible, showing a progress bar (step/total), loss, ETA, and a `stalled`/`error` state; an audio player that fetches the latest sample as a blob with the passphrase header and plays it.
- [ ] **Step 2: Verify by running the app** against a hand-written `training/status.json` in local storage (idle, training, stalled, done): confirm each renders and the sample plays. Note in report.
- [ ] **Step 3: Commit.**

## Task 10: Speak page

**Files:**
- Create: `web/speak.html`, `web/speak.js`
- Modify: `web/styles.css`, `web/index.html` (nav link)

**Interfaces:**
- Consumes: `GET /api/voice/status`, `POST /api/speak` (Task 5), passphrase handling, `service-notice.js`.

- [ ] **Step 1: Build the page**: a textarea (the voice phrase), a Speak button disabled with a friendly message until `/api/voice/status` is ready; on Speak, POST the text, show a waveform decoded from the returned WAV via Web Audio, play it, and offer Download. Split text over 600 chars by sentence (reuse a small client splitter), synth each chunk, and stitch/queue playback and the download.
- [ ] **Step 2: Handle states**: 503 (not ready), 429 (busy, ask to retry), 422 (too long/empty) shown as plain in-voice messages.
- [ ] **Step 3: Verify by running the app** with a patched/stub speak endpoint returning a short WAV: confirm play, download, waveform, and the disabled/busy/not-ready messages. Note in report.
- [ ] **Step 4: Commit.**

## Task 11: Service-hours notice (reusable, every page)

**Files:**
- Create: `web/service-notice.js`, `web/service-notice.css`
- Modify: `web/index.html`, `web/train.html`, `web/speak.html` (include on every page)

**Interfaces:**
- Produces: a self-initializing snippet reading a small config (warm window `09:00-17:00`, tz `Africa/Johannesburg`, message) from a `window.SERVICE_NOTICE` object or data attributes.

- [ ] **Step 1: Implement the notice**: outside the warm window, render a slim dismissible banner (dismissed per session via sessionStorage) explaining the after-hours rest and possible ~1 min first-request delay; expose a `markWaking()`/`markAwake()` the pages call around slow requests to show a transient "Waking the server, one moment..." state. Respect `prefers-reduced-motion`; plain copy.
- [ ] **Step 2: Include it on all three pages** and call `markWaking()` before the first backend request on each.
- [ ] **Step 3: Verify by running the app**: force the clock outside the window (config override) and confirm the banner shows, dismisses, and the waking state appears on a delayed request. Note in report.
- [ ] **Step 4: Commit.**

## Task 12: Colab training notebook + backend client

**Files:**
- Create: `training/backend_client.py`, `training/finetune.ipynb`, `training/README.md`
- Test: `server/tests/test_backend_client.py` (or `training/tests/`), run under the server venv

**Interfaces:**
- Consumes: `POST /api/train/upload-url`, `GET /api/download`, `POST`/`PUT` presigned URLs.
- Produces: `backend_client.BackendClient(base_url, passphrase)` with `download_dataset(dest_zip) -> None`, `put(key, data: bytes) -> None` (asks `/api/train/upload-url` for `key`, then HTTP PUTs the bytes to the returned URL), `write_status(dict) -> None`, `publish_sample(step, wav_bytes) -> None`, `publish_model(version, onnx, onnx_json) -> None` (uploads model objects then writes `current.json`).

- [ ] **Step 1: Write failing tests for `BackendClient`** with a mocked HTTP layer: `put` calls upload-url with the key and PUTs bytes to the returned URL; `write_status` targets `training/status.json` and includes an `updated_at`; `publish_model` uploads the versioned objects before flipping `current.json` (order asserted).
- [ ] **Step 2: Run, verify fail.**
- [ ] **Step 3: Implement `backend_client.py`** (stdlib `urllib`/`requests`; no B2 key).
- [ ] **Step 4: Author `finetune.ipynb`**: form fields for backend URL + passphrase; install pinned Piper training repo commit + espeak-ng; download dataset via the client; Piper preprocess (resamples to the base 22.05 kHz); download the CC-BY base checkpoint; fine-tune; every N steps synthesize the fixed sample sentence and `publish_sample` + `write_status`; on finish `publish_model`. Checkpoint to B2 so a dropped session resumes. Document the "Run all" flow and the license in `training/README.md`.
- [ ] **Step 5: Run the backend-client tests, verify pass. Commit.**

## Task 13: Deploy glue, licensing, keep-alive ops, docs

**Files:**
- Create: `NOTICE`, `.github/workflows/keepalive.yml`
- Modify: `server/render.yaml`, `server/requirements.txt` (pins), `README.md`, vault template reference in the docs
- Test: none new (config/docs); run the full suite

**Interfaces:** none (integration + docs).

- [ ] **Step 1: `NOTICE`** with the base voice's CC BY 4.0 attribution and license text; reference it in the app footer copy and `README.md`. Verify the base's actual dataset license at build (do not assume).
- [ ] **Step 2: `render.yaml`** add `KEEPALIVE_PEERS`, `KEEPALIVE_WINDOW`, `KEEPALIVE_TZ` (sync:false), confirm `STORAGE_BACKEND=s3` and the S3_* keys, start command and health check unchanged.
- [ ] **Step 3: Keep-alive ops**: `.github/workflows/keepalive.yml` (cron every ~10 min, curl each of the three `/api/ping`) as fallback; `README.md` documents cron-job.org as the primary heartbeat and the 750h / three-service / 09:00-17:00 math, plus the "one service 24/7 or spread across hosts" alternatives.
- [ ] **Step 4: Docs**: update `README.md` with the new pages, the Colab training flow, and the env vars; note the vault template needs the new keys (template only, no secret values).
- [ ] **Step 5: Run the full backend suite** (`cd server && ./.venv/Scripts/python.exe -m pytest -q`), verify all green. **Commit.**

---

## Self-Review

- **Spec coverage:** Record live waveform (T7) + UI script editor (T8, T4); Train page live progress + samples (T9, T3); Speak page text-to-voice + download (T10, T5); presigned-URL training (T1, T3, T12); model versioning/pointer (T5, T12); keep-alive module (T6, T2, T13); service-hours notice (T11); commercial licensing/NOTICE (T13); all free hosting (T13). Covered.
- **Type consistency:** `get_storage`/`require_passphrase`/`Storage` reused as defined in `serve.py`/`auth.py`/`storage.py`; new keys centralized as module constants (`STATUS_KEY`, `CURRENT_KEY`, `PROMPTS_KEY`, `is_allowed_upload_key`); `to_spoken` reused for prompt cleaning.
- **Review Focus:** every item maps to a backend task's tests (T1, T3, T4, T5, T6).
- **Proportion:** tasks give signatures, test names, and assertions, not bodies; frontend tasks are manual-verify because there is no JS harness.
- **Non-goals respected:** no GPU inference, no multi-speaker, training stays in Colab, engine swap left as a future config change.
