import json
import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
import config  # noqa: E402
import register  # noqa: E402


class RegisterEndpointTests(unittest.TestCase):
    def test_builds_url_and_body(self):
        seen = {}

        def http_post(url, headers, data):
            seen["url"] = url
            seen["headers"] = headers
            seen["body"] = json.loads(data)
            return 200

        status = register.register_endpoint("https://b.example/", "tok",
                                            "https://x.trycloudflare.com", http_post=http_post)
        self.assertEqual(status, 200)
        self.assertEqual(seen["url"], "https://b.example/api/voice/endpoint")
        self.assertEqual(seen["headers"]["Authorization"], "Bearer tok")
        self.assertEqual(seen["body"], {"url": "https://x.trycloudflare.com"})


class FetchPassphraseTests(unittest.TestCase):
    def test_parses_passphrase(self):
        def http_get(url, headers):
            self.assertTrue(url.endswith("/api/voice/passphrase"))
            self.assertEqual(headers["Authorization"], "Bearer tok")
            return {"passphrase": " pp "}

        self.assertEqual(register.fetch_passphrase("https://b.example", "tok", http_get=http_get), "pp")


class ResolvePassphraseTests(unittest.TestCase):
    def test_prefers_explicit(self):
        s = config.LocalSettings(passphrase="explicit", backend_url="https://b", colab_token="t")
        self.assertEqual(register.resolve_passphrase(s, fetch=lambda *a, **k: "fetched"), "explicit")

    def test_falls_back_to_fetch(self):
        s = config.LocalSettings(passphrase=None, backend_url="https://b", colab_token="t")
        self.assertEqual(register.resolve_passphrase(s, fetch=lambda url, tok: "fetched"), "fetched")

    def test_empty_when_nothing(self):
        s = config.LocalSettings(passphrase=None, backend_url=None, colab_token=None)
        self.assertEqual(register.resolve_passphrase(s, fetch=lambda *a, **k: "x"), "")


class HeartbeatLoopTests(unittest.TestCase):
    def test_registers_then_stops(self):
        stop = threading.Event()
        calls = []

        def fake_register(backend_url, token, public_url):
            calls.append(public_url)
            if len(calls) >= 2:
                stop.set()
            return 200

        register.heartbeat_loop(lambda: "https://x.trycloudflare.com", "tok",
                                "https://b.example", 0.01, stop, register=fake_register)
        self.assertEqual(len(calls), 2)

    def test_skips_when_no_url(self):
        stop = threading.Event()
        calls = []
        ticks = {"n": 0}

        def get_url():
            ticks["n"] += 1
            if ticks["n"] >= 2:
                stop.set()
            return None  # no tunnel yet

        register.heartbeat_loop(get_url, "tok", "https://b.example", 0.01, stop,
                                register=lambda *a: calls.append(1) or 200)
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
