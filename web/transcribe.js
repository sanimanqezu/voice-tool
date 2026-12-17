// Main-thread wrapper around transcribe-worker.js. Lazily spawns the worker,
// resamples each segment to 16 kHz (what Whisper expects), and fills in a draft
// transcript. Every failure path degrades to manual typing: if the model can't
// load, transcribeSegments returns {ok:false} and leaves transcripts blank.
//
// Browser-only (Worker + OfflineAudioContext); verified manually.

const WHISPER_RATE = 16000;

async function resampleTo16k(float32, srcRate) {
  if (srcRate === WHISPER_RATE) return float32;
  const frames = Math.ceil((float32.length * WHISPER_RATE) / srcRate);
  const OAC = window.OfflineAudioContext || window.webkitOfflineAudioContext;
  const ctx = new OAC(1, Math.max(1, frames), WHISPER_RATE);
  const src = ctx.createBuffer(1, float32.length, srcRate);
  src.copyToChannel(float32, 0);
  const node = ctx.createBufferSource();
  node.buffer = src;
  node.connect(ctx.destination);
  node.start();
  const rendered = await ctx.startRendering();
  return rendered.getChannelData(0);
}

/** Spawn the worker and return a small client; call ready() before transcribe(). */
export function createTranscriber() {
  let worker = null;
  let readyResolve;
  const readyPromise = new Promise((res) => { readyResolve = res; });
  const pending = new Map();
  let seq = 0;

  function start() {
    if (worker) return;
    if (typeof Worker === 'undefined') { readyResolve(false); return; }
    try {
      worker = new Worker(new URL('./transcribe-worker.js', import.meta.url), { type: 'module' });
    } catch (_) { readyResolve(false); return; }
    worker.onmessage = (e) => {
      const m = e.data || {};
      if (m.type === 'ready') readyResolve(true);
      else if (m.type === 'unsupported') readyResolve(false);
      else if (m.type === 'result') { const p = pending.get(m.id); if (p) { p.resolve(m.text); pending.delete(m.id); } }
      else if (m.type === 'error') { const p = pending.get(m.id); if (p) { p.reject(new Error(m.message)); pending.delete(m.id); } }
    };
    worker.onerror = () => readyResolve(false);
    worker.postMessage({ type: 'init' });
  }

  start();

  return {
    ready: () => readyPromise,
    transcribe(audio16k) {
      return new Promise((resolve, reject) => {
        if (!worker) { reject(new Error('transcriber unavailable')); return; }
        const id = ++seq;
        pending.set(id, { resolve, reject });
        worker.postMessage({ type: 'transcribe', id, audio: audio16k });
      });
    },
    close() { if (worker) { worker.terminate(); worker = null; } },
  };
}

/**
 * Draft transcripts for the segments in place. Each segment needs a `samples`
 * Float32 (24 kHz). On success sets seg.transcript + transcriptSource='auto'.
 * Returns {ok:false} if the model never loaded, so the caller can tell the user
 * to type manually. onUpdate(seg) fires after each segment is attempted.
 */
export async function transcribeSegments(segments, { onUpdate } = {}) {
  const client = createTranscriber();
  const ok = await client.ready();
  if (!ok) { client.close(); return { ok: false }; }
  for (const seg of segments) {
    try {
      if (seg.samples && seg.samples.length) {
        const at16k = await resampleTo16k(seg.samples, 24000);
        const text = await client.transcribe(at16k);
        if (text) { seg.transcript = text; seg.transcriptSource = 'auto'; }
      }
    } catch (_) { /* leave blank; user types it */ }
    if (onUpdate) onUpdate(seg);
  }
  client.close();
  return { ok: true };
}
