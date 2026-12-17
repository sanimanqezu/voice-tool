// Client for the Phase 3A dataset/segment/generation/migration endpoints.
//
// The pure builders (newIdempotencyKey, segmentUploadForm, exportUrl) touch no
// browser-only globals, so Node unit-tests them (dataset-api.test.js). The async
// wrappers go through the shared api() helper and are exercised by the UI tasks.
import { API_BASE } from './config.js';
import { api } from './api.js';

// --- pure builders (unit-tested) ---

/** A unique idempotency key; generate once per segment and reuse across retries. */
export function newIdempotencyKey() {
  const rnd = (typeof crypto !== 'undefined' && crypto.randomUUID)
    ? crypto.randomUUID()
    : Math.random().toString(36).slice(2);
  return `${Date.now().toString(36)}-${rnd}`;
}

/** Build the multipart body the segment upload expects (file field "audio"). */
export function segmentUploadForm({ wavBlob, transcript, transcriptSource, durationS, quality, sessionId, idempotencyKey }) {
  const fd = new FormData();
  fd.set('audio', wavBlob, 'segment.wav');
  fd.set('transcript', transcript || '');
  fd.set('transcript_source', transcriptSource || 'typed');
  fd.set('duration_s', String(durationS));
  fd.set('quality', JSON.stringify(quality));
  fd.set('session_id', sessionId);
  fd.set('idempotency_key', idempotencyKey);
  return fd;
}

/** Export zip URL (opened/fetched with the Bearer token by the caller). */
export function exportUrl(dsid) {
  return `${API_BASE}/api/datasets/${dsid}/export`;
}

// --- async wrappers over api() (verified via the UI tasks) ---

const json = async (res) => { try { return await res.json(); } catch { return {}; } };

export async function listDatasets() {
  return (await json(await api('/api/datasets'))).datasets || [];
}
export async function createDataset(name) {
  return json(await api('/api/datasets', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name }),
  }));
}
export async function renameDataset(dsid, name) {
  return json(await api(`/api/datasets/${dsid}`, {
    method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name }),
  }));
}
export async function setActiveDataset(dsid) {
  return json(await api(`/api/datasets/${dsid}`, {
    method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ active: true }),
  }));
}
export async function deleteDataset(dsid) {
  const res = await api(`/api/datasets/${dsid}`, { method: 'DELETE' });
  return { ok: res.ok, status: res.status, body: await json(res) };
}
export async function createSession(dsid, source, originalName) {
  return json(await api(`/api/datasets/${dsid}/sessions`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ source, original_name: originalName || null }),
  }));
}
export async function uploadSegment(dsid, formData) {
  const res = await api(`/api/datasets/${dsid}/segments`, { method: 'POST', body: formData });
  return { ok: res.ok, status: res.status, body: await json(res) };
}
export async function listSegments(dsid) {
  return (await json(await api(`/api/datasets/${dsid}/segments`))).segments || [];
}
export async function updateTranscript(dsid, segid, transcript) {
  return json(await api(`/api/datasets/${dsid}/segments/${segid}`, {
    method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ transcript }),
  }));
}
export async function deleteSegment(dsid, segid) {
  const res = await api(`/api/datasets/${dsid}/segments/${segid}`, { method: 'DELETE' });
  return res.ok;
}
export async function listGenerations() {
  return (await json(await api('/api/generations'))).generations || [];
}
export async function deleteGeneration(gid) {
  const res = await api(`/api/generations/${gid}`, { method: 'DELETE' });
  return res.ok;
}
export async function runMigration() {
  return json(await api('/api/migrate', { method: 'POST' }));
}

/**
 * Fetch an audio object (segment or generation) with the Bearer token and return
 * an object URL for an <audio> element. Caller must URL.revokeObjectURL when done.
 */
export async function segmentAudioObjectUrl(dsid, segid) {
  const res = await api(`/api/datasets/${dsid}/segments/${segid}/audio`);
  return URL.createObjectURL(await res.blob());
}
export async function generationAudioObjectUrl(gid) {
  const res = await api(`/api/generations/${gid}/audio`);
  return URL.createObjectURL(await res.blob());
}

/** Fetch the LJSpeech export zip with the Bearer token; returns a Blob for download. */
export async function exportBlob(dsid) {
  const res = await api(`/api/datasets/${dsid}/export`);
  if (!res.ok) throw new Error('export failed: ' + res.status);
  return res.blob();
}
