# Voice Cloning Project — Full Context, History, and Plan

_Last updated: 2026-12-09_

This document captures the whole journey that led to this project, what we tried, why it
did not work, the root cause, and a concrete plan for the application to be built. It is
written so I (or anyone picking this up) can resume without re-deriving everything.

---

## 1. The big picture

I run **ProtoGen Social Agent**, a social-media management product. I am making
**short-form vertical marketing videos** (TikTok / Reels / YouTube Shorts, 9:16, 1080x1920)
in the "founder talking-head + screen demo" style: my face in a corner talking, the app
demo filling the frame, bold word-by-word captions, a sharp 3-second hook.

To scale this, I want to be able to **type a script and have it narrated in my own voice**,
so I can make many videos (including ones targeting specific businesses, e.g. restaurants,
takeaways, bakeries) without re-recording each time.

**The blocker this project exists to solve:** get a voice that genuinely sounds like me, a
**South African accent**, from typed text, for free and locally if possible.

---

## 2. What "done" looks like

- I type an ad script.
- A tool speaks it back in **my voice and my South African accent**, convincingly.
- That audio goes into the video pipeline (background-removed talking head over demo
  footage, captions, music).
- Ideally runs **locally and free**, with no per-generation limits.

---

## 3. Everything we tried (and the result)

| Tool | Type | Cost | Result for my accent | Notes |
|------|------|------|-----------------------|-------|
| **HeyGen** | Cloud avatar + voice | Free tier (ran out of credits) | Usable but limited | 1 custom avatar, ~3 videos/mo, watermark. Credits exhausted. |
| **ElevenLabs** | Cloud voice clone | Cloning needs paid (Starter ~$5-6/mo) | n/a | Free plan does NOT include instant voice cloning, and no commercial licence on free. |
| **Fish Audio** | Cloud voice clone | Free | **Best of the clones** (accent not flagged as wrong) | 500-char/generation limit (split into chunks), 3 voice slots. Main complaint was pacing/pauses, not accent. |
| **Chatterbox** | Local TTS (MIT, commercial OK) | Free | **FAILED** — imposes American accent | Trained mostly on American English; overrides speaker accent. Retuning `cfg_weight`/`exaggeration` did not fix it. |
| **XTTS v2 (coqui-tts)** | Local TTS | Free | **FAILED** — still not South African | Tried single 67s reference, a tight 24s reference, and all 24 clips blended. License is **non-commercial**. |
| **F5-TTS** | Local TTS (strongest free zero-shot) | Free | **FAILED** — still not South African | Clones directly from the reference (should preserve accent better) but still drifted. License is **non-commercial**. |
| **MiniMax** | Cloud voice clone | Free credits | Not tested to conclusion | Stronger multilingual model, worth a try; Chinese platform (privacy consideration). |

### Engine setup notes
- Everything local ran **CPU-only** (torch 2.6.0+cpu on Windows, Python 3.11.9).
- XTTS broke on `transformers==5.x` (`'NoneType' object has no attribute 'get_seq_length'`);
  fixed by pinning `transformers>=4.57,<5` (4.57.6).
- F5-TTS auto-transcription needs `ffmpeg` on PATH; worked around by passing the reference
  transcript explicitly (`ref_text=...`) instead of letting it call Whisper.
- faster-whisper ("base", int8, CPU) was used to transcribe references.

---

## 4. Root cause (the important part)

**No free or open-source TTS model has been trained on South African English.**

- Zero-shot cloners (XTTS, F5-TTS, Chatterbox) are trained overwhelmingly on American and
  general English. When they "clone," they reproduce timbre but snap the **accent** back
  toward what they were trained on. That is why I keep sounding American/Indian/neutral, not
  South African.
- This is **not** a problem of too little reference data from me, and it is **not** fixable
  by feeding the model more famous/celebrity voices. More American voices would make it
  worse. Training a large TTS model from scratch is infeasible (needs many high-end GPUs for
  weeks and a huge dataset).

**The fix that actually targets the cause:** adapt a model to *my* voice specifically by
**fine-tuning on a clean dataset of my own speech**. Fine-tuning teaches the model my exact
voice and accent, instead of relying on a generic pretrained accent.

**The guaranteed 100%:** my own recording. If a video must sound exactly like me, recording
myself is always an option and is the ground truth.

---

## 5. The decision: Option B — fine-tune on my own voice

We chose **Option B**: build an app around collecting my voice and fine-tuning a model on it.

The experience I want:
1. A **frontend that shows text on screen for me to read while it records me** (teleprompter
   style), capturing clean audio aligned to known text.
2. Use that data to **clone / fine-tune**, then type anything and hear it in my voice.

---

## 6. Build plan for the application

### Phase 1 — Recording frontend (teleprompter + dataset builder)
Goal: produce a clean, aligned dataset `(audio clip, exact transcript)` with minimal effort.

- **UI:** show one sentence/prompt at a time, large and centered. Buttons: Record / Stop /
  Re-record / Next. A level meter and a short countdown. Progress ("12 / 150 lines").
- **Script set:** a curated list of 100-200 phonetically varied sentences (cover all common
  English sounds), plus my real ad scripts so the voice matches the use case.
