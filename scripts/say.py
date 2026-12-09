#!/usr/bin/env python
"""Local voice tool: type a script, get it spoken in YOUR cloned voice. Free, unlimited.

Usage:
    python say.py script.txt output.wav [reference.wav]

- script.txt     : the text to speak (any length; auto-split into chunks)
- output.wav     : where to save the result
- reference.wav  : a clean ~10-40s sample of your voice to clone
                   (defaults to the sample we built)
"""
import sys, os, re, time

DEFAULT_REF = r"C:/Users/sanel/Downloads/Social Agent FINAL/voice sample for cloning.wav"


def split_sentences(text, max_len=280):
    text = re.sub(r"\s+", " ", text.strip())
    # break into sentences, then pack into chunks under max_len
    parts = re.split(r"(?<=[.!?])\s+", text)
    chunks, cur = [], ""
    for p in parts:
        if not p:
            continue
        if len(cur) + len(p) + 1 <= max_len:
            cur = (cur + " " + p).strip()
        else:
            if cur:
                chunks.append(cur)
            # if a single sentence is too long, hard-split on commas
            if len(p) > max_len:
                for seg in re.split(r"(?<=,)\s+", p):
                    if len(seg) > max_len:
                        for i in range(0, len(seg), max_len):
                            chunks.append(seg[i:i+max_len])
                    else:
                        chunks.append(seg)
                cur = ""
            else:
                cur = p
    if cur:
        chunks.append(cur)
    return chunks


def main():
    script_path = sys.argv[1]
    out_path = sys.argv[2]
    ref = sys.argv[3] if len(sys.argv) > 3 else DEFAULT_REF

    with open(script_path, "r", encoding="utf-8") as f:
        text = f.read()
    chunks = split_sentences(text)
    print(f"ref voice : {ref}", flush=True)
    print(f"chunks    : {len(chunks)}", flush=True)

    import torch, torchaudio
    from chatterbox.tts import ChatterboxTTS

    dev = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"device    : {dev}", flush=True)
    t0 = time.time()
    model = ChatterboxTTS.from_pretrained(device=dev)
    print(f"model loaded in {time.time()-t0:.0f}s", flush=True)

    sr = model.sr
    gap = torch.zeros(1, int(sr * 0.35))  # 0.35s pause between chunks
    pieces = []
    for i, c in enumerate(chunks, 1):
        tc = time.time()
        wav = model.generate(c, audio_prompt_path=ref)
        if wav.dim() == 1:
            wav = wav.unsqueeze(0)
        pieces.append(wav)
        if i < len(chunks):
            pieces.append(gap)
        print(f"[{i}/{len(chunks)}] {time.time()-tc:.0f}s  \"{c[:50]}...\"", flush=True)

    full = torch.cat(pieces, dim=1)
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    torchaudio.save(out_path, full, sr)
    dur = full.shape[1] / sr
    print(f"=== DONE: {dur:.1f}s audio -> {out_path} ({time.time()-t0:.0f}s total) ===", flush=True)


if __name__ == "__main__":
    main()
