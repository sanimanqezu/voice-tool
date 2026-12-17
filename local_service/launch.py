"""Launcher: boot the service, open a Cloudflare quick tunnel, register it.

One command on the Windows PC brings the voice online:

    python local_service/launch.py

It starts the stdlib HTTP service in-process, launches `cloudflared tunnel --url`
(a free quick tunnel - no account, no domain), reads the ephemeral
`*.trycloudflare.com` URL from cloudflared's output, and runs the heartbeat that
re-registers that URL with the backend every ~120s. When the quick tunnel
restarts with a new URL, the heartbeat picks up the change automatically.

cloudflared must be installed and on PATH (or pass its path). See
docs/local-inference/03-cloudflare-tunnel.md.
"""
import dataclasses
import os
import re
import subprocess
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import register as register_mod  # noqa: E402
from app import load_synthesizer, make_handler  # noqa: E402
from config import get_settings  # noqa: E402

_TRYCF = re.compile(r"https://[a-z0-9][a-z0-9-]*\.trycloudflare\.com", re.IGNORECASE)


# ----------------------------- pure helpers -----------------------------

def extract_tunnel_url(text: str):
    """The first *.trycloudflare.com URL in a line of cloudflared output, or None."""
    m = _TRYCF.search(text or "")
    return m.group(0) if m else None


def build_cloudflared_cmd(port: int, cloudflared: str = "cloudflared",
                          local_host: str = "127.0.0.1") -> list:
    return [cloudflared, "tunnel", "--no-autoupdate", "--url",
            f"http://{local_host}:{port}"]


class UrlHolder:
    """Thread-safe current-tunnel-URL holder shared by the reader and heartbeat."""

    def __init__(self):
        self._lock = threading.Lock()
        self._url = None

    def get(self):
        with self._lock:
            return self._url

    def set(self, url):
        with self._lock:
            self._url = url


def scan_lines(lines, holder: UrlHolder, on_url=None):
    """Watch cloudflared output lines; when a new URL appears, store it and
    notify. Only reacts to changes (first sight, or a restart's new URL)."""
    for line in lines:
        url = extract_tunnel_url(line)
        if url and url != holder.get():
            holder.set(url)
            if on_url:
                on_url(url)


# ----------------------------- runtime -----------------------------

def start_service(settings, synthesizer):
    """Start the HTTP service in a daemon thread; return the server."""
    httpd = ThreadingHTTPServer((settings.host, settings.port),
                                make_handler(settings, synthesizer))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def start_cloudflared(port, holder, cloudflared="cloudflared"):
    """Spawn cloudflared and stream its output into the holder (daemon thread)."""
    proc = subprocess.Popen(
        build_cloudflared_cmd(port, cloudflared=cloudflared),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1,
    )

    def reader():
        scan_lines(iter(proc.stdout.readline, ""), holder,
                   on_url=lambda u: print(f"tunnel: {u}"))

    threading.Thread(target=reader, daemon=True).start()
    return proc


def main():
    settings = get_settings()
    # Resolve the shared passphrase (prefer the backend's value so it always
    # matches what the backend sends) and bake it into the settings the service
    # validates against.
    passphrase = register_mod.resolve_passphrase(settings)
    settings = dataclasses.replace(settings, passphrase=passphrase or settings.passphrase)

    synthesizer = load_synthesizer(settings)
    start_service(settings, synthesizer)
    print(f"service on http://{settings.host}:{settings.port} (ready: {synthesizer.ready()})")
    if not synthesizer.ready():
        print("  note: /speak returns 503 until the GPT-SoVITS wrapper is wired (post-benchmark).")

    holder = UrlHolder()
    cloudflared = os.environ.get("VOICE_CLOUDFLARED") or "cloudflared"
    start_cloudflared(settings.port, holder, cloudflared=cloudflared)

    if settings.backend_url and settings.colab_token:
        register_mod.start_heartbeat(
            get_public_url=holder.get,
            token=settings.colab_token,
            backend_url=settings.backend_url,
            interval=settings.heartbeat_s,
            on_result=lambda url, status, err: print(
                f"register {url} -> {status if err is None else 'error: ' + str(err)}"),
        )
    else:
        print("  note: VOICE_BACKEND_URL / VOICE_COLAB_TOKEN unset - not registering "
              "with the backend (tunnel still runs for local testing).")

    # Block forever; daemon threads carry the work.
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        print("shutting down")


if __name__ == "__main__":
    main()
