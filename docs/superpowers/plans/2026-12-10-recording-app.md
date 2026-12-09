# Voice-Tool Recording App Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A deployed, phone-usable teleprompter that records Sanele reading prompts and saves clean `(24 kHz mono WAV, exact transcript)` training pairs to a private cloud bucket, downloadable as one zip.

**Architecture:** Vanilla JS/HTML/CSS frontend (Vercel) captures raw Float32 PCM via an AudioWorklet and POSTs it to a FastAPI backend (Render). Python is the single source of truth: it resamples to 24 kHz mono 16-bit, runs quality guards, and writes the dataset (training clip + mic-native master + `metadata.csv` + `progress.json`) to a private Cloudflare R2 bucket through an S3 client. Every data endpoint is gated by a shared passphrase. A storage abstraction lets dev/tests run against the local filesystem.

**Tech Stack:** Python 3.11, FastAPI, uvicorn, numpy, soundfile, scipy (resample), boto3 (R2/S3); vanilla JS + Web Audio API (AudioWorklet); Cloudflare R2; Render + Vercel.

**Spec:** `docs/superpowers/specs/2026-12-09-recording-app-design.md`

## Global Constraints

- Training clip format, exact: **mono, 24 kHz, 16-bit PCM WAV**. Used by XTTS v2 and F5-TTS with no resample.
- Master clip format, exact: **mono, mic-native sample rate** (whatever the AudioContext reports), 16-bit PCM WAV. Never resampled; it is the archival ground truth.
- `metadata.csv` line format, exact: `wavs/clip_XXXX.wav|transcript` (pipe-delimited, LJSpeech-style, no header). Clip id is zero-padded width 4 (`clip_0001`).
- Quality guards, exact thresholds: **clipping** reject if peak >= 0.99 full-scale; **too quiet** reject if RMS < -40 dBFS; **duration** reject if < 1.5 s or > 15 s (target 2-12 s); **noise** = soft, non-blocking SNR warning only, never a hard reject.
- Transcript stored == prompt displayed, **verbatim**. Prompts are authored in spoken form; the app never transforms text between display and storage.
- Resume pairs a prompt to a clip by **recorded prompt text, not line index**.
- A clip is saved on **Accept**, never on Stop, and is written to the durable bucket before the request returns. Nothing persists only in server memory or temp disk.
- **No ffmpeg** dependency anywhere.
- Bucket is **private**; no object is ever served by a public URL - only through the passphrase-gated backend. Secrets (R2 creds, passphrase) come from the portfolio-secrets vault; never committed, never logged/printed.
- Read the mic's real sample rate from the `AudioContext`; **never assume 48 kHz**. Capture starts on a user tap (iOS Safari gesture rule).
- All user-visible copy uses a plain hyphen `-`, never an em/en dash. Sentence case.
- Commits use author **Sanele Khanyile <sanimanqezu@gmail.com>**, his name only - no co-author or generated-by trailer.

## Review Focus

- **Upload with a missing or wrong passphrase** must be rejected (401) with nothing written - tested in Task 6.
- **A mic native rate that is not 48 kHz** (e.g. iOS reporting 44.1 kHz) must still produce a 24 kHz training clip, converting from the reported rate - tested in Task 1.
- **Re-recording an already-accepted prompt** must rewrite that one clip and its single `metadata.csv` line, never append a duplicate - tested in Task 3.
- **`prompts.txt` edited between sessions** (line inserted/reordered) must not mis-pair a clip; resume lands on the first prompt with no recording *by text* - tested in Task 3.
- **Downloading a partial or large dataset** must stream the zip (one clip in memory at a time, not the whole dataset) and reproduce the exact tree; an empty dataset yields a valid zip - tested in Task 3.

---

### Task 1: Audio pipeline and quality guards

**Files:**
- Create: `server/audio.py`
- Test: `server/tests/test_audio.py`

