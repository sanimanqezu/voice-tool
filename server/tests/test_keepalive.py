from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import FastAPI
from fastapi.testclient import TestClient

import keepalive
from config import Settings

JHB = ZoneInfo("Africa/Johannesburg")


def at(h, m=0):
    return datetime(2026, 12, 10, h, m, tzinfo=JHB)


def test_in_window_inside():
    assert keepalive.in_window(at(12), "09:00-17:00") is True


def test_in_window_outside():
    assert keepalive.in_window(at(8), "09:00-17:00") is False
    assert keepalive.in_window(at(18), "09:00-17:00") is False


def test_in_window_boundaries_start_inclusive_end_exclusive():
    assert keepalive.in_window(at(9, 0), "09:00-17:00") is True
    assert keepalive.in_window(at(17, 0), "09:00-17:00") is False


def test_in_window_malformed_is_false():
    assert keepalive.in_window(at(12), "nonsense") is False
    assert keepalive.in_window(at(12), "25:00-26:00") is False
    assert keepalive.in_window(at(12), "") is False


def test_to_local_uses_tz_and_bad_tz_falls_back():
    utc = datetime(2026, 12, 10, 7, 30, tzinfo=ZoneInfo("UTC"))
    assert keepalive.to_local(utc, "Africa/Johannesburg").hour == 9
    assert keepalive.to_local(utc, "Not/AZone") is not None


def test_ping_all_empty_peers_never_calls_pinger():
    calls = []
    keepalive.ping_all((), calls.append)
    assert calls == []


def test_ping_all_pings_each_peer():
    calls = []
    keepalive.ping_all(("https://a.example", "https://b.example"), calls.append)
    assert calls == ["https://a.example", "https://b.example"]


def test_ping_all_swallows_dead_peer_and_continues():
    calls = []

    def pinger(url):
        calls.append(url)
        if url == "https://a.example":
            raise RuntimeError("dead https://a.example?token=secret")

    keepalive.ping_all(("https://a.example", "https://b.example"), pinger)
    assert calls == ["https://a.example", "https://b.example"]


def test_install_registers_ping_without_peers():
    app = FastAPI()
    keepalive.install(app, Settings())
    r = TestClient(app).get("/api/ping")
    assert r.status_code == 200 and r.json() == {"ok": True}


class FakeStop:
    """Event stand-in: runs `iterations` loop passes, never really waits."""

    def __init__(self, iterations):
        self.left = iterations
        self.waits = []

    def is_set(self):
        if self.left <= 0:
            return True
        self.left -= 1
        return False

    def wait(self, t):
        self.waits.append(t)


def _settings(window="09:00-17:00"):
    return Settings(keepalive_peers=("https://a.example", "https://b.example"),
                    keepalive_window=window, keepalive_tz="Africa/Johannesburg")


def test_run_loop_pings_inside_window():
    calls = []
    stop = FakeStop(1)
    keepalive.run_loop(_settings(), stop, pinger=calls.append, clock=lambda: at(12), interval=7)
    assert calls == ["https://a.example", "https://b.example"]
    assert stop.waits == [7]


def test_run_loop_skips_outside_window():
    calls = []
    keepalive.run_loop(_settings(), FakeStop(2), pinger=calls.append, clock=lambda: at(20))
    assert calls == []


def test_run_loop_survives_raising_pinger_and_clock():
    calls = []

    def pinger(url):
        calls.append(url)
        raise RuntimeError("boom")

    stop = FakeStop(2)
    keepalive.run_loop(_settings(), stop, pinger=pinger, clock=lambda: at(12))
    assert len(calls) == 4  # both peers, both iterations
    assert len(stop.waits) == 2

    def bad_clock():
        raise RuntimeError("clock")

    stop = FakeStop(2)
    keepalive.run_loop(_settings(), stop, pinger=calls.append, clock=bad_clock)
    assert len(stop.waits) == 2  # outer except kept the loop alive


def test_install_with_peers_starts_daemon_thread_and_stops_cleanly():
    import threading

    app = FastAPI()
    # empty window (start == end) -> the real loop never pings, so no network
    keepalive.install(app, _settings(window="00:00-00:00"))
    with TestClient(app) as c:
        assert c.get("/api/ping").json() == {"ok": True}
        t = next(t for t in threading.enumerate() if t.name == "keepalive")
        assert t.daemon and t.is_alive()
    t.join(timeout=5)
    assert not t.is_alive()


def test_swallowed_ping_error_logs_no_url_or_secret(caplog):
    def pinger(url):
        raise RuntimeError(f"dead {url}?token=s3cret")

    with caplog.at_level("DEBUG", logger="keepalive"):
        keepalive.ping_all(("https://a.example",), pinger)
    assert "RuntimeError" in caplog.text
    assert "a.example" not in caplog.text
    assert "s3cret" not in caplog.text
