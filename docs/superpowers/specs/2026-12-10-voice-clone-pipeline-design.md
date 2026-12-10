# Voice Clone Pipeline - Design

**Date:** 2026-12-10
**Owner:** Sanele Khanyile
**Status:** Draft for approval
**Builds on:** the recording app already on `main` (FastAPI backend on Render, static frontend on Vercel, Backblaze B2 storage).

## Intent and why

Sanele wants a single, live, browser-driven experience that turns his own
voice into a reusable clone and then speaks arbitrary text in that voice for
ProtoGen Social Agent marketing videos. Everything he watches - recording,
cloning progress, the finished result - happens in his own frontend. He does
not edit code or a baked-in script to use it. The clone must keep his South
African accent, which rules out instant zero-shot cloning (already tried,
failed on accent) and commits us to fine-tuning a model on his recordings.

A secondary goal: keep his three Render free-tier backends warm during working
hours (09:00-17:00) without paying for a monitoring service, now that his free
UptimeRobot allowance is exhausted, and tell users plainly when an after-hours
cold start might make the first request slow.

## Goals

- Record voice in the browser with a live moving waveform.
- Manage the reading script from the UI (add/remove lines); never edit code.
- Kick off a fine-tune on a free GPU and watch its progress stream live into
  the frontend: progress bar, training loss, ETA, and sample clips generated
  at checkpoints so the clone is audibly improving in real time.
- A "Speak as me" page: type any text (the voice phrase always comes from the
  frontend), hear the cloned voice say it, see a waveform, download the audio.
- Everything free to run: Vercel + Render free + B2 + Colab free GPU.
- The clone is usable commercially (these are marketing videos).
- A reusable keep-alive module any of his FastAPI backends can drop in (three
  backends, each warm 09:00-17:00, cold start after hours).
- A reusable service-hours notice any frontend drops into every page, so users
  expect a possible after-hours cold start instead of thinking it is broken.

## Non-goals

- Studio/broadcast audio quality. Piper is good-not-perfect; adequate for
  social marketing VO. Upgrading the engine later is a swap, not a rebuild.
- Instant (seconds) cloning. The quality path trains for minutes; we show
  progress live, but it is not a few-second turnaround.
- Multi-speaker or multi-language cloning. One voice (Sanele), English.
- Running the GPU training inside the frontend or on Render. Free hosting has
  no GPU; training borrows a free Colab GPU via one notebook run.

## Anti-goals (what would make this a failure even if it "works")

- A clone that sounds like generic American/British TTS, not Sanele.
- Requiring him to edit `prompts.txt` or any code to record or to speak.
- A keep-alive scheme that silently burns the 750h/month Render allowance and
  gets his services suspended.
- Any secret value committed to the repo.

## Constraints (Global)

- **Free, no credit card.** Vercel, Render free, Backblaze B2 (10 GB free),
  Google Colab free GPU, and a free external cron (cron-job.org or GitHub
  Actions). No paid tiers assumed.
- **Render free tier:** services spin down after 15 min idle; 750 instance
  hours/month shared per account (~744h in a month), so at most one free
  service can stay awake 24/7.
- **Commercial licensing:** the Piper engine is GPL-3.0-or-later and is used
  unmodified as an external tool (no distribution of modified engine source).
  The fine-tuned voice inherits its base voice's license, so we fine-tune from
  a commercial-safe base: `en_US-hifi_tts_92-medium` (CC BY 4.0). Attribution
  for that base ships in a `NOTICE` file and the app footer.
- **Audio:** recording app saves 24 kHz mono 16-bit training pairs
  (LJSpeech-style `metadata.csv` + `wavs/`). Piper medium models are 22.05 kHz;
  the training notebook resamples during preprocessing.
- **Secrets:** real values live only in the gitignored vault env and in Render/
  Colab env settings, never in the repo. Repo holds REPLACE_ME templates only.
- **User-visible text:** plain hyphens only (no em/en dashes).
- **Git authorship:** commits authored Sanele Khanyile
  <sanimanqezu@gmail.com>, no co-author or generated-by trailers.

