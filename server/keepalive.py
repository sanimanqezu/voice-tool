"""Keep-alive: /api/ping plus a daytime-only peer pinger (reusable across backends)."""
import contextlib
import logging
import re
import threading
import urllib.request
from datetime import datetime, time as dtime, timezone
from zoneinfo import ZoneInfo

log = logging.getLogger("keepalive")

INTERVAL_SECONDS = 13 * 60
_WINDOW_RE = re.compile(r"^\s*(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})\s*$")


def _parse_window(window: str):
    m = _WINDOW_RE.match(window or "")
    if not m:
        return None
    sh, sm, eh, em = (int(g) for g in m.groups())
    if sh > 23 or eh > 23 or sm > 59 or em > 59:
        return None
    return dtime(sh, sm), dtime(eh, em)


def in_window(now_local: datetime, window: str) -> bool:
    """True if now_local's time is in [start, end). Malformed window -> False."""
    parsed = _parse_window(window)
    if parsed is None:
        return False
    start, end = parsed
    t = now_local.time().replace(second=0, microsecond=0, tzinfo=None)
    if start <= end:
        return start <= t < end
    return t >= start or t < end  # window wrapping midnight


def to_local(now: datetime, tz_name: str) -> datetime:
    """Convert an aware datetime to tz_name; unknown tz falls back to UTC."""
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = timezone.utc
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now.astimezone(tz)


def http_pinger(peer: str) -> None:
    """Plain GET <peer>/api/ping with a short timeout; no custom headers."""
    url = peer.rstrip("/") + "/api/ping"
    with urllib.request.urlopen(url, timeout=10) as resp:
        resp.read(64)


def ping_all(peers, pinger=http_pinger) -> None:
    """Ping every peer once; a failing peer never stops the others."""
    for peer in peers:
        try:
            pinger(peer)
        except Exception as exc:
            # Log only the exception type: URLs/messages may carry secrets.
            log.warning("keepalive ping failed (%s)", type(exc).__name__)


def run_loop(settings, stop: threading.Event, pinger=http_pinger, clock=None, interval=INTERVAL_SECONDS):
    clock = clock or (lambda: datetime.now(timezone.utc))
    while not stop.is_set():
        try:
            if in_window(to_local(clock(), settings.keepalive_tz), settings.keepalive_window):
                ping_all(settings.keepalive_peers, pinger)
        except Exception as exc:
            log.warning("keepalive loop error (%s)", type(exc).__name__)
        stop.wait(interval)


def install(app, settings) -> None:
    @app.get("/api/ping")
    def ping():
        return {"ok": True}

    if not settings.keepalive_peers:
        return

    inner = app.router.lifespan_context

    @contextlib.asynccontextmanager
    async def lifespan(a):
        stop = threading.Event()
        t = threading.Thread(target=run_loop, args=(settings, stop), daemon=True, name="keepalive")
        t.start()
        try:
            async with inner(a) as state:
                yield state
        finally:
            stop.set()

    app.router.lifespan_context = lifespan
