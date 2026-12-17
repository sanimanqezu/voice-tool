import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
import inference  # noqa: E402


class RunWithTimeoutTests(unittest.TestCase):
    def test_returns_fast_result(self):
        self.assertEqual(inference.run_with_timeout(lambda: 42, 1.0), 42)

    def test_raises_on_overrun(self):
        with self.assertRaises(inference.SynthTimeout):
            inference.run_with_timeout(lambda: time.sleep(0.3), 0.05)


class FakeSynthesizerTests(unittest.TestCase):
    def test_returns_wav(self):
        f = inference.FakeSynthesizer(wav=b"RIFFxx")
        self.assertTrue(f.ready())
        self.assertEqual(f.voice_label(), "fake")
        self.assertEqual(f.synthesize("hi", None), b"RIFFxx")

    def test_raises_chosen_error(self):
        f = inference.FakeSynthesizer(raises=inference.SynthOOM("boom"))
        with self.assertRaises(inference.SynthOOM):
            f.synthesize("hi", None)


class NotReadyTests(unittest.TestCase):
    def test_not_ready_and_refuses(self):
        n = inference.NotReadySynthesizer()
        self.assertFalse(n.ready())
        self.assertIsNone(n.voice_label())
        with self.assertRaises(inference.SynthError):
            n.synthesize("hi", None)


if __name__ == "__main__":
    unittest.main()
