// Browser-side silence segmentation + per-segment quality metrics. Pure (operates
// on Float32Array), so Node can unit-test it (see segment.test.js). Used by the
// upload and record flows to cut a take into training segments and to build the
// `quality` object the backend segment upload requires.

export const DEFAULT_SEGMENT_CONFIG = { minS: 3.0, targetS: 8.0, maxS: 12.0 };

const WINDOW_S = 0.02; // 20 ms analysis windows
const BRIDGE_S = 0.3; // silence gaps shorter than this stay inside one segment
const FLOOR_TO_PEAK_FRAC = 0.15; // silence threshold sits this far floor->peak
const CLIP_LEVEL = 0.99;
const SILENCE_EPS = 1e-4; // peak at/below this = the whole buffer is silence

/** Per-window RMS over non-overlapping WINDOW_S windows. */
function windowRms(samples, rate) {
  const win = Math.max(1, Math.round(WINDOW_S * rate));
  const count = Math.ceil(samples.length / win);
  const rms = new Float32Array(count);
  for (let w = 0; w < count; w++) {
    const start = w * win;
    const end = Math.min(start + win, samples.length);
    let sum = 0;
    for (let i = start; i < end; i++) sum += samples[i] * samples[i];
    rms[w] = Math.sqrt(sum / Math.max(1, end - start));
  }
  return { rms, win };
}

/** Threshold below which a window counts as silence. */
function silenceThreshold(rms) {
  let floor = Infinity;
  let peak = 0;
  for (const v of rms) { if (v < floor) floor = v; if (v > peak) peak = v; }
  if (!isFinite(floor)) floor = 0;
  return { floor, peak, threshold: floor + FLOOR_TO_PEAK_FRAC * (peak - floor) };
}

/**
 * Cut samples into training segments, cutting only at silences.
 * Returns [{startSample, endSample, durationS}] honouring config min/max.
 */
export function findSegments(samples, rate, config = DEFAULT_SEGMENT_CONFIG) {
  const { rms, win } = windowRms(samples, rate);
  const { peak, threshold } = silenceThreshold(rms);
  if (peak <= SILENCE_EPS) return [];

  const voiced = Array.from(rms, (v) => v > threshold);
  const W = voiced.length;

  // Voiced runs, bridging silence gaps shorter than BRIDGE_S (window indices).
  const bridge = Math.max(1, Math.round(BRIDGE_S / WINDOW_S));
  const runs = [];
  let cur = null;
  for (let i = 0; i < W; i++) {
    if (voiced[i]) {
      if (cur) cur.end = i + 1;
      else cur = { start: i, end: i + 1 };
    } else if (cur) {
      runs.push(cur);
      cur = null;
    }
  }
  if (cur) runs.push(cur);

  const merged = [];
  for (const run of runs) {
    const last = merged[merged.length - 1];
    if (last && run.start - last.end < bridge) last.end = run.end;
    else merged.push({ ...run });
  }

  // Window ranges -> sample ranges.
  let segs = merged.map((m) => ({
    startSample: m.start * win,
    endSample: Math.min(m.end * win, samples.length),
  }));
  const dur = (s) => (s.endSample - s.startSample) / rate;

  // Merge a sub-minS segment into its nearest neighbour (extend across the gap).
  for (let guard = 0; guard < segs.length + 1; guard++) {
    const idx = segs.findIndex((s) => dur(s) < config.minS);
    if (idx === -1 || segs.length < 2) break;
    if (idx > 0) {
      segs[idx - 1].endSample = segs[idx].endSample;
      segs.splice(idx, 1);
    } else {
      segs[idx + 1].startSample = segs[idx].startSample;
      segs.splice(idx, 1);
    }
  }

  // Split an over-maxS segment at its quietest interior point, keeping halves >= minS.
  const minSamp = Math.round(config.minS * rate);
  for (let guard = 0; guard < 64; guard++) {
    const idx = segs.findIndex((s) => dur(s) > config.maxS);
    if (idx === -1) break;
    const s = segs[idx];
    const lo = s.startSample + minSamp;
    const hi = s.endSample - minSamp;
    let split;
    if (hi <= lo) {
      split = Math.floor((s.startSample + s.endSample) / 2);
    } else {
      let quietest = Infinity;
      let bestWin = Math.floor((lo / win + hi / win) / 2);
      for (let w = Math.ceil(lo / win); w <= Math.floor(hi / win) && w < rms.length; w++) {
        if (rms[w] < quietest) { quietest = rms[w]; bestWin = w; }
      }
      split = bestWin * win;
    }
    segs.splice(idx, 1,
      { startSample: s.startSample, endSample: split },
      { startSample: split, endSample: s.endSample });
  }

  return segs.map((s) => ({
    startSample: s.startSample,
    endSample: s.endSample,
    durationS: dur(s),
  }));
}

/** Quality metrics for one segment, with the exact keys the backend expects. */
export function computeQuality(samples, rate, config = DEFAULT_SEGMENT_CONFIG) {
  let sumSq = 0;
  let peak = 0;
  let clipped = 0;
  for (let i = 0; i < samples.length; i++) {
    const a = Math.abs(samples[i]);
    sumSq += samples[i] * samples[i];
    if (a > peak) peak = a;
    if (a >= CLIP_LEVEL) clipped++;
  }
  const n = Math.max(1, samples.length);
  const { rms } = windowRms(samples, rate);
  const { threshold } = silenceThreshold(rms);
  let silent = 0;
  for (const v of rms) if (v <= threshold) silent++;
  return {
    rms: Math.sqrt(sumSq / n),
    peak,
    clipped_pct: (100 * clipped) / n,
    silence_ratio: rms.length ? silent / rms.length : 1,
    too_short: samples.length / rate < config.minS,
  };
}
