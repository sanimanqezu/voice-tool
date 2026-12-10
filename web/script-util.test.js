import { test } from 'node:test';
import assert from 'node:assert/strict';
import { splitText, estimateScript, plural } from './script-util.js';

test('plural: singular for 1, plural otherwise', () => {
  assert.equal(plural(1, 'part'), 'part');
  assert.equal(plural(2, 'part'), 'parts');
  assert.equal(plural(0, 'part'), 'parts');
  assert.equal(plural(1, 'word'), 'word');
  assert.equal(plural(3, 'word'), 'words');
});

test('splitText: empty is no chunks', () => {
  assert.deepEqual(splitText(''), []);
  assert.deepEqual(splitText('   '), []);
});

test('splitText: short text is one chunk', () => {
  assert.deepEqual(splitText('One. Two. Three.', 600), ['One. Two. Three.']);
});

test('splitText: packs sentences up to max', () => {
  const chunks = splitText('Aaaa. Bbbb. Cccc.', 10);
  assert.ok(chunks.length >= 2);
  assert.ok(chunks.every((c) => c.length <= 10));
});

test('splitText: hard-splits an oversize sentence', () => {
  const chunks = splitText('x'.repeat(25), 10);
  assert.ok(chunks.length >= 3);
  assert.ok(chunks.every((c) => c.length <= 10));
});

test('estimateScript: empty', () => {
  assert.deepEqual(estimateScript(''), { chars: 0, words: 0, seconds: 0, parts: 0 });
});

test('estimateScript: counts words, chars, ~duration, one part', () => {
  const e = estimateScript('Hello world.', 600);
  assert.equal(e.words, 2);
  assert.equal(e.chars, 12);
  assert.equal(e.seconds, 1); // round(2 / 2.4)
  assert.equal(e.parts, 1);
});

test('estimateScript: duration uses ~2.4 words/sec', () => {
  const text = Array.from({ length: 24 }, (_, i) => `w${i}`).join(' ');
  assert.equal(estimateScript(text, 600).seconds, 10); // round(24 / 2.4)
});

test('estimateScript: long script splits into multiple parts', () => {
  const text = ('word '.repeat(200)).trim(); // ~999 chars, no sentence breaks
  const e = estimateScript(text, 600);
  assert.equal(e.words, 200);
  assert.ok(e.parts >= 2);
  assert.equal(e.parts, splitText(text, 600).length);
});
