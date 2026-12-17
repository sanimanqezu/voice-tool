import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
import assets  # noqa: E402


class VoicePrefixTests(unittest.TestCase):
    def test_builds_namespaced_prefix(self):
        self.assertEqual(assets.voice_prefix("acc1", "myvoice"),
                         "accounts/acc1/voices/myvoice/")

    def test_rejects_traversal_and_slashes(self):
        for acc, voice in [("../x", "v"), ("a", "a/b"), ("a", ".."), ("", "v"), ("a", "")]:
            with self.assertRaises(assets.AccessError):
                assets.voice_prefix(acc, voice)


def fake_downloader(contents):
    """contents: {basename: bytes}. Returns a downloader(key, dest) that writes
    the matching bytes, raising KeyError for unknown keys."""
    def dl(key, dest):
        name = key.rsplit("/", 1)[-1]
        if name not in contents:
            raise KeyError(key)
        Path(dest).write_bytes(contents[name])
    return dl


class ResolveTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())

    def tearDown(self):
        import shutil
        shutil.rmtree(self.root, ignore_errors=True)

    def _resolver(self, keys, contents):
        calls = {"list": 0}

        def lister(prefix):
            calls["list"] += 1
            return [prefix + k for k in keys]

        r = assets.AssetResolver(self.root, downloader=fake_downloader(contents), lister=lister)
        return r, calls

    def test_fine_tuned_when_weights_present(self):
        r, _ = self._resolver(
            ["gpt.ckpt", "sovits.pth"],
            {"gpt.ckpt": b"g", "sovits.pth": b"s"},
        )
        a = r.resolve("acc1", "v")
        self.assertEqual(a.mode, "fine-tuned")
        self.assertEqual(a.gpt_weights.read_bytes(), b"g")
        self.assertEqual(a.sovits_weights.read_bytes(), b"s")

    def test_zero_shot_with_reference_and_text(self):
        r, _ = self._resolver(
            ["reference.wav", "reference.txt"],
            {"reference.wav": b"RIFF", "reference.txt": b"the exact transcript"},
        )
        a = r.resolve("acc1", "v")
        self.assertEqual(a.mode, "zero-shot")
        self.assertEqual(a.reference_wav.read_bytes(), b"RIFF")
        self.assertEqual(a.reference_text, "the exact transcript")
        self.assertIsNone(a.gpt_weights)

    def test_no_assets_raises(self):
        r, _ = self._resolver(["notes.txt"], {"notes.txt": b"x"})
        with self.assertRaises(assets.AssetError):
            r.resolve("acc1", "v")

    def test_result_is_cached(self):
        r, calls = self._resolver(["reference.wav"], {"reference.wav": b"RIFF"})
        r.resolve("acc1", "v")
        r.resolve("acc1", "v")
        self.assertEqual(calls["list"], 1)  # second call served from cache

    def test_bad_identifiers_raise_access_error(self):
        r, _ = self._resolver(["reference.wav"], {"reference.wav": b"RIFF"})
        with self.assertRaises(assets.AccessError):
            r.resolve("../other", "v")


if __name__ == "__main__":
    unittest.main()
