import { API_BASE, COLAB_NOTEBOOK_URL } from './config.js';
import { authHeader, getToken, me, signOut } from './auth.js';
import { initHeader } from './profile-menu.js';
import { splitText, estimateScript, formatDuration, plural } from './script-util.js';
import { refreshLibrary, revokeLibraryUrls } from './library.js';

const MAX_CHARS = 600;               // server limit per request

const $ = (id) => document.getElementById(id);
const els = {
  state: $('voice-state'), wake: $('voice-wake'), wakeLink: $('wake-link'), phrase: $('phrase'),
  estWords: $('est-words'), estWordsU: $('est-words-u'),
  estTime: $('est-time'), estParts: $('est-parts'), estPartsU: $('est-parts-u'),
  btn: $('speak-btn'), msg: $('speak-msg'), out: $('out'),
  progress: $('progress'), progressBar: $('progress-bar'),
  wave: $('wave'), player: $('player'), dl: $('download'),
  lib: $('library'), libPanel: $('library-panel'),
};

let ready = false;
let busy = false;
let audioUrl = null;

function setMsg(text, kind) {
  els.msg.textContent = text;
  els.msg.className = 'notice' + (kind ? ' notice-' + kind : '');
}

function refresh() {
  els.btn.disabled = !ready || busy || !els.phrase.value.trim();
  els.btn.textContent = busy ? 'Reading...' : 'Read in my voice';
  const e = estimateScript(els.phrase.value, MAX_CHARS);
  els.estWords.textContent = e.words;
  els.estWordsU.textContent = plural(e.words, 'word');
  els.estTime.textContent = formatDuration(e.seconds);
  els.estParts.textContent = e.parts;
  els.estPartsU.textContent = plural(e.parts, 'part');
}

function showProgress(done, total) {
  els.progress.hidden = false;
  els.progressBar.style.width = (total ? Math.round((done / total) * 100) : 0) + '%';
}

function hideProgress() {
  els.progress.hidden = true;
  els.progressBar.style.width = '0%';
}

async function checkReady() {
  try {
    window.serviceNotice && window.serviceNotice.markWaking();
    let res;
    try { res = await fetch(API_BASE + '/api/voice/status', { headers: authHeader() }); } finally { window.serviceNotice && window.serviceNotice.markAwake(); }
    if (!res.ok) throw new Error('HTTP ' + res.status);
    const j = await res.json();
    ready = !!j.ready;
    els.state.textContent = ready ? 'The voice is ready.' : 'Your voice is asleep - wake it to speak.';
    els.state.className = 'train-state' + (ready ? ' notice-ok' : ' notice-warn');
    els.wake.hidden = ready;
  } catch (e) {
    ready = false;
    els.state.textContent = 'Could not reach the server.';
    els.state.className = 'train-state notice-warn';
    els.wake.hidden = true;
  }
  refresh();
}

class SpeakError extends Error {}

async function synth(text) {
  let res;
  try {
    res = await fetch(API_BASE + '/api/speak', {
      method: 'POST',
      headers: Object.assign({ 'Content-Type': 'application/json' }, authHeader()),
      body: JSON.stringify({ text }),
    });
  } catch (e) {
    throw new SpeakError('Could not reach the server.');
  }
  if (res.status === 200) return res.arrayBuffer();
  if (res.status === 401) throw new SpeakError('Your session ended. Open the booth and log in again.');
  if (res.status === 503) { ready = false; await checkReady(); throw new SpeakError('Your voice went to sleep. Wake it above, then try again.'); }
  if (res.status === 429) throw new SpeakError('The voice is busy with another phrase. Try again in a moment.');
  if (res.status === 422) throw new SpeakError('That text is empty or too long. Add some words, or shorten it.');
  throw new SpeakError('Something went wrong (' + res.status + '). Try again.');
}

function encodeWav(samples, rate) {
  const buf = new ArrayBuffer(44 + samples.length * 2);
  const v = new DataView(buf);
  const str = (o, s) => { for (let i = 0; i < s.length; i++) v.setUint8(o + i, s.charCodeAt(i)); };
  str(0, 'RIFF'); v.setUint32(4, 36 + samples.length * 2, true); str(8, 'WAVE');
  str(12, 'fmt '); v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
  v.setUint32(24, rate, true); v.setUint32(28, rate * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true);
  str(36, 'data'); v.setUint32(40, samples.length * 2, true);
  for (let i = 0; i < samples.length; i++) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    v.setInt16(44 + i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true);
  }
  return new Blob([buf], { type: 'audio/wav' });
}

