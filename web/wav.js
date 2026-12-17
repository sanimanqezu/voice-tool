// WAV encoding + 24 kHz resample. The encoding half is pure and Node-testable
// (see wav.test.js); resampleTo24k uses OfflineAudioContext and is browser-only.

export const TRAINING_RATE = 24000;

/** Clamp Float32 samples to [-1, 1] and scale to signed 16-bit PCM. */
export function floatToPcm16(float32) {
  const out = new Int16Array(float32.length);
  for (let i = 0; i < float32.length; i++) {
    let s = float32[i];
    if (s > 1) s = 1;
    else if (s < -1) s = -1;
    // Asymmetric full-scale: positive max 32767, negative min -32768.
    out[i] = s < 0 ? Math.round(s * 32768) : Math.round(s * 32767);
  }
  return out;
}

/** Encode mono Float32 samples as a 16-bit PCM WAV (44-byte RIFF header). */
export function encodeWav(float32, sampleRate) {
  const pcm = floatToPcm16(float32);
  const dataBytes = pcm.length * 2;
  const buf = new ArrayBuffer(44 + dataBytes);
  const dv = new DataView(buf);
  const writeStr = (offset, str) => {
    for (let i = 0; i < str.length; i++) dv.setUint8(offset + i, str.charCodeAt(i));
  };
  writeStr(0, 'RIFF');
  dv.setUint32(4, 36 + dataBytes, true); // ChunkSize
  writeStr(8, 'WAVE');
  writeStr(12, 'fmt ');
  dv.setUint32(16, 16, true); // Subchunk1Size (PCM)
  dv.setUint16(20, 1, true); // AudioFormat = PCM
  dv.setUint16(22, 1, true); // NumChannels = mono
  dv.setUint32(24, sampleRate, true); // SampleRate
  dv.setUint32(28, sampleRate * 2, true); // ByteRate = rate * blockAlign
  dv.setUint16(32, 2, true); // BlockAlign = channels * bytesPerSample
  dv.setUint16(34, 16, true); // BitsPerSample
  writeStr(36, 'data');
  dv.setUint32(40, dataBytes, true); // Subchunk2Size
  let offset = 44;
  for (let i = 0; i < pcm.length; i++, offset += 2) dv.setInt16(offset, pcm[i], true);
  return new Uint8Array(buf);
}

/**
 * Resample mono Float32 samples to 24 kHz using OfflineAudioContext.
 * Browser-only (OfflineAudioContext is not available in Node) - not unit-tested.
 */
export async function resampleTo24k(float32, srcRate) {
  if (srcRate === TRAINING_RATE) return float32;
  const frames = Math.ceil((float32.length * TRAINING_RATE) / srcRate);
  const OAC = window.OfflineAudioContext || window.webkitOfflineAudioContext;
  const ctx = new OAC(1, frames, TRAINING_RATE);
  const src = ctx.createBuffer(1, float32.length, srcRate);
  src.copyToChannel(float32, 0);
  const node = ctx.createBufferSource();
  node.buffer = src;
  node.connect(ctx.destination);
  node.start();
  const rendered = await ctx.startRendering();
  return rendered.getChannelData(0);
}
