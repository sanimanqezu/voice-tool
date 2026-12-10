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

- `server/` - FastAPI backend (`serve:app`), per-account auth with signed tokens
- `web/` - static frontend (no build step)

### Local dev

```
cd server
python -m venv .venv
.venv/Scripts/activate        # Windows; on macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
set VOICE_PASSPHRASE=choose-a-passphrase    # PowerShell: $env:VOICE_PASSPHRASE="..."
set AUTH_TOKEN_SECRET=choose-a-random-secret
uvicorn serve:app
```

Run uvicorn from `server/`, because the modules resolve relative to it.
Open the localhost URL that uvicorn prints, then sign up (the first account) and log in. The backend serves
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

## Pages

- **Record** (`index.html`) - a short guided read: 5 sentences (~40s) that capture your
  voice, with a live waveform meter and an in-app script editor.
- **Speak** (`speak.html`) - type text, your cloned voice speaks it; download the WAV. Shows
  online/offline depending on whether a Colab session is live.

## Bringing the voice online (Colab)

No training and no base voice. You record the 5 sentences once, then run
`training/voice_clone.ipynb` on a free Colab GPU: it downloads your clips, runs F5-TTS behind a
free cloudflared tunnel, and registers that tunnel URL with the backend (using your Colab token). The
backend's `POST /api/speak` proxies to the live Colab URL and `GET /api/voice/status` reports
online/offline (a registration older than 5 minutes counts as offline). Keep the Colab tab open
while you use the Speak page. Full steps: [`training/README.md`](training/README.md).

## Environment variables

| Variable | Notes |
|---|---|
| `STORAGE_BACKEND` | `local` (default) or `s3` |
| `AUTH_TOKEN_SECRET` | secret; signs account session tokens (HMAC). Required when `s3`; the backend refuses to start without it. Rotating it logs everyone out. |
| `MAX_ACCOUNTS` | cap on sign-ups (default `5`) |
| `VOICE_PASSPHRASE` | secret; the backend-to-Colab machine secret for `POST /api/speak` only. Required when `s3`. |
| `S3_BUCKET`, `S3_ENDPOINT`, `S3_REGION` | required when `s3` |
| `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY` | secrets; required when `s3` |
| `CORS_ORIGIN` | exact Vercel origin |
| `LOCAL_STORAGE_ROOT` | local mode data dir (default `./data`) |
| `PORT` | set by Render |
| `KEEPALIVE_PEERS` | comma-separated base URLs of the other backends (`sync: false`) |
| `KEEPALIVE_WINDOW` | warm window `HH:MM-HH:MM`; code default `09:00-17:00`, but `render.yaml` sets `09:00-16:30` so the spin-down tail ends by ~16:45 and the account stays under the 750h free cap |
| `KEEPALIVE_TZ` | default `Africa/Johannesburg` |

Vault template: the `voice-tool` template in the portfolio-secrets vault needs the new keys
(`AUTH_TOKEN_SECRET`, `KEEPALIVE_PEERS`, `KEEPALIVE_WINDOW`, `KEEPALIVE_TZ`) added as
`REPLACE_ME` placeholders. Template only - never commit real values here.

## Accounts

The booth is per-account. Anyone can sign up (name, email, phone, password) until
`MAX_ACCOUNTS` is reached; there is no shared login. Passwords are hashed with scrypt and
accounts are stored as JSON under `accounts/index.json` in storage (no database). A
successful sign-up or login returns a session token (HMAC-signed with `AUTH_TOKEN_SECRET`)
that the browser keeps in `localStorage` (`voice.token`) and sends as `Authorization:
Bearer`. Each account's recordings and cloned voice live under `accounts/<id>/`, so voices
are never shared. The Colab notebook authenticates with a longer-lived token copied from the
profile menu ("Copy Colab token").

## Choosing and rotating `VOICE_PASSPHRASE`

`VOICE_PASSPHRASE` is now only the machine secret the backend sends to the Colab `/speak`
endpoint; user-facing writes and reads are gated by account tokens (see Accounts above). It
lives in the server environment and in the Colab notebook config. It is never stored in this
repo - the repo only knows the key exists, as `sync: false` in `render.yaml` and `REPLACE_ME`
in the vault template.

Use a long random value, not a memorable phrase. Generate one in your own terminal (do not
paste it into logs, screenshots, or commits):

```
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

That yields ~43 header-safe characters (`A-Z a-z 0-9 _ -`), about 256 bits of
entropy. There is no login throttling in front of the endpoint, so the length of
this value is the whole defense against scripted guessing - do not shorten it.

To rotate (do this immediately if it ever leaks):

1. Generate a new value with the command above.
2. Update the real value in the gitignored `voice-tool.env` in the portfolio-secrets
   repo (the real file, not the `.example` template), then run `npm run seal` there
   (uses your `AGE_KEY`). Commit and push the resulting encrypted `.age` file - it is
   safe to commit because it is encrypted. (To get working quickly you can instead set
   `VOICE_PASSPHRASE` directly in the Render dashboard and move it into the vault later.)
3. Redeploy the Render service so it boots with the new value.
4. Update `PASSPHRASE` in the Colab notebook config cell to the new value and re-run it, so
   the live `/speak` tunnel keeps matching the backend.

The moment the server restarts with the new value, the old passphrase stops working, and any
Colab tunnel still on the old value is rejected at `/speak` until you update it.

## Keep-alive (free-tier hours)

Render's free tier gives 750 instance-hours/month per account. Heartbeats run 09:00-16:30 SAST
(7.5h of active pinging). Render keeps a service warm ~15 min after the last request, so warmth
reaches ~16:45. Worst case per service is ~8h/day x 31 = ~248h; x3 services = ~744h, under the
750h/account free cap. Outside the window services are left to sleep (the app shows an
after-hours notice).

- **Primary heartbeat: cron-job.org.** Create one job per backend hitting `<backend>/api/ping`
  every 10 minutes, restricted to 09:00-16:30 Africa/Johannesburg. It MUST STOP by 16:30 SAST and
  run only inside that window, not 24/7: an all-day heartbeat keeps every service warm (~2232h for three) and blows
  the 750h budget.
- **Fallback:** `.github/workflows/keepalive.yml` pings every 10 minutes, already restricted to the window in UTC (capped at 14:30 UTC = 16:30 SAST). Set the repo variable
  `KEEPALIVE_PEERS` (Settings > Secrets and variables > Actions > Variables) to the three
  comma-separated backend base URLs. One dead peer does not fail the job.
- **Alternatives:** run a single service 24/7 (~720h, fits one account), or spread services
  across separate hosting accounts so each has its own 750h.

## Licensing

See [`NOTICE`](NOTICE): the voice is cloned from your own recordings by F5-TTS (Colab only).
Verify the F5-TTS code and checkpoint licenses before any commercial use - do not assume the
default checkpoint is free for commercial use.
