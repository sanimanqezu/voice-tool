// Voice booth: account login, noise calibration, teleprompter flow.
import { Recorder } from './recorder.js';
import { API_BASE } from './config.js';
import { createScriptEditor } from './script-editor.js';
import { authHeader, clearToken, me, login, signup, signOut } from './auth.js';
import { initHeader, hideHeader } from './profile-menu.js';

const NOISE_KEY = 'voice.noise_rms';
const SKIP_KEY = 'voice.skip_listen';
const CAL_MS = 2000;

const $ = (id) => document.getElementById(id);
const views = {
  auth: $('view-auth'),
  calibrate: $('view-calibrate'),
  booth: $('view-booth'),
  done: $('view-done'),
  script: $('view-script'),
};
const els = {
  loginForm: $('login-form'),
  loginEmail: $('login-email'),
  loginPassword: $('login-password'),
  signupForm: $('signup-form'),
  signupName: $('signup-name'),
  signupEmail: $('signup-email'),
  signupPhone: $('signup-phone'),
  signupPassword: $('signup-password'),
  authError: $('auth-error'),
  signupError: $('signup-error'),
  calStart: $('cal-start'),
  calStatus: $('cal-status'),
  count: $('count'),
  prompt: $('prompt'),
  timer: $('timer'),
  message: $('message'),
  actions: $('actions'),
  menuBtn: $('menu-btn'),
  menu: $('menu'),
  skip: $('skip-listen'),
  menuDownload: $('menu-download'),
  menuScript: $('menu-script'),
  doneScript: $('done-script'),
  menuRecal: $('menu-recal'),
  menuLock: $('menu-lock'),
  doneDownload: $('done-download'),
  doneMessage: $('done-message'),
};
const meters = Array.from(document.querySelectorAll('.meter'));

// state: idle | recording | review | uploading
const app = {
  prompts: [],
  index: 0,
  state: 'idle',
  rec: null,
  take: null, // { samples, sampleRate }
  timerId: null,
  startedAt: 0,
  noiseRms: null,
  downloading: false,
  loaded: false,
  account: null,
};

class AuthError extends Error {}

// ---------- helpers ----------

function show(name) {
  for (const [key, el] of Object.entries(views)) el.hidden = key !== name;
}

function setMessage(text, kind) {
  for (const el of [els.message, els.doneMessage]) {
    el.textContent = text || '';
    el.className = 'notice' + (kind ? ' notice-' + kind : '');
  }
}

function promptText(p) {
  return typeof p === 'string' ? p : (p && (p.text || p.prompt)) || '';
}

function formatTime(ms) {
  const s = Math.floor(ms / 1000);
  return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0');
}

function setMeter(rms, live) {
  // Speech RMS is small; a square root spreads it across the bar.
  const level = Math.max(0, Math.min(1, Math.sqrt(rms || 0) * 1.8));
  for (const m of meters) {
    m.classList.toggle('is-live', !!live);
    const fill = m.firstElementChild;
    if (fill) fill.style.transform = 'scaleX(' + level.toFixed(3) + ')';
  }
}

function resetMeter() { setMeter(0, false); }

// ---------- live waveform ----------

const wave = {
  canvas: $('wave'),
  cols: 160, // peak columns kept (scrolls right to left)
  peaks: [],
  rafId: 0,
  pending: 0, // max peak since last column was pushed
  lastPush: 0,
  reduced: window.matchMedia('(prefers-reduced-motion: reduce)'),
};

function waveSize() {
  const c = wave.canvas;
  const dpr = window.devicePixelRatio || 1;
  const w = Math.max(1, Math.round(c.clientWidth * dpr));
  const h = Math.max(1, Math.round(c.clientHeight * dpr));
  if (c.width !== w || c.height !== h) { c.width = w; c.height = h; }
  return { w, h, ctx: c.getContext('2d') };
}

