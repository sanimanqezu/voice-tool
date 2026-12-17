import { test } from 'node:test';
import assert from 'node:assert/strict';
import { portraitUploadForm, drivingAudioForm, avatarGenerateBody } from './avatar-api.js';

test('portraitUploadForm puts the image under field "image"', () => {
  const fd = portraitUploadForm(new Blob([new Uint8Array([1, 2, 3])], { type: 'image/png' }), 'face.png');
  assert.ok(fd.get('image'));
});

test('drivingAudioForm puts the wav under field "audio"', () => {
  const fd = drivingAudioForm(new Blob([new Uint8Array([1, 2, 3])], { type: 'audio/wav' }), 'clip.wav');
  assert.ok(fd.get('audio'));
});

test('avatarGenerateBody from a saved generation', () => {
  const b = avatarGenerateBody({ audioType: 'generation', audioId: 'g1', portraitId: 'p1', resolution: 256 });
  assert.deepEqual(b, { audio: { type: 'generation', id: 'g1' }, portrait_id: 'p1', resolution: 256 });
});

test('avatarGenerateBody from an upload, defaults resolution to 256', () => {
  const b = avatarGenerateBody({ audioType: 'upload', audioId: 'u1', portraitId: 'p1' });
  assert.equal(b.resolution, 256);
  assert.deepEqual(b.audio, { type: 'upload', id: 'u1' });
});

test('avatarGenerateBody carries settings through when given', () => {
  const b = avatarGenerateBody({ audioType: 'upload', audioId: 'u1', portraitId: 'p1', settings: { still: true } });
  assert.deepEqual(b.settings, { still: true });
});
