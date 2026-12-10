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
