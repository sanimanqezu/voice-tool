@echo off
REM ----------------------------------------------------------------------------
REM Copy this file to run.bat (which is gitignored) and fill in your values.
REM run.bat is what you run by hand, or what Windows Task Scheduler runs at logon
REM to bring the voice online automatically. It holds a token, so never commit it.
REM ----------------------------------------------------------------------------

REM Path to the GPT-SoVITS integrated package's embedded Python (has torch):
set PY=C:\gpt-sovits\runtime\python.exe

REM Backend + auth. Get the token from the site: profile menu -> "Copy Colab token".
set VOICE_BACKEND_URL=https://voice-tool-api-mqcs.onrender.com
set VOICE_COLAB_TOKEN=PASTE_YOUR_COLAB_TOKEN_HERE

REM Leave VOICE_PASSPHRASE unset: the launcher fetches it from the backend so it
REM always matches what the backend sends. Only set it for offline local testing.
REM set VOICE_PASSPHRASE=

REM Service bind port (cloudflared points the tunnel at this). Default 9900.
set VOICE_SERVICE_PORT=9900

REM If cloudflared is not on PATH, give its full path:
REM set VOICE_CLOUDFLARED=C:\cloudflared\cloudflared.exe

REM Run from the repo root so "local_service\launch.py" resolves.
cd /d "%~dp0.."
"%PY%" local_service\launch.py
