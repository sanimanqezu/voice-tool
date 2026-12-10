/*
 * service-notice.js - reusable after-hours notice. Self-contained, no dependencies.
 * Pair with service-notice.css. Optional config, set BEFORE this script loads:
 *   window.SERVICE_NOTICE = {
 *     window: "09:00-17:00",          // warm window, HH:MM-HH:MM in tz
 *     tz: "Africa/Johannesburg",      // IANA timezone
 *     message: "...",                 // banner text
 *     wakingText: "...",              // transient waking text
 *     storageKey: "svc-notice-dismissed",
 *     now: "2026-12-10T20:00:00+02:00" // test override (ISO string or epoch ms)
 *   };
 * Data attributes on the script tag (data-window, data-tz, data-message) also work.
 * API: window.serviceNotice = { isWarm, shouldShow, markWaking, markAwake, dismiss }
 */
(function (root) {
  'use strict';

  var DEFAULTS = {
    window: '09:00-17:00',
    tz: 'Africa/Johannesburg',
    message: 'The server rests after hours (outside 09:00 to 17:00 South African time). ' +
      'The first request may take about a minute while it wakes up.',
    wakingText: 'Waking the server, one moment...',
    storageKey: 'svc-notice-dismissed',
  };

  function parseWindow(w) {
    var m = /^\s*(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})\s*$/.exec(w || '');
    if (!m) return null;
    return { start: (+m[1]) * 60 + (+m[2]), end: (+m[3]) * 60 + (+m[4]) };
  }

  function minutesInTz(date, tz) {
    var parts = new Intl.DateTimeFormat('en-GB', {
      timeZone: tz, hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
    }).formatToParts(date);
    var h = 0, mi = 0;
    parts.forEach(function (p) {
      if (p.type === 'hour') h = parseInt(p.value, 10) % 24;
      if (p.type === 'minute') mi = parseInt(p.value, 10);
    });
    return h * 60 + mi;
  }

  // Pure: is `date` inside the warm window, judged in timezone `tz`?
  // Window is start-inclusive, end-exclusive; start > end wraps midnight.
  function isWarm(date, win, tz) {
    var w = parseWindow(win);
    if (!w) return true; // bad config: stay quiet
    var t;
    try { t = minutesInTz(date, tz); } catch (e) { return true; }
    if (w.start === w.end) return true;
    return w.start < w.end ? (t >= w.start && t < w.end) : (t >= w.start || t < w.end);
  }

  function shouldShow(date, win, tz) { return !isWarm(date, win, tz); }

  var api = { isWarm: isWarm, shouldShow: shouldShow, markWaking: noop, markAwake: noop, dismiss: noop };
  function noop() {}
  root.serviceNotice = api;

  var doc = root.document;
  if (!doc) { // node: expose pure functions only
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
    return;
  }

  var script = doc.currentScript;
  var data = (script && script.dataset) || {};
  var cfg = {};
  var user = root.SERVICE_NOTICE || {};
  Object.keys(DEFAULTS).forEach(function (k) {
    cfg[k] = user[k] || data[k] || DEFAULTS[k];
  });

  function nowDate() {
    if (user.now !== undefined && user.now !== null) {
      var d = new Date(user.now);
      if (!isNaN(d.getTime())) return d;
    }
    return new Date();
  }

  function dismissed() {
    try { return root.sessionStorage.getItem(cfg.storageKey) === '1'; } catch (e) { return false; }
  }

  var banner = null;
  var pill = null;
  var waking = 0;

  function el(tag, cls, text) {
    var e = doc.createElement(tag);
    e.className = cls;
    if (text) e.textContent = text;
    return e;
  }

  function dismiss() {
    try { root.sessionStorage.setItem(cfg.storageKey, '1'); } catch (e) { /* ignore */ }
    if (banner && banner.parentNode) banner.parentNode.removeChild(banner);
    banner = null;
  }

  function buildBanner() {
    banner = el('div', 'svc-notice');
    banner.setAttribute('role', 'region');
    banner.setAttribute('aria-label', 'Service hours notice');
    banner.appendChild(el('p', 'svc-notice__text', cfg.message));
    var btn = el('button', 'svc-notice__close', '×');
    btn.type = 'button';
    btn.setAttribute('aria-label', 'Dismiss service hours notice');
    btn.addEventListener('click', dismiss);
    banner.addEventListener('keydown', function (ev) { if (ev.key === 'Escape') dismiss(); });
    banner.appendChild(btn);
    doc.body.insertBefore(banner, doc.body.firstChild);
  }

  function ensurePill() {
    if (pill) return pill;
    pill = el('div', 'svc-notice-waking');
    pill.setAttribute('role', 'status');
    pill.setAttribute('aria-live', 'polite');
    doc.body.appendChild(pill);
    return pill;
  }

  // Shown only if the request is still pending after SHOW_DELAY_MS, so fast
  // requests never flash the message.
  var SHOW_DELAY_MS = 1500;
  var showTimer = null;

  function markWaking() {
    waking += 1;
    if (waking > 1 || showTimer || !doc.body) return;
    showTimer = setTimeout(function () {
      showTimer = null;
      if (waking > 0) {
        var p = ensurePill();
        p.textContent = cfg.wakingText;
        p.classList.add('is-on');
      }
    }, SHOW_DELAY_MS);
  }

  function markAwake() {
    waking = Math.max(0, waking - 1);
    if (waking === 0) {
      if (showTimer) { clearTimeout(showTimer); showTimer = null; }
      if (pill) { pill.classList.remove('is-on'); pill.textContent = ''; }
    }
  }

  api.markWaking = markWaking;
  api.markAwake = markAwake;
  api.dismiss = dismiss;

  function init() {
    ensurePill(); // live region exists before it is first filled, so it is announced
    if (shouldShow(nowDate(), cfg.window, cfg.tz) && !dismissed()) buildBanner();
  }

  if (doc.body) init();
  else doc.addEventListener('DOMContentLoaded', init);
})(typeof window !== 'undefined' ? window : globalThis);
