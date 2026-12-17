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

// --- detail (expanded in Task 5; upload/record actions in Tasks 6/8) ---
function openDataset(id) {
  openId = id;
  renderDetail(id);
  els.detail.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

// Overridden/extended in Task 5. Kept minimal here so "Open" is never a dead end.
function renderDetail(id) {
  const d = datasets.find((x) => x.id === id);
  if (!d) { els.detail.hidden = true; return; }
  els.detail.hidden = false;
  els.detailTitle.textContent = d.name || 'Dataset';
}

els.create.addEventListener('submit', onCreate);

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
