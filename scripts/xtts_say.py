#!/usr/bin/env python
"""Local voice tool (XTTS, accent-faithful): type a script, get YOUR voice.

Usage:
    python xtts_say.py script.txt output.wav [reference.wav]
"""
import os, sys, glob, time
os.environ["COQUI_TOS_AGREED"] = "1"

DEFAULT_REF = r"D:/voice-tool/refs"


def main():
    script_path = sys.argv[1]
    out_path = sys.argv[2]
    ref = sys.argv[3] if len(sys.argv) > 3 else DEFAULT_REF
    with open(script_path, "r", encoding="utf-8") as f:
        text = f.read().strip()

    # ref can be a single wav or a folder of wavs (XTTS blends them all)
    if os.path.isdir(ref):
        speaker = sorted(glob.glob(os.path.join(ref, "*.wav")))
    else:
        speaker = ref
    nref = len(speaker) if isinstance(speaker, list) else 1

    from TTS.api import TTS
    t0 = time.time()
    tts = TTS("tts_models/multilingual/multi-dataset/xtts_v2").to("cpu")
    print(f"model loaded {time.time()-t0:.0f}s  refs={nref}", flush=True)
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    tts.tts_to_file(text=text, speaker_wav=speaker, language="en",
                    file_path=out_path, split_sentences=True)
    print(f"=== DONE -> {out_path}  ({time.time()-t0:.0f}s) ===", flush=True)


if __name__ == "__main__":
    main()