**Interfaces:**
- Consumes: nothing (pure numpy).
- Produces:
  - `convert_clip(samples: np.ndarray, src_rate: int) -> tuple[bytes, bytes]` returning `(training_wav_bytes, master_wav_bytes)`. `samples` is Float32, mono (1-D) or multi-channel (2-D, channels last); it downmixes to mono. `training` = 24 kHz mono 16-bit WAV; `master` = `src_rate` mono 16-bit WAV.
  - `check_quality(samples: np.ndarray, src_rate: int, noise_rms: float | None = None) -> QualityResult` where `QualityResult` is a dataclass `{ok: bool, hard_reject: bool, reason: str | None, warning: str | None, peak: float, rms_dbfs: float, duration_s: float, snr_db: float | None}`.
  - `noise_floor_rms(samples: np.ndarray) -> float` (linear RMS of a silence sample, for calibration).

- [ ] **Step 1: Write the failing tests**

```python
# test_audio.py
def test_convert_downmixes_and_resamples_to_24k_16bit():
    # 1 s of 48kHz stereo float32 -> training WAV reads back as mono/24000/int16
    training, master = convert_clip(stereo_48k_1s, 48000)
    data, sr = soundfile.read(io.BytesIO(training), dtype="int16")
    assert sr == 24000 and data.ndim == 1
    # master keeps source rate, mono
    mdata, msr = soundfile.read(io.BytesIO(master), dtype="int16")
    assert msr == 48000 and mdata.ndim == 1

def test_convert_uses_reported_rate_not_48k():   # Review Focus: non-48k rate
    training, _ = convert_clip(mono_44100_1s, 44100)
    data, sr = soundfile.read(io.BytesIO(training), dtype="int16")
    assert sr == 24000
    assert abs(len(data) - 24000) <= 2   # ~1 s preserved, converted from 44.1k

def test_guard_rejects_clipping():       # peak >= 0.99
def test_guard_rejects_too_quiet():      # RMS < -40 dBFS
def test_guard_rejects_too_short():      # < 1.5 s
def test_guard_rejects_too_long():       # > 15 s
def test_guard_accepts_good_clip():      # 3 s, -20 dBFS, peak 0.8 -> ok, not hard_reject
def test_guard_noise_is_warning_not_reject():  # poor SNR -> ok True, warning set, hard_reject False
```

- [ ] **Step 2: Run to verify they fail**

Run: `cd server && python -m pytest tests/test_audio.py -v`
Expected: FAIL (module/functions not defined).

- [ ] **Step 3: Implement `audio.py`**

Downmix by averaging channels. Resample with `scipy.signal.resample_poly(samples, 24000, src_rate)` (no ffmpeg). Write WAV via `soundfile.write(buf, data_int16, rate, subtype="PCM_16", format="WAV")`. Guards compute peak = max abs, rms_dbfs = `20*log10(rms)`, duration = `len/src_rate`; SNR (when `noise_rms` given) = `20*log10(rms/noise_rms)`, warn below ~15 dB. First matching hard reject wins; its reason is a plain-language string.

- [ ] **Step 4: Run to verify pass**

Run: `cd server && python -m pytest tests/test_audio.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add server/audio.py server/tests/test_audio.py
git commit -m "feat: audio pipeline (24k mono 16-bit) and quality guards"
```

---

### Task 2: Storage adapters

**Files:**
- Create: `server/storage.py`
- Test: `server/tests/test_storage.py`

**Interfaces:**
- Consumes: nothing.
- Produces:
  - `class Storage(Protocol)`: `put(key: str, data: bytes) -> None`, `get(key: str) -> bytes`, `exists(key: str) -> bool`, `list(prefix: str) -> list[str]`, `delete(key: str) -> None`.
  - `class LocalStorage(root: Path)` - keys map to files under `root`; used by dev and all tests.
  - `class S3Storage(bucket: str, client)` - `client` is a boto3 S3 client pointed at the R2 endpoint; used in production.

- [ ] **Step 1: Write the failing tests** (against `LocalStorage(tmp_path)`)

```python
def test_put_then_get_roundtrips():
def test_exists_true_after_put_false_before():
def test_list_returns_keys_under_prefix_only():
def test_delete_removes_key():
def test_get_missing_raises_keyerror():
```

- [ ] **Step 2: Run to verify they fail**

