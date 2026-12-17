"""Phase 1 benchmark: measure GPT-SoVITS inference on this PC.

Runs as a *client* against a GPT-SoVITS API that you start yourself (its
`api_v2.py`), so the benchmark never has to import torch or know GPT-SoVITS
internals - it just sends text, times the response, reads the returned WAV, and
samples GPU memory with `nvidia-smi`. Stdlib only; runs on the integrated
package's Python with nothing to install.

Compare GPU FP16 vs CPU by running the API in each mode and tagging the run:

    # 1) start the API in GPU FP16 mode, then:
    python local_service/benchmark.py --mode gpu-fp16 \
        --ref-audio C:/path/to/reference.wav --prompt-text "exact transcript" \
        --out gpu.json

    # 2) restart the API in CPU mode, then:
    python local_service/benchmark.py --mode cpu --no-gpu-sampling \
        --ref-audio C:/path/to/reference.wav --prompt-text "exact transcript" \
        --out cpu.json

    # 3) see them side by side:
    python local_service/benchmark.py --compare gpu.json cpu.json

See docs/local-inference/02-run-benchmark.md for the full walkthrough.
We do NOT call any result "production ready" - this phase only measures.
"""
import argparse
import copy
import io
import json
import re
import statistics
import subprocess
import threading
import time
import urllib.request
import wave
from pathlib import Path

PLACEHOLDER = "{TEXT}"

# 6-12 word lines - the everyday case the app sends most.
SHORT_SENTENCES = [
    "Welcome to the booth, let us hear your voice today.",
    "The quick brown fox jumps over the lazy dog.",
    "Please book a table for four people this Friday evening.",
    "Thank you for calling, how may I help you now?",
    "Our kitchen closes at nine, but the bar stays open.",
]

# Longer paragraphs - where 4 GB VRAM is most likely to struggle.
LONG_SENTENCES = [
    (
        "Good evening and welcome. Tonight our chef has prepared a seasonal menu "
        "built around fresh local produce, slow-cooked meats, and a small "
        "selection of vegetarian dishes that change with the market each week."
    ),
    (
        "If you are planning a celebration, we can arrange a private area for up "
        "to twenty guests, a tailored set menu, and a sound system for music or "
        "speeches, provided you let us know at least three days in advance so the "
        "kitchen and the floor team can prepare everything properly for you."
    ),
]


class BenchmarkError(Exception):
    pass


# ----------------------------- pure helpers -----------------------------

def wav_duration_seconds(wav_bytes: bytes) -> float:
    """Audio length in seconds from WAV bytes (frames / frame rate)."""
    try:
        with wave.open(io.BytesIO(wav_bytes), "rb") as w:
            frames = w.getnframes()
            rate = w.getframerate()
    except (wave.Error, EOFError, OSError) as e:
        raise BenchmarkError(f"not a readable WAV: {e}") from e
    if rate <= 0:
        raise BenchmarkError("WAV frame rate is zero")
    return frames / float(rate)


def real_time_factor(gen_seconds: float, audio_seconds: float):
    """gen/audio. Below 1.0 is faster than real time. None if audio is empty."""
    if audio_seconds <= 0:
        return None
    return gen_seconds / audio_seconds


def parse_memory_used_mib(nvidia_smi_output: str, index: int = 0):
    """Pick the index-th GPU's used-memory (MiB) from nvidia-smi query output.

    Expected input is one line per GPU from
    `nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits`,
    but tolerate stray units/spaces. None if that index is absent.
    """
    values = []
    for line in nvidia_smi_output.splitlines():
        m = re.search(r"\d+", line)
        if m:
            values.append(int(m.group()))
    if 0 <= index < len(values):
        return values[index]
    return None


def summarize(samples) -> dict:
    """count/min/max/mean/median of a list of numbers; stats are None if empty."""
    samples = list(samples)
    if not samples:
        return {"count": 0, "min": None, "max": None, "mean": None, "median": None}
    return {
        "count": len(samples),
        "min": min(samples),
        "max": max(samples),
        "mean": statistics.fmean(samples),
        "median": statistics.median(samples),
    }


def build_request(template, text: str):
    """Deep-copy `template` and replace every PLACEHOLDER in its strings with
    `text`. Leaves the original untouched."""
    def sub(node):
        if isinstance(node, str):
            return node.replace(PLACEHOLDER, text)
        if isinstance(node, list):
            return [sub(x) for x in node]
        if isinstance(node, dict):
            return {k: sub(v) for k, v in node.items()}
        return node

    return sub(copy.deepcopy(template))


def looks_like_oom(status: int, body_text: str) -> bool:
    """True when a failure looks like a CUDA out-of-memory condition."""
    t = (body_text or "").lower()
    return "out of memory" in t or "outofmemory" in t


