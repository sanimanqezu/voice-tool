// Datasets page controller: dataset manager (list, create, rename, delete, set
// active) + one-time legacy migration. Dataset detail, upload and record flows
// are added by later tasks and mount through renderDetail / the detail panel.
import { getToken, me, signOut } from './auth.js';
import { initHeader } from './profile-menu.js';
import * as dsApi from './dataset-api.js';

const $ = (id) => document.getElementById(id);
const els = {
  msg: $('ds-msg'),
  listPanel: $('ds-list-panel'),
  list: $('ds-list'),
  create: $('ds-create'),
  name: $('ds-name'),
  detail: $('ds-detail'),
  detailBody: $('ds-detail-body'),
  detailTitle: $('ds-detail-title'),
};

let datasets = [];
let openId = null;

function setMsg(text, kind) {
  els.msg.textContent = text || '';
  els.msg.className = 'notice' + (kind ? ' notice-' + kind : '');
}

function fmtMin(seconds) {
  return ((seconds || 0) / 60).toFixed(1);
}

function datasetCard(d) {
  const li = document.createElement('li');
  li.className = 'ds-card' + (d.active ? ' ds-card-active' : '');
  const s = d.stats || {};
  li.innerHTML = `
    <div class="ds-card-head">
      <span class="ds-card-name"></span>
      ${d.active ? '<span class="ds-badge">active</span>' : ''}
    </div>
    <p class="script-meta">
      <span class="chip"><strong>${s.segment_count || 0}</strong> segments</span>
      <span class="chip"><strong>${fmtMin(s.usable_seconds)}</strong> / ${fmtMin(s.total_seconds)} min usable</span>
      <span class="chip"><strong>${s.needs_review_count || 0}</strong> to review</span>
    </div>
    <div class="actions ds-card-actions">
      <button class="btn btn-primary" data-act="open">Open</button>
      ${d.active ? '' : '<button class="btn btn-ghost" data-act="active">Set active</button>'}
      <button class="btn btn-quiet" data-act="rename">Rename</button>
      <button class="btn btn-quiet" data-act="delete">Delete</button>
    </div>`;
  li.querySelector('.ds-card-name').textContent = d.name || '(unnamed)';
  li.querySelector('[data-act="open"]').addEventListener('click', () => openDataset(d.id));
  const activeBtn = li.querySelector('[data-act="active"]');
  if (activeBtn) activeBtn.addEventListener('click', () => onSetActive(d.id));
  li.querySelector('[data-act="rename"]').addEventListener('click', () => onRename(d));
  li.querySelector('[data-act="delete"]').addEventListener('click', () => onDelete(d));
  return li;
}

function renderList() {
  els.list.innerHTML = '';
  if (!datasets.length) {
    const li = document.createElement('li');
    li.className = 'ds-empty';
    li.textContent = 'No datasets yet. Create one to start collecting your voice.';
    els.list.appendChild(li);
    return;
  }
  for (const d of datasets) els.list.appendChild(datasetCard(d));
}

async function refresh() {
  try {
    datasets = await dsApi.listDatasets();
  } catch (e) {
    setMsg('Could not load your datasets. Check your connection and reload.', 'error');
    return;
  }
  renderList();
  if (openId && datasets.some((d) => d.id === openId)) renderDetail(openId);
  else { openId = null; els.detail.hidden = true; }
}

async function onCreate(e) {
  e.preventDefault();
  const name = els.name.value.trim();
  if (!name) { setMsg('Give the dataset a name.', 'warn'); return; }
  setMsg('Creating...');
  try {
    await dsApi.createDataset(name);
    els.name.value = '';
    setMsg('');
    await refresh();
  } catch (_) {
    setMsg('Could not create the dataset.', 'error');
  }
}

async function onSetActive(id) {
  try { await dsApi.setActiveDataset(id); await refresh(); }
  catch (_) { setMsg('Could not set the active dataset.', 'error'); }
}

async function onRename(d) {
  const name = window.prompt('Rename dataset', d.name || '');
  if (name == null) return;
  const trimmed = name.trim();
  if (!trimmed) { setMsg('A dataset needs a name.', 'warn'); return; }
  try { await dsApi.renameDataset(d.id, trimmed); await refresh(); }
  catch (_) { setMsg('Could not rename the dataset.', 'error'); }
}

async function onDelete(d) {
  if (!window.confirm(`Delete "${d.name}" and all its segments? This cannot be undone.`)) return;
  setMsg('Deleting...');
  try {
    const res = await dsApi.deleteDataset(d.id);
    if (!res.ok) {
      setMsg('Some files could not be deleted - the dataset was kept. Try again.', 'error');
    } else {
      setMsg('');
      if (openId === d.id) { openId = null; els.detail.hidden = true; }
    }
    await refresh();
  } catch (_) {
    setMsg('Could not delete the dataset.', 'error');
  }
}

// --- detail: segment table, inline transcript edit, play, delete, export ---
let playUrl = null; // object URL for the currently playing segment