Run: `cd server && python -m pytest tests/test_storage.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement `storage.py`**

`LocalStorage` writes bytes to `root/<key>` (creating parent dirs), `list` walks the prefix and returns forward-slash keys. `S3Storage` wraps `put_object`/`get_object`/`head_object`/`list_objects_v2`/`delete_object`; `get` raises `KeyError` on missing. No network in tests - `S3Storage` is exercised only via the API task's dependency wiring with a local backend by default.

- [ ] **Step 4: Run to verify pass**

Run: `cd server && python -m pytest tests/test_storage.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add server/storage.py server/tests/test_storage.py
git commit -m "feat: storage interface with local and R2 (S3) adapters"
```

---

### Task 3: Dataset layer (save, resume, zip)

**Files:**
- Create: `server/dataset.py`
- Test: `server/tests/test_dataset.py`

**Interfaces:**
- Consumes: `Storage` (Task 2).
- Produces:
  - Keys: `dataset/wavs/clip_%04d.wav`, `dataset/masters/clip_%04d.wav`, `dataset/metadata.csv`, `dataset/progress.json`.
  - `save_clip(storage, prompt_text: str, training_wav: bytes, master_wav: bytes, warning: str | None) -> ClipRecord` where `ClipRecord = {clip_id: int, wav_path: str}`. If `prompt_text` already has a clip, that id is reused and its audio + metadata line are overwritten; else the next id is assigned. `metadata.csv` and `progress.json` are rewritten whole (build new bytes, then one `put` each).
  - `load_progress(storage) -> dict[str, ClipRecord-ish]` keyed by exact `prompt_text`.
  - `resume_index(prompts: list[str], progress) -> int` - index of the first prompt whose text has no recording (or `len(prompts)` when all done).
  - `build_zip_stream(storage) -> Iterator[bytes]` - yields a zip of the whole `dataset/` tree, reading one object at a time.

- [ ] **Step 1: Write the failing tests** (LocalStorage)

```python
def test_save_clip_writes_wav_master_and_metadata_line():
def test_metadata_line_format_is_pipe_path_transcript():  # "wavs/clip_0001.wav|<text>"
def test_rerecord_same_prompt_reuses_id_and_rewrites_one_line():  # Review Focus: re-record
    r1 = save_clip(s, "the cat sat", wav_a, m_a, None)
    r2 = save_clip(s, "the cat sat", wav_b, m_b, None)
    assert r1.clip_id == r2.clip_id
    assert metadata_text(s).count("the cat sat") == 1
def test_resume_index_skips_recorded_by_text_after_insert():  # Review Focus: prompt edit
    # record line 2 of 3, then prepend a new line -> resume lands on the new unrecorded line
def test_resume_index_is_total_when_all_recorded():
def test_zip_stream_reproduces_tree_and_is_lazy_generator():  # Review Focus: partial/large zip
    assert inspect.isgenerator(build_zip_stream(s))
    # unzip the concatenated chunks -> contains dataset/wavs/clip_0001.wav and metadata.csv
def test_zip_stream_of_empty_dataset_is_valid_zip():
```

- [ ] **Step 2: Run to verify they fail**

Run: `cd server && python -m pytest tests/test_dataset.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement `dataset.py`**

`progress.json` holds `{prompt_text: {clip_id, warned}}` plus a `next_id` counter; it is the lookup for both id-reuse and resume. `metadata.csv` is derived from progress order. Rewrite both atomically per save (whole-object `put`; R2/local puts are atomic at the object level). `build_zip_stream` uses Python's `zipfile.ZipFile` over a streaming buffer (e.g. `zipstream-ng`, or a generator that writes each entry to a `SpooledTemporaryFile` and yields) so only the current clip is resident.

- [ ] **Step 4: Run to verify pass**

Run: `cd server && python -m pytest tests/test_dataset.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add server/dataset.py server/tests/test_dataset.py
git commit -m "feat: dataset save/resume/zip over the storage layer"
```

---

### Task 4: Prompt set and spoken-form normalization

**Files:**
- Create: `server/prompts.py`, `server/prompts.txt` (generated default)
- Test: `server/tests/test_prompts.py`
- Read: `restaurant_script.txt` (repo root)

