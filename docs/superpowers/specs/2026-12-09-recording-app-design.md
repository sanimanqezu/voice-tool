# Recording App (Phase 1) - Design

_Date: 2026-12-09 (updated 2026-12-10) · Project: voice-tool · Status: approved; deploy + phone-recording decisions folded in_

## Intent and the why

`voice-tool` exists to let Sanele type an ad script and hear it spoken back in his
**own voice and South African accent**, for the founder talking-head marketing videos for
ProtoGen Social Agent. The research in [`docs/CONVERSATION_AND_PLAN.md`](../../CONVERSATION_AND_PLAN.md)
established that no free, open TTS model is trained on SA English, so every zero-shot clone
drifts to an American accent. The chosen fix is **Option B: fine-tune a model on a clean
dataset of Sanele's own voice.**

Fine-tuning needs that dataset, and it does not exist yet. **This app is the thing that
produces it.** It is a teleprompter: it shows a sentence, records Sanele reading it, and
saves a clean, training-ready `(audio clip, exact transcript)` pair. Run it for ~20-40
minutes of reading and the output is a dataset a fine-tuner (XTTS or F5-TTS) can consume
directly.

**Deployed, recorded from his phone (decided 2026-12-10).** Sanele will deploy this live and
record from his phone rather than only a PC at `localhost`. A phone held near the mouth gives
a cleaner, more natural signal, and he can record anywhere. That moves two things: mic access
now needs **HTTPS** (the host provides it), and clips can no longer live on a local disk - they
go to **private cloud storage**, from which he downloads the finished dataset. His voice
therefore leaves his machine; the tradeoff is accepted, bounded by a **private, passphrase-gated
bucket that is never public** (see Deployment architecture).

**Why this first:** everything downstream is blocked until the dataset exists; the dataset
is useful no matter which engine wins (or even as reference clips for a cloud clone, or as
his own hero-line recordings); and it needs no GPU, so it runs on this machine today. The
eventual fine-tune is a later, separable step (likely a free cloud GPU - the local RTX 2050
has only 4 GB VRAM, fine for inference but tight for training).

## Goals

- Show one prompt at a time, large and centered, pleasant to read aloud for a long sitting.
- Record via the browser; save each clip as **mono WAV, 24 kHz, 16-bit PCM**.
- Produce the exact layout a fine-tuner expects: `wavs/clip_XXXX.wav` + `metadata.csv`
  (`wavs/clip_XXXX.wav|transcript`), LJSpeech-style.
- **Quality guards at save time:** reject clips that are too quiet, clipped, or the wrong
  length, and prompt a re-record before moving on.
- **Resume:** closing and reopening continues where he left off; never lose recorded work.
- Keep all audio **private**: a private cloud bucket that is never public, reachable only with
  the passphrase; the dataset is never committed to git or exposed on a public URL.
- Target volume: 20-40 minutes of clean speech (~150 prompts gets there comfortably).
- **Deployed and usable from a phone:** served over HTTPS, responsive single screen that works
  one-handed on a mobile browser; mic capture works on mobile Chrome and iOS Safari.
- **Download the dataset:** a single button fetches the whole dataset (training clips + masters
  + `metadata.csv`) as one `.zip` to his machine, ready for Phase 2/3.
- **Access-gated:** only Sanele can record into or download the dataset (a shared passphrase),
  so a public URL can't be polluted or scraped.

## Non-goals

- No fine-tuning, no dataset *training* here (that is Phase 3).
- No TTS inference / playback of a cloned voice (Phase 4).
- No user accounts / sign-up / multi-user system. Access is one shared passphrase, not logins.
  (It is deployed and cloud-backed - that part of the original "no hosting" non-goal is dropped.)
- No multi-speaker support; this is Sanele's voice only.
- No audio editing (trim/denoise) UI - the backend normalizes; manual editing is out.

## Anti-goals (what makes it a failure even if it "works")

