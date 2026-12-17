import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
import b2  # noqa: E402


class DownloadCachedTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.dir = Path(tempfile.mkdtemp())

    def tearDown(self):
        import shutil
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_downloads_when_absent(self):
        dest = self.dir / "sub" / "gpt.ckpt"
        calls = []

        def dl(key, tmp):
            calls.append(key)
            Path(tmp).write_bytes(b"weights")

        out = b2.download_cached("accounts/a/voices/v/gpt.ckpt", dest, dl)
        self.assertEqual(out, dest)
        self.assertEqual(dest.read_bytes(), b"weights")
        self.assertEqual(calls, ["accounts/a/voices/v/gpt.ckpt"])

    def test_skips_when_present(self):
        dest = self.dir / "gpt.ckpt"
        dest.write_bytes(b"already here")

        def dl(key, tmp):
            raise AssertionError("should not download when cached")

        out = b2.download_cached("k", dest, dl)
        self.assertEqual(out.read_bytes(), b"already here")

    def test_redownloads_when_cached_file_empty(self):
        dest = self.dir / "gpt.ckpt"
        dest.write_bytes(b"")  # zero bytes - treat as not cached
        calls = []

        def dl(key, tmp):
            calls.append(key)
            Path(tmp).write_bytes(b"real")

        out = b2.download_cached("k", dest, dl)
        self.assertEqual(out.read_bytes(), b"real")
        self.assertEqual(calls, ["k"])

    def test_no_tmp_left_behind_on_success(self):
        dest = self.dir / "gpt.ckpt"
        b2.download_cached("k", dest, lambda key, tmp: Path(tmp).write_bytes(b"x"))
        leftovers = [p.name for p in self.dir.iterdir() if p.name != "gpt.ckpt"]
        self.assertEqual(leftovers, [])

    def test_missing_object_propagates_and_cleans_tmp(self):
        dest = self.dir / "gpt.ckpt"

        def dl(key, tmp):
            raise KeyError(key)

        with self.assertRaises(KeyError):
            b2.download_cached("k", dest, dl)
        self.assertFalse(dest.exists())
        self.assertEqual(list(self.dir.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