**Interfaces:**
- Consumes: nothing.
- Produces:
  - `to_spoken(text: str) -> str` - expands written-but-spoken-differently forms to words: digits/currency (`R50` -> "fifty rand"), `24/7` -> "twenty four seven", `%`, `&`, common abbreviations; leaves brand names (ProtoGen) as written.
  - `split_sentences(text: str) -> list[str]`.
  - `load_prompts(path: str) -> list[str]` - one prompt per non-blank line.

- [ ] **Step 1: Write the failing tests**

```python
def test_to_spoken_expands_currency():     # "R50" -> "fifty rand"
def test_to_spoken_expands_24_7():         # "24/7" -> "twenty four seven"
def test_to_spoken_keeps_brand_names():    # "ProtoGen" unchanged
def test_split_sentences_splits_on_terminal_punctuation():
def test_load_prompts_ignores_blank_lines():
```

- [ ] **Step 2: Run to verify they fail**

Run: `cd server && python -m pytest tests/test_prompts.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement `prompts.py`** (use `num2words` for number-to-words), then **generate `server/prompts.txt`**: the public-domain Harvard Sentences (ship the list as data) followed by `restaurant_script.txt` run through `split_sentences` + `to_spoken`, ~150 lines total.

- [ ] **Step 4: Run to verify pass + eyeball the file**

Run: `cd server && python -m pytest tests/test_prompts.py -v` (PASS), then open `server/prompts.txt` and confirm every line is plain spoken text with no digits/symbols left.

- [ ] **Step 5: Commit**

```bash
git add server/prompts.py server/prompts.txt server/tests/test_prompts.py
git commit -m "feat: prompt set (Harvard + ad copy) with spoken-form normalization"
```

---

### Task 5: Config and passphrase auth

**Files:**
- Create: `server/config.py`, `server/auth.py`
- Test: `server/tests/test_auth.py`

**Interfaces:**
- Consumes: nothing.
- Produces:
  - `config.get_settings() -> Settings` reading env: `VOICE_PASSPHRASE`, `STORAGE_BACKEND` (`local`|`r2`, default `local`), `LOCAL_STORAGE_ROOT`, `R2_ACCOUNT_ID`/`R2_ACCESS_KEY_ID`/`R2_SECRET_ACCESS_KEY`/`R2_BUCKET`/`R2_ENDPOINT`, `CORS_ORIGIN`, `PORT` (default 8000). A missing passphrase in `r2` mode raises at startup.
  - `config.make_storage(settings) -> Storage` - `LocalStorage` or `S3Storage` (builds the boto3 client from R2 settings).
  - `auth.verify_passphrase(provided: str | None, settings) -> bool` - constant-time (`hmac.compare_digest`); false on `None`.
  - `auth.require_passphrase` - FastAPI dependency reading header `X-Voice-Passphrase`; raises `HTTPException(401)` when `verify_passphrase` is false.

- [ ] **Step 1: Write the failing tests**

```python
def test_verify_true_on_exact_match():
def test_verify_false_on_wrong_or_none():
def test_make_storage_returns_local_by_default():
def test_settings_r2_mode_requires_passphrase():  # raises when unset
```

- [ ] **Step 2: Run to verify they fail**

Run: `cd server && python -m pytest tests/test_auth.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement `config.py` and `auth.py`.** Never log secret values.

- [ ] **Step 4: Run to verify pass**

Run: `cd server && python -m pytest tests/test_auth.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add server/config.py server/auth.py server/tests/test_auth.py
git commit -m "feat: settings, storage factory, and passphrase auth"
```

---

### Task 6: FastAPI app and routes

**Files:**
- Create: `server/serve.py`, `server/requirements.txt`
- Test: `server/tests/test_api.py`

