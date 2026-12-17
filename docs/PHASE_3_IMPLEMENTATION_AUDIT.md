# Phase 3 Implementation Audit (voice-tool)

_Date: 2026-12-17 · Read-only inspection. No code changed. Required by the Phase 3 supplement §10; implementation must not start until this is accepted._

Companion design: `docs/superpowers/specs/2026-12-17-voice-dataset-manager-design.md` (approved with the §10-20 revisions).

---

## 1. Existing architecture

- **Backend**: one FastAPI app, `server/serve.py` (~504 lines), started as `uvicorn serve:app --host 0.0.0.0 --port $PORT --workers 1` (`render.yaml:17`). Render **free** tier (512 MB RAM, CPU, ephemeral FS). `--workers 1` is mandatory - the clip-save path relies on a process-local lock. Python pinned 3.11.9.
- **Dependencies** (`server/requirements.txt`): fastapi, uvicorn==0.30.6, numpy, soundfile, scipy, boto3, num2words, python-multipart, httpx, tzdata, pytest. **No ML, no ffmpeg.** `soundfile`+`numpy`+`scipy` are present (so cheap server-side WAV *header* validation is possible without new deps).
- **Persistence**: object storage only, **no SQL DB**. `Storage` Protocol (`server/storage.py`) with `LocalStorage` (dev FS) and `S3Storage` (boto3 → Backblaze B2 in prod). Methods: `put/get/exists/list/delete/download_file`.
- **Frontend**: static, multi-page vanilla ES modules in `web/` - `index.html` (the booth) and `speak.html` (the Speak page), no SPA router, no framework. Served by Vercel in prod; a `StaticFiles` mount serves it in local dev.
- **Inference**: user-run Google Colab notebook (`training/voice_clone.ipynb`) running **F5-TTS zero-shot** behind a cloudflared quick-tunnel; it registers its URL at `/api/voice/endpoint` (freshness TTL 300 s) and `/api/speak` proxies to it.
- **Secrets**: portfolio-secrets age vault. Render dashboard holds only `AGE_KEY`; `server/load-secrets.sh` decrypts the committed `server/secrets.env.age` → `.env` at boot (`render.yaml:17`). Vercel gets only public `API_BASE`/`COLAB_NOTEBOOK_URL` (`web/config.js`).

## 2. Relevant files and functions

**Backend**
- `serve.py` - routes: `/api/auth/signup|login|me|colab-token`, `/api/voice/passphrase`, `/api/prompts` (GET/PUT), `/api/progress`, `/api/noise`, `/api/clips` (POST), `/api/download`, `/api/voice/endpoint`, `/api/voice/status`, `/api/speak`, `/api/health`, `/api/version`. `require_account` dependency (Bearer → account_id, or passphrase → None). In-memory per-IP rate limiter (`RATE_LIMIT_PER_MINUTE`, default 60). `_valid_endpoint_url` restricts tunnels to `https://*.trycloudflare.com`. Caps: `MAX_CHARS=600`, `MAX_AUDIO_BYTES=8MB`, `MAX_UPLOAD_BYTES=25MB`.
- `config.py` - `Settings` (secrets `repr=False`), `make_storage()`, `STORAGE_BACKEND` `local|s3`; s3 requires `VOICE_PASSPHRASE`, `AUTH_TOKEN_SECRET`, `S3_BUCKET/ENDPOINT/REGION/ACCESS_KEY_ID/SECRET_ACCESS_KEY`.
- `accounts.py` - `account_base(id)` → `"accounts/<id>/"`; `create/verify/get`; scrypt hashing; `INDEX_KEY="accounts/index.json"`; `public()` strips secret fields; verify has user-enumeration-timing protection.
- `session.py` - `issue()/verify()` HMAC-SHA256 tokens `{sub, exp}` (stdlib only).
- `auth.py` - `require_passphrase` / `verify_passphrase` (the machine gate used by `/api/speak` ↔ Colab).
- `dataset.py` - `PREFIX="dataset/"`; `_name(id)="clip_%04d.wav"`; `_wav_key`→`wavs/`, `_master_key`→`masters/`; `save_clip()` writes `wavs/`, `masters/`, `metadata.csv`, `progress.json` (audio first, then indexes); `_metadata_bytes()` emits `wavs/clip_NNNN.wav|transcript` lines sorted by clip_id (newlines flattened); `build_zip_stream()` streams a zip rooted at `dataset/` (strips the account base, one object in memory at a time).
- `audio.py` - `TRAINING_RATE=24000`; `convert_clip()` → `(training 24 kHz mono, master src_rate mono)` both PCM16; `normalize()` (single gain boost); `check_quality()` (`MIN_DURATION_S=1.5`, `MAX_DURATION_S=300`, `CLIP_PEAK=0.99`, `MIN_RMS_DBFS=-50`, `MIN_SNR_DB=15`); `noise_floor_rms()`.
- `voice_endpoint.py` - tunnel registry, `DEFAULT_TTL=300`.
- `keepalive.py`, `prompts.py`, `promptstore.py` - keep-alive peers; prompt text store.

