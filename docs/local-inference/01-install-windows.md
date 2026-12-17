# Phase 0 - Install GPT-SoVITS on Windows (RTX 2050, 4 GB)

Goal of this phase: get GPT-SoVITS v2 running on your PC and prove it can
produce **one** zero-shot clip from a short reference recording. This is a
manual, one-time setup you run on your machine - nothing here touches the
cloud backend or the F5-TTS Colab path. When it works, report back the few
facts at the bottom; those feed the Phase 1 benchmark.

> We are not claiming anything about speed or stability yet. Phase 0 only
> answers "does it install and synthesize at all on this card?"

## 0. Prerequisites

- Windows 11 (you have this).
- NVIDIA RTX 2050, 4 GB VRAM (you have this). It is an Ampere card (sm_86),
  well supported by the packaged CUDA build.
- A recent **NVIDIA driver**. Check it opens: run `nvidia-smi` in PowerShell;
  you should see the GPU and a CUDA version. If that command is missing,
  install/update the GeForce driver first.
- About **10-15 GB free disk** (the integrated package plus models is large).
- [7-Zip](https://www.7-zip.org/) to extract the `.7z` package.

## 1. Download the integrated package (recommended path)

The official project ships a prebuilt Windows package with an embedded Python,
a compatible PyTorch/CUDA build, and the models - so you avoid dependency and
TorchCodec problems. **Get the current link from the official README** (it
changes with releases), then download the latest **v2** integrated package:

- Official repo + README: <https://github.com/RVC-Boss/GPT-SoVITS>
- The README's Windows section links the integrated 7z (historically the
  `lj1995/GPT-SoVITS-windows-package` repo on Hugging Face). Prefer whatever the
  current README points to over any link pasted elsewhere.

Extract the `.7z` to a short path with **no spaces**, e.g. `C:\gpt-sovits\`
(deep or spaced paths can break the embedded Python).

> If the README only offers a newer line (v2Pro / v4), v2 or v2Pro is the right
> target for 4 GB - avoid v4 for now (heavier, no streaming). We confirm the
> exact version works in Phase 1.

## 2. Launch the WebUI

In the extracted folder, double-click **`go-webui.bat`** (this launches the v2
UI; `go-webui-v1.bat` is the older line - do not use it). A console window opens
and a browser tab appears. Leave the console open; closing it stops the server.

If it fails to start, read the console: a `CUDA` / driver error means update the
NVIDIA driver (step 0); a missing-file error usually means the extract path had
spaces or was incomplete.

## 3. Confirm the base (pretrained) models are present

The integrated package normally bundles the v2 pretrained models under
`GPT_SoVITS\pretrained_models\` (the `gsv-v2final-pretrained` set, plus the
Chinese-RoBERTa BERT and the HuBERT feature extractor). If the inference UI
later complains a model is missing, download the v2 pretrained set from the
link in the official README into `GPT_SoVITS\pretrained_models\`.

We use these **base** models for zero-shot. Your own **fine-tuned** GPT and
SoVITS weights (trained later on Kaggle/Colab and stored in B2) are a Phase 4
add-on; you do not need them to finish Phase 0.

## 4. Prepare a reference clip (your voice)

Zero-shot cloning copies the voice from a short reference. Prepare one:

- **3 to 10 seconds**, clean, single speaker, quiet room, no music.
- **Mono, 24 kHz, WAV** (match the training format the app already uses). You can
  reuse a clean slice of the passage you recorded in the booth.
- Write down the **exact transcript** of what is said in the clip - GPT-SoVITS
  asks for the reference text, and an accurate transcript improves the result.

Keep this clip on your PC only. Do not commit it; `samples/` and `*.wav` are
gitignored for a reason (it is personal voice data).

## 5. Do one zero-shot synthesis

In the WebUI, open the **inference** page (the v2 inference WebUI; the launcher
may also expose `go-webui.bat` -> "1-GPT-SoVITS-TTS" -> inference, or a separate
`go-webui-v2.bat`). Then:

1. Load the **base/pretrained** GPT model and SoVITS model (the defaults).
2. Set your **reference audio** (the clip from step 4) and paste its
   **reference text**.
3. Make sure **half precision (`is_half` / FP16)** is **on** - this roughly
   halves VRAM and is important on 4 GB.
4. Enter a short target sentence (say 6-12 words) and synthesize.
5. Listen. It will sound like a zero-shot clone: the timbre should resemble you;
   a non-US accent will only come out fully once you fine-tune (expected, per the
   voice-cloning notes).

If you get a **CUDA out-of-memory** error: confirm FP16 is on, use a shorter
sentence, close other GPU apps (browsers, games). If it still OOMs, note that -
Phase 1 will decide whether to move BERT/feature-extraction to CPU or run CPU-only.

## 6. Report back (this unblocks Phase 1)

Tell me:

1. **Which package/version** you installed (e.g. "v2 integrated, release date / name").
2. **Did step 5 synthesize?** (yes / no; if no, the exact console error).
3. **Roughly how long** the 6-12 word sentence took (eyeball seconds).
4. **Did FP16 on the GPU work, or did it OOM / fall back to CPU?**
5. The `nvidia-smi` CUDA version line.

With that, I will write `local_service/benchmark.py` (Phase 1) so you can
measure CPU vs GPU FP16 properly - short and long sentences, VRAM, time, and OOM
behaviour - before we build the service around the winning mode.

## Sources

- GPT-SoVITS (official): <https://github.com/RVC-Boss/GPT-SoVITS>
- Windows integrated package (historical host): <https://huggingface.co/lj1995/GPT-SoVITS-windows-package>
