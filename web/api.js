// Shared authenticated fetch wrapper, extracted from the app.js api() pattern so
// the dataset/generation client can reuse it. app.js keeps its own copy (left
// untouched on purpose); new modules import this one.
import { API_BASE } from './config.js';
import { authHeader, clearToken } from './auth.js';

export class AuthError extends Error {}

/**
 * fetch(API_BASE + path) with the Bearer header attached and the service-notice
 * wake markers toggled. On 401 it clears the token and throws AuthError so the
 * caller can send the user back to sign-in.
 */
export async function api(path, options = {}) {
  const headers = Object.assign({}, options.headers, authHeader());
  if (typeof window !== 'undefined' && window.serviceNotice) window.serviceNotice.markWaking();
  let res;
  try {
    res = await fetch(API_BASE + path, Object.assign({}, options, { headers }));
  } finally {
    if (typeof window !== 'undefined' && window.serviceNotice) window.serviceNotice.markAwake();
  }
  if (res.status === 401) {
    clearToken();
    // Token missing/expired: send the user back to the booth to sign in again.
    // (Callers catch AuthError too, but the redirect is the reliable recovery.)
    if (typeof window !== 'undefined' && window.location) window.location.href = '/';
    throw new AuthError('unauthorized');
  }
  return res;
}