**Frontend**
- `recorder.js` - `Recorder`: raw-PCM capture via AudioWorklet at the context's native rate (Float32), level/frame callbacks, local playback.
- `app.js` - booth flow (auth → calibrate → booth → done). Uploads a take to `POST /api/clips?src_rate=&prompt_text=&noise_rms=` as **raw Float32 PCM bytes** (not a WAV). UI floor `MIN_SECONDS=60`.
- `speak.js` - `GET /api/voice/status`, `POST /api/speak {text}` → `arrayBuffer`; splits text by 600 chars; `encodeWav`/`stitch`/download.
- `auth.js`, `config.js` (`API_BASE`, `COLAB_NOTEBOOK_URL`), `profile-menu.js`, `passage.js`, `script-util.js`, `pcm-worklet.js`.

**Colab**
- `training/voice_clone.ipynb` + `training/backend_client.py` (also embedded verbatim in the notebook; kept in sync by `tests/test_notebook_bootstrap.py`): `BackendClient.download_dataset()` → `GET /api/download`; `register_endpoint()`; `fetch_passphrase()`; `build_reference()` (concat masters in order, trim ~15 s).

**Tests** (`server/tests/`): `test_api.py` (HTTP surface), plus `test_dataset, test_audio, test_accounts, test_session, test_auth, test_config, test_voice_endpoint, test_backend_client, test_prompts, test_promptstore, test_storage, test_keepalive`, `conftest.py`. Frontend: `web/script-util.test.js`. (Tests run against `LocalStorage`.)

## 3. Current storage layout
```
accounts/index.json                              # [{id,email,name,...}] (secrets stripped from API output)
accounts/<id>/dataset/progress.json              # {next_id, clips:{prompt_text:{clip_id,warned}}}
accounts/<id>/dataset/metadata.csv               # wavs/clip_0001.wav|transcript  (sorted by clip_id)
accounts/<id>/dataset/wavs/clip_0001.wav         # 24 kHz mono PCM16 (training)
accounts/<id>/dataset/masters/clip_0001.wav      # src_rate mono PCM16 (high-fidelity master)
```
`/api/clips` writes under `account_base(id)+"dataset/"`. `build_zip_stream` re-roots the zip at `dataset/`.

## 4. Existing authentication behaviour
- Signup/login (`accounts.create/verify`, scrypt) → HMAC session token (`session.issue`, browser TTL ~30 d). Browser stores `voice.token` in localStorage, sends `Authorization: Bearer`. `require_account` returns the account_id or falls through to the passphrase path.
- **Colab token**: same mechanism, longer TTL (~180 d), via `/api/auth/colab-token`.
- **Machine gate**: `/api/speak` and the Colab `/speak` use the `X-Voice-Passphrase` header (`auth.py`), driven by `VOICE_PASSPHRASE`.
- Per-IP in-memory rate limiting; per-account storage isolation under `accounts/<id>/`.
- **Implication for Phase 3**: every new dataset/segment/generation route uses `require_account` and keys strictly under `accounts/<id>/`; ownership (account → dataset → session → segment) must be re-checked on every call (supplement §16).

