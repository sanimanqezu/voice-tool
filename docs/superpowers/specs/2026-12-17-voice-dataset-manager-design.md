# Voice Dataset Manager (Phase 3) - Design

_Date: 2026-12-17_
_Status: Approved with revisions (2026-12-17 supplement, sections 10-20). See `docs/PHASE_3_IMPLEMENTATION_AUDIT.md`. Settled: D1 = 24 kHz masters in the export, D2 = copy migration, supplement section 20 ends at "Whisper inference". Ready for the implementation plan._
_Scope: Phase 3 of the voice-tool upgrade (dataset + storage). No GPU, no training. The dataset is built **purely for the future fine-tune (Phase 4)**; today's zero-shot Colab path, `GET /api/download`, and the old `accounts/<id>/dataset/` tree are left **completely untouched** and keep running off the existing sample._

---

## 1. Intent and why

Today voice-tool captures **one short teleprompter read per account** (record a ~60s passage, accept, done) and stores it as **one clip per prompt line** under `accounts/<id>/dataset/`. That is enough for a single zero-shot reference, but not for what the owner actually needs next: a **growing, clean dataset of his own South African-accented speech** that a later phase can fine-tune on.

The root-cause doc (`docs/CONVERSATION_AND_PLAN.md`) already settled that the accent problem is only fixable by fine-tuning on the owner's own voice. Fine-tuning needs **20-40 minutes of clean, short `(audio, exact transcript)` pairs**. Phase 3 builds the tool that collects and manages that dataset, plus it makes generated speech persist (Problem D). It deliberately stops short of training (Phase 4) and of replacing Colab (Phase 5).

This phase also closes the persistence gap found in the audit: generated speech from `/api/speak` is currently streamed back and never stored, so there is no history of what was produced.

## 2. Goals

- Record **across many sessions** and keep accumulating, instead of a single "done" sample.
- **Upload audio the owner already has** (phone memos, old recordings) into the dataset.
- **Auto-split long recordings/uploads into training segments** (a few seconds each), cutting only at silences so a word is never split.
- A **dataset manager**: see total and usable minutes, segment count, how many segments still need a transcript; create / rename / delete datasets; play, edit the transcript of, or delete any segment.
- Each segment carries its **exact transcript** - typed/pasted, auto-drafted in the browser (Whisper via transformers.js) and corrected, or inherited from the teleprompter prompt.
- **Persist generated speech** and list it in a simple audio library (play, download, delete).
- **Export** the dataset as a zip of `metadata.csv` + `wavs/` + `masters/` (all 24 kHz mono) - a standard LJSpeech training set for the Phase 4 fine-tune that is **also consumable by today's Colab notebook unmodified** (the notebook reads audio from `masters/`; see audit section 6 and supplement section 18). `/api/download` and the old `dataset/` tree stay untouched.
- Migrate any existing single-sample clips into the new model with nothing lost.

## 3. Non-goals (later phases, explicitly out of scope here)

