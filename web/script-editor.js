// Script editor: manage the teleprompter lines stored on the server.
// The server cleans every line on save, so the list shown afterwards is
// always the list the server returned, never what was typed.

export function createScriptEditor({ root, api, isAuthError, onSaved, onClose }) {
  const $ = (sel) => root.querySelector(sel);
  const listEl = $('[data-lines]');
  const addInput = $('[data-add-input]');
  const addBtn = $('[data-add]');
  const saveBtn = $('[data-save]');
  const closeBtn = $('[data-close]');
  const statusEl = $('[data-status]');
  const countEl = $('[data-count]');

  let lines = [];
  let busy = false;

  function setStatus(text, kind) {
    statusEl.textContent = text || '';
    statusEl.className = 'notice' + (kind ? ' notice-' + kind : '');
  }

  function setBusy(value) {
    busy = value;
    saveBtn.disabled = value;
    addBtn.disabled = value;
    closeBtn.disabled = value;
  }

  function render(focusIndex) {
    listEl.replaceChildren();
    lines.forEach((text, i) => {
      const li = document.createElement('li');
      li.className = 'script-line';
      const input = document.createElement('input');
      input.type = 'text';
      input.value = text;
      input.setAttribute('aria-label', 'Line ' + (i + 1));
      input.addEventListener('input', () => { lines[i] = input.value; });
      const rm = document.createElement('button');
      rm.type = 'button';
      rm.className = 'btn btn-quiet';
      rm.textContent = 'Remove';
      rm.setAttribute('aria-label', 'Remove line ' + (i + 1));
      rm.addEventListener('click', () => {
        lines.splice(i, 1);
        render(Math.min(i, lines.length - 1));
        setStatus('Line removed. Save to keep the change.');
      });
      li.append(input, rm);
      listEl.append(li);
    });
    countEl.textContent = lines.length + (lines.length === 1 ? ' line' : ' lines');
    if (typeof focusIndex === 'number' && focusIndex >= 0) {
      const el = listEl.querySelectorAll('input')[focusIndex];
      if (el) el.focus();
    }
  }

  function addLine() {
    const text = addInput.value.trim();
    if (!text) { setStatus('Type a line to add first.', 'warn'); addInput.focus(); return; }
    lines.push(text);
    addInput.value = '';
    render();
    setStatus('Line added. Save to keep the change.');
    addInput.focus();
  }

  addBtn.addEventListener('click', addLine);
  addInput.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') { e.preventDefault(); addLine(); }
  });

  saveBtn.addEventListener('click', async () => {
    if (busy) return;
    if (!lines.some((l) => l.trim())) { setStatus('Add a line first. The script cannot be empty.', 'warn'); return; }
    setBusy(true);
    setStatus('Saving.');
    try {
      const res = await api('/api/prompts', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ prompts: lines }),
      });
      if (!res.ok) throw new Error('status ' + res.status);
      const data = await res.json();
      lines = (data.prompts || []).map(String);
      render();
      setStatus('Saved. ' + lines.length + (lines.length === 1 ? ' line' : ' lines') +
        ', written the way they are spoken.', 'ok');
      if (onSaved) {
        try {
          await onSaved(lines);
        } catch (err) {
          if (isAuthError(err)) return;
          // The save itself worked; only the booth refresh failed.
          setStatus('Saved, but the booth could not refresh. Reload the page.', 'warn');
        }
      }
    } catch (err) {
      if (isAuthError(err)) return;
      setStatus('The script could not be saved. Check the connection, then save again.', 'warn');
    } finally {
      setBusy(false);
    }
  });

  closeBtn.addEventListener('click', () => { if (onClose) onClose(); });

  return {
    async open() {
      setBusy(true);
      setStatus('Loading.');
      lines = [];
      render();
      try {
        const res = await api('/api/prompts');
        if (!res.ok) throw new Error('status ' + res.status);
        const data = await res.json();
        lines = (data.prompts || []).map(String);
        render();
        setStatus('');
      } catch (err) {
        if (isAuthError(err)) return;
        setStatus('The script could not be loaded. Go back and try again.', 'warn');
      } finally {
        setBusy(false);
      }
      addInput.focus();
    },
  };
}