**Interfaces:**
- Consumes: `audio` (T1), `storage` (T2), `dataset` (T3), `prompts` (T4), `config`/`auth` (T5).
- Produces the app and endpoints (all except the health check depend on `require_passphrase`):
  - `GET /api/health` -> `{"status": "ok"}` (ungated).
  - `GET /api/prompts` -> `{"prompts": [...], "total": n}`.
  - `GET /api/progress` -> `{"next_index": i, "recorded": [prompt_text...], "total": n}`.
  - `POST /api/noise` (body: raw little-endian Float32 PCM; query `src_rate`) -> `{"noise_rms": float}`.
  - `POST /api/clips` (body: raw Float32 PCM; query `src_rate`, `prompt_text`, optional `noise_rms`) -> on hard reject `422 {"reason": ...}`; on ok `200 {"clip_id", "wav_path", "warning"}` and the clip is already in storage.
  - `GET /api/download` -> `StreamingResponse` of `build_zip_stream`, `Content-Disposition: attachment; filename="voice-dataset.zip"`.
  - CORS: allow only `settings.CORS_ORIGIN`. Static mount of `../web` for local dev convenience.

- [ ] **Step 1: Write the failing tests** (FastAPI `TestClient`, `STORAGE_BACKEND=local`, a known passphrase)

```python
def test_health_ok_without_passphrase():
def test_clips_without_passphrase_is_401_and_writes_nothing():  # Review Focus: auth
def test_clips_with_passphrase_saves_and_returns_path():
def test_clips_hard_reject_returns_422_and_no_write():  # e.g. 0.5 s clip
def test_progress_reflects_saved_clip():
def test_download_returns_zip_bytes():
```

- [ ] **Step 2: Run to verify they fail**

