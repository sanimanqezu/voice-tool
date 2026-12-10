// Browser raw-PCM capture. Vanilla ES module, no dependencies.
//
// Usage (call start() directly from a tap/click handler - iOS Safari needs
// the AudioContext created/resumed and getUserMedia called inside a gesture):
//   const rec = new Recorder();
//   rec.onlevel(rms => { /* 0..1 meter */ });
//   await rec.start();
//   const { samples, sampleRate } = rec.stop();
//   await rec.playback(samples, sampleRate);

export class Recorder {
  constructor() {
    this._ctx = null;
    this._stream = null;
    this._source = null;
    this._node = null;
    this._sink = null;
    this._chunks = [];
    this._levelCb = null;
    this._frameCb = null;
    this._playCtx = null;
    this._playSource = null;
  }

  /** Register a callback receiving the current RMS level (0..1). */
  onlevel(cb) {
    this._levelCb = typeof cb === 'function' ? cb : null;
  }

  /** Register a callback receiving each captured frame (Float32Array) for drawing. Read-only. */
  onframe(cb) {
    this._frameCb = typeof cb === 'function' ? cb : null;
  }

  /** Create/resume the context, open the mic, begin capture. Gesture-safe. */
  async start() {
    if (this._ctx) {
      throw new Error('Recorder already started');
    }
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) throw new Error('Web Audio is not supported in this browser');
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      throw new Error('Microphone access is not available (HTTPS required)');
    }

    // Create the context synchronously first, before any await, so it stays
    // within the user-gesture activation window.
    const ctx = new AC();
    this._ctx = ctx;
    this._chunks = [];

    try {
      const resumed = ctx.state === 'suspended' ? ctx.resume() : null;

      this._stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          channelCount: 1,
          echoCancellation: false,
          noiseSuppression: false,
          autoGainControl: false,
        },
      });
      if (resumed) await resumed;
      if (ctx.state === 'suspended') await ctx.resume();

      await ctx.audioWorklet.addModule('pcm-worklet.js');

      this._source = ctx.createMediaStreamSource(this._stream);
      this._node = new AudioWorkletNode(ctx, 'pcm-capture', {
        numberOfInputs: 1,
        numberOfOutputs: 1,
        channelCount: 1,
        channelCountMode: 'explicit',
      });
      this._node.port.onmessage = (e) => {
        const msg = e.data;
        if (!msg) return;
        if (msg.type === 'frame') {
          this._chunks.push(msg.samples);
          if (this._frameCb) this._frameCb(msg.samples);
        } else if (msg.type === 'level' && this._levelCb) {
          this._levelCb(msg.rms);
        }
      };

      // Some engines only pull a worklet that reaches the destination; route
      // through a muted gain so nothing is heard (no feedback).
      this._sink = ctx.createGain();
      this._sink.gain.value = 0;
      this._source.connect(this._node);
      this._node.connect(this._sink);
      this._sink.connect(ctx.destination);
    } catch (err) {
      this._teardown();
      throw err;
    }
  }

  /** Stop capture and return all mono samples at the context's real rate. */
  stop() {
    if (!this._ctx) {
      return { samples: new Float32Array(0), sampleRate: 0 };
    }
    const sampleRate = this._ctx.sampleRate;
    const chunks = this._chunks;
    this._chunks = [];
    this._teardown();

    let total = 0;
    for (const c of chunks) total += c.length;
    const samples = new Float32Array(total);
    let offset = 0;
    for (const c of chunks) {
      samples.set(c, offset);
      offset += c.length;
    }
    return { samples, sampleRate };
  }

  /** Play captured audio locally. Resolves once playback has started. */
  async playback(samples, sampleRate) {
    this.stopPlayback();
    const AC = window.AudioContext || window.webkitAudioContext;
    // Created in the caller's (gesture) context; separate from capture ctx.
    const ctx = new AC();
    this._playCtx = ctx;
    if (ctx.state === 'suspended') await ctx.resume();

    const buffer = ctx.createBuffer(1, samples.length, sampleRate);
    buffer.copyToChannel(samples, 0);
    const src = ctx.createBufferSource();
    src.buffer = buffer;
    src.connect(ctx.destination);
    src.onended = () => {
      if (this._playSource === src) this.stopPlayback();
    };
    this._playSource = src;
    src.start();
  }

  /** Stop any local playback and release its context. */
  stopPlayback() {
    const src = this._playSource;
    const ctx = this._playCtx;
    this._playSource = null;
    this._playCtx = null;
    if (src) {
      src.onended = null;
      try { src.stop(); } catch (_) { /* already stopped */ }
      try { src.disconnect(); } catch (_) {}
    }
    if (ctx) ctx.close().catch(() => {});
  }

  _teardown() {
    if (this._node) {
      this._node.port.onmessage = null;
      try { this._node.disconnect(); } catch (_) {}
    }
    if (this._source) { try { this._source.disconnect(); } catch (_) {} }
    if (this._sink) { try { this._sink.disconnect(); } catch (_) {} }
    if (this._stream) {
      for (const t of this._stream.getTracks()) t.stop();
    }
    if (this._ctx) this._ctx.close().catch(() => {});
    this._ctx = this._stream = this._source = this._node = this._sink = null;
  }
}
