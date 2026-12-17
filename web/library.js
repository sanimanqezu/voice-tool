// Audio library for the speak page: lists past generations (newest first) with
// play, download, and delete. Best-effort - a failure to load just leaves the
// section empty. The backend saves each /api/speak result; call refreshLibrary
// after a successful read to pull the newest in.
import * as dsApi from './dataset-api.js';

let urls = [];
function clearUrls() { for (const u of urls) URL.revokeObjectURL(u); urls = []; }

function when(ts) {
  if (!ts) return '';
  try { return new Date(ts * 1000).toLocaleString(); } catch (_) { return ''; }
}

async function play(container, id) {
  try {
    const url = await dsApi.generationAudioObjectUrl(id);
    const audio = container.querySelector('[data-lib-player]');
    // Revoke the previously-played clip's URL so repeated plays don't accumulate.
    if (audio.src && audio.src.startsWith('blob:')) {
      URL.revokeObjectURL(audio.src);
      const i = urls.indexOf(audio.src);
      if (i !== -1) urls.splice(i, 1);
    }
    urls.push(url);
    audio.hidden = false;
    audio.src = url;
    audio.play().catch(() => {});
  } catch (_) { /* ignore */ }
}

async function download(id, text) {
  try {
    const url = await dsApi.generationAudioObjectUrl(id);
    const a = document.createElement('a');
    a.href = url;
    a.download = (text || 'voice').slice(0, 24).replace(/[^\w-]+/g, '_') + '.wav';
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (_) { /* ignore */ }
}

/** Render the library into `container`. Safe to call repeatedly. */
export async function refreshLibrary(container) {
  if (!container) return;
  let gens = [];
  try { gens = await dsApi.listGenerations(); } catch (_) { return; }
  clearUrls();
  container.innerHTML = '<audio data-lib-player controls hidden></audio>';
  if (!gens.length) {
    const p = document.createElement('p');
    p.className = 'ds-empty';
    p.textContent = 'Nothing saved yet. Read a script and it will appear here.';
    container.appendChild(p);
    return;
  }
  const list = document.createElement('ul');
  list.className = 'ds-review-list';
  for (const g of gens) {
    const li = document.createElement('li');
    li.className = 'ds-review-item';
    li.innerHTML = `
      <p class="script-meta"><span class="chip">${when(g.created_at)}</span></p>
      <p class="lib-text"></p>
      <div class="ds-seg-actions">
        <button class="btn btn-quiet" data-act="play" type="button">Play</button>
        <button class="btn btn-quiet" data-act="dl" type="button">Download</button>
        <button class="btn btn-quiet" data-act="del" type="button">Delete</button>
      </div>`;
    li.querySelector('.lib-text').textContent = (g.text || '').slice(0, 160);
    li.querySelector('[data-act="play"]').addEventListener('click', () => play(container, g.id));
    li.querySelector('[data-act="dl"]').addEventListener('click', () => download(g.id, g.text));
    li.querySelector('[data-act="del"]').addEventListener('click', async () => {
      if (!window.confirm('Delete this clip?')) return;
      try { await dsApi.deleteGeneration(g.id); await refreshLibrary(container); } catch (_) { /* ignore */ }
    });
    list.appendChild(li);
  }
  container.appendChild(list);
}

export function revokeLibraryUrls() { clearUrls(); }