function waveDraw() {
  const { w, h, ctx } = waveSize();
  ctx.clearRect(0, 0, w, h);
  ctx.fillStyle = getComputedStyle(wave.canvas).color;
  const mid = h / 2;
  if (wave.reduced.matches) {
    // Static level bar: no scrolling, redrawn only when a new level arrives.
    const level = Math.min(1, Math.sqrt(wave.peaks.length ? wave.peaks[wave.peaks.length - 1] : 0) * 1.4);
    const bar = Math.max(2, level * (w - 4));
    ctx.fillRect(2, mid - h * 0.1, bar, h * 0.2);
    return;
  }
  const colW = w / wave.cols;
  const start = wave.cols - wave.peaks.length;
  for (let i = 0; i < wave.peaks.length; i++) {
    const amp = Math.min(1, Math.sqrt(wave.peaks[i]) * 1.4);
    const bh = Math.max(2, amp * h * 0.9);
    ctx.fillRect((start + i) * colW, mid - bh / 2, Math.max(1, colW - 1), bh);
  }
}

function waveTick(now) {
  if (now - wave.lastPush >= 33) { // ~30 columns per second
    wave.peaks.push(wave.pending);
    if (wave.peaks.length > wave.cols) wave.peaks.shift();
    wave.pending = 0;
    wave.lastPush = now;
  }
  waveDraw();
  wave.rafId = requestAnimationFrame(waveTick);
}

function waveFrame(samples) {
  let peak = 0;
  for (let i = 0; i < samples.length; i++) {
    const v = Math.abs(samples[i]);
    if (v > peak) peak = v;
  }
  if (wave.reduced.matches) {
    wave.peaks = [peak];
    waveDraw();
  } else if (peak > wave.pending) {
    wave.pending = peak;
  }
}

function waveStart(rec) {
  waveStop();
  wave.canvas.classList.add('is-live');
  rec.onframe(waveFrame);
  if (!wave.reduced.matches) wave.rafId = requestAnimationFrame(waveTick);
  else waveDraw();
}

function waveStop() {
  if (wave.rafId) { cancelAnimationFrame(wave.rafId); wave.rafId = 0; }
  wave.peaks = [];
  wave.pending = 0;
  wave.canvas.classList.remove('is-live');
  const { w, h, ctx } = waveSize();
  ctx.clearRect(0, 0, w, h);
}

// ---------- API ----------

async function api(path, options = {}) {
  const headers = Object.assign({}, options.headers, authHeader());
  window.serviceNotice && window.serviceNotice.markWaking();
  let res;
  try {
    res = await fetch(API_BASE + path, Object.assign({}, options, { headers }));
  } finally {
    window.serviceNotice && window.serviceNotice.markAwake();
  }
  if (res.status === 401) {
    clearToken();
    showAuth('Your session ended. Log in again.');
    throw new AuthError('unauthorized');
  }
  return res;
}

// ---------- auth view ----------

function showAuth(error) {
  teardownRecorder();
  app.loaded = false;
  closeMenu();
  hideHeader();
  show('auth');
  els.signupForm.hidden = true;
  els.loginForm.hidden = false;
  els.authError.hidden = !error;
  els.authError.textContent = error || '';
  els.signupError.hidden = true;
  els.loginEmail.focus();
}

function authErrorText(status, reason) {
  if (status === 403) return 'Sign-ups are closed right now.';
  if (status === 409) return 'That email already has an account. Log in instead.';
  if (status === 401) return 'Wrong email or password.';
  if (status === 422) return 'Check your details and try again.';
  return reason || 'Something went wrong. Try again.';
}

els.loginForm.querySelector('[data-show-signup]').addEventListener('click', () => {
  els.loginForm.hidden = true;
  els.signupForm.hidden = false;
  els.signupName.focus();
});
els.signupForm.querySelector('[data-show-login]').addEventListener('click', () => {
  els.signupForm.hidden = true;
  els.loginForm.hidden = false;
  els.loginEmail.focus();
});

els.loginForm.addEventListener('submit', async (e) => {
  e.preventDefault();
  els.authError.hidden = true;
  const r = await login(els.loginEmail.value.trim(), els.loginPassword.value);
  if (r.ok) { app.account = r.account; await boot(); return; }
  els.authError.hidden = false;
  els.authError.textContent = authErrorText(r.status, r.reason);
});

els.signupForm.addEventListener('submit', async (e) => {
  e.preventDefault();
  els.signupError.hidden = true;
  const r = await signup({
    name: els.signupName.value.trim(),
    email: els.signupEmail.value.trim(),
    phone: els.signupPhone.value.trim(),
    password: els.signupPassword.value,
  });
  if (r.ok) { app.account = r.account; await boot(); return; }
  els.signupError.hidden = false;
  els.signupError.textContent = authErrorText(r.status, r.reason);
});