## 5. Existing API request/response formats (the ones Phase 3 touches)
- `POST /api/clips?src_rate&prompt_text&noise_rms` - body `application/octet-stream` = **raw Float32 PCM**; server runs `normalize()`+`check_quality()`+`convert_clip()` then `save_clip()`. → `200 {warning?}` / `422 {reason}`. **Phase 3's new segment upload is a different contract** (browser sends a finished 24 kHz WAV), so it is a *new* route, leaving `/api/clips` untouched.
- `GET /api/download` - streamed zip (`build_zip_stream`) of the old `dataset/` tree. **Left untouched** (§15/§17).
- `POST /api/speak {text}` - → `audio/wav` bytes / `401|422|429|503`. Persistence must wrap this without changing its response (§15).
- `GET /api/voice/status` → `{ready}`. `GET /api/progress` → `{recorded:[...]}`.

## 6. Colab ZIP compatibility requirements (verified from the real notebook)
`training/voice_clone.ipynb` cell-8, exact behaviour:
1. `GET /api/download` → `dataset.zip`, `extractall` to `clips/`.
2. Finds metadata by `rglob("metadata.csv")` → `dataset_dir = <that file>.parent` (tolerant of nesting depth).
3. Parses lines `wavs/clip_NNNN.wav|transcript` (split on `|`, keeps only `Path(name).name`), **in file order**.
4. **Reads audio from `dataset_dir/masters/<clip_name>`** via `soundfile`, at native rate; `build_reference` raises if clip rates differ.
5. Concatenates masters in order, trims to ~15 s.

**Therefore, to work with the UNMODIFIED notebook, any export zip must contain:**
- `metadata.csv` (any depth), `|`-delimited, lines whose filename `.name` matches files in `masters/`;
- a sibling **`masters/<clip_name>`** directory of audio at a **single consistent sample rate**;
- clips in the intended reference order.

A plain `wavs/`-only LJSpeech zip would **fail** (the notebook never reads `wavs/` for audio). This is the §18 contract. (`wavs/` is still wanted for standard fine-tuners, so the export should carry both.)

## 7. Risks and proposed migration strategy

**Risk R1 - export ↔ notebook (the §18 vs "dataset is for fine-tune" tension).**
Resolution: the new `GET /api/datasets/{dsid}/export` zip emits `dataset/metadata.csv` + `dataset/wavs/clip_NNNN.wav` + `dataset/masters/clip_NNNN.wav`, where **both `wavs/` and `masters/` hold the same 24 kHz segment WAVs** (one consistent rate). This satisfies the unmodified notebook *and* standard fine-tune layout. `/api/download` and the old tree stay exactly as they are. **Residual decision D1**: today's masters are src-rate "high fidelity"; the new masters would be 24 kHz. For F5 (which runs at 24 kHz) this is functionally fine; retaining per-segment native-rate would cost ~2x storage. Recommend 24 kHz masters.

**Risk R2 - upload contract & quality.** New segment upload sends a finished 24 kHz WAV from the browser, bypassing server `normalize()`/SNR. Per §16 the server validates the WAV **header** (RIFF/PCM, mono, 24 kHz, size, duration) - cheap with `soundfile` (≤12 s mono ≈ <1 MB). Per §11-12 quality metrics (rms, peak, clipping %, silence ratio) are computed in the browser and stored as indicators; questionable clips are **flagged, not auto-discarded** (§12.1). The paired-noise SNR gate does not apply to uploads (no noise sample) and is dropped for the new pipeline; `/api/clips` keeps its gate.

**Risk R3 - 512 MB / `--workers 1`.** No Whisper or heavy decode server-side (§20). Only header validation + object store/stream. Export reuses the one-object-at-a-time `build_zip_stream` pattern. New writes respect the existing process-local lock and extend it to related manifest ops (§14.1).