def peak_delta(baseline_mib: int, samples):
    """Highest sample above the baseline (MiB), floored at 0. None if no samples."""
    samples = list(samples)
    if not samples:
        return None
    return max(0, max(samples) - baseline_mib)


def default_template(ref_audio: str, prompt_text: str, lang: str, text_split: str = "cut5") -> dict:
    """A GPT-SoVITS api_v2 /tts POST body with {TEXT} where the target goes."""
    return {
        "text": PLACEHOLDER,
        "text_lang": lang,
        "ref_audio_path": ref_audio,
        "prompt_text": prompt_text,
        "prompt_lang": lang,
        "text_split_method": text_split,
        "media_type": "wav",
        "streaming_mode": False,
    }


# ----------------------------- runtime -----------------------------

def read_gpu_memory(index: int):
    """One nvidia-smi sample (MiB used by the index-th GPU), or None if the tool
    is missing or errors."""
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5,
        )
    except (FileNotFoundError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    return parse_memory_used_mib(out.stdout, index=index)


class GpuSampler:
    """Polls GPU memory in a background thread between start() and stop()."""

    def __init__(self, index: int = 0, interval: float = 0.1, enabled: bool = True):
        self.index = index
        self.interval = interval
        self.enabled = enabled
        self.samples = []
        self._stop = threading.Event()
        self._thread = None
        self.available = enabled

    def _loop(self):
        while not self._stop.is_set():
            v = read_gpu_memory(self.index)
            if v is None:
                self.available = False
                return
            self.samples.append(v)
            self._stop.wait(self.interval)

    def start(self):
        self.samples = []
        self._stop.clear()
        if not self.enabled:
            self.available = False
            return
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)


def http_post_json(url: str, body: dict, timeout: float):
    """POST JSON; return (status, body_bytes, content_type). Never raises for an
    HTTP error status - that is data we want to record."""
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        url, data=data, method="POST", headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read(), resp.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers.get("Content-Type", "") if e.headers else ""


def run_one(url, template, text, kind, timeout, sampler, baseline):
    """One synthesis request, fully measured."""
    body = build_request(template, text)
    sampler.start()
    t0 = time.perf_counter()
    try:
        status, payload, ctype = http_post_json(url, body, timeout)
    except Exception as e:  # noqa: BLE001 - urllib timeout/connection errors are results
        gen = time.perf_counter() - t0
        sampler.stop()
        return {
            "kind": kind, "text": text, "chars": len(text), "ok": False,
            "status": None, "gen_seconds": round(gen, 3), "audio_seconds": None,
            "rtf": None, "vram_peak_delta_mib": None, "oom": "out of memory" in str(e).lower(),
            "error": f"{type(e).__name__}: {e}",
        }
    gen = time.perf_counter() - t0
    sampler.stop()

    is_wav = status == 200 and b"RIFF" in payload[:12]
    audio_seconds = wav_duration_seconds(payload) if is_wav else None
    body_text = "" if is_wav else payload[:2000].decode("utf-8", "replace")
    return {
        "kind": kind, "text": text, "chars": len(text),
        "ok": bool(is_wav), "status": status,
        "gen_seconds": round(gen, 3),
        "audio_seconds": round(audio_seconds, 3) if audio_seconds else None,
        "rtf": round(real_time_factor(gen, audio_seconds), 4) if audio_seconds else None,
        "vram_peak_delta_mib": peak_delta(baseline, sampler.samples) if sampler.available else None,
        "oom": looks_like_oom(status or 0, body_text),
        "error": None if is_wav else (body_text or f"HTTP {status}"),
    }


def aggregate(results) -> dict:
    """Per-kind (short/long) and overall roll-up."""
    out = {}
    for kind in ("short", "long", "all"):
        rows = results if kind == "all" else [r for r in results if r["kind"] == kind]
        ok = [r for r in rows if r["ok"]]
        out[kind] = {
            "requests": len(rows),
            "ok": len(ok),
            "failed": len(rows) - len(ok),
            "oom": sum(1 for r in rows if r["oom"]),
            "gen_seconds": summarize([r["gen_seconds"] for r in ok]),
            "rtf": summarize([r["rtf"] for r in ok if r["rtf"] is not None]),
            "vram_peak_delta_mib": summarize(
                [r["vram_peak_delta_mib"] for r in ok if r["vram_peak_delta_mib"] is not None]
            ),
        }
    return out


def _fmt(x):
    return "-" if x is None else (f"{x:.2f}" if isinstance(x, float) else str(x))


