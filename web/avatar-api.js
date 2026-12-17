// Client for the talking-avatar endpoints. Pure builders (portraitUploadForm,
// drivingAudioForm, avatarGenerateBody) touch no browser-only globals so Node
// unit-tests them; the async wrappers go through the shared api() helper and are
// exercised by the UI. Mirrors dataset-api.js.
import { api } from './api.js';

// --- pure builders (unit-tested) ---

/** Multipart body for a portrait upload (file field "image"). */
export function portraitUploadForm(imageBlob, filename) {
  const fd = new FormData();
  fd.set('image', imageBlob, filename || 'portrait');
  return fd;
}

/** Multipart body for a driving-audio upload (file field "audio"). */
export function drivingAudioForm(wavBlob, filename) {
  const fd = new FormData();
  fd.set('audio', wavBlob, filename || 'audio.wav');
  return fd;
}

/** JSON body for POST /api/avatar/generate. resolution defaults to 256. */
export function avatarGenerateBody({ audioType, audioId, portraitId, resolution, settings }) {
  const body = {
    audio: { type: audioType, id: audioId },
    portrait_id: portraitId,
    resolution: resolution || 256,
  };
  if (settings) body.settings = settings;
  return body;
}

// --- async wrappers over api() ---

const json = async (res) => { try { return await res.json(); } catch { return {}; } };

export async function avatarStatus() {
  return json(await api('/api/avatar/status'));
}

export async function listPortraits() {
  return (await json(await api('/api/avatar/portraits'))).portraits || [];
}
export async function uploadPortrait(imageBlob, filename) {
  const res = await api('/api/avatar/portraits', { method: 'POST', body: portraitUploadForm(imageBlob, filename) });
  return { ok: res.ok, status: res.status, body: await json(res) };
}
export async function deletePortrait(pid) {
  const res = await api(`/api/avatar/portraits/${pid}`, { method: 'DELETE' });
  return res.ok;
}
export async function portraitObjectUrl(pid) {
  const res = await api(`/api/avatar/portraits/${pid}`);
  return URL.createObjectURL(await res.blob());
}

export async function uploadDrivingAudio(wavBlob, filename) {
  const res = await api('/api/avatar/audio', { method: 'POST', body: drivingAudioForm(wavBlob, filename) });
  return { ok: res.ok, status: res.status, body: await json(res) };
}

export async function generateAvatar(spec) {
  const res = await api('/api/avatar/generate', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(avatarGenerateBody(spec)),
  });
  return { ok: res.ok, status: res.status, body: await json(res) };
}

export async function listAvatarJobs() {
  return (await json(await api('/api/avatar/jobs'))).jobs || [];
}
export async function getAvatarJob(jid) {
  return json(await api(`/api/avatar/jobs/${jid}`));
}
export async function deleteAvatarJob(jid) {
  const res = await api(`/api/avatar/jobs/${jid}`, { method: 'DELETE' });
  return { ok: res.ok, status: res.status, body: await json(res) };
}
export async function avatarVideoObjectUrl(jid) {
  const res = await api(`/api/avatar/jobs/${jid}/video`);
  if (!res.ok) throw new Error('video not ready: ' + res.status);
  return URL.createObjectURL(await res.blob());
}