- **Capture:** record via the browser (`MediaRecorder`) or a small local backend. Save each
  clip as **mono WAV, 24 kHz**, named to its line id, with a `metadata.csv`
  (`filename|transcript`) in the format fine-tuners expect (LJSpeech-style).
- **Quality guards:** reject clips that are too quiet/clipped/too short; prompt a re-record.
- **Target volume:** aim for **20-40 minutes** of clean speech total (more is better for
  fine-tuning; even 10-15 min helps).
- **Suggested stack:** simple React/Vite or plain HTML+JS frontend; optional FastAPI/Flask
  backend to save files and serve the next prompt. Keep audio local (private).

### Phase 2 — Dataset prep
- Normalize: trim silence, resample to mono 24 kHz, peak-normalize.
- Validate transcript alignment; keep clips 2-12 s each.
- Produce the trainer's expected layout (e.g. `wavs/` + `metadata.csv`).

### Phase 3 — Fine-tune (GPU strongly recommended)
Two candidate paths:
- **XTTS v2 fine-tune** (coqui-tts / coqui-tts-trainer) on my dataset. Mature recipe,
  speaker-adaptation works well. License is **non-commercial** — fine for personal/testing,
  needs review for commercial ads.
- **F5-TTS fine-tune** on my dataset (F5-TTS repo provides a finetuning path). Also
  **non-commercial** weights.
- **Compute:** CPU is too slow for training in practice. Use a CUDA GPU locally, or a cloud
  GPU (e.g. Colab/RunPod/Lambda) for the fine-tune, then run inference locally.

### Phase 4 — Inference service
- Load the fine-tuned model; expose `text -> wav` (CLI first, then a small API the frontend
  can call).
- Add pacing controls (pauses between sentences), since natural pauses were a past pain point.

### Phase 5 — Video integration
- Hand the generated voice to the existing video build: background-removed talking head over
  demo scenes, word-by-word captions, low-vocal background music, export MP4 1080x1920.

---

## 7. Technical environment (as used so far)

- **OS:** Windows 11, Python **3.11.9**.
- **Torch:** `2.6.0+cpu`, `torchaudio 2.6.0` (Windows PyPI defaults to CPU build).
- **Engines / key pins:**
  - F5-TTS `1.2.0`; transformers `5.24.1` imported OK for inference with explicit `ref_text`.
  - XTTS: `coqui-tts 0.28.0`, **`transformers>=4.57,<5`** (5.x breaks XTTS GPT inference).
  - Chatterbox: `chatterbox-tts` (MIT).
- **Reference audio:** best results need a **short, clean, single-speaker clip with an exact
  transcript**. My raw recordings had pauses, false starts, and some non-English words, which
  hurt zero-shot quality.
- Each engine lives in its own venv; recreate from the `requirements-*.txt` files.

---

## 8. Licensing — read before any commercial use

- **XTTS v2** and **F5-TTS** model weights are **non-commercial**. Using them to generate a
  commercial advert is a licensing risk.
- **Chatterbox** is MIT (commercial OK) but failed on accent.
- **Options for a commercial, accent-correct voice:**
  1. **My own recording** (always safe, always 100% me).
  2. A **commercially-licensed** engine/voice (paid), or a base model with a commercial
     licence that I fine-tune.
  3. Confirm current licence terms before shipping anything that uses these weights.

---

## 9. Privacy

- My voice recordings are **personal data**. They are gitignored here and must not be
  published. Cloud tools (HeyGen, Fish Audio, MiniMax, ElevenLabs) receive my voice when
  used, that is a conscious trade-off, not a default.
- Do not build or use tooling that harvests other real people's voices (celebrities, Siri,
  etc.) to train a cloner. That is the deepfake/impersonation path and is out of scope.

---

## 10. Open questions / next actions

- [ ] Decide final fine-tune target: **XTTS** vs **F5-TTS** (test both on a small dataset).
- [ ] Decide compute: local GPU vs cloud GPU for training.
- [ ] Build Phase 1 recording frontend and generate a 20-40 min dataset.
- [ ] Resolve commercial licensing before using any fine-tuned open weights in a live ad.
- [ ] (Optional) Re-test **MiniMax** and the existing **Fish Audio** clone as a cloud
      fallback while the local fine-tune is built.
- [ ] I will also **record my own voice** and provide it — this is both the fine-tune dataset
      and the guaranteed-100% fallback.

---

## 11. File reference

- `scripts/f5_test.py` — F5-TTS zero-shot test (supply `ref.wav`, `out.wav`, text;
  `F5_REFTEXT` env var or default sets the reference transcript).
- `scripts/xtts_test.py` — XTTS test; `ref` arg can be a single wav or a **folder** of wavs
  (blended). Defaults to `D:/voice-tool/refs`.
- `scripts/xtts_say.py` — XTTS full-script generator (reads a script file).
- `scripts/say.py` — Chatterbox full-script generator (chunked, concatenated).
- `scripts/test_voice.py` — Chatterbox accent test with tunable `cfg_weight`/`exaggeration`.
- `restaurant_script.txt` — sample ad script.
- `samples/` — my voice references (**private, gitignored**).
