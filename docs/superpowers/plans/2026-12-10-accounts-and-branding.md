# voice-tool accounts + per-account voices + branding - Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give voice-tool a normal sign-up / login / sign-out flow with a profile menu, a logo/header/footer, per-account voices (each account clones and speaks in its own voice), and a generated ~1-minute read with a 60-second minimum.

**Architecture:** Accounts live as JSON in the existing B2 bucket (no database). Passwords are `scrypt`-hashed; an HMAC-signed token replaces the browser passphrase. Voice data is namespaced by account id. The Colab notebook authenticates with a per-account "Colab token". Backend is FastAPI; frontend is vanilla HTML/CSS/JS.

**Tech Stack:** Python 3.11 stdlib only for auth (`hashlib.scrypt`, `hmac`, `base64`, `json`); FastAPI; vanilla JS/HTML/CSS; existing `storage` abstraction (LocalStorage/S3Storage).

**Spec:** docs/superpowers/specs/2026-12-10-accounts-and-branding-design.md

## Global Constraints

- No new runtime dependency. Password hashing = `hashlib.scrypt`; token signing = `hmac`/`hashlib`/`base64`/`json` (all stdlib). Verify `requirements.txt` is unchanged.
- No database and no hosted auth vendor. Accounts + voice data live in the B2 bucket via the `storage` Protocol.
- New settings from env (vault): `AUTH_TOKEN_SECRET` (token-signing key), `MAX_ACCOUNTS` (int, default 5). Never log or commit secrets.
- Per-account isolation is by storage-path scoping to the token's account id. A path-building bug crosses accounts; that code gets tests.
- `VOICE_PASSPHRASE` is retained ONLY as the backend->Colab `/speak` machine secret (used in `_post_speak` and validated inside the notebook). It is removed from the browser->backend path.
- Passwords and tokens never appear in responses, logs, or commits.
- No em dash in any user-visible copy; use a plain hyphen. Commits show only the repo owner's name (no co-author / generated-by trailer).
- Frontend has no JS test runner; frontend-only tasks are verified manually against the running app. Backend uses pytest (`server/.venv`).

## Review Focus

- **Cross-account leak:** a request with account A's token must never read or write account B's clips, dataset, live endpoint, or speak. Exercised in Task 8; the path-scoping helper is unit-tested in Task 7.
- **Token forgery / expiry:** a tampered signature, a wrong-secret token, or an expired token must be rejected (401), never resolve to an account. Task 1 + Task 4.
- **Cap enforcement:** sign-up number N+1 past `MAX_ACCOUNTS` is refused (403), and a duplicate email is refused (409), with nothing written. Task 2 + Task 4.
- **60-second bypass:** a clip under 60s posted directly to `/api/clips` (bypassing the browser) is rejected (422). Task 11.
- **Password disclosure:** the stored account object and every API response exclude the password hash and salt; a bad login cannot distinguish "no such email" from "wrong password" in timing beyond the hash compare. Task 2 + Task 4.

---

# Phase 1 - accounts + app shell

The existing single voice stays global behind the login so the app still works end to end. `require_account` is dual-mode (token OR passphrase) this phase, so the current Colab session keeps working unchanged; Phase 2 tightens it.

### Task 1: `session.py` - signed tokens

**Files:**
- Create: `server/session.py`
- Test: `server/tests/test_session.py`

**Interfaces:**
- Produces: `issue(account_id: str, now: float, secret: str, ttl: float) -> str`; `verify(token: str, now: float, secret: str) -> str | None` (returns account id or None). Token = `b64url(json{"sub","exp"})` + "." + `b64url(hmac_sha256(secret, payload))`, using `hmac.compare_digest`.

- [ ] **Step 1:** Write failing tests: `test_issue_then_verify_roundtrips` (verify returns the id within ttl); `test_tampered_payload_rejected` (flip a byte -> None); `test_wrong_secret_rejected`; `test_expired_rejected` (verify at now > exp -> None); `test_malformed_token_rejected` (no dot / bad base64 -> None).
- [ ] **Step 2:** Run `pytest tests/test_session.py -v`; expect fail (module missing).
- [ ] **Step 3:** Implement `session.py` per the interface.
- [ ] **Step 4:** Run tests; expect pass.
- [ ] **Step 5:** Commit.

### Task 2: `accounts.py` - account store

**Files:**
- Create: `server/accounts.py`
- Test: `server/tests/test_accounts.py`

