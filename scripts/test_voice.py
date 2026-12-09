#!/usr/bin/env python
"""Quick accent test: generate a short line with tunable settings."""
import sys, time, torch, torchaudio
from chatterbox.tts import ChatterboxTTS

REF = r"C:/Users/sanel/Downloads/Social Agent FINAL/voice sample for cloning.wav"
OUT = r"C:/Users/sanel/Downloads/Social Agent FINAL/accent test.wav"
TEXT = ("You run a restaurant, not a marketing team. "
        "And, well, an empty feed can mean empty tables.")

cfg = float(sys.argv[1]) if len(sys.argv) > 1 else 0.3
exg = float(sys.argv[2]) if len(sys.argv) > 2 else 0.5

t0 = time.time()
m = ChatterboxTTS.from_pretrained(device="cpu")
print(f"model loaded {time.time()-t0:.0f}s  cfg={cfg} exaggeration={exg}", flush=True)
wav = m.generate(TEXT, audio_prompt_path=REF, cfg_weight=cfg, exaggeration=exg)
if wav.dim() == 1:
    wav = wav.unsqueeze(0)
torchaudio.save(OUT, wav, m.sr)
print(f"DONE -> {OUT}  ({time.time()-t0:.0f}s)", flush=True)
