# voice-tool

A local, free toolkit for cloning **my own voice** (South African accent) so I can type a
script and have it spoken back in my voice, for short-form marketing videos for
**ProtoGen Social Agent**.

> **Status:** research / prototype. Zero-shot cloning of a South African accent with free
> models has NOT worked well yet (see [`docs/CONVERSATION_AND_PLAN.md`](docs/CONVERSATION_AND_PLAN.md)).
> The planned path forward is **Option B: fine-tune a model on my own voice**, fed by a
> purpose-built **recording frontend** (read-on-screen teleprompter) that captures clean,
> transcript-aligned audio.

## The goal in one line

Type text, hear it in my real voice and accent, and drop that audio into a founder
talking-head promo video.

## What's here

```
voice-tool/
├─ scripts/                  # the experiments run so far
│  ├─ f5_test.py             # F5-TTS zero-shot clone test (strongest free model tried)
│  ├─ xtts_test.py           # XTTS v2 (coqui-tts) accent test, single or blended refs
│  ├─ xtts_say.py            # XTTS full-script generator
│  ├─ say.py                 # Chatterbox full-script generator (American accent problem)
│  └─ test_voice.py          # Chatterbox tunable accent test
├─ docs/
│  └─ CONVERSATION_AND_PLAN.md   # full history, findings, root cause, and the roadmap
├─ requirements-f5.txt       # frozen deps for the F5-TTS environment
├─ requirements-xtts.txt     # frozen deps for the XTTS environment
├─ requirements-chatterbox.txt
├─ restaurant_script.txt     # sample ad script
└─ samples/                  # my voice references (GITIGNORED - private, local only)
```

> `samples/`, all `*.wav`/`*.mp3`, the venvs and model weights are **gitignored**. They stay
> on disk but are never published. Do not commit real voice recordings.

## Environments

Each engine has its own Python 3.11 virtual environment (not committed). Recreate with:

```bash
python -m venv f5-venv
f5-venv/Scripts/python -m pip install -r requirements-f5.txt      # F5-TTS

python -m venv xtts-venv
xtts-venv/Scripts/python -m pip install -r requirements-xtts.txt  # XTTS v2
```

All runs so far are **CPU only** (torch 2.6.0+cpu on Windows). A CUDA GPU is strongly
recommended for the fine-tuning step.

## Quick runs (zero-shot, current state)

```bash
# F5-TTS: clone from a short clean reference + its exact transcript
f5-venv/Scripts/python scripts/f5_test.py <ref.wav> <out.wav> "text to speak"

# XTTS: clone from a single wav OR a folder of wavs (blended)
xtts-venv/Scripts/python scripts/xtts_test.py <ref_or_folder> <out.wav>
```

## Where this is going (Option B)

1. **Recording frontend** - a teleprompter web app: show sentences on screen, record me
   reading them, save each clip paired with its exact text. This builds a clean, aligned
   dataset of my voice.
2. **Dataset prep** - segment, resample to mono 24 kHz, pair audio + transcript.
3. **Fine-tune** a TTS model (XTTS or F5-TTS) on *my* voice specifically (GPU recommended).
4. **Inference** - type text, get my cloned voice.
5. **Video pipeline** - feed the audio into the founder talking-head promo build.

See [`docs/CONVERSATION_AND_PLAN.md`](docs/CONVERSATION_AND_PLAN.md) for the full reasoning,
everything already tried, the licensing caveats, and a detailed build plan.

## Important caveats

- **No tool clones a voice at 100%.** The only true 100% is my own recording.
- **No free model is trained on South African English**, which is why zero-shot clones drift
  toward an American/neutral accent. Fine-tuning on my own voice is the fix.
- **Licensing:** XTTS and F5-TTS model weights are **non-commercial**. For a commercial ad,
  either use my real recording, fine-tune a commercially-licensed base, or use a paid engine
  with a commercial licence. Chatterbox is commercially licensed but had the accent problem.

## Recording app

A phone-first teleprompter that shows one prompt at a time and records clean 24 kHz mono
WAV audio, saved with its transcript as a training pair for fine-tuning.

- `server/` - FastAPI backend (`serve:app`), gated by a passphrase
- `web/` - static frontend (no build step)

### Local dev

```
cd server
python -m venv .venv
.venv/Scripts/activate        # Windows; on macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
set VOICE_PASSPHRASE=choose-a-passphrase    # PowerShell: $env:VOICE_PASSPHRASE="..."
uvicorn serve:app
```

Run uvicorn from `server/`, because `prompts.txt` and the modules resolve relative to it.
Open the localhost URL that uvicorn prints and enter the passphrase. The backend serves
`web/` itself, so `API_BASE` in `web/config.js` stays empty (same-origin). Clips go to the
local storage backend by default. Run the tests with `python -m pytest -v` from `server/`.

### Deploy

- **Frontend:** Vercel, static site, root directory `web/` (see `web/vercel.json`).
- **Backend:** Render web service from `server/render.yaml`. That file is in `server/`, not the repo root, so point the Render
  Blueprint path at `server/render.yaml` (or create the service manually with root
  directory `server/`). It must run with
  `--workers 1`, because the clip-id save path uses a process-local lock.
- **Storage:** a private S3-compatible bucket (`STORAGE_BACKEND=s3`). Backblaze B2 is the
  recommended host: 10 GB free, no card needed. Create a private bucket and an application
  key, then set these env vars: `S3_BUCKET`, `S3_ENDPOINT` (for example
  `https://s3.us-west-004.backblazeb2.com`), `S3_REGION`, `S3_ACCESS_KEY_ID` and
  `S3_SECRET_ACCESS_KEY`. `S3_REGION` must match the region in the bucket's endpoint
  (for example `us-west-004`), because request signing needs it. Any other S3-compatible
  host (Cloudflare R2, etc.) works too by setting its endpoint and region.
- **Secrets:** the `voice-tool` entry in the portfolio-secrets vault holds the env vars
  (copy `secrets/voice-tool.env.example`, fill real values, then run `npm run seal` in the portfolio-secrets vault repo, not in this repo).
  Render decrypts them at boot like the other backends.

Two requirements before going live:

1. Set `CORS_ORIGIN` on the backend to the exact Vercel origin (for example
   `https://voice-tool.vercel.app`). CORS is only enabled when this is set, so without it
   the browser preflight fails.
2. Set `API_BASE` in `web/config.js` to the Render URL (no trailing slash).