**Interfaces:**
- Consumes: `storage` Protocol (`get` raises `KeyError` when absent).
- Produces: key `accounts/index.json` = `{"accounts":[{id, email, name, phone, pw_salt, pw_hash, scrypt_n, scrypt_r, scrypt_p, created_at}]}`. Functions: `load(storage) -> list[dict]`; `create(storage, email, password, name, phone, max_accounts, now) -> dict` (raises `EmailTaken`, `CapReached`, `InvalidInput`; returns the public account dict without secrets); `verify(storage, email, password) -> dict | None`; `get(storage, account_id) -> dict | None`; `public(account) -> dict` (strips `pw_*`). `id` is a short random hex; email lowercased/trimmed; password hashed with `hashlib.scrypt` + a random 16-byte salt.

- [ ] **Step 1:** Write failing tests (LocalStorage fixture): `test_create_then_verify_roundtrips`; `test_verify_wrong_password_is_none`; `test_verify_unknown_email_is_none`; `test_duplicate_email_raises_EmailTaken` (case-insensitive); `test_cap_reached_raises` (create `max_accounts`, next raises `CapReached`, index unchanged); `test_invalid_input_raises` (empty email/password/name); `test_stored_record_has_no_plaintext_password` (password string not in the stored bytes); `test_public_strips_secrets`.
- [ ] **Step 2:** Run; expect fail.
- [ ] **Step 3:** Implement `accounts.py`. Reuse the caller's `_write_lock` for serialization (create is read-modify-write).
- [ ] **Step 4:** Run; expect pass.
- [ ] **Step 5:** Commit.

### Task 3: settings for auth

**Files:**
- Modify: `server/config.py`
- Test: `server/tests/test_config.py` (create if absent)

**Interfaces:**
- Produces: `Settings.auth_token_secret: str | None` (from `AUTH_TOKEN_SECRET`); `Settings.max_accounts: int` (from `MAX_ACCOUNTS`, default 5).

- [ ] **Step 1:** Write failing tests: `test_max_accounts_defaults_to_5`; `test_max_accounts_parsed_from_env`; `test_auth_token_secret_read_from_env`.
- [ ] **Step 2:** Run; expect fail.
- [ ] **Step 3:** Add the two fields to `Settings` and `get_settings()`.
- [ ] **Step 4:** Run; expect pass.
- [ ] **Step 5:** Commit.

### Task 4: auth routes + `require_account`

**Files:**
- Modify: `server/serve.py`
- Test: `server/tests/test_api.py`

**Interfaces:**
- Consumes: Task 1 `session`, Task 2 `accounts`, Task 3 settings.
- Produces: `POST /api/auth/signup {email,password,name,phone?}` -> 200 `{token, account}` | 409 `EmailTaken` | 403 `CapReached` | 422 `InvalidInput`. `POST /api/auth/login {email,password}` -> 200 `{token, account}` | 401. `GET /api/auth/me` (Bearer) -> 200 `{account}` | 401. Dependency `require_account(authorization, x_voice_passphrase) -> str | None`: valid Bearer token -> account id; else correct passphrase -> `None` (owner/global); else 401. Replace `require_passphrase` with `require_account` on `/api/prompts` (GET/PUT), `/api/progress`, `/api/noise`, `/api/clips`, `/api/speak`. Keep `require_passphrase` on `/api/voice/endpoint` and `/api/download` this phase; `/api/voice/status` stays ungated. Add `X-Voice-Passphrase`, `Authorization` to CORS `allow_headers`.

- [ ] **Step 1:** Write failing tests (extend the `client` fixture with `AUTH_TOKEN_SECRET`, `MAX_ACCOUNTS=2`): `test_signup_then_me_roundtrips`; `test_signup_duplicate_email_409`; `test_signup_cap_reached_403`; `test_signup_invalid_422`; `test_login_good_and_bad` (200/401); `test_me_requires_valid_token` (missing/expired/tampered -> 401); `test_gated_endpoint_accepts_token`; `test_gated_endpoint_still_accepts_passphrase`.
- [ ] **Step 2:** Run; expect fail.
- [ ] **Step 3:** Implement the routes and `require_account`; wire the dependency swaps.
- [ ] **Step 4:** Run `pytest -q`; expect pass (whole suite green).
- [ ] **Step 5:** Commit.

### Task 5: frontend auth (login / signup / signout)

**Files:**
- Create: `web/auth.js`
- Modify: `web/index.html` (replace the passphrase gate with an auth view), `web/app.js` (Bearer token in `api()`, boot via `me()`), `web/speak.js` (Bearer token), `web/speak.html`
- Verify: manual (no JS test runner)

