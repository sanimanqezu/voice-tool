#!/usr/bin/env python
"""XTTS accent test: short line, your voice, accent-faithful."""
import os, sys, glob, time
os.environ["COQUI_TOS_AGREED"] = "1"

REF = sys.argv[1] if len(sys.argv) > 1 else r"D:/voice-tool/refs"
OUT = sys.argv[2] if len(sys.argv) > 2 else r"C:/Users/sanel/Downloads/Social Agent FINAL/accent test XTTS.wav"
TEXT = ("You run a restaurant, not a marketing team. "
        "And, well, an empty feed can mean empty tables.")

# REF can be a single wav or a folder of wavs (XTTS blends them all)
if os.path.isdir(REF):
    speaker = sorted(glob.glob(os.path.join(REF, "*.wav")))
else:
    speaker = REF
nref = len(speaker) if isinstance(speaker, list) else 1

from TTS.api import TTS
t0 = time.time()
tts = TTS("tts_models/multilingual/multi-dataset/xtts_v2").to("cpu")
print(f"model loaded {time.time()-t0:.0f}s  refs={nref}", flush=True)
tts.tts_to_file(text=TEXT, speaker_wav=speaker, language="en", file_path=OUT)
print(f"DONE -> {OUT}  ({time.time()-t0:.0f}s)", flush=True)
