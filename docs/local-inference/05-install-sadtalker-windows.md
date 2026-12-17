# Phase 2 - Install SadTalker on Windows (RTX 2050, 4 GB)

Goal of this phase: get **SadTalker** running on your PC and prove it can turn
**one** portrait photo + **one** short WAV into a talking-head MP4. Like the
GPT-SoVITS setup, this is a manual, one-time install you run on your machine.
Nothing here touches the cloud backend or the voice path. When it works, run the
benchmark in `06-benchmark-sadtalker.md` and report the numbers; those decide
whether we flip the avatar engine from the honest "unavailable" stub to the real
SadTalker wrapper.

> We are **not** claiming SadTalker works on 4 GB until you have benchmarked it
> on this card. Public reports of success are mostly on 6-8 GB cards (RTX 3060
> is the comfortable target). 4 GB is plausible **only** in 256px mode with the
> face enhancer off. This phase finds out; it does not assume.

## License note (read before any commercial use)

SadTalker's own code is Apache-2.0 (the earlier non-commercial clause was
removed). But it bundles third-party pieces - a pinned Wav2Lip commit, GFPGAN,
the 3DMM/BFM model, and the pretrained checkpoints - whose commercial-use terms
are **not all resolved** (see OpenTalker/SadTalker issues #583 and #1056). For
**personal use of your own face and your own voice**, this is fine. Do **not**
distribute or sell anything built on it until each bundled dependency's license
is checked. This repo treats avatar output as private, same as your voice clips.

## 0. Prerequisites

- Windows 11 (you have this).
- NVIDIA RTX 2050, 4 GB VRAM. Ampere (sm_86), supported by current CUDA wheels.
- A recent **NVIDIA driver**. Confirm `nvidia-smi` prints the GPU and a CUDA
  version in PowerShell. If it is missing, update the GeForce driver first.
- **Git** and **Miniconda** (or the Python 3.10 you used for GPT-SoVITS). A fresh
  conda env is cleanest because SadTalker pins older libraries.
- **ffmpeg** on PATH (SadTalker shells out to it). Check: `ffmpeg -version`.
  If missing: `winget install Gyan.FFmpeg`, then reopen PowerShell.
- About **8-10 GB free disk** (checkpoints + enhancer weights are large).

## 1. Clone the repo

Use a short path with no spaces, next to your GPT-SoVITS folder:

```powershell
cd C:\
git clone https://github.com/OpenTalker/SadTalker.git C:\sadtalker
cd C:\sadtalker
```

Official repo + README: <https://github.com/OpenTalker/SadTalker>. Prefer
whatever the current README says over any link pasted elsewhere.

## 2. Create an isolated environment

Keep this separate from the GPT-SoVITS embedded Python - they pin different
library versions and must not share a site-packages.

```powershell
conda create -n sadtalker python=3.10 -y
conda activate sadtalker
```

## 3. Install PyTorch with CUDA (not the CPU default)

Windows PyPI `torch` is CPU-only by default. Install a CUDA build explicitly.
Use the CUDA line the SadTalker README currently recommends; a known-good
combination for Ampere is:

```powershell
pip install torch==2.0.1 torchvision==0.15.2 torchaudio==2.0.2 --index-url https://download.pytorch.org/whl/cu118
```

Then the rest:

```powershell
pip install -r requirements.txt
```

Verify CUDA is visible to Torch before going further:

```powershell
python -c "import torch; print(torch.__version__, torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'no gpu')"
```

You want `True` and your RTX 2050 named. If it prints `False`, you installed the
CPU wheel - uninstall `torch torchvision torchaudio` and redo step 3.

## 4. Download the checkpoints

SadTalker ships a download script. From the repo root:

```powershell
# Windows: the README provides download links / a .ps1 or .sh script.
# Run the script the README names, OR download the checkpoints/ and gfpgan/
# weights it lists into those folders by hand.
bash scripts/download_models.sh
```

If you have no bash, open `scripts/download_models.sh`, copy each URL, and place
the files into `.\checkpoints\` and `.\gfpgan\weights\` exactly as the script
does. When done you should have (names vary by release):
`checkpoints\mapping_*.pth.tar`, `checkpoints\SadTalker_V0.0.2_256.safetensors`
(and/or the 512 variant), and the GFPGAN/face-detection weights under `gfpgan\`.

## 5. One test render (256px, enhancer OFF - the 4 GB path)

Prepare inputs:

- A clear, **front-facing portrait** (PNG or JPEG), face centered, good light.
- A short **WAV**, a few seconds. Reuse a clip your cloned voice read in the
  booth. Keep both on your PC only - do not commit them.

Set the allocator to reduce fragmentation OOM, then run the smallest mode:

```powershell
$env:PYTORCH_CUDA_ALLOC_CONF = "max_split_size_mb:128"
python inference.py --driven_audio C:\path\to\voice.wav --source_image C:\path\to\face.jpg --result_dir .\results --size 256 --preprocess crop --still
```

Notes on the flags, all chosen for 4 GB:
- `--size 256` - the small model. Do **not** try 512 first.
- **No** `--enhancer gfpgan` - the enhancer is the biggest VRAM cost; leave it
  off until the basic path is proven.
- `--still` - less head motion, a bit lighter and steadier.
- `--preprocess crop` - crops to the face (lighter than `full`).

When it finishes, open the MP4 under `.\results\`. The mouth should track the
audio. Quality in 256/no-enhancer mode is modest - that is expected; we are
proving it runs, not that it is pretty.

## 6. If it runs out of memory

In order:
1. Confirm `PYTORCH_CUDA_ALLOC_CONF` is set in this same shell (step 5).
2. Close other GPU users (browsers with lots of tabs, games, the GPT-SoVITS
   WebUI - it must not hold VRAM at the same time).
3. Use a shorter WAV.
4. If it still OOMs on the GPU, run CPU-only to confirm the install is otherwise
   correct: `python inference.py ... --cpu`. CPU is much slower (minutes), but a
   successful CPU render tells us the pieces work and the only question is VRAM.

Write down exactly where it failed if it does - that decides the fallback.

## 7. Report back (this unblocks the real engine)

Run `06-benchmark-sadtalker.md` and tell me its five numbers. In short:
1. Did step 5 (256px, no enhancer, GPU) produce an MP4? yes / no + any error.
2. Seconds taken, and peak VRAM from `nvidia-smi` during the run.
3. Did 512 or `--enhancer gfpgan` fit, or OOM?
4. CPU-only time for the same inputs (so we know the fallback cost).
5. The `nvidia-smi` CUDA version line and the `torch.cuda.is_available()` result.

With those, I replace the `NotReadyAvatarEngine` stub in
`local_service/avatar_engine.py` with a real SadTalker wrapper tuned to the mode
that actually fits, and wire it into the shared GPU lock alongside GPT-SoVITS.

## Sources

- SadTalker (official): <https://github.com/OpenTalker/SadTalker>
- Commercial-use caveats: issues #583 and #1056 in that repo.
