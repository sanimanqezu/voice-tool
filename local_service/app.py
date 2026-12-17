"""HTTP shell for the local inference service (stdlib http.server, no installs).

Routes:
  POST /speak   - passphrase-gated; {text, voice?} -> audio/wav   (backend proxy)
  GET  /health  - {ok, ready, voice}                              (no auth)

Synthesis is serialized under a lock: one GPU, one model, so requests queue
rather than collide. Run with:  python local_service/app.py
"""
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from config import get_settings  # noqa: E402
from inference import NotReadySynthesizer  # noqa: E402
from service import health_response, speak_response  # noqa: E402

_synth_lock = threading.Lock()


def make_handler(settings, synthesizer, lock=_synth_lock):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            # Silent: request text is personal; never write it to a log.
            pass

        def _send(self, status, headers, body):
            self.send_response(status)
            for k, v in headers.items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/health":
                self._send(*health_response(synthesizer))
            else:
                self._send(404, {"Content-Type": "application/json"}, b'{"reason":"not found"}')

        def do_POST(self):
            if self.path == "/speak":
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else b""
                with lock:
                    status, headers, out = speak_response(self.headers, body, settings, synthesizer)
                self._send(status, headers, out)
            else:
                self._send(404, {"Content-Type": "application/json"}, b'{"reason":"not found"}')

    return Handler


def load_synthesizer(settings):
    """Return the synthesizer to serve.

    Skeleton default: NotReadySynthesizer (so /speak honestly reports the model
    is not loaded). The GPT-SoVITS wrapper replaces this once Phase 1 picks a
    mode; it will implement the same Synthesizer interface (inference.py).
    """
    return NotReadySynthesizer()


def main():
    settings = get_settings()
    synthesizer = load_synthesizer(settings)
    handler = make_handler(settings, synthesizer)
    httpd = ThreadingHTTPServer((settings.host, settings.port), handler)
    ready = synthesizer.ready()
    print(f"local inference service on http://{settings.host}:{settings.port} "
          f"(model ready: {ready})")
    if not ready:
        print("  note: inference not wired yet - /speak returns 503 until the "
              "GPT-SoVITS wrapper lands (after the benchmark).")
    # Heartbeat registration is started from the launcher once the tunnel URL is
    # known (Phase 3); not started here so the bare service can run for local tests.
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        httpd.shutdown()


if __name__ == "__main__":
    main()