- Fine-tuning / training a model (Phase 4).
- Replacing the manual Colab GPU step with hosted/automatic inference (Phase 5).
- Actually fixing the Indian/American accent - that is the fine-tune result, not this phase.
- Resolving commercial licensing (owner's decision: personal use for now).
- New authentication, roles, or a SQL database.

## 4. Anti-goals (what would make this a failure even if it "works")

- Breaking the current Colab inference path or the `/api/speak` flow.
- Adding server-side ML or heavy audio processing that blows the 512 MB free Render tier.
- Introducing a new secret or a second secrets system (must reuse the vault + existing B2 creds).
- Losing or corrupting any existing recording during migration.
- Shipping segmentation that cuts words in half, or a dataset whose export the notebook can't read.

## 5. Constraints (the environment this must live in)

- **Backend**: single-file-ish FastAPI on Render **free** tier - 512 MB RAM, CPU only, `--workers 1` (clip save uses a process-local lock), ephemeral filesystem, keep-alive window 09:00-16:30 SAST. The backend must stay a **thin storage + API layer**.
- **Storage**: S3-compatible object storage (Backblaze B2, 10 GB free) via the existing `Storage` protocol (`put/get/exists/list/delete/download_file`), plus small JSON manifests. **No SQL database.** Everything namespaced under `accounts/<id>/`.
- **Secrets**: reuse the portfolio-secrets age vault; Render gets only `AGE_KEY`; Vercel gets only public config. **Phase 3 needs no new secret** (reuses `S3_*` already in the vault).
- **Compute**: free-only. No paid GPU/API. Heavy work (recording, silence-splitting, Whisper) runs **in the browser on the owner's machine**.
- **Frontend**: static vanilla ES modules on Vercel. No framework. Build on the existing `Recorder`, `auth`, `config`, `api()` helpers.
- **Browser features used**: AudioWorklet (already in use), `AudioContext.decodeAudioData`, `OfflineAudioContext` (resample to 24 kHz), Web Workers, and transformers.js (WebGPU with WASM fallback) for in-browser Whisper.
- **Privacy**: voice data stays in the owner's B2; transcription runs locally in the browser (no third-party STT service).
- Existing **183 backend tests must stay green**; new endpoints get their own tests.

## 6. Approaches considered

### 6a. Data model - **chosen: B**
- **(A) Extend the prompt-keyed model.** Keep one-clip-per-prompt, bolt on an "extra recordings" bucket and uploads. Less churn; the existing zip keeps working untouched. Rejected: sessions, segmentation, and stats graft on awkwardly and keep fighting the prompt-keying - the real feature set never fits.
- **(B) Sessions -> segments -> dataset.** A recording or upload is a *session*; each session yields one or more *segments* (audio + transcript); segments roll up into a named *dataset* with a manifest and live stats. Chosen: it is exactly the feature set, and it maps straight to a fine-tune manifest in Phase 4. Cost: larger change to storage layout, API, and frontend, plus a one-time migration.

### 6b. Transcripts - **chosen: 2**
- **(1) Typed/known only** - teleprompter reads know their text; for uploads the owner types/pastes. Lightest, zero new compute. Weak spot: transcribing long uploads by hand is tedious.
- **(2) Typed + browser-side auto-transcription** (chosen) - as (1), plus Whisper running in the browser (transformers.js) drafting a transcript per segment that the owner edits. Best fit for uploads; free; private. Cost: more frontend work and a model download (~75-150 MB, cached).
- **(3) Server/Colab transcription** - rejected: 512 MB Render can't hold Whisper, and pushing it to Colab re-introduces the manual GPU step Phase 5 exists to remove.

### 6c. Stack - **chosen: extend the existing stack** (only sensible way)
Extend FastAPI + vanilla JS + the `Storage` abstraction. A rewrite (React) or adding a SQL DB was rejected: it fights the "build on the existing repo" rule, adds a new secret (DB), and throws away working auth/storage/keepalive for no gain.

### 6d. Where segmentation + transcription run - **chosen: browser**
Do silence-splitting and Whisper **in the browser**; the backend only stores finished segments. Rejected server-side splitting: the free tier can't absorb the CPU/RAM, and the browser has already decoded the audio for Whisper, so splitting there is free and consistent.

## 7. The design

### 7a. Storage layout (new, under the existing account namespace)
```
accounts/<id>/
  datasets/index.json                   # [{id, name, created_at, active}]
  datasets/<dsid>/manifest.json         # {id, name, created_at, updated_at, segment_config}
  datasets/<dsid>/sessions/<sid>.json   # {id, source:"record"|"upload", original_name?, created_at, segment_ids:[...]}
  datasets/<dsid>/segments/<segid>.wav  # mono 24 kHz PCM WAV, training-ready
  datasets/<dsid>/segments/<segid>.json # {id, session_id, transcript, transcript_source:"typed"|"auto"|"prompt",
                                        #  duration_s, created_at, quality:{rms, clipped, too_short}}
  generations/index.json                # [{id, text, created_at, dataset_id?, voice?}]
  generations/<genid>.wav               # persisted /api/speak output
```
- The old `accounts/<id>/dataset/` tree is left in place and **migrated** (see 7e).
- Stats (total/usable minutes, counts, % transcribed) are computed by listing `segments/*.json` - no separate counter to keep in sync.

### 7b. Backend API (additions; existing endpoints unchanged)
All require the account Bearer token via the existing `require_account`. All writes respect `--workers 1` + the existing lock.

- `GET  /api/datasets` -> list with computed stats.
- `POST /api/datasets` `{name}` -> create, returns `{id}`.
- `PATCH /api/datasets/{dsid}` `{name?, active?}` -> rename / set active.
- `DELETE /api/datasets/{dsid}` -> delete the dataset and all its objects.
- `POST /api/datasets/{dsid}/segments?src_rate=...&session_id=...&idempotency_key=...` body = WAV bytes (already mono 24 kHz from the browser) + `transcript`, `transcript_source`, `duration_s` as query/form fields -> store one segment, returns `{id}`. One POST per segment (simple, streamable, retry-safe via `idempotency_key`).
- `GET  /api/datasets/{dsid}/segments` -> segment metadata list.
- `GET  /api/datasets/{dsid}/segments/{segid}/audio` -> the segment WAV (playback/review).
- `PATCH /api/datasets/{dsid}/segments/{segid}` `{transcript}` -> edit transcript.
- `DELETE /api/datasets/{dsid}/segments/{segid}` -> delete one segment.
- `POST /api/datasets/{dsid}/sessions` `{source, original_name?}` -> register a session, returns `{id}`.
- `GET  /api/datasets/{dsid}/export` -> zip in LJSpeech layout (`dataset/metadata.csv` + `dataset/wavs/clip_*.wav`), same root the notebook expects. Reuses `build_zip_stream` logic.
- **Persist generations**: on a successful `/api/speak`, also store the WAV to `generations/<genid>.wav` + append to `generations/index.json`. Add `GET /api/generations`, `GET /api/generations/{id}/audio`, `DELETE /api/generations/{id}`.

Upload caps (`MAX_UPLOAD_BYTES`) and the per-IP rate limit from the recent hardening apply to the new upload endpoints too.

### 7c. Browser processing (new `web/` modules)
- **WAV + resample util**: take `Float32Array` + source rate -> mono 24 kHz -> 16-bit PCM WAV `Blob`. Resample via `OfflineAudioContext`.
- **Recording**: reuse `Recorder` (raw PCM). A finished take becomes a *session*; it is segmented, then each segment uploaded.
- **Upload**: `<input type=file accept="audio/*">` -> `decodeAudioData` -> same segmentation pipeline.
- **Segmentation (Web Worker)**: energy/RMS-based silence detection over the decoded samples. Find silence gaps (below the measured noise floor) longer than a threshold; cut at gap midpoints; enforce configurable **min/max segment length** (default 3-12 s); merge too-short, split an over-long run at its quietest interior point. Never cut inside continuous speech -> never mid-word.
- **Transcription (Web Worker)**: transformers.js Whisper (tiny/base), WebGPU with WASM fallback, drafts a transcript per segment. Optional per segment; the owner can type instead, and teleprompter segments inherit the prompt text (`transcript_source:"prompt"`).

### 7d. Frontend screens (new, in the existing visual style)
- **Dataset manager**: list of datasets with stats; create / rename / delete; choose the active dataset.
- **Dataset detail**: segment table (play, transcript, duration, quality flags; edit; delete); "Add by recording" and "Add by upload" actions; live totals.
- **Add-by-upload flow**: pick file -> decode -> show proposed segments -> (optional) auto-transcribe -> review/edit transcripts -> save all to the dataset.
- **Record flow**: reuse the booth, but a take is segmented and added to the active dataset (replacing the single-sample "done" dead-end).
- **Audio library**: generations list (play, download, delete).

### 7e. Migration (one-time, idempotent, non-destructive)
On first load of the new UI, if `accounts/<id>/dataset/` has clips and no migration marker exists: create a dataset "Imported voice", turn each old clip into a session + one segment with the clip's `prompt_text` as the transcript (`transcript_source:"prompt"`), write a marker, and **leave the old files in place**. Migrated full-length clips are flagged `needs_split:true` so the UI can offer to split them later; no server-side reprocessing.

## 8. Testing

- Backend: pytest for every new endpoint and the storage/manifest helpers, against `LocalStorage` (as the existing suite does). Cover create/list/delete dataset, segment upload (incl. idempotency-key dedupe), transcript edit, export zip layout, generation persistence, and migration (idempotent + non-destructive). Existing 183 tests stay green.
- Frontend: unit-test the WAV/resample util and the segmentation algorithm (fixed sample buffers -> expected cut points, min/max enforcement, no mid-speech cut). Whisper itself is not unit-tested (model-dependent); the draft-then-edit path is exercised manually.
- Manual: record-many-sessions, upload a long file and confirm segment boundaries fall on pauses, export and run the existing notebook against the zip, persist and replay a generation.
- Nothing is claimed working without a run (project rule).

## 9. What's left to the builder

- Final silence-detection parameters and the default min/max segment length (starting point 3-12 s), exposed as `segment_config` in the manifest.
- transformers.js model pick (tiny vs base) and the exact WebGPU->WASM fallback handling.
- Idempotency-key format and the dedupe check on segment upload.
- Exact UI layout/markup within the existing CSS system.
- Whether "record flow" segments a single booth take or keeps the guided passage as one segment by default.
```
