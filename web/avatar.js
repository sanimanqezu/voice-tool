import { authHeader, getToken, me, signOut } from './auth.js';
import { initHeader } from './profile-menu.js';
import { listGenerations } from './dataset-api.js';
import * as av from './avatar-api.js';

const $ = (id) => document.getElementById(id);
const els = {
  avail: $('avatar-availability'),
  portraitFile: $('portrait-file'), portraitMsg: $('portrait-msg'), portraits: $('portraits'),
  audioFile: $('audio-file'), audioMsg: $('audio-msg'), audioList: $('audio-list'),
  genBtn: $('generate-btn'), genMsg: $('generate-msg'), makeSummary: $('make-summary'),
  videos: $('videos'),
};

const ACTIVE = new Set(['queued', 'processing']);
const MAX_IMAGE_BYTES = 10 * 1024 * 1024;
const MAX_AUDIO_BYTES = 25 * 1024 * 1024;

let status = { ready: false, worker_online: false };
let selectedPortraitId = null;
let selectedAudio = null;            // { type: 'generation'|'upload', id, label }
let busy = false;
let pollTimer = null;
let urls = [];                       // object URLs to revoke on leave

function trackUrl(u) { urls.push(u); return u; }
function clearUrls() { for (const u of urls) URL.revokeObjectURL(u); urls = []; }

function setMsg(el, text, kind) {
  el.textContent = text || '';
  el.className = 'notice' + (kind ? ' notice-' + kind : '');
}

function when(ts) {
  if (!ts) return '';
  try { return new Date(ts * 1000).toLocaleString(); } catch (_) { return ''; }
}

function updateGenerate() {
  const can = !!selectedPortraitId && !!selectedAudio && status.ready && !busy;
  els.genBtn.disabled = !can;
  els.genBtn.textContent = busy ? 'Queueing...' : 'Generate talking video';
  if (!selectedPortraitId || !selectedAudio) {
    els.makeSummary.textContent = 'Choose a face and a voice clip above, then generate.';
  } else if (!status.ready) {
    els.makeSummary.textContent = 'Face and voice are set. The video engine is offline (see the note above), so generation is paused.';
  } else {
    els.makeSummary.textContent = `Ready: "${selectedAudio.label}" spoken by your chosen face.`;
  }
}

async function refreshStatus() {
  try { status = await av.avatarStatus(); } catch (_) { status = { ready: false, worker_online: false }; }
  if (status.ready) {
    els.avail.hidden = true;
  } else {
    els.avail.hidden = false;
    els.avail.textContent = status.worker_online
      ? 'Your machine is connected but the video engine is still loading. Generation will enable once it is ready.'
      : 'Talking-video generation is not available yet. It runs on your own machine - start the local studio worker to enable it. You can still prepare faces and voice clips here.';
  }
  updateGenerate();
}

// --- portraits ---

async function refreshPortraits() {
  let list = [];
  try { list = await av.listPortraits(); } catch (_) { /* leave empty */ }
  els.portraits.innerHTML = '';
  if (!list.length) {
    const p = document.createElement('p');
    p.className = 'ds-empty';
    p.textContent = 'No faces yet. Upload a portrait to use in your video.';
    els.portraits.appendChild(p);
    return;
  }
  if (selectedPortraitId && !list.some((p) => p.id === selectedPortraitId)) selectedPortraitId = null;
  const grid = document.createElement('div');
  grid.className = 'portrait-grid';
  for (const p of list) {
    const card = document.createElement('div');
    card.className = 'portrait-card' + (p.id === selectedPortraitId ? ' is-selected' : '');
    const img = document.createElement('img');
    img.alt = 'Saved portrait';
    img.loading = 'lazy';
    av.portraitObjectUrl(p.id).then((u) => { img.src = trackUrl(u); }).catch(() => {});
    const pick = document.createElement('button');
    pick.type = 'button';
    pick.className = 'portrait-pick';
    pick.setAttribute('aria-pressed', String(p.id === selectedPortraitId));
    pick.appendChild(img);
    pick.addEventListener('click', () => { selectedPortraitId = p.id; refreshPortraits(); updateGenerate(); });
    const del = document.createElement('button');
    del.type = 'button';
    del.className = 'btn btn-quiet';
    del.textContent = 'Delete';
    del.addEventListener('click', async () => {
      if (!window.confirm('Delete this face?')) return;
      try { await av.deletePortrait(p.id); if (selectedPortraitId === p.id) selectedPortraitId = null; await refreshPortraits(); updateGenerate(); } catch (_) { /* ignore */ }
    });
    card.appendChild(pick);
    card.appendChild(del);
    grid.appendChild(card);
  }
  els.portraits.appendChild(grid);
}

