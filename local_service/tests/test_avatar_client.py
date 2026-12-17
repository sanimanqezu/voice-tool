import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
import avatar_client  # noqa: E402


class FakeTransport:
    """Records requests and returns scripted (status, headers, body)."""

    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    def __call__(self, method, url, headers, data, timeout):
        self.calls.append({"method": method, "url": url, "headers": headers, "data": data})
        return self._responses.pop(0)


def client(responses):
    t = FakeTransport(responses)
    return avatar_client.AvatarClient("https://api.example.com/", "TOKEN", request=t), t


class MultipartTests(unittest.TestCase):
    def test_builds_parseable_multipart(self):
        body, ctype = avatar_client.build_multipart("video", "out.mp4", b"MP4BYTES", "video/mp4")
        self.assertTrue(ctype.startswith("multipart/form-data; boundary="))
        self.assertIn(b'name="video"', body)
        self.assertIn(b'filename="out.mp4"', body)
        self.assertIn(b"MP4BYTES", body)


class AvatarClientTests(unittest.TestCase):
    def test_claim_returns_job_on_200(self):
        c, t = client([(200, {}, json.dumps({"id": "j1"}).encode())])
        self.assertEqual(c.claim()["id"], "j1")
        self.assertEqual(t.calls[0]["method"], "POST")
        self.assertEqual(t.calls[0]["url"], "https://api.example.com/api/avatar/worker/claim")
        self.assertEqual(t.calls[0]["headers"]["Authorization"], "Bearer TOKEN")

    def test_claim_returns_none_on_204(self):
        c, _ = client([(204, {}, b"")])
        self.assertIsNone(c.claim())

    def test_fetch_job_audio(self):
        c, t = client([(200, {}, b"WAVDATA")])
        self.assertEqual(c.fetch_job_audio("j1"), b"WAVDATA")
        self.assertIn("/api/avatar/jobs/j1/audio", t.calls[0]["url"])

    def test_fetch_portrait_returns_bytes_and_ctype(self):
        c, _ = client([(200, {"Content-Type": "image/png"}, b"PNGDATA")])
        data, ctype = c.fetch_portrait("p1")
        self.assertEqual(data, b"PNGDATA")
        self.assertEqual(ctype, "image/png")

    def test_heartbeat_parses_cancel(self):
        c, t = client([(200, {}, json.dumps({"cancel_requested": True, "status": "processing"}).encode())])
        self.assertTrue(c.heartbeat("j1", 0.5)["cancel_requested"])
        self.assertEqual(json.loads(t.calls[0]["data"])["progress"], 0.5)

    def test_complete_posts_multipart(self):
        c, t = client([(200, {}, json.dumps({"status": "completed"}).encode())])
        path = os.path.join(tempfile.mkdtemp(), "out.mp4")
        with open(path, "wb") as f:
            f.write(b"MP4BYTES")
        c.complete("j1", path)
        call = t.calls[0]
        self.assertIn("/api/avatar/worker/jobs/j1/complete", call["url"])
        self.assertIn(b"MP4BYTES", call["data"])
        self.assertTrue(call["headers"]["Content-Type"].startswith("multipart/form-data"))

    def test_fail_posts_json(self):
        c, t = client([(200, {}, json.dumps({"status": "failed"}).encode())])
        c.fail("j1", "cuda oom", recoverable=True)
        payload = json.loads(t.calls[0]["data"])
        self.assertEqual(payload, {"error": "cuda oom", "recoverable": True})

    def test_announce_posts_engine_ready(self):
        c, t = client([(200, {}, b'{"ok":true}')])
        c.announce(True)
        self.assertIn("/api/avatar/worker/heartbeat", t.calls[0]["url"])
        self.assertEqual(json.loads(t.calls[0]["data"]), {"engine_ready": True})

    def test_announce_swallows_transport_error(self):
        def boom(*a, **k):
            raise OSError("network down")
        c = avatar_client.AvatarClient("https://api.example.com", "T", request=boom)
        c.announce(False)  # must not raise

    def test_http_error_on_audio_raises(self):
        c, _ = client([(404, {}, b'{"reason":"audio not found"}')])
        with self.assertRaises(avatar_client.AvatarClientError):
            c.fetch_job_audio("j1")


if __name__ == "__main__":
    unittest.main()
