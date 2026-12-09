import os, sys, time

REF = sys.argv[1] if len(sys.argv) > 1 else r"D:/voice-tool/f5_ref.wav"
OUT = sys.argv[2] if len(sys.argv) > 2 else r"C:/Users/sanel/Downloads/Social Agent FINAL/accent test F5.wav"
GEN = sys.argv[3] if len(sys.argv) > 3 else (
    "You run a restaurant, not a marketing team. "
    "And, well, an empty feed can mean empty tables."
)
REFTEXT = os.environ.get("F5_REFTEXT", "social agent generates posts for you and schedule them.")

from f5_tts.api import F5TTS

t0 = time.time()
f5 = F5TTS()  # default F5TTS_v1_Base
print(f"model loaded {time.time()-t0:.0f}s  ref={os.path.basename(REF)}", flush=True)
# ref_text="" -> auto-transcribe the reference with whisper
wav, sr, spec = f5.infer(
    ref_file=REF,
    ref_text=REFTEXT,
    gen_text=GEN,
    file_wave=OUT,
)
print(f"DONE -> {OUT}  ({time.time()-t0:.0f}s)", flush=True)