async function onPortraitFile(ev) {
  const file = ev.target.files && ev.target.files[0];
  ev.target.value = '';
  if (!file) return;
  if (file.size > MAX_IMAGE_BYTES) { setMsg(els.portraitMsg, 'That image is too large (max 10 MB).', 'error'); return; }
  setMsg(els.portraitMsg, 'Uploading...');
  try {
    const r = await av.uploadPortrait(file, file.name);
    if (r.ok) {
      setMsg(els.portraitMsg, 'Face added.', 'ok');
      if (r.body && r.body.id) selectedPortraitId = r.body.id;
      await refreshPortraits();
      updateGenerate();
    } else if (r.status === 413) {
      setMsg(els.portraitMsg, 'That image is too large.', 'error');
    } else {
      setMsg(els.portraitMsg, 'That file is not a valid PNG or JPEG image.', 'error');
    }
  } catch (_) { setMsg(els.portraitMsg, 'Could not reach the server.', 'error'); }
}

// --- audio ---

function audioItem(label, sub, selected) {
  const li = document.createElement('li');
  li.className = 'ds-review-item' + (selected ? ' is-selected' : '');
  li.innerHTML = `
    <p class="script-meta"><span class="chip">${sub}</span></p>
    <p class="lib-text"></p>
    <div class="ds-seg-actions">
      <button class="btn btn-quiet" data-act="pick" type="button">${selected ? 'Selected' : 'Use this clip'}</button>
    </div>`;
  li.querySelector('.lib-text').textContent = label;
  return li;
}

async function refreshAudio() {
  let gens = [];
  try { gens = await listGenerations(); } catch (_) { /* leave empty */ }
  els.audioList.innerHTML = '';
  const list = document.createElement('ul');
  list.className = 'ds-review-list';

  if (selectedAudio && selectedAudio.type === 'upload') {
    const li = audioItem(selectedAudio.label, 'uploaded', true);
    li.querySelector('[data-act="pick"]').disabled = true;
    list.appendChild(li);
  }

  for (const g of gens) {
    const selected = !!selectedAudio && selectedAudio.type === 'generation' && selectedAudio.id === g.id;
    const label = (g.text || 'Voice clip').slice(0, 120);
    const li = audioItem(label, when(g.created_at), selected);
    li.querySelector('[data-act="pick"]').addEventListener('click', () => {
      selectedAudio = { type: 'generation', id: g.id, label };
      refreshAudio(); updateGenerate();
    });
    list.appendChild(li);
  }

  if (!list.childElementCount) {
    const p = document.createElement('p');
    p.className = 'ds-empty';
    p.textContent = 'No voice clips yet. Read a script on the Speak page, or upload a WAV.';
    els.audioList.appendChild(p);
    return;
  }
  els.audioList.appendChild(list);
}

async function onAudioFile(ev) {
  const file = ev.target.files && ev.target.files[0];
  ev.target.value = '';
  if (!file) return;
  if (file.size > MAX_AUDIO_BYTES) { setMsg(els.audioMsg, 'That audio is too large (max 25 MB).', 'error'); return; }
  setMsg(els.audioMsg, 'Uploading...');
  try {
    const r = await av.uploadDrivingAudio(file, file.name);
    if (r.ok && r.body && r.body.id) {
      selectedAudio = { type: 'upload', id: r.body.id, label: file.name || 'Uploaded clip' };
      setMsg(els.audioMsg, 'Clip uploaded and selected.', 'ok');
      await refreshAudio();
      updateGenerate();
    } else {
      setMsg(els.audioMsg, 'That file is not a valid WAV, or is too long.', 'error');
    }
  } catch (_) { setMsg(els.audioMsg, 'Could not reach the server.', 'error'); }
}

// --- generate + videos ---

async function onGenerate() {
  if (busy || els.genBtn.disabled) return;
  busy = true;
  updateGenerate();
  setMsg(els.genMsg, 'Queueing your video...');
  try {
    const r = await av.generateAvatar({
      audioType: selectedAudio.type, audioId: selectedAudio.id, portraitId: selectedPortraitId, resolution: 256,
    });
    if (r.ok) {
      setMsg(els.genMsg, 'Queued. It will render on your machine and appear below.', 'ok');
      await refreshVideos();
      startPolling();
    } else if (r.status === 404) {
      setMsg(els.genMsg, 'The chosen face or voice clip could not be found. Pick again.', 'error');
    } else {
      setMsg(els.genMsg, 'Could not queue the video (' + r.status + ').', 'error');
    }
  } catch (_) { setMsg(els.genMsg, 'Could not reach the server.', 'error'); } finally {
    busy = false;
    updateGenerate();
  }
}