- A dataset with **silent correctness bugs** (wrong sample rate, stereo, transcript/audio
  mismatch, clipped audio) - worse than no dataset, because fine-tuning on it wastes hours
  and produces a bad voice, and the fault is invisible until then. The whole reason the
  conversion lives in Python is to make this class of bug impossible at the source.
- A tool so tedious that he never records enough to matter.
- His voice **exposed publicly**: a bucket or URL anyone can read, list, index, or record into.
  Uploading to a *private, passphrase-gated* bucket is the accepted design; a *public* object,
  an open endpoint, or committing audio to git is the failure.
- **Losing recorded clips to an ephemeral host.** Render/Vercel disks don't persist, so a clip
  must land in the durable bucket on Accept - never be held only in server memory or temp disk
  where a restart or sleep would drop it.

## Constraints

- Python 3.11 backend; `soundfile`/`numpy` for the audio pipeline. Reuse, don't reinvent.
  (Dev can still run locally; production runs on the host below.)
- Microphone access requires a **secure context**. Deployed = **HTTPS**, which the hosts
  provide automatically; `localhost` also counts for local dev. No self-signed cert needed.
- **Mobile browsers:** iOS Safari resumes `AudioContext` only after a user gesture and may
  report a different native sample rate; capture must start on a tap and read the real rate
  from the `AudioContext`, never assume 48 kHz. Must be verified on a real phone.
- Private voice data must stay out of git (`.gitignore` already excludes `data/`, `datasets/`,
  `*.wav`) **and** out of any public bucket/URL.
- Cloud-storage and passphrase **secrets live in the portfolio-secrets vault** (age-encrypted),
  never committed, never printed - consistent with the rest of the portfolio.
- No ffmpeg dependency (the F5 experiments showed ffmpeg-on-PATH is unreliable here).
- Free-tier hosts: pick services with a usable free tier and tolerate cold starts (his existing
  keep-alive covers this); zero-egress storage matters because datasets get downloaded whole.

## Approaches considered

**A - Pure browser, no backend.** Record with `MediaRecorder`, resample + encode WAV in JS,
write files via the File System Access API. _Rejected:_ Chrome/Edge-only file writing, and
the in-browser resample/WAV/CSV code is exactly where silent dataset bugs hide - which is
the anti-goal.

**B - Browser front end + tiny local Python backend (FastAPI). [CHOSEN]** The page captures
audio and POSTs it; Python does the authoritative resample-to-24k-mono, runs the quality
guards, and writes the dataset. _Why:_ reuses the Python already here, makes the dataset
correct at the source, same toolchain as Phase 2/3, works in any browser, output needs no
cleanup. _Cost:_ one local server to start (`python serve.py`).

**C - Pure Python desktop (Tkinter + sounddevice).** _Rejected:_ the teleprompter reading
experience is clunky in Tkinter, and sitting through 150 prompts there is unpleasant - works
against the "record enough" goal.

**Chosen: B.** Languages: **Python** (backend), **vanilla JS/HTML/CSS** (front end, single
screen, no framework/build step).

## Deployment architecture (decided 2026-12-10 - my calls, Sanele handed me the "how")

Sanele asked for this deployed live, recorded from his phone, with clips in cloud storage. He
spoke in outcomes, so the following are **my builder calls**, each chosen to match the rest of
his portfolio and the free-tier/privacy constraints. He can override any of them.

- **Frontend host - Vercel.** The static vanilla page deploys there like his other frontends;
  automatic HTTPS (needed for phone mic); trivial redeploys. `NEXT_PUBLIC`-style config not
  needed - a tiny `config.js` or build-time env gives it the backend URL.
- **Backend host - Render.** FastAPI as a Python web service, same platform as `portfolio-api`;
  automatic HTTPS; his existing UptimeRobot + KeepAlive already handles Render cold starts. The
  backend does the authoritative resample + quality guards (unchanged) and now also streams
  uploads to, and the download zip from, object storage.
