import { test } from 'node:test';
import assert from 'node:assert/strict';
import { floatToPcm16, encodeWav } from './wav.js';

test('floatToPcm16 clamps out-of-range samples', () => {
  const out = floatToPcm16(new Float32Array([0, 1, -1, 2, -2]));
  assert.equal(out[0], 0);
  assert.equal(out[1], 32767);
  assert.equal(out[2], -32768);
  assert.equal(out[3], 32767);
  assert.equal(out[4], -32768);
});

test('encodeWav writes a RIFF/WAVE mono 16-bit header for the rate', () => {
  const b = encodeWav(new Float32Array(100), 24000);
  const dv = new DataView(b.buffer, b.byteOffset, b.byteLength);
  assert.equal(String.fromCharCode(b[0], b[1], b[2], b[3]), 'RIFF');
  assert.equal(String.fromCharCode(b[8], b[9], b[10], b[11]), 'WAVE');
  assert.equal(dv.getUint16(22, true), 1); // mono
  assert.equal(dv.getUint32(24, true), 24000); // sample rate
  assert.equal(dv.getUint16(34, true), 16); // bits per sample
  assert.equal(b.length, 44 + 100 * 2); // header + 100 int16 frames
});

test('encodeWav data-chunk length matches sample count', () => {
  const b = encodeWav(new Float32Array(50), 24000);
  const dv = new DataView(b.buffer, b.byteOffset, b.byteLength);
  assert.equal(dv.getUint32(40, true), 50 * 2); // Subchunk2Size
});