## Approaches considered

**Engine (the decision that sets everything):**

- *Piper, fine-tuned from a commercial-safe base* - CHOSEN. Only engine that
  runs inference on a free CPU host (fits Render free), and trains from exactly
  the LJSpeech format the recording app already produces. Accent comes from
  Sanele's recordings.
- *Coqui XTTS v2* - rejected: license bans commercial use, needs a GPU to run.
- *Chatterbox* - rejected: commercial-OK but needs a GPU for inference, so it
  cannot be hosted free.
- *F5-TTS* - rejected: research/non-commercial, needs a GPU.

**Training host / live-progress (the free vs effort decision):**

- *Colab free GPU, presigned-URL uploads, status streamed to the frontend via
  B2* - CHOSEN. One "Run all" in a notebook borrows a free GPU. The notebook
  holds no B2 key: it authenticates to the backend with the app passphrase,
  pulls the dataset via the existing gated `/api/download`, and requests
  short-lived presigned PUT URLs from the backend for each output it writes
  (status, samples, model). The frontend reads status/samples and shows it
  live. One manual click, everything watched is in the frontend, fully free.
- *Frontend-triggered GPU job on a free-credit service (Modal/RunPod)* -
  rejected: no manual click, but depends on a third-party free tier that can
  need a card or run dry, against the no-card rule.
- *Train on Render CPU* - rejected: no GPU, would take days.
- *Notebook holds a scoped B2 key* - rejected in favour of presigned URLs:
  Sanele chose that no B2 key ever sits in Colab.

