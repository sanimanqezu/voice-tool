// Pure script helpers for the Speak page. No browser APIs, so Node can unit-test
// them (see script-util.test.js). Shared by speak.js.

export const WORDS_PER_SEC = 2.4; // conversational read pace (matches passage.js)

/** Split on sentence ends, pack into chunks <= max, hard-split oversize sentences. */
export function splitText(text, max = 600) {
  text = text.trim();
  if (!text) return [];
  const sentences = text.match(/[^.!?\n]+[.!?]*["')\]]*\s*|\n+/g) || [text];
  const chunks = [];
  let cur = '';
  const flush = () => { if (cur.trim()) chunks.push(cur.trim()); cur = ''; };
  for (let s of sentences) {
    while (s.length > max) {
      let cut = s.lastIndexOf(' ', max);
      if (cut < max * 0.5) cut = max;
      flush();
      chunks.push(s.slice(0, cut).trim());
      s = s.slice(cut);
    }
    if ((cur + s).length > max) flush();
    cur += s;
  }
  flush();
  return chunks.filter(Boolean);
}

/** Quick read estimate for a script: character count, word count, approx spoken
 *  seconds, and how many /api/speak parts it will be sent in. */
export function estimateScript(text, max = 600) {
  const words = (text.trim().match(/\S+/g) || []).length;
  return {
    chars: text.length,
    words,
    seconds: Math.round(words / WORDS_PER_SEC),
    parts: splitText(text, max).length,
  };
}

/** "1 part" / "2 parts" - pick the right noun form for a count. */
export function plural(n, singular, pluralForm = singular + 's') {
  return n === 1 ? singular : pluralForm;
}

/** "1:05" / "0:48" from seconds, for display. */
export function formatDuration(seconds) {
  seconds = Math.max(0, Math.round(seconds));
  const m = Math.floor(seconds / 60);
  const s = String(seconds % 60).padStart(2, '0');
  return `${m}:${s}`;
}
