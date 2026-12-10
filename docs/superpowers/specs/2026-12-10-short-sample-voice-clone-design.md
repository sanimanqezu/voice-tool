# Short-Sample Voice Clone - Design

**Date:** 2026-12-10
**Status:** approved 2026-12-10 (reference capture = guided read of ~5 sentences)

## Intent / Why

Replace the 209-prompt "record a full dataset then train a Piper voice" flow with a
modern short-sample clone (ElevenLabs-style): record ~30-60 seconds once, then type
any text and hear it in your own voice. Keep it free by running the GPU model on
Google Colab, while the website and storage stay always-on.

## Goals

- Record a short reference sample (seconds, not hundreds of prompts).
- Type arbitrary text on the existing "speak as me" page and hear it in your voice.
- Stay on the current free stack: Vercel (site), Render free CPU (API/proxy), Backblaze (storage), Colab free GPU (model).
- Keep the site URL stable and the speak page's UX unchanged.

## Non-Goals

- 24/7 always-on synthesis (free GPU can't do this; would need a paid GPU host).
- Multi-user / multi-voice.
- Guaranteed low latency or streaming token-by-token audio.

## The one accepted constraint

Synthesis only works **while a Colab session is running**. Recording, storage, and the
website are always-on; the speak page shows "voice offline" when no Colab is live.

## Approach (chosen)

"Through your own site": Colab self-registers its live address with the Render backend;
the existing speak page proxies through Render to the live Colab model.

### Data flow

1. **Record (always-on):** Booth captures a short reference clip (quality-gated), uploads to Backblaze.
2. **Start Colab (when you want to speak):** "Run all" -> loads your sample + the clone model on GPU -> starts a tiny inference server -> opens a public tunnel -> registers that URL with the backend (passphrase-gated), then heartbeats every few minutes.
3. **Speak (while Colab live):** Speak page -> `POST /api/speak` on Render -> Render proxies the text to the registered Colab URL -> streams the WAV back. No Colab live -> 503 "voice offline".

## Components and changes

### Frontend (Vercel)
- **Booth:** replace the 209-prompt script with a short reference capture (default: read ~5 short sentences, ~30-45s total), keeping the existing quality checks (too quiet / clipping / noisy). Upload as the reference sample.
- **Speak-as-me page:** unchanged UX. Reads `/api/voice/status` to show online/offline.
- **Train page:** retired or repurposed to show "Colab session live?" status (no Piper training anymore).

### Backend (Render, CPU, free)
- **NEW `POST /api/voice/endpoint`** (passphrase-gated): Colab registers `{url, ts}`; stored as a small JSON in Backblaze so it survives a Render restart within a session.
- **MODIFY `POST /api/speak`:** proxy text to the registered Colab URL, stream the WAV back; 503 if none fresh.
- **MODIFY `GET /api/voice/status`:** "online" iff a registered endpoint's timestamp is fresh (< ~5 min).
- **REMOVE** Piper synthesis (`tts.py`), `piper-tts`, `onnxruntime`, and the `/api/train/*` dataset endpoints. Lighter image.

### Colab notebook (GPU) - new
- Install the clone model; load the reference sample from Backblaze (S3 creds via the vault values).
- Serve `POST /speak {text} -> WAV` using the cloned voice.
- Start a cloudflared quick tunnel (free, no account); register + heartbeat the public URL to the backend using the passphrase; best-effort deregister on shutdown.

### Storage (Backblaze)
- `voice/reference.wav` (the sample), `voice/endpoint.json` (current Colab URL + timestamp).

## Decisions made (my calls - please sanity-check)

- **Model:** F5-TTS (MIT license, actively maintained, strong few-shot cloning). Fallback XTTS v2 if F5 setup is fiddly in Colab.
- **Tunnel:** cloudflared quick tunnel - free, no signup, no token.
- **Reference capture:** a short guided read (~5 sentences) rather than free-form, so the audio is clean and consistent. (Easy to switch to free-form.)
- **Shared secret:** reuse `VOICE_PASSPHRASE` to authenticate Colab<->backend calls.
- **Endpoint freshness window:** 5 minutes.

## Open question for you

- Reference capture: a short guided read (~5 sentences) - OR would you rather just "talk freely for ~45 seconds"? (Default: guided read.)
