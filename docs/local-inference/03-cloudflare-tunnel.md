# Phase 3 - Cloudflare quick tunnel + Windows autostart

This exposes your local service to the cloud backend over a **free Cloudflare
quick tunnel** (no account, no domain), and makes it start with Windows so the
voice is available whenever your PC is on. The launcher
(`local_service/launch.py`) wires it all together: it starts the service, opens
the tunnel, discovers the tunnel's URL, and registers it with the backend on a
heartbeat.

> Zero cost: quick tunnels need no Cloudflare login and no domain. We move to a
> named tunnel (stable hostname) only later, once a domain is configured.

## 1. Install cloudflared

Install the Cloudflare Tunnel client and make sure it runs:

- `winget install --id Cloudflare.cloudflared` (easiest), or download
  `cloudflared.exe` from Cloudflare's releases and put it somewhere on PATH.
- Verify: open PowerShell and run `cloudflared --version`.

If you keep `cloudflared.exe` in a folder that is not on PATH, set
`VOICE_CLOUDFLARED` to its full path (see the run template).

## 2. Configure and run (by hand first)

1. Copy `local_service/run.example.bat` to `local_service/run.bat` (gitignored).
2. Edit `run.bat`:
   - `PY` -> your GPT-SoVITS integrated package's `runtime\python.exe`.
   - `VOICE_COLAB_TOKEN` -> from the site: profile menu -> "Copy Colab token".
   - leave `VOICE_PASSPHRASE` unset (the launcher fetches it from the backend so
     it always matches what the backend sends).
3. Double-click `run.bat` (or run it in a terminal).

You should see:

```
service on http://127.0.0.1:9900 (ready: False)
  note: /speak returns 503 until the GPT-SoVITS wrapper is wired (post-benchmark).
tunnel: https://<random-words>.trycloudflare.com
register https://<random-words>.trycloudflare.com -> 200
```

`ready: False` is expected for now - the service and tunnel are proven, but
inference is wired after the benchmark. Once the GPT-SoVITS wrapper lands,
`ready` becomes `True` and the site's Speak page flips to "the voice is ready".

The quick-tunnel URL changes every time cloudflared restarts; the heartbeat
re-registers the new URL automatically (every ~120 s), so there is never a URL
to copy by hand.

## 3. Start automatically at logon (Task Scheduler)

So you do not have to launch it manually:

1. Open **Task Scheduler** -> **Create Task** (not "Basic Task").
2. **General:** name it "Voice Tool local inference". Select "Run only when user
   is logged on" (a quick tunnel and the GPU session are simplest under your
   login).
3. **Triggers:** New -> "At log on" -> your user.
4. **Actions:** New -> "Start a program" -> Program/script:
   `C:\path\to\voice-tool\local_service\run.bat`.
5. **Conditions:** untick "Start the task only if the computer is on AC power" if
   you want it on battery too.
6. Save. Log out and back in to test; the console window appears and registers.

Alternative (runs as a background Windows service, survives logout):
[NSSM](https://nssm.cc/) -> `nssm install VoiceToolInference` pointing at
`run.bat`. Only worthwhile if you want the voice up without being logged in; the
GPU session is usually happiest under an interactive login, so Task Scheduler at
logon is the recommended path.

## 4. Verify end to end

- `run.bat` prints a `trycloudflare.com` URL and `register ... -> 200`.
- `GET http://127.0.0.1:9900/health` returns `{"ok": true, "ready": ...}`.
- On the site, `GET /api/voice/status` reports `ready: true` within a few
  seconds of registering (once inference is wired).
- Nothing secret is printed: the token and passphrase never appear in the
  console or logs (request logging is silenced on purpose).

## 5. Keep in mind

- **The PC must be on and awake.** If it sleeps, the tunnel drops and the voice
  goes offline - the same model as the Colab tab today. Consider disabling sleep,
  or only expect the voice up while you are working.
- **A restart gives a new tunnel URL** - handled automatically by the heartbeat.
- The F5-TTS Colab path is untouched; you can still run it instead. Whichever
  registers most recently is the live endpoint the backend proxies to.