**Risk R4 - B2 transaction cost.** Stats computed by listing+reading every segment JSON would burn Class-B transactions. Cache a stats roll-up in the dataset manifest, updated on write/delete, with a rebuild path; the segment objects remain the source of truth (§14.1 validate-before-use, detect orphans).

**Risk R5 - idempotency (§16).** Each segment stores `idempotency_key` + payload checksum. Same key + same checksum → return existing segment id (no duplicate object/metadata); same key + different checksum → conflict error.

**Risk R6 - deletion safety (§14.2).** Verify ownership → enumerate objects → delete → update index → report partials; never report success while objects remain.

**Risk R7 - frontend is multi-page.** The dataset manager and audio library are new pages (e.g. `datasets.html`, `library.html`) + modules, plus two Web Workers (segmenter, Whisper). The booth and Speak page must keep working; shared modules (`recorder.js`, `auth.js`, `config.js`, `script-util.js`) are reused, not forked.

**Risk R8 - test suite.** The existing suite must stay green; new modules get their own tests; `test_notebook_bootstrap.py` must still pass (do not touch the notebook/backend_client).

**Migration strategy (§17, idempotent, non-destructive).** On first dataset-manager load, if `accounts/<id>/dataset/progress.json` has clips and no migration marker: create dataset "Imported voice"; per clip create session + segment metadata and **copy** the old audio into the new `datasets/<dsid>/` layout (leaving the old `dataset/` tree fully intact); transcript = the stored `prompt_text` (`transcript_source:"prompt"`, reviewed=false); full-length (~60 s) clips get `needs_split:true` (owner splits later in-browser; max segment is 12 s). Track per-clip status (`pending|in_progress|completed|failed`), resume after interruption, verify imported count against the source, mark complete only after verification, and emit a migration report (naming any clip that could not be imported and why). **Residual decision D2**: copy old audio into the new layout (self-contained, ~duplicate storage) vs reference the old keys in place. Recommend copy.

## 8. Files expected to change / be added

**New backend**: `server/datasets.py` (dataset/session/segment model + manifest integrity + stats roll-up), `server/generations.py` (persist + library), `server/migrate.py` (§17 migration); reuse `audio.py` for WAV-header validation. Routes added to `serve.py`.
**Changed backend**: `serve.py` (new routes; wrap `/api/speak` to persist-after-return per §15; **no change** to `/api/clips`, `/api/download`, or the machine gate). Possibly `config.py` for a couple of optional settings (generation cap, segment defaults) - kept minimal, documented.
**New frontend**: `web/datasets.html` + `web/datasets.js`; `web/library.html` + `web/library.js`; `web/wav-encode.js` (Float32 → 24 kHz mono PCM16 WAV via `OfflineAudioContext`); `web/segmenter.worker.js` (silence-based, §11); `web/whisper.worker.js` (transformers.js, §13). Reuse `recorder.js`, `auth.js`, `config.js`, `script-util.js`; add nav links. transformers.js is a **client** asset (CDN/vendored), not a server dep.
**New tests**: `server/tests/test_datasets.py`, `test_segments.py`, `test_generations.py`, `test_migrate.py`; extend `test_api.py`; frontend tests for `wav-encode` and the segmenter.
**Unchanged (hard rule)**: `training/voice_clone.ipynb`, `training/backend_client.py`, `/api/download`, `/api/clips`, and the old `accounts/<id>/dataset/` tree (§15/§17/§18).
**New env vars**: none required (reuses existing `S3_*` from the vault). Any optional tuning var (e.g. a generation-retention cap) will be documented per the mandatory-rules.

---

## Residual decisions - SETTLED (2026-12-17)
- **D1 [RESOLVED]**: export `masters/` at **24 kHz** (same clips as `wavs/`). No separate native-rate copy; no extra storage.
- **D2 [RESOLVED]**: migration **copies** old audio into the new layout; the old `dataset/` tree stays fully intact.
- **D3 [RESOLVED]**: supplement section 20 **ends** at "The backend must not perform: - Whisper inference." There is no further text; the backend does no Whisper inference (all transcription is browser-side).
