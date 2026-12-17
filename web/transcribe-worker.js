// Module Web Worker: in-browser speech-to-text with transformers.js (Whisper).
// Runs off the main thread so the page stays responsive while the model loads
// and infers. Tries WebGPU first, falls back to WASM. If the model cannot load
// at all it reports 'unsupported' and the page degrades to manual typing.
//
// Not Node-testable (needs a browser Worker + WebGPU/WASM + network for the
// model); verified manually in the browser.
import { pipeline, env } from 'https://cdn.jsdelivr.net/npm/@huggingface/transformers@3.0.2';

// Models are fetched from the HF CDN; never look for local model files.
env.allowLocalModels = false;

const MODEL = 'Xenova/whisper-tiny.en';
let asrPromise = null;

async function getAsr() {
  if (asrPromise) return asrPromise;
  asrPromise = (async () => {
    try {
      return await pipeline('automatic-speech-recognition', MODEL, { device: 'webgpu' });
    } catch (_) {
      // No WebGPU (or it failed to init) - fall back to the WASM backend.
      return pipeline('automatic-speech-recognition', MODEL);
    }
  })();
  return asrPromise;
}

self.onmessage = async (e) => {
  const { type, id, audio } = e.data || {};
  if (type === 'init') {
    try { await getAsr(); self.postMessage({ type: 'ready' }); }
    catch (err) { self.postMessage({ type: 'unsupported', message: String(err && err.message || err) }); }
    return;
  }
  if (type === 'transcribe') {
    try {
      const asr = await getAsr();
      const out = await asr(audio); // Float32 mono @ 16 kHz
      self.postMessage({ type: 'result', id, text: (out && out.text ? out.text : '').trim() });
    } catch (err) {
      self.postMessage({ type: 'error', id, message: String(err && err.message || err) });
    }
  }
};
