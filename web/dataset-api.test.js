import { test } from 'node:test';
import assert from 'node:assert/strict';
import { newIdempotencyKey, segmentUploadForm, exportUrl } from './dataset-api.js';

test('newIdempotencyKey is unique per call', () => {
  assert.notEqual(newIdempotencyKey(), newIdempotencyKey());
});

test('segmentUploadForm puts the WAV under field "audio", quality as JSON, fields as strings', () => {
  const fd = segmentUploadForm({
    wavBlob: new Blob([new Uint8Array([1, 2, 3])], { type: 'audio/wav' }),
    transcript: 'hi', transcriptSource: 'auto', durationS: 4.2,
    quality: { rms: 0.1, peak: 0.5, clipped_pct: 0, silence_ratio: 0.1, too_short: false },
    sessionId: 's1', idempotencyKey: 'k1',
  });
  assert.ok(fd.get('audio'));
  assert.equal(fd.get('transcript'), 'hi');
  assert.equal(fd.get('transcript_source'), 'auto');
  assert.equal(fd.get('duration_s'), '4.2');
  assert.equal(JSON.parse(fd.get('quality')).peak, 0.5);
  assert.equal(fd.get('session_id'), 's1');
  assert.equal(fd.get('idempotency_key'), 'k1');
});

test('exportUrl targets the dataset export route', () => {
  assert.ok(exportUrl('d1').endsWith('/api/datasets/d1/export'));
});