**Build order:** build the full pipeline up front (Sanele's call), rather than
gating Speak and keep-alive behind a first-clone listening test. The Train
page's checkpoint samples still give an early read on quality.

**Keep-alive (the Render 750h reality):**

- *Working-hours cross-ping + free external cron, cold start after hours* -
  CHOSEN. A light `/api/ping` endpoint, a config-driven peer list (env var, no
  code edits), an in-app scheduler that pings peers only within a daily window,
  plus a free external cron as the reliable heartbeat. Sanele has **three**
  backends and keeps each warm **8h/day (09:00-17:00)**; outside that they are
  allowed to cold start. The budget fits: `services x hours/day x days <= 750`
  means `3 x 8 x 31 = 744 <= 750` even in a long month (`N x H <= 24` per day).
- *Keep all services awake 24/7* - rejected: impossible on one Render account
  (one service 24/7 is already ~720h, three would be ~2160h).
- *Spread across free hosts, or separate workspaces, or pay $7 for the
  critical one* - noted as alternatives if Sanele later needs longer windows.

Because after-hours cold starts are accepted, every page of every active
frontend carries a user-facing notice (see Frontend) so visitors are not
surprised by a slow first request outside working hours.

## Architecture

Three phases, one shared B2 bucket (`sanele-voice-tool`), one FastAPI backend
on Render serving both recording and speaking, two frontend pages on Vercel.

```
[A] RECORD (browser)        [B] TRAIN (Colab GPU, one click)     [C] SPEAK (browser)
live waveform, UI script -> dataset in B2                        type text ->
POST /api/clips             notebook fine-tunes Piper,           POST /api/speak ->
                            writes status + samples to B2,       backend runs model ->
                            uploads final model to B2            audio back, waveform,
         frontend polls GET /api/train/status  <----------------  download
```

### Backend (FastAPI on Render, extends the existing service)

Existing (done): `/api/health`, `/api/prompts`, `/api/progress`, `/api/noise`,
`/api/clips`, `/api/download`.

New:
- `GET /api/train/status` - reads `training/status.json` from B2 and returns
  `{status, step, total_steps, loss, eta_seconds, latest_sample, updated_at,
  message}`. `status` in `idle | preprocessing | training | done | error`. The
  backend reports `stalled` if `updated_at` is older than ~10 min while still
  `training` (covers a dead Colab session). Ungated read (reveals nothing).
- `GET /api/train/sample/{name}` - streams a checkpoint sample WAV from B2.
  Gated (it is Sanele's voice); the frontend fetches it as a blob with the
  passphrase header and plays it via a blob URL, since `<audio src>` cannot
  send headers. `name` validated against `^sample_step_\d+\.wav$` to block key
  traversal.
- `POST /api/train/upload-url` - gated. Body `{key}`; returns a short-lived
  presigned PUT URL for that key, restricted to the `training/` prefix and a
  name allowlist (status.json, sample_step_*.wav, model files, current.json).
  This is how the Colab notebook uploads without holding a B2 key.
- `POST /api/speak` - gated. Body `{text}`. Runs Piper on CPU in a threadpool
  (not on the event loop); one synth in flight at a time, returning 429 if
  busy. Returns `audio/wav`. 422 on empty/oversized text (cap ~600 chars; the
  Speak page splits longer scripts by sentence and concatenates client-side).
  503 with a clear message if no trained model exists yet.
- `GET /api/voice/status` - ungated `{ready: bool}` so the Speak page can
  enable/disable itself based on whether a current model is present in B2.
- Prompt management (UI-driven script): `GET /api/prompts` reads `prompts.json`
  from B2, seeding once from the shipped `prompts.txt` default; `PUT /api/prompts`
  (gated) replaces the list. `/api/progress` uses the same loader. Clips are
  keyed by prompt text, so removing a line is ignored (not a delete) and does
  not desync `progress.json`. The frontend has a small editor - no code edits.
- `GET /api/ping` - cheap `{ok: true}` for keep-alive.

Model handling: the notebook uploads the model under a versioned key, then
flips a `training/current.json` pointer, so a half-uploaded model is never
served. The backend lazily downloads the current model to local disk (via a
new `Storage.download_file` to avoid holding ~60 MB in RAM) and caches it,
reloading when the pointer's version changes.

CORS: add `PUT` to allowed methods (preflight for `/api/prompts` fails
otherwise).

New modules: `tts.py` (load model from disk, synthesize, length guards),
`training_status.py` (read/write status JSON, stalled detection),
`presign.py` (validated presigned PUT URLs), `keepalive.py` (reusable).

### Training (Colab notebook, `training/finetune.ipynb`)

One notebook, "Run all". Cells: read the backend URL and app passphrase from a
form field (pasted once - no B2 key); install Piper training deps (pinned
Piper training repo commit + espeak-ng + en_US phonemizer; this Colab/Torch
compatibility is the main build risk); download the dataset via the gated
`/api/download` zip; preprocess with Piper (its `preprocess` resamples to the
base model's 22.05 kHz, so no separate resample step); download the CC-BY base
checkpoint; fine-tune. Every N steps it synthesizes a fixed sample sentence and
PUTs `sample_step_XXXX.wav` plus an updated `training/status.json` (with
`updated_at`) using presigned URLs from `/api/train/upload-url`. On finish it
PUTs `model.onnx` + `model.onnx.json` under a versioned key and flips
`training/current.json`. A helper (`training/backend_client.py`) wraps the
"ask for a presigned URL, then PUT" dance and the status writes. Checkpoints to
B2 let a dropped Colab session resume.

### Frontend (Vercel, extends the existing static site)

- **Record page** (exists): add a live scrolling waveform canvas fed by the
  AudioWorklet; add a script editor (reads/writes `/api/prompts`).
- **Train page** (new): a "Start training" panel with copy explaining the one
  Colab click and a link to the notebook; then a live view polling
  `/api/train/status` every few seconds - progress bar, loss number, ETA, and
  an audio player for the latest checkpoint sample. No code, no config files.
- **Speak page** (new): textarea (the voice phrase), "Speak" button -> calls
  `/api/speak`, shows a waveform while playing, offers download. Disabled with
  a friendly message until `/api/voice/status` is ready.

**Service-hours notice (every page, every frontend):** a small reusable
snippet (`service-notice.js` + minimal CSS, framework-free) that any of
Sanele's frontends drops into every page. It knows the warm window
(`09:00-17:00` Africa/Johannesburg, configurable) and:
- Outside the window, shows a slim, dismissible banner: the server rests after
  hours to stay free, so the first action may take up to a minute to wake.
- On a request it issues, if the response is slow (cold start), it shows a
  transient "Waking the server, one moment..." state instead of looking broken.
Copy is plain and in the app's voice; the banner is dismissible per session and
respects reduced-motion. Config-driven (window, timezone, message) so it is the
same drop-in across all active frontends.

Design: carry the existing visual system (foam/ink/vermilion, Bricolage
Grotesque + Public Sans + Plex Mono, phone-first). Each page is one clear job.

### Keep-alive module (reusable across his backends)

`keepalive.py` provides the `GET /api/ping` route and a background asyncio task
that reads `KEEPALIVE_PEERS` (comma-separated URLs, default empty = off),
`KEEPALIVE_WINDOW` (default `09:00-17:00`) and `KEEPALIVE_TZ` (default
`Africa/Johannesburg`, since Render runs in UTC) and pings each peer's `/ping`
once every ~13 min inside the window only. Env-driven so peers change without
code edits. Shipped as a README snippet to drop into any FastAPI app (used on
all three of Sanele's backends, each listing the other two as peers).

The external cron is the real heartbeat (an in-process task on a sleeping
Render service cannot wake itself; it only pings while already awake).
**cron-job.org is primary** (no card, 1-min granularity, survives repo
inactivity); a GitHub Actions workflow (`.github/workflows/keepalive.yml`) is
the fallback, with its caveats noted (5-min minimum, delayed in practice,
auto-disabled after 60 days of repo inactivity). Both just GET each of the
three services' `/api/ping` on the 09:00-17:00 schedule. The backend URLs and
the exact window are supplied at deploy time via env/cron config, not hardcoded.

## Risks and mitigations

- **Accent fidelity** depends on how much Sanele records. The 209-line script
  is a solid start; the Train page nudges recording more if samples sound off.
  Re-running the notebook on more data improves it.
- **Render 512 MB RAM** must hold onnxruntime + the Piper model during
  `/api/speak`. Medium model (~60 MB) + onnxruntime (~200-300 MB) should fit
  with `--workers 1`; if it OOMs, fall back to the `low`-quality model
  (smaller, faster) - a config switch, not a rebuild.
- **Cold start on first speak** after idle (free tier) adds ~1 min; the keep-
  alive window covers active hours.
- **Colab session limits** (free GPU time caps). Fine-tuning from a base, not
  from scratch, keeps runs short (tens of minutes); the notebook checkpoints to
  B2 so a dropped session can resume.
- **Model-in-B2 bootstrapping:** backend downloads the model lazily on first
  `/api/speak` and caches it; `/api/voice/status` reflects presence so the UI
  never calls speak before a model exists.

## What is left to the builder

- Exact Piper training hyperparameters and the base checkpoint URL (pin in the
  notebook; sensible fine-tune defaults).
- Waveform rendering approach (canvas draw cadence) - any smooth, reduced-
  motion-respecting implementation. Speak page decodes the fetched blob via Web
  Audio.
- Polling interval and backoff for the Train page (5-10 s, only while visible).
- Precise RAM tuning on Render (medium vs low model) - decided by a real deploy
  test; falling back to the `low` model is a config switch.
- The fixed sample sentence used for checkpoint previews.
- Verify the base voice's dataset license at build and copy its text into
  `NOTICE` (HiFi-TTS is CC BY 4.0; check Piper's voice metadata, do not assume).
- Pin `piper-tts`/`onnxruntime` versions and the Piper training repo commit.

Reuse (not rebuilt): `storage.py` (`get_storage`, put/get/exists/list/delete,
plus a new `download_file`), `auth.py` (`require_passphrase`, `X-Voice-Passphrase`),
`config.py` (fail-fast env pattern; add `KEEPALIVE_*` and model-key settings),
`dataset.py` + `/api/download` (dataset the notebook pulls).
```
