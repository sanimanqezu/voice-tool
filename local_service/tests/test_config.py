import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
import config  # noqa: E402


class ConfigTests(unittest.TestCase):
    def test_defaults_when_env_empty(self):
        s = config.get_settings(env={})
        self.assertIsNone(s.backend_url)
        self.assertIsNone(s.passphrase)
        self.assertEqual(s.host, "127.0.0.1")
        self.assertEqual(s.port, 9900)
        self.assertEqual(s.max_chars, 1000)
        self.assertEqual(s.gen_timeout_s, 180.0)
        self.assertEqual(s.heartbeat_s, 120.0)

    def test_reads_env(self):
        s = config.get_settings(env={
            "VOICE_BACKEND_URL": "https://b.example",
            "VOICE_COLAB_TOKEN": "tok",
            "VOICE_PASSPHRASE": "pp",
            "VOICE_SERVICE_PORT": "9999",
            "VOICE_MAX_CHARS": "50",
            "VOICE_GEN_TIMEOUT_S": "30",
            "VOICE_HEARTBEAT_S": "60",
        })
        self.assertEqual(s.backend_url, "https://b.example")
        self.assertEqual(s.colab_token, "tok")
        self.assertEqual(s.passphrase, "pp")
        self.assertEqual(s.port, 9999)
        self.assertEqual(s.max_chars, 50)
        self.assertEqual(s.gen_timeout_s, 30.0)
        self.assertEqual(s.heartbeat_s, 60.0)

    def test_b2_defaults_and_reads(self):
        s = config.get_settings(env={})
        self.assertIsNone(s.b2_key_id)
        self.assertIsNone(s.b2_bucket)
        self.assertEqual(s.cache_root, "weights_cache")
        s2 = config.get_settings(env={
            "B2_KEY_ID": "k", "B2_APP_KEY": "a", "B2_BUCKET": "b",
            "B2_ENDPOINT": "https://s3.example", "VOICE_WEIGHTS_CACHE": "C:/cache",
        })
        self.assertEqual(s2.b2_key_id, "k")
        self.assertEqual(s2.b2_bucket, "b")
        self.assertEqual(s2.b2_endpoint, "https://s3.example")
        self.assertEqual(s2.cache_root, "C:/cache")

    def test_secrets_not_in_repr(self):
        s = config.get_settings(env={
            "VOICE_COLAB_TOKEN": "sekrit", "VOICE_PASSPHRASE": "hush",
            "B2_KEY_ID": "keyid123", "B2_APP_KEY": "appkey456",
        })
        text = repr(s)
        self.assertNotIn("sekrit", text)
        self.assertNotIn("hush", text)
        self.assertNotIn("keyid123", text)
        self.assertNotIn("appkey456", text)


if __name__ == "__main__":
    unittest.main()