// ---------- boot ----------

async function boot() {
  if (!app.account) {
    const account = await me();
    if (!account) { showAuth(''); return; }
    app.account = account;
  }
  initHeader(app.account, { onSignOut: doSignOut });
  try {
    const [pr, pg] = await Promise.all([api('/api/prompts'), api('/api/progress')]);
    if (!pr.ok || !pg.ok) throw new Error('status ' + pr.status + '/' + pg.status);
    const prompts = await pr.json();
    const progress = await pg.json();
    app.prompts = prompts.prompts || [];
    app.index = progress.next_index || 0;
  } catch (err) {
    if (err instanceof AuthError) return;
    show('auth');
    els.loginForm.hidden = false;
    els.signupForm.hidden = true;
    els.authError.hidden = false;
    els.authError.textContent = 'The booth could not reach the server. Check the connection, then log in again.';
    els.loginEmail.focus();
    return;
  }
  app.loaded = true;
  const stored = localStorage.getItem(NOISE_KEY);
  app.noiseRms = stored !== null && stored !== '' && Number.isFinite(Number(stored)) ? Number(stored) : null;
  els.skip.checked = localStorage.getItem(SKIP_KEY) === '1'; // off by default
  if (app.noiseRms === null) {
    showCalibrate();
  } else {
    enterBooth();
  }
}

// ---------- calibration ----------

function showCalibrate() {
  show('calibrate');
  resetMeter();
  els.calStart.disabled = false;
  els.calStatus.className = 'notice';
  els.calStatus.textContent = 'Ready when you are.';
  els.calStart.focus();
}

els.calStart.addEventListener('click', async () => {
  els.calStart.disabled = true;
  els.calStatus.className = 'notice';
  els.calStatus.textContent = 'Listening. Stay quiet.';
  const rec = new Recorder();
  app.rec = rec;
  rec.onlevel((rms) => setMeter(rms, true));
  try {
    await rec.start(); // first await, still inside the tap gesture
  } catch (err) {
    app.rec = null;
    calFail(micError(err));
    return;
  }
  setTimeout(async () => {
    if (app.rec !== rec) return; // locked or replaced meanwhile
    const { samples, sampleRate } = rec.stop();
    app.rec = null;
    resetMeter();
    if (!samples.length) { calFail('The booth heard nothing. Check your microphone, then start again.'); return; }
    els.calStatus.textContent = 'Measuring.';
    try {
      const res = await api('/api/noise?src_rate=' + Math.round(sampleRate), {
        method: 'POST',
        headers: { 'Content-Type': 'application/octet-stream' },
        body: new Blob([samples.buffer]),
      });
      if (!res.ok) throw new Error('status ' + res.status);
      const data = await res.json();
      if (typeof data.noise_rms === 'number' && Number.isFinite(data.noise_rms)) {
        app.noiseRms = data.noise_rms;
        localStorage.setItem(NOISE_KEY, String(data.noise_rms));
      }
      enterBooth();
    } catch (err) {
      if (err instanceof AuthError) return;
      calFail('The booth could not save the measurement. Check the connection and start again.');
    }
  }, CAL_MS);
});

function calFail(text) {
  resetMeter();
  els.calStart.disabled = false;
  els.calStatus.className = 'notice notice-warn';
  els.calStatus.textContent = text;
}

function micError(err) {
  const name = err && err.name;
  if (name === 'NotAllowedError' || name === 'SecurityError') {
    return 'Microphone access is blocked. Allow the microphone for this site, then try again.';
  }
  if (name === 'NotFoundError') return 'No microphone found. Plug one in, then try again.';
  return (err && err.message ? err.message + '. ' : '') + 'Check your microphone, then try again.';
}

// ---------- booth ----------

function enterBooth() {
  if (app.index >= app.prompts.length) { show('done'); els.doneDownload.focus(); return; }
  show('booth');
  app.state = 'idle';
  app.take = null;
  renderPrompt();
  render();
}

function renderPrompt() {
  els.prompt.textContent = promptText(app.prompts[app.index]);
  els.count.textContent = 'Prompt ' + (app.index + 1) + ' of ' + app.prompts.length;
  els.timer.textContent = '0:00';
  resetMeter();
}

