// Upload flow: decode an audio file the user picked, resample to 24 kHz, cut it
// into training segments, and build an upload-ready descriptor per segment. The
// decode/resample steps use browser audio APIs (not Node-testable); the shape
// here is consumed by the review UI in datasets.js.
import { TRAINING_RATE, encodeWav, resampleTo24k } from './wav.js';
import { DEFAULT_SEGMENT_CONFIG, findSegments, computeQuality } from './segment.js';
import { newIdempotencyKey } from './dataset-api.js';

export class DecodeError extends Error {}

/**
 * Decode a File/Blob into mono Float32 samples. Rejects with DecodeError when
 * the browser cannot decode the file (wrong/corrupt format).
 */
export async function decodeFile(file) {
  const AC = window.AudioContext || window.webkitAudioContext;
  if (!AC) throw new DecodeError('This browser cannot decode audio.');
  const ctx = new AC();
  try {
    const bytes = await file.arrayBuffer();
    let audioBuf;
    try {
      audioBuf = await ctx.decodeAudioData(bytes);
    } catch (_) {
      throw new DecodeError('Could not read that audio file. Try a WAV, MP3, or M4A.');
    }
    return { samples: new Float32Array(audioBuf.getChannelData(0)), sampleRate: audioBuf.sampleRate };
  } finally {
    if (ctx.close) ctx.close().catch(() => {});
  }
}

/**
 * Turn decoded samples into upload-ready segments. Returns descriptors with a
 * stable per-segment idempotency key (shared base + index), so re-saving after
 * a failure reuses keys and the backend dedups instead of duplicating.
 */
export async function buildSegments(samples, sampleRate, config = DEFAULT_SEGMENT_CONFIG) {
  const at24k = await resampleTo24k(samples, sampleRate);
  const ranges = findSegments(at24k, TRAINING_RATE, config);
  const base = newIdempotencyKey();
  return ranges.map((r, i) => {
    const slice = at24k.subarray(r.startSample, r.endSample);
    const wavBytes = encodeWav(slice, TRAINING_RATE);
    return {
      index: i,
      wavBlob: new Blob([wavBytes], { type: 'audio/wav' }),
      samples: new Float32Array(slice), // 24 kHz mono, kept for in-browser transcription
      durationS: r.durationS,
      quality: computeQuality(slice, TRAINING_RATE, config),
      transcript: '',
      transcriptSource: 'typed',
      idempotencyKey: `${base}-${i}`,
      include: true,
    };
  });
}

/** Decode a file and build its segments in one step. */
export async function segmentsFromFile(file, config = DEFAULT_SEGMENT_CONFIG) {
  const { samples, sampleRate } = await decodeFile(file);
  return buildSegments(samples, sampleRate, config);
}