function stitch(buffers) {
  const rate = buffers[0].sampleRate; // chunks come from one model, so rates match
  const total = buffers.reduce((n, b) => n + b.length, 0);
  const all = new Float32Array(total);
  let off = 0;
  for (const b of buffers) { all.set(b.getChannelData(0), off); off += b.length; }
  return { samples: all, rate };
}

function drawWave(samples) {
  const c = els.wave;
  const dpr = window.devicePixelRatio || 1;
  const w = c.clientWidth, h = c.clientHeight;
  c.width = Math.max(1, Math.floor(w * dpr));
  c.height = Math.max(1, Math.floor(h * dpr));
  const g = c.getContext('2d');
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, w, h);
  g.strokeStyle = getComputedStyle(c).color;
  g.lineWidth = 1.5;
  const mid = h / 2, step = samples.length / w;
  g.beginPath();
  for (let x = 0; x < w; x++) {
    let peak = 0;
    const a = Math.floor(x * step), b = Math.min(samples.length, Math.floor((x + 1) * step) + 1);
    for (let i = a; i < b; i++) { const s = Math.abs(samples[i]); if (s > peak) peak = s; }
    const y = Math.max(0.5, peak * mid * 0.95);
    g.moveTo(x + 0.5, mid - y);
    g.lineTo(x + 0.5, mid + y);
  }
  g.stroke();
}

function setOutput(blob, samples) {
  const url = URL.createObjectURL(blob); // one blob serves playback and download
  const old = audioUrl;
  audioUrl = url;
  els.player.src = url;
  els.dl.href = url;
  if (old) URL.revokeObjectURL(old);
  els.out.hidden = false;
  drawWave(samples);
}

async function onSpeak() {
  if (busy || !ready) return;
  const chunks = splitText(els.phrase.value, MAX_CHARS);
  if (!chunks.length) { setMsg('Paste a script for your voice to read.', 'warn'); return; }
  busy = true;
  refresh();
  showProgress(0, chunks.length);
  const ctx = new (window.AudioContext || window.webkitAudioContext)();
  try {
    const buffers = [];
    for (let i = 0; i < chunks.length; i++) {
      setMsg(chunks.length > 1 ? `Reading part ${i + 1} of ${chunks.length}...` : 'Reading...');
      const wav = await synth(chunks[i]);
      try { buffers.push(await ctx.decodeAudioData(wav)); }
      catch (e) { throw new SpeakError('The audio came back in a form this browser could not read.'); }
      showProgress(i + 1, chunks.length);
    }
    const { samples, rate } = stitch(buffers);
    setOutput(encodeWav(samples, rate), samples);
    setMsg(chunks.length > 1 ? 'Done - your voice read the whole script.' : 'Done.', 'ok');
    els.player.play().catch(() => {});
    refreshLibrary(els.lib); // the backend saved this read; pull it into the library
  } catch (e) {
    setMsg(e instanceof SpeakError ? e.message : 'Could not reach the server.', 'error');
  } finally {
    ctx.close().catch(() => {});
    busy = false;
    hideProgress();
    refresh();
  }
}

els.phrase.addEventListener('input', refresh);
els.btn.addEventListener('click', onSpeak);
window.addEventListener('pagehide', revokeLibraryUrls);
window.addEventListener('pagehide', () => { if (audioUrl) URL.revokeObjectURL(audioUrl); });

async function initSpeak() {
  els.wakeLink.href = COLAB_NOTEBOOK_URL;
  if (!getToken()) {
    setMsg('Open the booth and log in first.', 'warn');
    refresh();
    return;
  }
  const account = await me();
  if (account) {
    initHeader(account, { onSignOut: () => { signOut(); window.location.href = '/'; } });
    els.libPanel.hidden = false;
    refreshLibrary(els.lib);
  } else {
    setMsg('Your session ended. Open the booth and log in again.', 'warn');
  }
  refresh();
  checkReady();
}
initSpeak();