Run: `cd server && python -m pytest tests/test_api.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement `serve.py`** wiring the modules; parse the Float32 body with `np.frombuffer(body, dtype="<f4")`. Write `requirements.txt` (fastapi, uvicorn, numpy, soundfile, scipy, boto3, num2words, python-multipart, zipstream-ng, pytest).

- [ ] **Step 4: Run to verify pass + whole suite green**

Run: `cd server && python -m pytest -v`
Expected: PASS (all tasks).

- [ ] **Step 5: Commit**

```bash
git add server/serve.py server/requirements.txt server/tests/test_api.py
git commit -m "feat: FastAPI routes for prompts, clips, progress, download"
```

---

### Task 7: Browser PCM capture (AudioWorklet)

**Files:**
- Create: `web/pcm-worklet.js`, `web/recorder.js`

**Interfaces:**
- Consumes: nothing.
- Produces (loaded as ES modules by Task 8):
  - `pcm-worklet.js` - an `AudioWorkletProcessor` that forwards input Float32 frames to the main thread and posts a periodic RMS level.
  - `recorder.js` - `class Recorder` with `async start()` (creates/resumes `AudioContext` inside the tap handler, reads `ctx.sampleRate`, begins capture), `stop(): {samples: Float32Array, sampleRate: number}`, an `onlevel(cb)` hook for the meter, and `playback(samples, sampleRate)` using an `AudioBufferSourceNode` (local, no server round-trip).

- [ ] **Step 1: Implement capture.** Mono capture; concatenate frames on stop; `sampleRate` is whatever the context reports (never hardcoded). Start strictly inside the user-gesture handler so iOS Safari resumes the context.

- [ ] **Step 2: Manual verify on desktop Chrome.** Serve `web/` and a scratch page that imports `Recorder`, record 3 s, log `sampleRate` and `samples.length`; confirm `length approx = 3 * sampleRate` and playback is audible.

- [ ] **Step 3: Manual verify on a real phone** (iOS Safari + Android Chrome) over the deployed HTTPS URL once Task 9 is live, or via a tunnel: mic prompt appears, capture starts on tap, playback works, logged `sampleRate` recorded (may be 44100 on iOS).

- [ ] **Step 4: Commit**

```bash
git add web/pcm-worklet.js web/recorder.js
git commit -m "feat: AudioWorklet raw-PCM capture with level meter and local playback"
```

---

### Task 8: Frontend UI and flow

**Files:**
- Create: `web/index.html`, `web/app.js`, `web/styles.css`, `web/config.js`

**Interfaces:**
- Consumes: `Recorder` (T7); backend API (T6) via `config.js` `API_BASE`.
- Produces: the single-screen app.

**Design direction (builder guidance, not generic defaults):** the subject is a focused recording booth for one voice - calm, legible, phone-first. One memorable element: the prompt itself, set large in a confident display face, everything else quiet around it. Pick a deliberate palette and type pairing for *this* (a recording/teleprompter feel), not a cream+serif+terracotta or dark+acid-green default. Large one-handed tap targets; visible focus; `prefers-reduced-motion` respected; the level meter is the one live motion. All copy sentence case, plain hyphens, active voice ("Accept", "Re-record", "Download dataset").

- [ ] **Step 1: Build the passphrase gate.** First view asks for the passphrase; store in `localStorage`; send as `X-Voice-Passphrase` on every call; a 401 clears it and returns to the gate with "That passphrase did not work. Try again."

- [ ] **Step 2: Build the teleprompter flow.** On load, GET `/api/prompts` + `/api/progress`, jump to `next_index`. Per prompt: Record -> live meter + timer -> Stop -> auto playback -> Accept / Re-record. Accept POSTs PCM to `/api/clips`; on 200 advance (show saved, or the warning); on 422 show `reason` and stay. A "skip listen-back" toggle, off by default. One-time noise calibration on first run (record ~2 s silence -> `/api/noise`, keep `noise_rms`, send it with clips).

- [ ] **Step 3: Resume + download.** Resume comes from the backend `next_index` (text-matched server-side). A menu action calls `/api/download` and saves the zip.

- [ ] **Step 4: Manual verify end to end** against the local backend: record several prompts, force a too-quiet and a too-short clip (see the reject reasons), re-record one already accepted and confirm no duplicate line, reload and confirm resume, download and unzip the tree. Check mobile layout at 390px width and keyboard focus.

- [ ] **Step 5: Commit**

```bash
git add web/index.html web/app.js web/styles.css web/config.js
git commit -m "feat: recording UI - passphrase gate, teleprompter flow, resume, download"
```

---

### Task 9: Deploy manifests, vault entry, and docs

**Files:**
- Create: `server/render.yaml` (or Render dashboard notes), `web/vercel.json`, `.gitignore` check
- Modify: `README.md`; portfolio-secrets: `secrets/voice-tool.env.example` and `projects.json`

**Interfaces:**
- Consumes: all prior tasks.
- Produces: deployable configuration and the vault template; no new runtime code.

- [ ] **Step 1: Backend deploy config.** `render.yaml` for a Python web service: `pip install -r server/requirements.txt`, start `uvicorn serve:app --host 0.0.0.0 --port $PORT` (cwd `server`), env from the vault (decrypted at boot like the other backends), `STORAGE_BACKEND=r2`. Confirm no secret is committed.

- [ ] **Step 2: Frontend deploy config.** `web/vercel.json` for a static deploy; `config.js` `API_BASE` points at the Render URL. Confirm `.gitignore` still excludes `data/`, `datasets/`, `*.wav`.

- [ ] **Step 3: Vault template.** Add `secrets/voice-tool.env.example` listing `VOICE_PASSPHRASE`, `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET`, `R2_ENDPOINT`, `CORS_ORIGIN`, `STORAGE_BACKEND=r2`; add a `voice-tool` entry to `projects.json` pointing at the voice-tool repo. (Real values and sealing are Sanele's step - he creates R2/Render/Vercel and sets the passphrase; nothing secret passes through the agent.)

- [ ] **Step 4: README.** Document local dev (`python -m venv`, install, `uvicorn serve:app`, open the page) and the deploy shape (Vercel + Render + R2 + vault). Plain hyphens, sentence case.

- [ ] **Step 5: Verify + commit.** Run the full backend suite once more (`cd server && python -m pytest -v`, PASS), then:

```bash
git add server/render.yaml web/vercel.json README.md
git commit -m "docs: deploy config, vault template entry, and run/deploy README"
```

(The vault template + `projects.json` are committed separately in the portfolio-secrets repo.)

---

## Notes for the executor

- Run all Python from `server/` so `import audio`, `import storage`, etc. resolve; tests live in `server/tests/`.
- Keep bodies out of the plan's code steps - signatures and test assertions are given; write idiomatic Python/JS for the rest.
- Go-live is gated on Sanele providing the R2 bucket, Render service, Vercel project, and passphrase (per the design doc's "His to provide" section). The build and the full test suite complete without any of those (local storage backend).