**Interfaces:**
- Consumes: Task 4 routes.
- Produces: `auth.js` exporting `getToken/setToken/clearToken`, `signup(b)`, `login(email,password)`, `me()`, `signOut()`; token in `localStorage['voice.token']`.

- [ ] **Step 1:** Implement `auth.js`.
- [ ] **Step 2:** Replace `#view-gate` with `#view-auth`: a login form and a sign-up form (toggle). Map errors 401/409/403/422 to copy ("sign-ups are closed" for 403).
- [ ] **Step 3:** In `app.js`/`speak.js`, send `Authorization: Bearer <token>`; on boot, a token -> `me()` -> enter; else show auth. A 401 clears the token and returns to the auth view.
- [ ] **Step 4:** Manual verification: sign up to the cap, log in, reload stays logged in, 401 returns to login. Record the steps run.
- [ ] **Step 5:** Commit.

### Task 6: logo, header, footer, profile menu

**Files:**
- Create: `web/profile-menu.js`, `web/logo.svg` (or inline SVG partial)
- Modify: `web/index.html`, `web/speak.html`, `web/styles.css`
- Verify: manual (mockups shown to the owner for logo/name)

**Interfaces:**
- Consumes: `auth.js` (`me()` account, `signOut`).
- Produces: a header (logo left; profile menu right: initials avatar + name + chevron; dropdown with name/email/phone, a "Copy Colab token" placeholder disabled until Phase 2, and a red Sign out) and a footer (wordmark, the F5-TTS/NOTICE credit, a copyright line). Ported from barberflow `ProfileMenu.tsx` into existing CSS; no framework.

- [ ] **Step 1:** Build mockups (wordmark/name + header/footer); show the owner; capture the pick.
- [ ] **Step 2:** Implement the logo, header, profile menu (`profile-menu.js`), and footer across both pages.
- [ ] **Step 3:** Manual verification: avatar initials correct, dropdown opens/closes (click-outside + Escape), Sign out returns to the auth view, footer renders on both pages.
- [ ] **Step 4:** Commit.

---

# Phase 2 - per-account voices

### Task 7: scope storage by account

**Files:**
- Modify: `server/dataset.py`, `server/voice_endpoint.py`
- Test: `server/tests/test_dataset.py` (or test_promptstore.py), `server/tests/test_voice_endpoint.py`

**Interfaces:**
- Produces: a `prefix` argument threaded through the storage-keyed functions, defaulting to today's behavior: `dataset.save_clip(storage, prefix, ...)`, `load_progress(storage, prefix)`, `build_zip_stream(storage, prefix)` with keys under `prefix` (e.g. `prefix + "wavs/..."`); `voice_endpoint.register(storage, prefix, url, now)`, `live_url(storage, prefix, now)` keyed at `prefix + "voice/endpoint.json"`. A helper `account_base(account_id) -> "accounts/<id>/"` (used by serve to build `account_base(id) + "dataset/"` and `account_base(id)`).

- [ ] **Step 1:** Write failing tests: `test_two_prefixes_do_not_collide` (save under A, B separate; A's list excludes B's keys); `test_voice_endpoint_scoped_by_prefix` (register under A, `live_url` under B is None).
- [ ] **Step 2:** Run; expect fail.
- [ ] **Step 3:** Thread `prefix` through; keep defaults so unrelated tests pass.
- [ ] **Step 4:** Run `pytest -q`; expect pass.
- [ ] **Step 5:** Commit.

### Task 8: account-scoped endpoints + colab token

**Files:**
- Modify: `server/serve.py`
- Test: `server/tests/test_api.py`

**Interfaces:**
- Consumes: Task 7 scoping, Task 4 `require_account`.
- Produces: `require_account` now returns a REQUIRED account id (token only) for voice/booth endpoints; each of `/api/prompts`, `/api/progress`, `/api/noise`, `/api/clips`, `/api/download`, `/api/voice/endpoint`, `/api/voice/status`, `/api/speak` scopes its storage to `account_base(id)`. `GET /api/auth/colab-token` (Bearer) -> `{token}` with a longer TTL. `_post_speak` still sends `VOICE_PASSPHRASE` to the resolved account's live Colab url.

