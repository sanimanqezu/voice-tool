import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
import avatar_engine  # noqa: E402


class NotReadyEngineTests(unittest.TestCase):
    def test_not_ready_and_refuses_to_generate(self):
        eng = avatar_engine.NotReadyAvatarEngine()
        self.assertFalse(eng.ready)
        self.assertEqual(eng.name, "unavailable")
        with self.assertRaises(avatar_engine.AvatarError):
            eng.generate(image_path="i.png", audio_path="a.wav", out_path="o.mp4",
                         resolution=256, settings={}, is_cancelled=lambda: False)


class FakeEngineTests(unittest.TestCase):
    def _tmp(self):
        d = tempfile.mkdtemp()
        return os.path.join(d, "out.mp4")

    def test_fake_writes_output(self):
        eng = avatar_engine.FakeAvatarEngine(out_bytes=b"MP4DATA")
        self.assertTrue(eng.ready)
        out = self._tmp()
        eng.generate(image_path="i.png", audio_path="a.wav", out_path=out,
                     resolution=256, settings={}, is_cancelled=lambda: False)
        with open(out, "rb") as f:
            self.assertEqual(f.read(), b"MP4DATA")

    def test_fake_can_raise_oom(self):
        eng = avatar_engine.FakeAvatarEngine(raises=avatar_engine.AvatarOOM("cuda oom"))
        with self.assertRaises(avatar_engine.AvatarOOM):
            eng.generate(image_path="i.png", audio_path="a.wav", out_path=self._tmp(),
                         resolution=256, settings={}, is_cancelled=lambda: False)

    def test_fake_honours_cancellation(self):
        eng = avatar_engine.FakeAvatarEngine()
        with self.assertRaises(avatar_engine.AvatarCancelled):
            eng.generate(image_path="i.png", audio_path="a.wav", out_path=self._tmp(),
                         resolution=256, settings={}, is_cancelled=lambda: True)


class LoadEngineTests(unittest.TestCase):
    def test_default_engine_is_not_ready(self):
        # Until SadTalker is installed + benchmarked, the system must not pretend
        # it can make real videos.
        eng = avatar_engine.load_engine(None)
        self.assertFalse(eng.ready)


if __name__ == "__main__":
    unittest.main()
