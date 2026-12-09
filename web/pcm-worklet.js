// AudioWorkletProcessor: forwards mono (channel 0) Float32 frames to the main
// thread and periodically posts an RMS level for a live meter.
//
// Message contract (worklet -> main thread, via this.port):
//   { type: 'frame', samples: Float32Array }  // transferred (ArrayBuffer moved)
//   { type: 'level', rms: number }            // 0..1, roughly every 50 ms
class PcmCaptureProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this._sumSquares = 0;
    this._count = 0;
    // Report a level about every 50 ms (sampleRate is a worklet global).
    this._levelEvery = Math.max(128, Math.round(sampleRate * 0.05));
  }

  process(inputs) {
    const input = inputs[0];
    if (!input || input.length === 0 || !input[0]) {
      return true; // no input connected yet; keep alive
    }
    const channel = input[0];
    // Copy: the engine reuses the underlying buffer between calls.
    const copy = new Float32Array(channel);

    for (let i = 0; i < copy.length; i++) {
      this._sumSquares += copy[i] * copy[i];
    }
    this._count += copy.length;

    this.port.postMessage({ type: 'frame', samples: copy }, [copy.buffer]);

    if (this._count >= this._levelEvery) {
      const rms = Math.sqrt(this._sumSquares / this._count);
      this.port.postMessage({ type: 'level', rms: Math.min(1, rms) });
      this._sumSquares = 0;
      this._count = 0;
    }
    return true;
  }
}

registerProcessor('pcm-capture', PcmCaptureProcessor);
