// Account auth: token in localStorage, Bearer on every API call.
import { API_BASE } from './config.js';

const TOKEN_KEY = 'voice.token';

export function getToken() { return localStorage.getItem(TOKEN_KEY) || ''; }
export function setToken(t) { localStorage.setItem(TOKEN_KEY, t); }
export function clearToken() { localStorage.removeItem(TOKEN_KEY); }

export function authHeader() {
  const t = getToken();
  return t ? { Authorization: 'Bearer ' + t } : {};
}

async function postJson(path, body) {
  let res;
  window.serviceNotice && window.serviceNotice.markWaking();
  try {
    res = await fetch(API_BASE + path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
  } finally {
    window.serviceNotice && window.serviceNotice.markAwake();
  }
  let data = {};
  try { data = await res.json(); } catch (_) {}
  return { status: res.status, ok: res.ok, data };
}

// Returns { ok, status, account, reason }
export async function signup({ email, password, name, phone }) {
  const r = await postJson('/api/auth/signup', { email, password, name, phone });
  if (r.ok) { setToken(r.data.token); return { ok: true, account: r.data.account }; }
  return { ok: false, status: r.status, reason: r.data.reason || '' };
}

export async function login(email, password) {
  const r = await postJson('/api/auth/login', { email, password });
  if (r.ok) { setToken(r.data.token); return { ok: true, account: r.data.account }; }
  return { ok: false, status: r.status, reason: r.data.reason || '' };
}

// Returns the account object, or null if the token is missing/invalid.
export async function me() {
  if (!getToken()) return null;
  let res;
  window.serviceNotice && window.serviceNotice.markWaking();
  try {
    res = await fetch(API_BASE + '/api/auth/me', { headers: authHeader() });
  } finally {
    window.serviceNotice && window.serviceNotice.markAwake();
  }
  if (!res.ok) { if (res.status === 401) clearToken(); return null; }
  const data = await res.json();
  return data.account;
}

export function signOut() { clearToken(); }
