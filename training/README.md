# Voice clone on Colab (short sample)

Brings your cloned voice online with F5-TTS on a free Colab GPU. No training, no model
upload: you record one short passage in the booth once, and this notebook uses it as a
reference to speak any text in your voice for as long as the Colab tab stays open.

## One-time setup (so you never paste anything again)

Do this once; after it, starting the voice is just "open the notebook and Run all".

1. **Save the notebook to your Drive.** Open `voice_clone.ipynb` in Google Colab once
   (File > Upload notebook, or open it from GitHub), then **File > Save a copy in Drive**.
   From now on open that Drive copy.
2. **Add one Colab Secret.** In Colab's left sidebar click the key icon and add:
   - `COLAB_TOKEN` - on the site, open the profile menu and choose "Copy Colab token"
     (valid ~180 days; refresh it when it finally expires).

   Toggle "Notebook access" on. The notebook reads it in code - never pasted at runtime,
   never committed. The voice passphrase is **fetched from the backend** using this token
   (`GET /api/voice/passphrase`), so you never store or look it up. (If the secret is
   missing, or the fetch fails, the notebook falls back to a one-time prompt.)

The notebook carries `backend_client.py` inside itself and writes it on run, so there is
**no second file to upload**.

## Every session after that

1. Record your passage in the booth (the home page) while logged in - only needed the
   first time, or when you want to recapture your voice. This stores your clips under your
   own account.
2. Open your Drive copy of `voice_clone.ipynb`. First time on a fresh runtime:
   Runtime > Change runtime type > GPU (T4 is fine).
3. **Runtime > Run all.** Nothing to type or upload.
4. Leave the tab open while you use the site's Speak page.

## What the notebook does

- Downloads your clips from `GET /api/download` (scoped to your account via the Colab token)
  and builds a short (~15s) `reference.wav` from the high-fidelity masters, with a matching
  transcript prefix (`build_reference` in `backend_client.py`). F5-TTS clones best from a
  short reference, so the long passage is trimmed automatically.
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

The reference is trimmed to ~15s automatically. If the voice sounds off, re-record the
passage more clearly in the booth, or lower `ref_seconds` in the reference cell (cell 6)
and re-run it.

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
