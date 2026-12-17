import { test } from 'node:test';
import assert from 'node:assert/strict';
import { findSegments, computeQuality } from './segment.js';

// --- synthetic-buffer helpers ---
function tone(sec, rate, amp = 0.3) {
  const n = Math.round(sec * rate);
  const a = new Float32Array(n);
  for (let i = 0; i < n; i++) a[i] = amp * Math.sin((2 * Math.PI * 220 * i) / rate);
  return a;
}
function silence(sec, rate) {
  return new Float32Array(Math.round(sec * rate));
}
function concat(...arrs) {
  let n = 0;
  for (const a of arrs) n += a.length;
  const out = new Float32Array(n);
  let o = 0;
  for (const a of arrs) { out.set(a, o); o += a.length; }
  return out;
}
function addInto(base, add, offsetSamples) {
  for (let i = 0; i < add.length; i++) {
    if (offsetSamples + i < base.length) base[offsetSamples + i] += add[i];
  }
  return base;
}

test('splits two speech blocks separated by a long pause', () => {
  const r = 24000;
  const s = concat(tone(5, r), silence(1, r), tone(5, r));
  const segs = findSegments(s, r);
  assert.equal(segs.length, 2);
  assert.ok(segs.every((x) => x.durationS >= 3 && x.durationS <= 12));
});

test('merges a too-short tail into its neighbour (no sub-min segment)', () => {
  const r = 24000;
  const s = concat(tone(4, r), silence(0.5, r), tone(1, r)); // 1s tail < minS
  const segs = findSegments(s, r);
  assert.ok(segs.every((x) => x.durationS >= 3));
});

test('splits an over-long continuous-ish run at its quietest point (<= maxS each)', () => {
  const r = 24000;
  const s = concat(tone(8, r), silence(0.2, r), tone(8, r)); // ~16s, gap below cut threshold
  const segs = findSegments(s, r);
  assert.ok(segs.every((x) => x.durationS <= 12));
  assert.ok(segs.length >= 2);
});

test('low-SNR audio (quiet speech over steady hum) still segments, not one giant blob', () => {
  const r = 24000;
  const hum = tone(11, r, 0.02); // constant low hum across the whole take
  const s = addInto(hum, tone(4, r, 0.2), 0); // speech 0-4s
  addInto(s, tone(4, r, 0.2), 6 * r); // speech 6-10s
  const segs = findSegments(s, r);
  assert.ok(segs.length >= 2 && segs.every((x) => x.durationS <= 12));
});

test('all-silence yields no segments', () => {
  assert.deepEqual(findSegments(silence(5, 24000), 24000), []);
});

test('computeQuality reports the backend keys; clipping and too_short detected', () => {
  const r = 24000;
  const loud = tone(1, r, 1.0); // at full scale -> clipped
  const q = computeQuality(loud, r);
  assert.ok('rms' in q && 'peak' in q && 'clipped_pct' in q && 'silence_ratio' in q && 'too_short' in q);
  assert.ok(q.peak >= 0.99 && q.clipped_pct > 0);
  assert.equal(q.too_short, true); // 1s < minS 3
  assert.equal(computeQuality(tone(5, r, 0.3), r).too_short, false);
});
