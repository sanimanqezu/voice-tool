import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
import config  # noqa: E402
import inference  # noqa: E402
import service  # noqa: E402


def settings(**over):
    base = dict(passphrase="secret", max_chars=20, gen_timeout_s=5.0)
    base.update(over)
    return config.LocalSettings(**base)


def body(**kw):
    return json.dumps(kw).encode("utf-8")


OK_HEADER = {"X-Voice-Passphrase": "secret"}


class AuthTests(unittest.TestCase):
    def test_not_configured_returns_503(self):
        st, _, b = service.speak_response(OK_HEADER, body(text="hi"), settings(passphrase=None),
                                          inference.FakeSynthesizer())
        self.assertEqual(st, 503)
        self.assertIn("not configured", b.decode())

    def test_missing_passphrase_header_401(self):
        st, _, _ = service.speak_response({}, body(text="hi"), settings(), inference.FakeSynthesizer())
        self.assertEqual(st, 401)

    def test_wrong_passphrase_401(self):
        st, _, _ = service.speak_response({"X-Voice-Passphrase": "nope"}, body(text="hi"),
                                          settings(), inference.FakeSynthesizer())
        self.assertEqual(st, 401)

    def test_header_is_case_insensitive(self):
        st, _, _ = service.speak_response({"x-voice-passphrase": "secret"}, body(text="hi"),
                                          settings(), inference.FakeSynthesizer(wav=b"RIFFok"))
        self.assertEqual(st, 200)


class ValidationTests(unittest.TestCase):
    def test_bad_json_400(self):
        st, _, _ = service.speak_response(OK_HEADER, b"{not json", settings(), inference.FakeSynthesizer())
        self.assertEqual(st, 400)

    def test_missing_text_422(self):
        st, _, _ = service.speak_response(OK_HEADER, body(voice="x"), settings(), inference.FakeSynthesizer())
        self.assertEqual(st, 422)

    def test_empty_text_422(self):
        st, _, _ = service.speak_response(OK_HEADER, body(text="   "), settings(), inference.FakeSynthesizer())
        self.assertEqual(st, 422)

    def test_too_long_422(self):
        st, _, b = service.speak_response(OK_HEADER, body(text="x" * 21), settings(),
                                          inference.FakeSynthesizer())
        self.assertEqual(st, 422)
        self.assertIn("exceeds", b.decode())


class DispatchTests(unittest.TestCase):
    def test_not_ready_503(self):
        st, _, _ = service.speak_response(OK_HEADER, body(text="hi"), settings(),
                                          inference.FakeSynthesizer(ready=False))
        self.assertEqual(st, 503)

    def test_happy_returns_wav(self):
        st, h, b = service.speak_response(OK_HEADER, body(text="hi"), settings(),
                                          inference.FakeSynthesizer(wav=b"RIFFaudio"))
        self.assertEqual(st, 200)
        self.assertEqual(h["Content-Type"], "audio/wav")
        self.assertEqual(b, b"RIFFaudio")

    def test_timeout_504(self):
        st, _, _ = service.speak_response(OK_HEADER, body(text="hi"), settings(),
                                          inference.FakeSynthesizer(delay=0.2), timeout=0.05)
        self.assertEqual(st, 504)

    def test_oom_503(self):
        st, _, b = service.speak_response(OK_HEADER, body(text="hi"), settings(),
                                          inference.FakeSynthesizer(raises=inference.SynthOOM()))
        self.assertEqual(st, 503)
        self.assertIn("out of memory", b.decode())

    def test_generic_synth_error_502(self):
        st, _, _ = service.speak_response(OK_HEADER, body(text="hi"), settings(),
                                          inference.FakeSynthesizer(raises=inference.SynthError()))
        self.assertEqual(st, 502)

    def test_unexpected_error_502(self):
        st, _, _ = service.speak_response(OK_HEADER, body(text="hi"), settings(),
                                          inference.FakeSynthesizer(raises=ValueError("boom")))
        self.assertEqual(st, 502)


class HealthTests(unittest.TestCase):
    def test_health_ready(self):
        st, h, b = service.health_response(inference.FakeSynthesizer(label="me"))
        self.assertEqual(st, 200)
        data = json.loads(b)
        self.assertTrue(data["ok"])
        self.assertTrue(data["ready"])
        self.assertEqual(data["voice"], "me")

    def test_health_not_ready(self):
        _, _, b = service.health_response(inference.NotReadySynthesizer())
        data = json.loads(b)
        self.assertFalse(data["ready"])
        self.assertIsNone(data["voice"])


if __name__ == "__main__":
    unittest.main()
