import { API_BASE } from './config.js';

const PASS_KEY = 'voice.passphrase'; // same key app.js uses
const POLL_MS = 7000;

const $ = (id) => document.getElementById(id);
const els = {
  state: $('train-state'), bar: $('train-bar'), fill: $('train-bar-fill'),
  facts: $('train-facts'), step: $('f-step'), loss: $('f-loss'),
  eta: $('f-eta'), updated: $('f-updated'),
  msg: $('sample-msg'), audio: $('sample-audio'),
};

let timer = null;
let loadedSample = null;
let objectUrl = null;
let fetching = false;

function getPass() { return localStorage.getItem(PASS_KEY) || ''; }

function num(v) { const n = Number(v); return Number.isFinite(n) ? n : null; }

function fmtEta(v) {
  if (typeof v === 'string' && v && num(v) === null) return v;
  const s = num(v);
  if (s === null || s < 0) return '-';
  if (s < 60) return Math.round(s) + ' s';
  const m = Math.round(s / 60);
  return m < 60 ? m + ' min' : Math.floor(m / 60) + ' h ' + (m % 60) + ' min';
}

function fmtUpdated(v) {
  if (!v) return '-';
  const d = new Date(typeof v === 'number' && v < 1e12 ? v * 1000 : v);
  return isNaN(d) ? '-' : d.toLocaleTimeString();
}

function setState(text, kind) {
  els.state.textContent = text;
  els.state.className = 'train-state' + (kind ? ' notice-' + kind : '');
}

function render(s) {
  s = s && typeof s === 'object' ? s : {};
  const status = s.status || 'idle';
  const step = num(s.step), total = num(s.total);
  const hasProg = step !== null && total !== null && total > 0;
  const pct = hasProg ? Math.max(0, Math.min(100, (step / total) * 100)) : 0;

  const showRun = status !== 'idle';
  els.bar.hidden = !(showRun && hasProg);
  els.facts.hidden = !showRun;
  els.bar.setAttribute('aria-valuenow', String(Math.round(pct)));
  els.bar.setAttribute('aria-valuetext', hasProg ? `Step ${step} of ${total}` : '');
  els.fill.style.transform = `scaleX(${pct / 100})`;
  els.step.textContent = hasProg ? `${step} of ${total}` : (step !== null ? String(step) : '-');
  const loss = num(s.loss);
  els.loss.textContent = loss === null ? '-' : loss.toFixed(4);
  els.eta.textContent = status === 'training' ? fmtEta(s.eta_seconds ?? s.eta) : '-';
  els.updated.textContent = fmtUpdated(s.updated_at);

  if (status === 'training') setState(hasProg ? `Training: ${Math.round(pct)}% done.` : 'Training.');
  else if (status === 'stalled') setState('Training seems to have stalled. Check that the Colab session is still running.', 'warn');
  else if (status === 'error') setState('Training stopped with an error.' + (s.error ? ' ' + String(s.error) : ' Check the Colab notebook.'), 'error');
  else if (status === 'done') setState('Training is done.', 'ok');
  else setState('No training is running.');

  if (typeof s.latest_sample === 'string' && s.latest_sample) loadSample(s.latest_sample);
  else if (!loadedSample) els.msg.textContent = 'No sample yet.';
}

async function loadSample(name) {
  if (name === loadedSample || fetching) return;
  if (!getPass()) {
    els.msg.textContent = 'Open the booth and enter your passphrase to hear samples.';
    return;
  }
  fetching = true;
  try {
    const res = await fetch(API_BASE + '/api/train/sample/' + encodeURIComponent(name),
      { headers: { 'X-Voice-Passphrase': getPass() } });
    if (res.status === 401) {
      els.msg.textContent = 'That passphrase did not work. Open the booth to enter it again.';
      return;
    }
    if (!res.ok) throw new Error('HTTP ' + res.status);
    const url = URL.createObjectURL(await res.blob());
    const old = objectUrl;
    objectUrl = url;
    els.audio.src = url;
    els.audio.hidden = false;
    if (old) URL.revokeObjectURL(old);
    loadedSample = name;
    els.msg.textContent = name;
  } catch (e) {
    els.msg.textContent = 'Could not load the sample. It will retry.';
  } finally {
    fetching = false;
  }
}

async function poll() {
  try {
    window.serviceNotice && window.serviceNotice.markWaking();
    let res;
    try { res = await fetch(API_BASE + '/api/train/status'); } finally { window.serviceNotice && window.serviceNotice.markAwake(); }
    if (!res.ok) throw new Error('HTTP ' + res.status);
    render(await res.json());
  } catch (e) {
    setState('Could not reach the server. Retrying.', 'warn');
  }
}

function start() {
  if (timer !== null) return;
  poll();
  timer = setInterval(poll, POLL_MS);
}
function stop() {
  if (timer !== null) { clearInterval(timer); timer = null; }
}
function sync() { if (document.visibilityState === 'visible') start(); else stop(); }

document.addEventListener('visibilitychange', sync);
window.addEventListener('pagehide', () => {
  stop();
  if (objectUrl) URL.revokeObjectURL(objectUrl);
});
sync();
