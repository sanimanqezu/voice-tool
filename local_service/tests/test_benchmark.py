"""Unit tests for the pure helpers in benchmark.py.

Stdlib `unittest` (no pytest needed) so this runs on the GPT-SoVITS integrated
package's embedded Python with nothing to install:

    python -m unittest discover -s local_service/tests

The runtime pieces (HTTP calls to the GPT-SoVITS API, nvidia-smi sampling) need
a live server and a GPU, so they are exercised by hand via 02-run-benchmark.md,
not here. Everything that can be a pure function is, and is tested here.
"""
import io
import sys
import unittest
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
import benchmark  # noqa: E402


def make_wav(seconds: float, rate: int = 24000) -> bytes:
    n = int(round(seconds * rate))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x00\x00" * n)
    return buf.getvalue()


class WavDurationTests(unittest.TestCase):
    def test_duration_matches_frames_over_rate(self):
        wav = make_wav(2.0, rate=24000)
        self.assertAlmostEqual(benchmark.wav_duration_seconds(wav), 2.0, places=3)

    def test_non_wav_bytes_raise(self):
        with self.assertRaises(benchmark.BenchmarkError):
            benchmark.wav_duration_seconds(b"not a wav file")


class RealTimeFactorTests(unittest.TestCase):
    def test_rtf_is_gen_over_audio(self):
        self.assertAlmostEqual(benchmark.real_time_factor(1.0, 2.0), 0.5)

    def test_zero_audio_returns_none(self):
        self.assertIsNone(benchmark.real_time_factor(1.0, 0.0))


class NvidiaSmiParseTests(unittest.TestCase):
    def test_picks_the_requested_gpu_index(self):
        out = "1024\n2048\n"
        self.assertEqual(benchmark.parse_memory_used_mib(out, index=0), 1024)
        self.assertEqual(benchmark.parse_memory_used_mib(out, index=1), 2048)

    def test_tolerates_units_and_spaces(self):
        self.assertEqual(benchmark.parse_memory_used_mib(" 1536 MiB \n", index=0), 1536)

    def test_missing_index_returns_none(self):
        self.assertIsNone(benchmark.parse_memory_used_mib("512\n", index=3))

    def test_empty_returns_none(self):
        self.assertIsNone(benchmark.parse_memory_used_mib("", index=0))


class SummarizeTests(unittest.TestCase):
    def test_summary_stats(self):
        s = benchmark.summarize([2.0, 4.0, 6.0])
        self.assertEqual(s["count"], 3)
        self.assertEqual(s["min"], 2.0)
        self.assertEqual(s["max"], 6.0)
        self.assertAlmostEqual(s["mean"], 4.0)
        self.assertAlmostEqual(s["median"], 4.0)

    def test_empty_summary_is_safe(self):
        s = benchmark.summarize([])
        self.assertEqual(s["count"], 0)
        self.assertIsNone(s["mean"])
        self.assertIsNone(s["median"])


class BuildRequestTests(unittest.TestCase):
    def test_substitutes_placeholder_in_nested_strings(self):
        template = {"text": "{TEXT}", "text_lang": "en", "nested": ["{TEXT}", "keep"]}
        out = benchmark.build_request(template, "hello world")
        self.assertEqual(out["text"], "hello world")
        self.assertEqual(out["text_lang"], "en")
        self.assertEqual(out["nested"], ["hello world", "keep"])

    def test_does_not_mutate_the_template(self):
        template = {"text": "{TEXT}"}
        benchmark.build_request(template, "x")
        self.assertEqual(template["text"], "{TEXT}")


class OomDetectionTests(unittest.TestCase):
    def test_cuda_out_of_memory_text_is_oom(self):
        self.assertTrue(benchmark.looks_like_oom(500, "RuntimeError: CUDA out of memory. Tried to allocate..."))

    def test_outofmemoryerror_is_oom(self):
        self.assertTrue(benchmark.looks_like_oom(500, "torch.cuda.OutOfMemoryError"))

    def test_success_is_not_oom(self):
        self.assertFalse(benchmark.looks_like_oom(200, "ok"))

    def test_other_error_is_not_oom(self):
        self.assertFalse(benchmark.looks_like_oom(422, "text is required"))


class PeakDeltaTests(unittest.TestCase):
    def test_peak_delta_over_baseline(self):
        self.assertEqual(benchmark.peak_delta(1000, [1200, 1500, 1100]), 500)

    def test_never_negative(self):
        self.assertEqual(benchmark.peak_delta(2000, [1800, 1900]), 0)

    def test_no_samples_returns_none(self):
        self.assertIsNone(benchmark.peak_delta(1000, []))


if __name__ == "__main__":
    unittest.main()
