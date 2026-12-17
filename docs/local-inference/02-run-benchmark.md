# Phase 1 - Benchmark GPT-SoVITS on your RTX 2050

This measures whether GPU FP16 inference is practical on 4 GB, and how CPU
compares, using `local_service/benchmark.py`. The benchmark is a **client**: you
start the GPT-SoVITS API, it sends text and times the response, reads the
returned WAV for its length, and samples GPU memory with `nvidia-smi`. It is
stdlib-only - run it with any Python 3.9+ (no installs).

> This phase only measures. We do not call any mode "production ready" here; the
> numbers from this run decide what Phase 2 builds and are reported honestly.

## Prerequisites

- Phase 0 done: GPT-SoVITS v2 installed and one zero-shot synthesis confirmed.
- Your reference clip (3-10s, mono/24 kHz WAV) and its exact transcript.
- Know the full path to the reference WAV, e.g. `C:\gpt-sovits\ref\reference.wav`.

## 1. Start the GPT-SoVITS API (GPU FP16)

GPT-SoVITS ships an HTTP API, `api_v2.py`, that the benchmark talks to. In the
integrated package, run it with the **embedded** Python (`runtime\python.exe`)
from the package root:

```bat
runtime\python.exe api_v2.py -a 127.0.0.1 -p 9880 -c GPT_SoVITS\configs\tts_infer.yaml
```

Set the device and precision in `GPT_SoVITS\configs\tts_infer.yaml` **before**
launching:

```yaml
device: cuda
is_half: true      # FP16 - important on 4 GB
```

Leave this console open. (The exact flag names can differ between GPT-SoVITS
versions; if `api_v2.py` rejects an argument, run `runtime\python.exe api_v2.py -h`
and adjust. If your build uses the older `api.py`, that works too - just point
`--endpoint` accordingly.)

## 2. Run the GPU benchmark

In a second terminal, from the repo root:

```bat
python local_service\benchmark.py --mode gpu-fp16 ^
  --api-url http://127.0.0.1:9880 --endpoint /tts ^
  --ref-audio C:\gpt-sovits\ref\reference.wav ^
  --prompt-text "the exact words spoken in your reference clip" ^
  --lang en --out gpu.json
```

It runs a cold-start warm-up, then five short sentences and two long paragraphs,
printing a table and writing `gpu.json`.

If your API needs a request body different from the default (version
differences), write a template file and pass `--request-json`. Put `{TEXT}`
where the target text goes:

```json
{
  "text": "{TEXT}",
  "text_lang": "en",
  "ref_audio_path": "C:/gpt-sovits/ref/reference.wav",
  "prompt_text": "the exact words spoken in your reference clip",
  "prompt_lang": "en",
  "text_split_method": "cut5",
  "media_type": "wav",
  "streaming_mode": false
}
```

```bat
python local_service\benchmark.py --mode gpu-fp16 --request-json my_request.json --out gpu.json
```

## 3. Run the CPU benchmark

Stop the API (Ctrl+C), set `device: cpu` and `is_half: false` in the yaml,
relaunch `api_v2.py`, then:

```bat
python local_service\benchmark.py --mode cpu --no-gpu-sampling ^
  --ref-audio C:\gpt-sovits\ref\reference.wav ^
  --prompt-text "the exact words spoken in your reference clip" ^
  --lang en --out cpu.json
```

`--no-gpu-sampling` skips `nvidia-smi` (CPU run).

## 4. Compare

```bat
python local_service\benchmark.py --compare gpu.json cpu.json
```

## How to read it

- **rtf (real-time factor) = generation time / audio length.** Below 1.0 means
  faster than real time. On a 4090 it is around 0.01; CPU is often above 1.0.
- **vram peak (MiB)** is how far GPU memory rose above idle during a request.
  Your card has ~4096 MiB total; if the peak approaches that, long inputs are at
  risk.
- **oom** counts out-of-memory failures. Any OOM on the GPU run is the key
  finding - it tells us to move BERT/feature-extraction to CPU, cap input
  length, or run CPU-only.
- **warmup (cold start)** is the first-call cost after the model loads; later
  calls are the warm numbers.

## What to report back

Send me `gpu.json` and `cpu.json` (or just the printed tables), plus:

1. Did the **GPU FP16** run finish all 7 sentences, or OOM on the long ones?
2. The **peak VRAM** on the GPU run vs the ~4 GB ceiling.
3. **Short-sentence rtf** on GPU vs CPU (the everyday case).
4. Anything unstable (crashes, the API dying, the console errors).

From those numbers we pick the mode Phase 2 builds the service around - and only
then do we talk about whether it is good enough to rely on.