function openDataset(id) {
  openId = id;
  renderDetail(id);
  els.detail.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

// Flag chips for a segment, mirroring the backend's usability rule.
function segmentFlags(seg) {
  const q = seg.quality || {};
  const flags = [];
  if (!(seg.transcript || '').trim()) flags.push('no transcript');
  if (q.too_short) flags.push('too short');
  if ((q.clipped_pct || 0) > 1.0 || (q.peak || 0) >= 0.99) flags.push('clipped');
  if (seg.needs_split) flags.push('long - split');
  return flags;
}

function segmentRow(d, seg, index) {
  const tr = document.createElement('tr');
  const flags = segmentFlags(seg);
  tr.innerHTML = `
    <td>${index + 1}</td>
    <td>${(seg.duration_s || 0).toFixed(1)}s</td>
    <td><textarea class="ds-seg-text" rows="2"></textarea></td>
    <td class="ds-seg-flag">${flags.join(', ')}</td>
    <td>
      <div class="ds-seg-actions">
        <button class="btn btn-quiet" data-act="play">Play</button>
        <button class="btn btn-quiet" data-act="save">Save text</button>
        <button class="btn btn-quiet" data-act="del">Delete</button>
      </div>
    </td>`;
  const textEl = tr.querySelector('.ds-seg-text');
  textEl.value = seg.transcript || '';
  tr.querySelector('[data-act="play"]').addEventListener('click', () => playSegment(d.id, seg.id));
  tr.querySelector('[data-act="save"]').addEventListener('click', () => saveTranscript(d.id, seg.id, textEl.value));
  tr.querySelector('[data-act="del"]').addEventListener('click', () => deleteSegment(d, seg));
  return tr;
}

async function playSegment(dsid, segid) {
  try {
    if (playUrl) { URL.revokeObjectURL(playUrl); playUrl = null; }
    playUrl = await dsApi.segmentAudioObjectUrl(dsid, segid);
    const audio = document.getElementById('ds-player');
    audio.src = playUrl;
    audio.play().catch(() => {});
  } catch (_) { setMsg('Could not play that segment.', 'error'); }
}

async function saveTranscript(dsid, segid, text) {
  try { await dsApi.updateTranscript(dsid, segid, text.trim()); setMsg('Transcript saved.', 'ok'); await refresh(); }
  catch (_) { setMsg('Could not save the transcript.', 'error'); }
}

async function deleteSegment(d, seg) {
  if (!window.confirm('Delete this segment?')) return;
  try { await dsApi.deleteSegment(d.id, seg.id); await refresh(); }
  catch (_) { setMsg('Could not delete the segment.', 'error'); }
}

async function onExport(dsid) {
  setMsg('Building export...');
  try {
    const blob = await dsApi.exportBlob(dsid);
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'dataset-ljspeech.zip';
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    setMsg('');
  } catch (_) {
    setMsg('Could not build the export. Add some usable segments first.', 'error');
  }
}

async function renderDetail(id) {
  const d = datasets.find((x) => x.id === id);
  if (!d) { els.detail.hidden = true; return; }
  els.detail.hidden = false;
  els.detailTitle.textContent = d.name || 'Dataset';
  const s = d.stats || {};
  els.detailBody.innerHTML = `
    <p class="script-meta">
      <span class="chip"><strong>${s.segment_count || 0}</strong> segments</span>
      <span class="chip"><strong>${fmtMin(s.usable_seconds)}</strong> / ${fmtMin(s.total_seconds)} min usable</span>
      <span class="chip"><strong>${s.transcribed_count || 0}</strong> transcribed</span>
    </p>
    <div class="actions" id="ds-detail-actions">
      <button class="btn btn-ghost" id="ds-export">Export LJSpeech (.zip)</button>
    </div>
    <div id="ds-add-controls"></div>
    <audio id="ds-player" controls hidden></audio>
    <p id="ds-seg-empty" class="ds-empty" hidden>No segments yet. Upload or record audio to add some.</p>
    <table class="ds-seg-table" id="ds-seg-table">
      <thead><tr><th>#</th><th>Length</th><th>Transcript</th><th>Flags</th><th></th></tr></thead>
      <tbody></tbody>
    </table>`;
  document.getElementById('ds-export').addEventListener('click', () => onExport(d.id));
  mountAddControls(d); // Upload (Task 6) / Record (Task 8) controls attach here

  let segments = [];
  try { segments = await dsApi.listSegments(d.id); }
  catch (_) { setMsg('Could not load segments.', 'error'); return; }
  const tbody = document.querySelector('#ds-seg-table tbody');
  const table = document.getElementById('ds-seg-table');
  const empty = document.getElementById('ds-seg-empty');
  if (!segments.length) {
    table.hidden = true; empty.hidden = false; return;
  }
  table.hidden = false; empty.hidden = true;
  const player = document.getElementById('ds-player');
  player.hidden = false;
  segments.forEach((seg, i) => tbody.appendChild(segmentRow(d, seg, i)));
}

// Extended in Tasks 6 (upload) and 8 (record). No-op until then.
function mountAddControls(_d) { /* upload/record controls added by later tasks */ }

els.create.addEventListener('submit', onCreate);
window.addEventListener('pagehide', () => { if (playUrl) URL.revokeObjectURL(playUrl); });

async function init() {
  if (!getToken()) {
    setMsg('Open the booth and log in first.', 'warn');
    return;
  }
  const account = await me();
  if (!account) { setMsg('Your session ended. Open the booth and log in again.', 'warn'); return; }
  initHeader(account, { onSignOut: () => { signOut(); window.location.href = '/'; } });
  els.listPanel.hidden = false;
  // One-time, idempotent import of any legacy single-sample recording.
  try { await dsApi.runMigration(); } catch (_) { /* best-effort; ignore */ }
  await refresh();
}
init();