function button(label, cls, onClick, opts = {}) {
  const b = document.createElement('button');
  b.type = 'button';
  b.className = 'btn ' + cls;
  b.textContent = label;
  if (opts.disabled) b.disabled = true;
  b.addEventListener('click', onClick);
  return b;
}

function render() {
  els.actions.replaceChildren();
  els.menuBtn.disabled = app.state === 'recording' || app.state === 'uploading';
  if (app.state === 'idle') {
    els.actions.append(button('Start recording', 'btn-primary', onRecord));
  } else if (app.state === 'recording') {
    els.actions.append(button('Stop', 'btn-live', onStop));
  } else if (app.state === 'review' || app.state === 'uploading') {
    const busy = app.state === 'uploading';
    els.actions.append(
      button(busy ? 'Saving' : 'Accept', 'btn-primary', onAccept, { disabled: busy }),
      button('Re-record', 'btn-ghost', onRerecord, { disabled: busy }),
      button('Play again', 'btn-ghost', onPlayAgain, { disabled: busy }),
    );
  }
  const first = els.actions.querySelector('button:not(:disabled)');
  if (first && app.state !== 'uploading') first.focus({ preventScroll: true });
}

async function onRecord() {
  if (app.state !== 'idle') return;
  closeMenu();
  setMessage('');
  const rec = new Recorder();
  rec.onlevel((rms) => setMeter(rms, true));
  app.rec = rec;
  app.state = 'recording'; // set before the await so a double tap cannot start twice
  render();
  try {
    await rec.start(); // first await, still inside the tap gesture
  } catch (err) {
    app.rec = null;
    app.state = 'idle';
    render();
    setMessage(micError(err), 'warn');
    return;
  }
  waveStart(rec);
  app.startedAt = performance.now();
  els.timer.textContent = '0:00';
  app.timerId = setInterval(() => {
    els.timer.textContent = formatTime(performance.now() - app.startedAt);
  }, 200);
}

async function onStop() {
  if (app.state !== 'recording' || !app.rec) return;
  clearInterval(app.timerId);
  app.timerId = null;
  const rec = app.rec;
  const take = rec.stop();
  rec.onframe(null);
  waveStop();
  resetMeter();
  if (!take.samples.length) {
    app.rec = null;
    app.state = 'idle';
    render();
    setMessage('The booth heard nothing. Check your microphone, then start recording again.', 'warn');
    return;
  }
  app.take = take;
  app.state = 'review';
  render();
  if (els.skip.checked) {
    setMessage('Accept to save, or re-record.');
  } else {
    setMessage('Listening back.');
    await play();
    if (app.state === 'review') setMessage('Accept to save, or re-record.');
  }
}

async function play() {
  const take = app.take;
  if (!take || !take.samples.length || !app.rec) return; // never play empty audio
  try {
    await app.rec.playback(take.samples, take.sampleRate);
  } catch (err) {
    setMessage('The booth could not play that back. You can still accept or re-record.', 'warn');
  }
}

async function onPlayAgain() {
  if (app.state !== 'review') return;
  await play();
}

function onRerecord() {
  if (app.state !== 'review') return;
  teardownRecorder();
  app.take = null;
  app.state = 'idle';
  setMessage('');
  resetMeter();
  els.timer.textContent = '0:00';
  render();
}

async function onAccept() {
  if (app.state !== 'review' || !app.take) return; // blocks duplicate submits
  const take = app.take;
  if (!take.samples.length) return;
  app.state = 'uploading';
  render(); // disables Accept, Re-record and Play again
  if (app.rec) app.rec.stopPlayback();
  setMessage('Saving.');
  const text = promptText(app.prompts[app.index]);
  let query = 'src_rate=' + Math.round(take.sampleRate) + '&prompt_text=' + encodeURIComponent(text);
  if (app.noiseRms !== null) query += '&noise_rms=' + encodeURIComponent(app.noiseRms);
  let res;
  try {
    res = await api('/api/clips?' + query, {
      method: 'POST',
      headers: { 'Content-Type': 'application/octet-stream' },
      body: new Blob([take.samples.buffer]),
    });
  } catch (err) {
    if (err instanceof AuthError) return; // gate is already showing
    backToReview('The booth could not reach the server. Check the connection, then accept again.', 'warn');
    return;
  }
  if (res.status === 200) {
    let warning = '';
    try { warning = (await res.json()).warning || ''; } catch (_) { /* body is optional */ }
    teardownRecorder();
    app.take = null;
    app.index += 1;
    app.state = 'idle';
    enterBooth();
    // setMessage writes both the booth and done-view notices, so the final clip's warning survives.
    if (app.index < app.prompts.length || warning) {
      setMessage(warning ? 'Saved. ' + warning : 'Saved.', warning ? 'warn' : 'ok');
    }
  } else if (res.status === 422) {
    let reason = 'The clip was rejected.';
    try { reason = (await res.json()).reason || reason; } catch (_) {}
    backToReview(reason + ' Re-record this prompt.', 'warn');
  } else {
    backToReview('The booth could not save that clip (error ' + res.status + '). Accept again, or re-record.', 'warn');
  }
}

