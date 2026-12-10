# Voice clone on Colab (short sample)

Brings your cloned voice online with F5-TTS on a free Colab GPU. No training, no model
upload: you record 5 short sentences in the booth once, and this notebook uses them as a
reference to speak any text in your voice for as long as the Colab tab stays open.

## Run all

1. Record the guided sentences in the booth (the home page) while logged in. This stores
   your clips under your own account.
2. Open `voice_clone.ipynb` in Google Colab. Runtime > Change runtime type > GPU (T4 is fine).
3. In cell 2, set `BACKEND_URL` to your backend's base URL and, when prompted, paste:
   - your `COLAB_TOKEN` - on the site, open the profile menu and choose "Copy Colab token";
     this scopes the download and registration to your account.
   - the shared `PASSPHRASE` (the backend's `VOICE_PASSPHRASE`) - this validates the backend's
     calls to the notebook's `/speak`. Both are entered at runtime, never committed.
4. Runtime > Run all.
5. Leave the tab open while you use the site's Speak page.

`voice_clone.ipynb` imports `backend_client.py` (next to it in this repo). If you run the
notebook outside the repo, upload `backend_client.py` to the Colab file pane first.

## What the notebook does

- Downloads your clips from `GET /api/download` (scoped to your account via the Colab token)
  and concatenates the high-fidelity masters into one `reference.wav` plus the matching transcript.
- Loads F5-TTS and serves a passphrase-gated `POST /speak {text} -> audio/wav`.
- Opens a free cloudflared quick tunnel (no account) and calls
  `backend_client.register_endpoint(...)` to tell the backend its public `*.trycloudflare.com`
  URL. It re-registers every ~120s (heartbeat).

The backend's `POST /api/speak` proxies text to this live URL; `GET /api/voice/status` reports
online/offline (a registration older than 5 minutes counts as offline).

## Verify

- The tunnel cell prints a `trycloudflare.com` URL and `register -> 200`.
- The site's Speak page flips to "The voice is ready" within a few seconds.
- Typing a sentence and pressing Speak returns audio in your voice.

If the voice sounds off, keep the reference under ~15s: slice the clips to the first one or
two sentences (keeping audio and transcript in sync) and re-run the reference cell.

## Migrating pre-accounts data (one-time)

Before accounts, clips lived at the bucket root under `dataset/` and the live endpoint at
`voice/endpoint.json`. Those keys are no longer read - every account now reads under
`accounts/<id>/...`. If you have recordings from before this change and want to keep them:

1. Sign up (or log in) once so your account exists, then note your account id - it is the
   `id` field returned by `GET /api/auth/me`.
2. In the storage bucket, copy `dataset/<...>` to `accounts/<id>/dataset/<...>` (keep the
   same sub-paths: `wavs/`, `masters/`, `metadata.csv`, `progress.json`).
3. The old `voice/endpoint.json` can be left to expire; just re-run the notebook to register
   a fresh per-account endpoint.

Fresh deployments with no prior data need none of this.

## Licenses

- F5-TTS runs only in Colab; the backend stays CPU-only with no ML inference dependencies.
- The cloned voice is derived from your own recordings and is yours to use.
- See F5-TTS's own license and model card for its terms; keep the project `NOTICE` current.