- **Object storage - Cloudflare R2 (S3-compatible).** 10 GB free, **zero egress fees** - which
  matters because the whole point is downloading the dataset back out; a public bucket would be
  the anti-goal, so the bucket is **private** and objects are reached only through the backend.
  Rationale over alternatives: Supabase Storage (fine, but egress-metered and ties in a DB we
  don't need); Render persistent disk (not free, and couples storage to one host). R2 via the
  `boto3` S3 client, no Cloudflare-specific SDK.
- **Access gate - one shared passphrase.** No accounts (that stays a non-goal). Sanele enters a
  passphrase once on his phone; it's kept in `localStorage` and sent as a header on every
  record/upload/download call. The backend compares it (constant-time) against a secret from the
  vault; every data endpoint is gated. This stops a public URL from being polluted or scraped
  without building an auth system. Rate-limit uploads lightly as defense in depth.
- **Secrets - portfolio-secrets vault.** R2 credentials (account id, access key, secret, bucket)
  and the passphrase go in the age-encrypted vault and are injected at deploy, exactly like the
  other backends; nothing secret is committed or logged. (Add a `voice-tool` entry + template.)
- **Repo/deploy shape.** One repo (already at github.com/sanimanqezu/voice-tool): `web/` static
  frontend -> Vercel, `server/` FastAPI -> Render. CORS on the backend allows only the Vercel
  origin. Both are also runnable locally for development.

## How it works (the decided design)

### Audio path (the critical part)
To avoid the ffmpeg dependency and the JS-conversion bug class at once:

1. The browser captures **raw PCM** via the Web Audio API (`AudioContext` + an
   `AudioWorklet`) at the mic's native rate (typically 48 kHz), as Float32 samples. Not
   `MediaRecorder` (which only gives WebM/Opus, which `libsndfile` can't read).
2. On Stop, the page POSTs the raw Float32 PCM + its source sample rate to the backend.
3. **Python is the single source of truth for conversion:** downmix to mono, resample to
   24 kHz (`soundfile`/`numpy`, or `librosa`/`scipy` for the resample), peak-normalize
   lightly, write 16-bit PCM WAV. The browser never decides the final format.

### Verify-before-save (the primary quality control)
A clip is **not saved on Stop.** On Stop the page plays the recording back and shows
**Accept / Re-record**. Only **Accept** sends it to the backend to be written. This is the
one guard that catches a **misread** - words that don't match the displayed prompt - which
every automatic guard below would pass (a clean recording of the wrong words is still clean).
A transcript/audio mismatch is the exact "worse than no dataset" anti-goal, so hearing each
clip before it enters the dataset is the most important check in the tool. (A "skip
listen-back" toggle is allowed for speed, off by default.)

### Automatic quality guards (server-side, on Accept)
Computed on the received audio before it's written:
- **Clipping:** reject if peak ≥ 0.99 full-scale.
- **Too quiet:** reject if RMS below ~-40 dBFS.
- **Duration:** reject if < 1.5 s or > 15 s (target clips 2-12 s).
- **Noise (soft):** a one-time **noise-floor calibration** at startup (record ~2 s of
  silence) sets a baseline; a clip whose estimated SNR is poor shows a non-blocking
  **warning** (not a hard reject - the reader decides). Guidance: record in a quiet room,
  consistent mic distance.
- On hard reject, return the reason; the UI shows it and asks for a re-record (nothing is
  written).

### Dataset output (private bucket; same layout, now object keys)
The layout is unchanged; it lives as **keys in the private R2 bucket** instead of local folders,
and the download zip reproduces exactly this tree on his machine:
```
dataset/
├─ wavs/
│  ├─ clip_0001.wav   # TRAINING clip: mono, 24 kHz, 16-bit (correct for XTTS v2 AND F5-TTS)
│  └─ ...
├─ masters/
│  ├─ clip_0001.wav   # ARCHIVAL master: mono, 48 kHz (mic-native), 16/24-bit
│  └─ ...
├─ metadata.csv        # one line per accepted clip: wavs/clip_0001.wav|exact spoken text
└─ progress.json       # resume map: prompt-text/id -> clip id, + accepted/warned flags
```
- On **Accept**, the backend converts, runs the guards, then **writes the training clip +
  master to the bucket** before returning success - the clip is durable immediately (meets the
  "never lose clips to an ephemeral host" anti-goal). Nothing is kept only in server memory.
- `metadata.csv` and `progress.json` are **small objects in the bucket**, rewritten atomically
  (write new object, then it's the source of truth) on each Accept / re-record.
- **Download** = one authenticated backend call that streams a `.zip` of this whole tree.
- The bucket is **private**; objects are never served by a public URL - only through the
  passphrase-gated backend.
- **Training clips** are 24 kHz mono - the native rate of both candidate engines (XTTS v2 and
  F5-TTS both operate at 24 kHz), so no resample is needed at fine-tune time.
- **Masters** keep the mic-native 48 kHz audio. This neutralizes the one irreversible risk:
  if a future engine wants 22.05/44.1 kHz, we resample from the master instead of
  re-recording. Masters are the ground truth; `wavs/` is derived.
- `metadata.csv` is kept **in sync**, not append-only: a clip and its line are written
  together atomically, and a re-record **rewrites** that clip's line (the whole file is
  written atomically via a temp-file swap so it never half-updates).
- The two-field `path|transcript` form is LJSpeech-style and trivially reformatted to
  whatever the chosen fine-tuner wants (e.g. adding a `speaker` column); reformatting a CSV
  is cheap and reversible, unlike sample rate.
- (`data/` is already gitignored.)

### Prompt set
A plain, **editable** `prompts.txt` (one prompt per line), shipped with a sensible default
of ~150 lines:
- a **phonetically balanced** base from the public-domain **Harvard Sentences** (designed
  exactly for this - broad phoneme coverage), plus
- **Sanele's own ad copy** (e.g. `restaurant_script.txt`) split into sentences, so the voice
  is trained on the kind of text it will actually speak.
He can edit `prompts.txt` freely; the app just reads it.

**Authored in spoken form (so transcript == what he says).** The displayed prompt is exactly
what he should read aloud, and the stored transcript is that same text verbatim - they can
never diverge. So the ad-copy prep step expands anything written-but-spoken-differently into
words *before* it becomes a prompt: digits and currency (`R50` -> "fifty rand"), times
(`24/7` -> "twenty four seven"), symbols and abbreviations. Harvard Sentences need none of
this. Brand names stay as written (he says "ProtoGen"). This also matches what fine-tuner
text front-ends expect.

### UI (one responsive screen, phone-first)
```
+-------------------------------------------------+
|                               12 / 150   ▓▓▓░░░ |
|                                                 |
|                                                 |
|     "The birch canoe slid on the smooth         |
|            planks."                             |
|                                                 |
|            ●  recording  00:04                  |
|          [ ▁▃▅▇▅▃▁ level meter ]                |
|                                                 |
|   [ Record ]  [ Stop ]                          |
|                                                 |
|   -- after Stop, plays back, then: --           |
|   ▶ 00:04   [ Accept ]  [ Re-record ]           |
|                                                 |
|   last clip: saved ✓   (or: too quiet - retry)  |
+-------------------------------------------------+
```
- Big centered prompt; progress `n / total` + bar top-right.
- Live level meter while recording (helps him keep level consistent).
- Flow: **Record → Stop → (auto play-back) → Accept or Re-record → Next.** Save happens on
  **Accept**, never on Stop, so he hears every clip before it joins the dataset.
- A short countdown before recording is a nice-to-have.
- Status line shows the last result (saved ✓, or the reject/warning reason).
- **Phone-first & responsive:** large tap targets, buttons reachable one-handed, prompt text
  scales to the viewport; must be comfortable held in one hand reading aloud. Record **starts on
  a tap** (satisfies iOS Safari's gesture rule for `AudioContext`).
- **Passphrase screen first:** on first open it asks for the passphrase (stored locally after);
  until entered, no recording or download. A simple "Download dataset (.zip)" control is
  available (e.g. in a small menu) so he can pull the dataset anytime.

### Resume (robust to prompt-file edits)
`prompts.txt` is editable between sessions, so resume must **not** assume `clip_N` == line N.
Each accepted clip records its **exact prompt text** (in `metadata.csv`, mirrored in
`progress.json`). On load, the front end matches the current `prompts.txt` lines against
already-recorded prompt texts: a line whose text is already recorded is "done"; the app jumps
to the first line with no matching recording. Inserting, deleting, or reordering prompts can
no longer silently re-pair a clip with the wrong sentence. Re-recording a done prompt
rewrites that clip's audio and its `metadata.csv` line (atomic rewrite).

### Run / deploy
- **Local dev:** `python server/serve.py` runs FastAPI (serving the page too for convenience);
  open `http://localhost:PORT`. `server/requirements.txt` pins fastapi, uvicorn, soundfile,
  numpy, boto3 (+ scipy/librosa if used for resampling).
- **Production:** `server/` deploys to Render (FastAPI web service); `web/` deploys to Vercel
  (static). R2 creds + passphrase come from the vault at deploy; CORS allows only the Vercel
  origin. Sanele creates the Render service, Vercel project, and R2 bucket and hands over the
  URLs/keys; per standing rule I don't create repos/accounts on his behalf.

## Calls left to the builder

- Exact resampling lib (`soundfile`+`scipy.signal.resample_poly` vs `librosa.resample`) -
  pick the one that's cleanest and already present; both are fine.
- `AudioWorklet` vs the older `ScriptProcessorNode` for PCM capture - prefer `AudioWorklet`;
  fall back only if it causes trouble on this Chrome.
- Port number, exact clip-naming width, countdown length, precise guard thresholds within the
  ranges above.
- Whether to split `restaurant_script.txt` into the default `prompts.txt` automatically or
  ship a pre-split file.
- Minimal tests: the audio pipeline (a known PCM buffer in → 24 kHz mono 16-bit WAV out) and
  each quality guard (quiet/clipped/short rejected, good accepted). The UI is exercised by
  hand.
- Storage adapter shape: a small interface with an **S3/R2 implementation** for production and
  a **local-filesystem implementation** for dev/tests, so the pipeline tests don't need cloud.
- Exact R2 object-key scheme, zip-streaming approach (stream from R2, don't buffer all in RAM),
  and how `metadata.csv`/`progress.json` objects are read back for resume + download.
- Passphrase header name, constant-time compare, and light upload rate-limiting.
- CORS allowed-origin value (the Vercel URL, once it exists).

## Resolved in builder review (calls made, for Sanele to check)
A fresh reviewer read this doc as a builder. Five plan-changing points came back, all on the
"silent dataset bug" anti-goal. None needed Sanele's input; resolved as above:
1. **Misread detection** - added verify-before-save (listen-back -> Accept); save on Accept.
2. **Clip<->prompt mapping across edits** - resume matches by recorded text, not line index;
   dropped the "append-only" contradiction (atomic rewrite).
3. **Normalization** - prompts authored in spoken form; transcript == displayed text.
4. **Sample rate ahead of engine choice** - 24 kHz is right for both XTTS v2 and F5-TTS;
   also archive 48 kHz masters so any future rate resamples from master, never a re-record.
5. **Noise** - one-time noise-floor calibration + soft SNR warning + quiet-room guidance.

## Open decision for Sanele (if any)
None blocking the build. The prompt-set composition (Harvard Sentences + his ad copy, ~150
lines, editable) is my call unless he wants different content or a different count. The
listen-back step adds a few seconds per clip; it's on by default (quality over speed) with a
toggle.

**His to provide for go-live (not blocking the build, needed to deploy):**
- Create the **Cloudflare R2 bucket** + the **Render service** + the **Vercel project**, and
  hand over URLs/keys (standing rule: I don't create accounts/repos on his behalf).
- Choose the **passphrase** value (goes into the vault; never passes through me in the clear).
- Confirm the **privacy tradeoff** is acceptable: his voice will be stored in a private cloud
  bucket (never public), reachable only via the passphrase-gated backend. The design is built
  to that bound; if he'd rather the voice never leave his machine, the local-only variant is
  still available and we'd skip R2/hosting.
