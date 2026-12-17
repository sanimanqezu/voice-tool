# Phase 3 - Benchmark SadTalker on the RTX 2050, and the combined voice+avatar workflow

Goal: measure what SadTalker actually does on your 4 GB card, and prove that
GPT-SoVITS and SadTalker can share the one GPU **without running at the same
time**. These numbers decide the real engine's default mode and confirm the
shared-GPU design is safe. Do `05-install-sadtalker-windows.md` first.

> Why this matters: the whole avatar design rests on one rule - **GPT-SoVITS and
> SadTalker never do GPU inference simultaneously** on 4 GB. The local worker
> enforces this with a single process-wide lock and explicit model load/unload
> (`local_service/gpu.py`). This phase checks the real memory behaviour that
> rule depends on.

## Part A - SadTalker alone

Run each mode once with the same portrait and the same short WAV (a few seconds).
In a second PowerShell window, watch VRAM live so you can read the peak:

```powershell
# window 2 - refresh VRAM twice a second
while ($true) { nvidia-smi --query-gpu=memory.used,memory.total --format=csv,noheader; Start-Sleep -Milliseconds 500 }
```

Time each run with `Measure-Command`:

```powershell
# window 1
$env:PYTORCH_CUDA_ALLOC_CONF = "max_split_size_mb:128"
Measure-Command { python inference.py --driven_audio C:\path\voice.wav --source_image C:\path\face.jpg --result_dir .\r256 --size 256 --preprocess crop --still }
```

Record, for each of these modes (stop at the first that OOMs - no need to go
heavier):

| Mode | Command delta from above | Fits? | Seconds | Peak VRAM |
|------|--------------------------|-------|---------|-----------|
| 256, no enhancer, still | (as above) | | | |
| 256, no enhancer, motion | drop `--still` | | | |
| 256 + gfpgan enhancer | add `--enhancer gfpgan` | | | |
| 512, no enhancer | `--size 512` | | | |
| CPU-only (256) | add `--cpu` | n/a | | n/a |

The **lightest mode that fits with headroom** becomes the engine default. On
4 GB the realistic winner is row 1 or 2; if even row 1 OOMs, CPU-only (last row)
is the fallback and we size timeouts around it.

## Part B - The combined GPT-SoVITS + SadTalker workflow

This proves the end-to-end studio flow on one GPU: make speech, then make video,
**one after the other**, each freeing VRAM before the next loads.

Do it by hand first, watching window 2 the whole time:

1. **Voice step.** In the GPT-SoVITS WebUI, synthesize a short line to a WAV.
   Watch VRAM rise while it loads + runs.
2. **Unload.** Close the GPT-SoVITS inference tab / stop its server so its VRAM
   is released. Confirm in window 2 that `memory.used` drops back near idle.
   **Do not skip this** - it is the real-world version of what the worker's
   `ModelManager.release()` does in code.
3. **Avatar step.** Run the SadTalker command from Part A on that WAV + your
   portrait. Watch VRAM rise again.

Record:
- Peak VRAM during step 1 (voice) and step 3 (avatar), separately.
- Whether step 3 succeeds **after** step 2 (it should).
- What happens if you **skip** step 2 and launch SadTalker while GPT-SoVITS still
  holds VRAM (expected: OOM or a near-miss - this is exactly why the lock and the
  load/unload exist; note which you see).

That contrast - works sequentially, fails or nearly fails concurrently - is the
evidence the shared-lock design is correct. In production the worker never runs
them concurrently; this manual test just confirms the hardware reason.

## Part C - Report these five facts

1. The Part A table, filled in (which modes fit, their seconds and peak VRAM).
2. The chosen default mode (lightest that fits with headroom), or "CPU fallback".
3. Part B: peak VRAM for voice vs avatar, and that sequential worked.
4. Part B: what happened when you ran them concurrently (OOM / near-miss).
5. `nvidia-smi` CUDA version + `python -c "import torch; print(torch.cuda.is_available())"`.

With these I will:
- Replace `NotReadyAvatarEngine` in `local_service/avatar_engine.py` with a real
  SadTalker wrapper hard-set to the chosen mode.
- Confirm the GPT-SoVITS wrapper and the SadTalker wrapper both go through the
  one `ModelManager`/`GPU_LOCK`, loading on demand and unloading before the other
  runs (the behaviour you just verified by hand).
- Set the worker's job timeouts from the measured seconds (with margin).