function statusLabel(job) {
  if (job.status === 'queued') return 'Waiting for the video engine';
  if (job.status === 'processing') return 'Rendering... ' + Math.round((job.progress || 0) * 100) + '%';
  if (job.status === 'completed') return 'Ready';
  if (job.status === 'failed') return 'Failed' + (job.error ? ': ' + job.error : '');
  if (job.status === 'cancelled') return 'Cancelled';
  return job.status || '';
}

async function playVideo(container, jid) {
  try {
    const url = await av.avatarVideoObjectUrl(jid);
    const v = container.querySelector('video');
    if (v.src && v.src.startsWith('blob:')) URL.revokeObjectURL(v.src);
    trackUrl(url);
    v.hidden = false;
    v.src = url;
    v.play().catch(() => {});
  } catch (_) { /* ignore */ }
}

async function downloadVideo(jid) {
  try {
    const url = await av.avatarVideoObjectUrl(jid);
    const a = document.createElement('a');
    a.href = url; a.download = 'talking-video.mp4';
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (_) { /* ignore */ }
}

async function refreshVideos() {
  let jobs = [];
  try { jobs = await av.listAvatarJobs(); } catch (_) { return false; }
  els.videos.innerHTML = '';
  if (!jobs.length) {
    const p = document.createElement('p');
    p.className = 'ds-empty';
    p.textContent = 'No videos yet. Make one above.';
    els.videos.appendChild(p);
    return false;
  }
  const list = document.createElement('ul');
  list.className = 'ds-review-list';
  let anyActive = false;
  for (const job of jobs) {
    if (ACTIVE.has(job.status)) anyActive = true;
    const li = document.createElement('li');
    li.className = 'ds-review-item';
    li.innerHTML = `
      <p class="script-meta"><span class="chip">${when(job.created_at)}</span><span class="chip">${statusLabel(job)}</span></p>
      <video controls hidden aria-label="Talking video"></video>
      <div class="ds-seg-actions"></div>`;
    const acts = li.querySelector('.ds-seg-actions');
    if (job.status === 'completed' && job.has_video) {
      const play = document.createElement('button'); play.type = 'button'; play.className = 'btn btn-quiet'; play.textContent = 'Preview';
      play.addEventListener('click', () => playVideo(li, job.id));
      const dl = document.createElement('button'); dl.type = 'button'; dl.className = 'btn btn-quiet'; dl.textContent = 'Download';
      dl.addEventListener('click', () => downloadVideo(job.id));
      acts.appendChild(play); acts.appendChild(dl);
    }
    const act = document.createElement('button');
    act.type = 'button'; act.className = 'btn btn-quiet';
    act.textContent = ACTIVE.has(job.status) ? 'Cancel' : 'Delete';
    act.addEventListener('click', async () => {
      if (!ACTIVE.has(job.status) && !window.confirm('Delete this video?')) return;
      try { await av.deleteAvatarJob(job.id); await refreshVideos(); } catch (_) { /* ignore */ }
    });
    acts.appendChild(act);
    list.appendChild(li);
  }
  els.videos.appendChild(list);
  return anyActive;
}

function startPolling() {
  if (pollTimer) return;
  pollTimer = setInterval(async () => {
    const active = await refreshVideos();
    await refreshStatus();
    if (!active) { clearInterval(pollTimer); pollTimer = null; }
  }, 4000);
}

els.portraitFile.addEventListener('change', onPortraitFile);
els.audioFile.addEventListener('change', onAudioFile);
els.genBtn.addEventListener('click', onGenerate);
window.addEventListener('pagehide', () => { clearUrls(); if (pollTimer) clearInterval(pollTimer); });

async function init() {
  if (!getToken()) { setMsg(els.genMsg, 'Open the booth and log in first.', 'warn'); return; }
  const account = await me();
  if (!account) { setMsg(els.genMsg, 'Your session ended. Open the booth and log in again.', 'warn'); return; }
  initHeader(account, { onSignOut: () => { signOut(); window.location.href = '/'; } });

  const params = new URLSearchParams(window.location.search);
  const pre = params.get('audio');
  if (pre) selectedAudio = { type: 'generation', id: pre, label: 'Selected clip' };

  await Promise.all([refreshStatus(), refreshPortraits(), refreshAudio(), refreshVideos()]);
  updateGenerate();
  if (await refreshVideos()) startPolling();
}
init();
