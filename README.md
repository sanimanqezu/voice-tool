# voice-tool

A local, free toolkit for cloning **my own voice** (South African accent) so I can type a
script and have it spoken back in my voice, for short-form marketing videos for
**ProtoGen Social Agent**.

> **Status:** research / prototype. Zero-shot cloning of a South African accent with free
> models has NOT worked well yet (see [`docs/CONVERSATION_AND_PLAN.md`](docs/CONVERSATION_AND_PLAN.md)).
> The planned path forward is **Option B: fine-tune a model on my own voice**, fed by a
> purpose-built **recording frontend** (read-on-screen teleprompter) that captures clean,
> transcript-aligned audio.

## The goal in one line

Type text, hear it in my real voice and accent, and drop that audio into a founder
talking-head promo video.

## What's here

```
voice-tool/
├─ scripts/                  # the experiments run so far
│  ├─ f5_test.py             # F5-TTS zero-shot clone test (strongest free model tried)
│  ├─ xtts_test.py           # XTTS v2 (coqui-tts) accent test, single or blended refs
│  ├─ xtts_say.py            # XTTS full-script generator
│  ├─ say.py                 # Chatterbox full-script generator (American accent problem)
│  └─ test_voice.py          # Chatterbox tunable accent test
├─ docs/
│  └─ CONVERSATION_AND_PLAN.md   # full history, findings, root cause, and the roadmap
├─ requirements-f5.txt       # frozen deps for the F5-TTS environment
├─ requirements-xtts.txt     # frozen deps for the XTTS environment
├─ requirements-chatterbox.txt
├─ restaurant_script.txt     # sample ad script
└─ samples/                  # my voice references (GITIGNORED - private, local only)
```

> `samples/`, all `*.wav`/`*.mp3`, the venvs and model weights are **gitignored**. They stay
> on disk but are never published. Do not commit real voice recordings.

## Environments

Each engine has its own Python 3.11 virtual environment (not committed). Recreate with:

```bash
python -m venv f5-venv
f5-venv/Scripts/python -m pip install -r requirements-f5.txt      # F5-TTS

python -m venv xtts-venv
xtts-venv/Scripts/python -m pip install -r requirements-xtts.txt  # XTTS v2
```

All runs so far are **CPU only** (torch 2.6.0+cpu on Windows). A CUDA GPU is strongly
recommended for the fine-tuning step.

## Quick runs (zero-shot, current state)

```bash
# F5-TTS: clone from a short clean reference + its exact transcript
f5-venv/Scripts/python scripts/f5_test.py <ref.wav> <out.wav> "text to speak"

# XTTS: clone from a single wav OR a folder of wavs (blended)
xtts-venv/Scripts/python scripts/xtts_test.py <ref_or_folder> <out.wav>
```

## Where this is going (Option B)

1. **Recording frontend** - a teleprompter web app: show sentences on screen, record me
   reading them, save each clip paired with its exact text. This builds a clean, aligned
   dataset of my voice.
2. **Dataset prep** - segment, resample to mono 24 kHz, pair audio + transcript.
3. **Fine-tune** a TTS model (XTTS or F5-TTS) on *my* voice specifically (GPU recommended).
4. **Inference** - type text, get my cloned voice.
5. **Video pipeline** - feed the audio into the founder talking-head promo build.

See [`docs/CONVERSATION_AND_PLAN.md`](docs/CONVERSATION_AND_PLAN.md) for the full reasoning,
everything already tried, the licensing caveats, and a detailed build plan.

## Important caveats

- **No tool clones a voice at 100%.** The only true 100% is my own recording.
- **No free model is trained on South African English**, which is why zero-shot clones drift
  toward an American/neutral accent. Fine-tuning on my own voice is the fix.
- **Licensing:** XTTS and F5-TTS model weights are **non-commercial**. For a commercial ad,
  either use my real recording, fine-tune a commercially-licensed base, or use a paid engine
  with a commercial licence. Chatterbox is commercially licensed but had the accent problem.
