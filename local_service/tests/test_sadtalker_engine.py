import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
import avatar_engine  # noqa: E402
import sadtalker_engine  # noqa: E402
from avatar_engine import AvatarCancelled, AvatarError, AvatarOOM  # noqa: E402


class FakeProc:
    def __init__(self, returncode=0, stderr=""):
        self.returncode = returncode
        self.stderr = stderr


def checkout_with_inference(tmp):
    with open(os.path.join(tmp, "inference.py"), "w") as f:
        f.write("# fake\n")
    return tmp


class BuildCommandTests(unittest.TestCase):
    def test_safe_4gb_flags(self):
        cmd = sadtalker_engine.SadTalkerEngine.build_command(
            "python", "inference.py", "face.jpg", "voice.wav", "out", 256, True)
        self.assertIn("--size", cmd)
        self.assertEqual(cmd[cmd.index("--size") + 1], "256")
        self.assertIn("--still", cmd)
        self.assertEqual(cmd[cmd.index("--source_image") + 1], "face.jpg")
        self.assertEqual(cmd[cmd.index("--driven_audio") + 1], "voice.wav")

    def test_motion_mode_drops_still(self):
        cmd = sadtalker_engine.SadTalkerEngine.build_command(
            "python", "inference.py", "f", "a", "o", 512, False)
        self.assertNotIn("--still", cmd)
        self.assertEqual(cmd[cmd.index("--size") + 1], "512")


class ErrorClassifyTests(unittest.TestCase):
    def test_oom_detected(self):
        e = sadtalker_engine.SadTalkerEngine._classify_error("RuntimeError: CUDA out of memory. Tried...")
        self.assertIsInstance(e, AvatarOOM)

    def test_other_error(self):
        e = sadtalker_engine.SadTalkerEngine._classify_error("FileNotFoundError: checkpoints missing")
        self.assertIsInstance(e, AvatarError)
        self.assertNotIsInstance(e, AvatarOOM)


class ReadyTests(unittest.TestCase):
    def test_ready_true_with_inference_py(self):
        tmp = checkout_with_inference(tempfile.mkdtemp())
        self.assertTrue(sadtalker_engine.SadTalkerEngine(tmp).ready)

    def test_ready_false_without_inference_py(self):
        self.assertFalse(sadtalker_engine.SadTalkerEngine(tempfile.mkdtemp()).ready)

    def test_ready_false_when_dir_missing(self):
        self.assertFalse(sadtalker_engine.SadTalkerEngine("Z:/nope/not/here").ready)


class GenerateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = checkout_with_inference(tempfile.mkdtemp())
        self.out = os.path.join(tempfile.mkdtemp(), "out.mp4")

    def test_success_copies_produced_mp4(self):
        def runner(cmd, cwd):
            result_dir = cmd[cmd.index("--result_dir") + 1]
            with open(os.path.join(result_dir, "animation.mp4"), "wb") as f:
                f.write(b"MP4CONTENT")
            return FakeProc(0)
        eng = sadtalker_engine.SadTalkerEngine(self.tmp, runner=runner)
        eng.generate(image_path="f.jpg", audio_path="a.wav", out_path=self.out,
                     resolution=256, settings={}, is_cancelled=lambda: False)
        with open(self.out, "rb") as f:
            self.assertEqual(f.read(), b"MP4CONTENT")

    def test_oom_exit_raises_recoverable(self):
        eng = sadtalker_engine.SadTalkerEngine(self.tmp, runner=lambda c, cwd: FakeProc(1, "CUDA out of memory"))
        with self.assertRaises(AvatarOOM):
            eng.generate(image_path="f", audio_path="a", out_path=self.out,
                         resolution=256, settings={}, is_cancelled=lambda: False)

    def test_other_exit_raises_error(self):
        eng = sadtalker_engine.SadTalkerEngine(self.tmp, runner=lambda c, cwd: FakeProc(1, "bad checkpoint"))
        with self.assertRaises(AvatarError):
            eng.generate(image_path="f", audio_path="a", out_path=self.out,
                         resolution=256, settings={}, is_cancelled=lambda: False)

    def test_no_output_raises_error(self):
        eng = sadtalker_engine.SadTalkerEngine(self.tmp, runner=lambda c, cwd: FakeProc(0))
        with self.assertRaises(AvatarError):
            eng.generate(image_path="f", audio_path="a", out_path=self.out,
                         resolution=256, settings={}, is_cancelled=lambda: False)

    def test_cancel_before_run(self):
        eng = sadtalker_engine.SadTalkerEngine(self.tmp, runner=lambda c, cwd: FakeProc(0))
        with self.assertRaises(AvatarCancelled):
            eng.generate(image_path="f", audio_path="a", out_path=self.out,
                         resolution=256, settings={}, is_cancelled=lambda: True)


class LoadEngineTests(unittest.TestCase):
    def test_default_is_not_ready_stub(self):
        self.assertIsInstance(avatar_engine.load_engine({}), avatar_engine.NotReadyAvatarEngine)

    def test_flag_without_dir_stays_stub(self):
        self.assertIsInstance(avatar_engine.load_engine({"AVATAR_ENGINE": "sadtalker"}),
                              avatar_engine.NotReadyAvatarEngine)

    def test_flag_with_dir_returns_sadtalker(self):
        eng = avatar_engine.load_engine({"AVATAR_ENGINE": "sadtalker", "SADTALKER_DIR": self_dir()})
        self.assertEqual(eng.name, "sadtalker")


def self_dir():
    return checkout_with_inference(tempfile.mkdtemp())


if __name__ == "__main__":
    unittest.main()