def print_report(report: dict):
    mode = report["mode"]
    print(f"\n=== GPT-SoVITS benchmark: {mode} ===")
    agg = report["aggregate"]
    print(f"{'group':6}  {'ok/req':>7}  {'oom':>3}  {'gen med(s)':>10}  "
          f"{'rtf med':>8}  {'vram peak(MiB)':>14}")
    for kind in ("short", "long", "all"):
        a = agg[kind]
        print(f"{kind:6}  {str(a['ok'])+'/'+str(a['requests']):>7}  {a['oom']:>3}  "
              f"{_fmt(a['gen_seconds']['median']):>10}  {_fmt(a['rtf']['median']):>8}  "
              f"{_fmt(a['vram_peak_delta_mib']['max']):>14}")
    if report.get("warmup"):
        w = report["warmup"]
        print(f"\nwarmup (cold start): {_fmt(w['gen_seconds'])} s, ok={w['ok']}")
    print("\nNote: rtf < 1.0 is faster than real time. This is a measurement, "
          "not a readiness claim.\n")


def print_compare(reports):
    print("\n=== comparison ===")
    print(f"{'mode':16}  {'short rtf':>9}  {'long rtf':>9}  {'long gen(s)':>11}  "
          f"{'vram peak':>9}  {'oom':>3}")
    for rep in reports:
        a = rep["aggregate"]
        print(f"{rep['mode']:16}  {_fmt(a['short']['rtf']['median']):>9}  "
              f"{_fmt(a['long']['rtf']['median']):>9}  "
              f"{_fmt(a['long']['gen_seconds']['median']):>11}  "
              f"{_fmt(a['all']['vram_peak_delta_mib']['max']):>9}  "
              f"{a['all']['oom']:>3}")
    print()


def run(args) -> dict:
    url = args.api_url.rstrip("/") + args.endpoint
    if args.request_json:
        template = json.loads(Path(args.request_json).read_text(encoding="utf-8"))
    else:
        if not args.ref_audio:
            raise BenchmarkError("provide --ref-audio (and --prompt-text) or --request-json")
        template = default_template(args.ref_audio, args.prompt_text or "", args.lang)

    sampler = GpuSampler(index=args.gpu_index, interval=args.sample_interval,
                         enabled=not args.no_gpu_sampling)
    baseline = read_gpu_memory(args.gpu_index) or 0

    warmup = None
    if not args.no_warmup:
        w = run_one(url, template, SHORT_SENTENCES[0], "short", args.timeout, sampler, baseline)
        warmup = {"gen_seconds": w["gen_seconds"], "ok": w["ok"], "error": w["error"]}

    sentences = ([(s, "short") for s in SHORT_SENTENCES]
                 + [(s, "long") for s in LONG_SENTENCES])
    results = []
    for text, kind in sentences:
        for _ in range(args.repeat):
            results.append(run_one(url, template, text, kind, args.timeout, sampler, baseline))

    report = {
        "mode": args.mode,
        "api_url": url,
        "baseline_vram_mib": baseline,
        "gpu_sampled": sampler.available,
        "warmup": warmup,
        "results": results,
        "aggregate": aggregate(results),
    }
    return report


def main(argv=None):
    p = argparse.ArgumentParser(description="Benchmark GPT-SoVITS inference (client).")
    p.add_argument("--compare", nargs="+", help="result JSON files to compare, then exit")
    p.add_argument("--mode", help="label for this run, e.g. gpu-fp16 or cpu")
    p.add_argument("--api-url", default="http://127.0.0.1:9880")
    p.add_argument("--endpoint", default="/tts")
    p.add_argument("--ref-audio", help="reference WAV path the API can read")
    p.add_argument("--prompt-text", help="exact transcript of the reference clip")
    p.add_argument("--lang", default="en")
    p.add_argument("--request-json", help="full request-body template (with {TEXT}) overriding the defaults")
    p.add_argument("--timeout", type=float, default=180.0)
    p.add_argument("--gpu-index", type=int, default=0)
    p.add_argument("--sample-interval", type=float, default=0.1)
    p.add_argument("--repeat", type=int, default=1, help="repeats per sentence")
    p.add_argument("--no-gpu-sampling", action="store_true", help="for CPU runs")
    p.add_argument("--no-warmup", action="store_true")
    p.add_argument("--out", help="write the full report JSON here")
    args = p.parse_args(argv)

    if args.compare:
        reports = [json.loads(Path(f).read_text(encoding="utf-8")) for f in args.compare]
        print_compare(reports)
        return 0

    if not args.mode:
        p.error("--mode is required (e.g. --mode gpu-fp16)")
    report = run(args)
    if args.out:
        Path(args.out).write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"wrote {args.out}")
    print_report(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
