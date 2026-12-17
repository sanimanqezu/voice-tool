// Record flow: capture a take with the existing Recorder, then run it through
// the same resample -> segment -> encode pipeline the upload flow uses, so a
// recorded take and an uploaded file both land in the shared review/save UI.
//
// Browser-only (Recorder needs the mic + AudioWorklet); verified manually.
import { Recorder } from './recorder.js';
import { buildSegments } from './upload-flow.js';
import { DEFAULT_SEGMENT_CONFIG } from './segment.js';

/** A one-take recorder: start(), onLevel() for a meter, then stopAndSegment(). */
export function createRecordFlow() {
  const rec = new Recorder();
  let recording = false;
  return {
    get recording() { return recording; },
    onLevel(cb) { rec.onlevel(cb); },
    async start() {
      await rec.start();
      recording = true;
    },
    /** Stop capture and return review-ready segments (empty array if silent). */
    async stopAndSegment(config = DEFAULT_SEGMENT_CONFIG) {
      recording = false;
      const { samples, sampleRate } = rec.stop();
      if (!samples.length || !sampleRate) return [];
      return buildSegments(samples, sampleRate, config);
    },
  };
}
