// Site header: logo + profile menu (initials avatar, dropdown, sign out).
// Ported in spirit from barberflow's ProfileMenu.
import { API_BASE } from './config.js';
import { authHeader } from './auth.js';

function initials(name, email) {
  const base = (name || email || '?').trim();
  const parts = base.split(/\s+/).filter(Boolean);
  if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
  return base.slice(0, 2).toUpperCase();
}

// account: {name,email,phone}. opts.onSignOut: () => void.
export function initHeader(account, opts = {}) {
  const header = document.getElementById('site-header');
  if (!header || !account) return;
  header.hidden = false;

  const avatar = header.querySelector('[data-avatar]');
  const menuName = header.querySelector('[data-name]');
  const menuEmail = header.querySelector('[data-email]');
  const menuPhone = header.querySelector('[data-phone]');
  const btn = header.querySelector('[data-profile-btn]');
  const menu = header.querySelector('[data-profile-menu]');
  const signOut = header.querySelector('[data-signout]');

  // Make the dataset manager reachable from every page that shows the header.
  if (menu && !menu.querySelector('[data-ds-link]')) {
    const link = document.createElement('a');
    link.className = 'profile-item';
    link.href = '/datasets';
    link.setAttribute('role', 'menuitem');
    link.setAttribute('data-ds-link', '');
    link.textContent = 'Dataset manager';
    menu.insertBefore(link, menu.firstChild);
  }

  if (avatar) avatar.textContent = initials(account.name, account.email);
  if (menuName) menuName.textContent = account.name || '';
  if (menuEmail) menuEmail.textContent = account.email || '';
  if (menuPhone) {
    if (account.phone) { menuPhone.textContent = account.phone; menuPhone.hidden = false; }
    else menuPhone.hidden = true;
  }

  const close = () => { menu.hidden = true; btn.setAttribute('aria-expanded', 'false'); };
  const toggle = () => {
    const open = menu.hidden;
    menu.hidden = !open;
    btn.setAttribute('aria-expanded', String(open));
  };
  btn.addEventListener('click', (e) => { e.stopPropagation(); toggle(); });
  document.addEventListener('click', (e) => {
    if (!menu.hidden && !menu.contains(e.target) && e.target !== btn) close();
  });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && !menu.hidden) { close(); btn.focus(); }
  });
  if (signOut) signOut.addEventListener('click', () => { close(); opts.onSignOut && opts.onSignOut(); });

  const copyColab = header.querySelector('[data-copy-colab]');
  if (copyColab) {
    copyColab.addEventListener('click', async () => {
      const label = 'Copy Colab token';
      copyColab.textContent = 'Getting token...';
      try {
        const res = await fetch(API_BASE + '/api/auth/colab-token', { headers: authHeader() });
        if (!res.ok) throw new Error('status ' + res.status);
        const token = (await res.json()).token;
        await navigator.clipboard.writeText(token);
        copyColab.textContent = 'Copied to clipboard';
      } catch (_) {
        copyColab.textContent = 'Could not copy - try again';
      }
      setTimeout(() => { copyColab.textContent = label; }, 2500);
    });
  }
}

export function hideHeader() {
  const header = document.getElementById('site-header');
  if (header) header.hidden = true;
}
