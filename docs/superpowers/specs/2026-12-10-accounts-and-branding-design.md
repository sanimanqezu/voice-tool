# voice-tool accounts + per-account voices + branding - design

## Intent and why

Today voice-tool opens on a single shared passphrase and has no identity, no
branding beyond a bare title, and a numbered teleprompter. The owner wants it to
feel like a real product: a normal sign-up / login / sign-out flow with a profile
menu (styled like the barberflow app's), a logo, a header and a footer, a read
flow that shows freshly generated text instead of a numbered prompt list, and -
crucially - **each account clones and speaks in its own voice**. Separate accounts
only make sense for a voice tool if each person gets their own voice.

The site is effectively unknown, so open sign-up is low-risk. A small hard cap
(default 5) keeps it from growing into something that needs real infrastructure
before that is a deliberate decision.

## Goals

- A normal account system: **sign up** (email + password + name, optional phone),
  **log in**, **log out**, and a **profile menu** (initials avatar + dropdown with
  the account's details and a Sign out action), visually matching barberflow's
  `ProfileMenu`.
- A **hard cap of N accounts** (configurable, default 5). Sign-up past the cap is
  refused with a clear "sign-ups are closed" message. Sign-up is **open** (not
  locked to the owner).
- The login replaces today's raw passphrase gate in the **browser**.
- **Per-account voices**: each account has its own recordings, its own cloned
  voice, and its own live Colab session. One account's audio never touches another's.
- A **logo** (wordmark + mark), a **header** carrying the logo and the profile
  menu, and a **footer**, across the Record and Speak pages.
- The read flow shows a **freshly generated ~1-minute passage** each session (no
  "Prompt X of Y" counter), and recording is **rejected below 60 seconds**
  (enforced in the browser and re-checked on the backend).

## Non-goals / anti-goals

- **Not** a new database or a hosted auth vendor. Accounts and per-account voice
  data live in the existing B2 bucket, consistent with voice-tool's storage-only
  architecture.
- **Not** email verification, password reset, "remember me", OAuth, or roles.
  Future work, out of scope now.
- **Not** sharing one voice across accounts (the previous draft's call, reversed by
  the owner).
- **Not** running more than one Colab session per account at a time (last
  registration wins, as today).

## Constraints

- Backend stays CPU-light and dependency-light (Render free, 512 MB). Password
  hashing uses `hashlib.scrypt`; token signing uses `hmac`/`hashlib` - both stdlib,
  **no new dependency**.
- Frontend stays vanilla HTML/CSS/JS (no React/Tailwind); barberflow's design is
  **ported** to the existing CSS, not imported.
- Secrets via the vault pattern: a new `AUTH_TOKEN_SECRET` (token-signing key) and
  `MAX_ACCOUNTS` (cap). `VOICE_PASSPHRASE` is retired from the request path once
  accounts land (tokens replace it); kept only if some machine path still needs it.
- No em dash in any user-visible copy; plain hyphen only.
- Security-sensitive surface (password handling, token signing, per-account
  isolation): built carefully; called out below.

## Approaches considered

### Account storage + auth
- **A - Object-store accounts + signed token (CHOSEN).** Accounts as JSON in B2;
  `scrypt` password hashing; an HMAC-signed token replaces the browser passphrase.
  No new infrastructure, reuses the vault, fits the architecture. Trade-off: auth is
  hand-rolled, so done with care (constant-time compares, per-password salt, expiry).
- **B - Hosted auth provider.** Rejected: a new vendor + SDK for <=5 users, fights
  the vanilla-JS frontend.
- **C - Keep the passphrase as the password, cosmetics only.** Rejected: not the
  normal sign-up / login the owner asked for.

### How Colab acts for a specific account (per-account voices)
The notebook must download one account's clips and register that account's live
voice. It needs to authenticate **as that account**.
- **Token copy (CHOSEN).** The signed-in user copies a per-account **Colab token**
  from their profile and pastes it into the notebook; the notebook uses it as the
  Bearer for `/api/download` and `/api/voice/endpoint`, which are now account-scoped
  by the token. Keeps passwords out of Colab; each user runs their own Colab.
  Trade-off: one extra copy-paste step and a token to show in the UI.
- **Email + password in the notebook.** Simpler UI (no token), but puts the account
  password into a Colab form. Rejected: worse hygiene for the same result.
- **Shared passphrase (today's model).** Rejected: cannot tell accounts apart, so it
  cannot scope per-account.

## The how (decided)

### Storage layout (B2)
- Accounts: single object `accounts/index.json` = `{"accounts":[{id, email, name,
  phone, pw_salt, pw_hash, scrypt_params, created_at}]}`. Low volume, one Render
  worker, so one guarded object is simpler than per-account files; writes serialized
  with the existing `_write_lock`. Email lowercased + unique; cap enforced on write.
- Per-account voice data is **namespaced by account id**: clips and dataset under
  `accounts/<id>/dataset/...`, the live endpoint at `accounts/<id>/voice/endpoint.json`.
  The current global `dataset/` and `voice/endpoint.json` become the Phase-1 owner's
  data, migrated under the owner's id in Phase 2.

### Backend (FastAPI)
- `accounts.py`: `load`, `create(... max_accounts ...)` (raises `EmailTaken`,
  `CapReached`, `InvalidInput`), `verify(email, password) -> account | None`,
  `get(id)`. Password: `scrypt`, random 16-byte salt per account, `compare_digest`.
- `session.py`: `issue(account_id, now, secret, ttl)`, `verify(token, now, secret)
  -> account_id | None`. Token = base64url(`{"sub":id,"exp":...}`) + "." +
  base64url(HMAC-SHA256); constant-time compare; expiry checked. Browser TTL ~7d;
  the Colab token is the same mechanism with a longer TTL (e.g. 30d).
- Auth routes (ungated): `POST /api/auth/signup`, `POST /api/auth/login` ->
  `{token, account}` (never the hash); `GET /api/auth/me` -> `{account}`;
  `GET /api/auth/colab-token` -> `{token}` (longer TTL, for the notebook).
- `require_account` dependency: resolves `Authorization: Bearer <token>` to an
  account, 401 otherwise, and **injects the account id**. The voice/booth endpoints
  (`/api/clips`, `/api/download`, `/api/progress`, `/api/prompts`, `/api/speak`,
  `/api/voice/status`, `/api/voice/endpoint`) key their storage paths off that id,
  so every request is scoped to the caller's account.

### Frontend (vanilla JS)
- `auth.js`: token in `localStorage` (`voice.token`); `signup`, `login`, `me`,
  `signOut`. On boot, a token -> `me()` -> enter app; else the auth view.
- Auth view replaces the passphrase gate: a login form and a sign-up form (toggle).
  Errors: 401 wrong credentials, 409 email taken, 403 sign-ups closed.
- `api()` in `app.js`/`speak.js` sends `Authorization: Bearer`; a 401 clears the
  token and returns to the auth view.
- Header: logo left, profile menu right (initials avatar, name, chevron; dropdown
  with name/email/phone, a "Copy Colab token" action, and a red Sign out). Footer:
  wordmark, the F5-TTS/NOTICE credit line, a copyright line. Logo: inline SVG
  wordmark + a simple mic/wave mark; name and look shown as browser mockups.

### Colab notebook (per-account)
- `voice_clone.ipynb` config takes the pasted **Colab token** (not the passphrase);
  `backend_client` sends it as `Authorization: Bearer`. Everything else (download
  clips, build reference, serve `/speak`, cloudflared tunnel, `register_endpoint`,
  heartbeat) is unchanged except it is now scoped to that account by the token.

### Read-flow change
- `prompts.js`: generate a fresh passage (~1 min of reading) from a built-in
  sentence bank, different each session; shown as the teleprompter and used as the
  exact transcript. Drop the "Prompt X of Y" counter (`app.js:331`); the booth
  becomes a single read.
- 60-second minimum: Stop/Accept disabled until the timer passes 60s; `/api/clips`
  re-checks duration and returns 422 below the floor.

## Phases (build order)

1. **Phase 1 - accounts + app shell.** `accounts.py`, `session.py`, auth routes,
   `require_account`; `auth.js` + auth view; header + profile menu + footer + logo;
   browser moves to Bearer tokens. The existing single voice stays global behind the
   login so the app still works end to end. Deliverable: sign up (to the cap), log
   in, profile, sign out.
2. **Phase 2 - per-account voices.** Namespace clips/dataset/endpoint by account id;
   scope every voice/booth endpoint to the token's account; add
   `GET /api/auth/colab-token` + the profile "Copy Colab token" action; update the
   notebook/`backend_client` to use the token. Migrate the owner's existing data
   under their id. Deliverable: two accounts clone and speak in two different voices.
3. **Phase 3 - generated read + 60s minimum.** `prompts.js` passage generator, drop
   the counter, enforce the 60s floor in browser and backend.

## Left to the builder

- Exact wordmark text/name and logo glyph (owner picks from mockups).
- Sentence-bank contents and passage length tuning to land near ~1 minute.
- Auth-view layout (single toggling card vs two views) within the described behavior.
- `scrypt` cost parameters (sensible interactive defaults; documented in the record).
- Token TTLs (browser vs Colab) within the described mechanism.

## Security notes for the owner

- Passwords are salted + `scrypt`-hashed, never stored or logged in plaintext.
- Tokens are HMAC-signed with a vault secret and expire; `AUTH_TOKEN_SECRET` must be
  strong, random, and never committed. The Colab token is longer-lived - treat it
  like a password; signing out does not revoke an already-issued token (no
  server-side session store yet).
- Per-account isolation is enforced only by scoping storage paths to the token's
  account id; a path-building bug would cross accounts, so that code gets tests.
- Open sign-up capped at 5 means the first five visitors can take the slots. The
  site is unknown, so this is accepted; revisit if it gets traffic.
- No reset/verification yet: a forgotten password means re-provisioning the account
  object. Acceptable at <=5 known users.