function backToReview(text, kind) {
  app.state = 'review'; // re-enables Accept after the response
  render();
  setMessage(text, kind);
}

function teardownRecorder() {
  if (app.timerId) { clearInterval(app.timerId); app.timerId = null; }
  waveStop();
  const rec = app.rec;
  app.rec = null;
  if (rec) {
    rec.onlevel(null);
    rec.onframe(null);
    rec.stopPlayback();
    rec.stop(); // releases mic if still open; harmless otherwise
  }
}

// ---------- menu ----------

function closeMenu() {
  els.menu.hidden = true;
  els.menuBtn.setAttribute('aria-expanded', 'false');
}

els.menuBtn.addEventListener('click', () => {
  const open = els.menu.hidden;
  els.menu.hidden = !open;
  els.menuBtn.setAttribute('aria-expanded', String(open));
  if (open) els.menu.querySelector('input, button').focus();
});

document.addEventListener('click', (e) => {
  if (!els.menu.hidden && !els.menu.contains(e.target) && e.target !== els.menuBtn) closeMenu();
});

document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && !els.menu.hidden) { closeMenu(); els.menuBtn.focus(); }
});

els.skip.addEventListener('change', () => {
  localStorage.setItem(SKIP_KEY, els.skip.checked ? '1' : '0');
});

els.menuRecal.addEventListener('click', () => {
  closeMenu();
  teardownRecorder();
  app.state = 'idle';
  showCalibrate();
});

function doSignOut() {
  signOut();
  app.account = null;
  showAuth('');
}

els.menuLock.addEventListener('click', doSignOut);

// ---------- script editor ----------

const editor = createScriptEditor({
  root: views.script,
  api,
  isAuthError: (err) => err instanceof AuthError,
  // Reload the list and progress so the teleprompter uses the saved script.
  // Clips are keyed by text, so a removed line that was recorded is just skipped.
  onSaved: async () => { await reloadScript(); },
  onClose: () => {
    if (app.index >= app.prompts.length) { show('done'); els.doneDownload.focus(); } else enterBooth();
  },
});

async function reloadScript() {
  // Throws on failure so the editor can tell the user; never leaves a half-updated state.
  const [pr, pg] = await Promise.all([api('/api/prompts'), api('/api/progress')]);
  if (!pr.ok || !pg.ok) throw new Error('status ' + pr.status + '/' + pg.status);
  const prompts = (await pr.json()).prompts || [];
  const next = (await pg.json()).next_index || 0;
  app.prompts = prompts;
  app.index = next;
}

function openEditor() {
  closeMenu();
  teardownRecorder();
  app.state = 'idle';
  show('script');
  editor.open();
}

els.menuScript.addEventListener('click', openEditor);
els.doneScript.addEventListener('click', openEditor);

// ---------- download ----------

async function download() {
  if (app.downloading) return;
  app.downloading = true;
  closeMenu();
  els.menuDownload.disabled = true;
  els.doneDownload.disabled = true;
  setMessage('Preparing the download.');
  try {
    const res = await api('/api/download');
    if (!res.ok) throw new Error('status ' + res.status);
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'voice-dataset.zip';
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
    setMessage('Dataset downloaded.', 'ok');
  } catch (err) {
    if (!(err instanceof AuthError)) {
      setMessage('The booth could not download the dataset. Check the connection, then try again.', 'warn');
    }
  } finally {
    app.downloading = false;
    els.menuDownload.disabled = false;
    els.doneDownload.disabled = false;
  }
}

els.menuDownload.addEventListener('click', download);
els.doneDownload.addEventListener('click', download);

// ---------- start ----------

boot();