- [ ] **Step 1:** Write failing tests: `test_clips_isolated_between_accounts` (A posts a clip; B's `/api/download` / progress does not see it); `test_speak_uses_callers_endpoint` (A registers endpoint EA, B registers EB; A's speak proxies to EA); `test_colab_token_downloads_and_registers_for_its_account`; `test_voice_endpoints_require_token_not_passphrase_now`.
- [ ] **Step 2:** Run; expect fail.
- [ ] **Step 3:** Implement scoping + `colab-token`; tighten Colab endpoints to token.
- [ ] **Step 4:** Run `pytest -q`; expect pass.
- [ ] **Step 5:** Commit.

### Task 9: Colab notebook + backend_client use the account token

**Files:**
- Modify: `training/backend_client.py`, `training/voice_clone.ipynb`, `web/profile-menu.js` (enable "Copy Colab token"), `training/README.md`
- Test: `server/tests/test_backend_client.py`

**Interfaces:**
- Consumes: Task 8 `colab-token`, account-scoped `/api/download` + `/api/voice/endpoint`.
- Produces: `BackendClient(base_url, token, ...)` and `register_endpoint(base_url, token, public_url, http_post=...)` send `Authorization: Bearer <token>` (not `X-Voice-Passphrase`); notebook config cell takes the pasted Colab token; profile menu "Copy Colab token" calls `/api/auth/colab-token` and copies it.

- [ ] **Step 1:** Write failing tests: `test_register_endpoint_sends_bearer_token`; `test_download_sends_bearer_token`.
- [ ] **Step 2:** Run; expect fail.
- [ ] **Step 3:** Update `backend_client.py`; update the notebook cells; enable the profile action.
- [ ] **Step 4:** Run `pytest -q`; expect pass. Document the one-time migration of the owner's existing global `dataset/` + `voice/endpoint.json` under `accounts/<owner-id>/` in `training/README.md`.
- [ ] **Step 5:** Manual verification (notebook): paste token -> downloads that account's clips -> registers -> Speak page for that account flips to ready. Commit.

---

# Phase 3 - generated read + 60-second minimum

### Task 10: generated passage replaces the numbered prompt

**Files:**
- Create: `web/passage.js`
- Modify: `web/app.js` (single-read flow; drop the `#count` "Prompt X of Y"), `web/index.html` (copy)
- Test: manual; plus a unit check if the bank module is pure (optional)

**Interfaces:**
- Produces: `passage.js` exporting `generate(targetSeconds=70) -> {text}` built from a built-in sentence bank, different each session, aiming for ~1 minute of reading. `app.js` shows `text` as the teleprompter, sends it as `prompt_text`, and no longer renders a prompt counter or walks a list.

- [ ] **Step 1:** Implement `passage.js` and the single-read flow; remove the counter (`app.js:331`) and the per-prompt walk.
- [ ] **Step 2:** Manual verification: each session shows a fresh passage, no "Prompt X of Y".
- [ ] **Step 3:** Commit.

### Task 11: 60-second minimum (browser + backend)

**Files:**
- Modify: `web/app.js` (gate Stop/Accept < 60s), `server/serve.py` and/or `server/audio.py` (reject short clips)
- Test: `server/tests/test_api.py`

**Interfaces:**
- Produces: `/api/clips` rejects a clip whose duration (`samples / src_rate`) is under 60s with 422 `{reason}` and writes nothing; the browser disables Stop until 60s and Accept until the take is >= 60s.

- [ ] **Step 1:** Write failing tests: `test_clip_under_60s_rejected_422` (duration < 60 -> 422, nothing stored); `test_clip_at_or_over_60s_accepted` (stub conversion so the test is fast).
- [ ] **Step 2:** Run; expect fail.
- [ ] **Step 3:** Add the backend duration floor (reuse `audio` duration); add the browser gating.
- [ ] **Step 4:** Run `pytest -q`; expect pass.
- [ ] **Step 5:** Manual verification (browser gating). Commit.

---

## Notes for the executor

- Phases are sequential (Phase 2 depends on Phase 1 accounts; Phase 3 is independent of Phase 2 but shares the booth). Each phase ends with working, deployable software and can take its own review gate.
- Keep `requirements.txt` unchanged; if a step wants a library, stop - the design forbids new deps.
- `_storage_for` is `lru_cache`d by `Settings`; tests that need fresh storage use a fresh `tmp_path` (distinct Settings), as existing tests do.
- Deploy is automatic on push (Render + Vercel); after Phase 1, set `AUTH_TOKEN_SECRET` and `MAX_ACCOUNTS` in the vault before the backend will accept logins.
