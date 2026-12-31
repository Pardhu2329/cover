# COVER - Security, secrets & incident response

**Repo:** https://github.com/Pardhu2329/cover · **Updated:** 2026-12-31

## Golden rules
1. **Never commit** a `*.db`, `documents/` receipts/PDFs, `.env`, tokens, API keys, private keys, or real personal invoices. `.gitignore` covers local state, sync bundles/event logs/leases, `gmail_token.json` and `policy_submissions/`; `tests/test_no_secrets.py` scans committed files for common secret patterns.
2. **Evidence snapshots are public.** Merchant pages often embed third-party keys (for example a Google Maps JS API key inside a `<script src="https://maps.googleapis.com/maps/api/js?key=...">` tag). Raw rendered/static HTML must be sanitized before it enters git.
   - `scripts/redaction.py` replaces known key/token/private-key/query-param patterns with `REDACTED_SECRET_*` placeholders while preserving the rest of the page (citations stay intact).
   - Both `scripts/capture_policy_dom.py` and `scripts/fetch_policy_evidence.py` run redaction automatically before writing snapshots/fixtures or manifest hashes.
   - If a new kind of embedded secret is encountered, add a pattern to `scripts/redaction.py` and a test to `tests/test_no_secrets.py`.
3. **Secrets only via environment variables** at runtime (`COVER_IMAP_*`, `COVER_SMTP_*`, `COVER_TELEGRAM_CHAT_ID` + token env var named by `--telegram-token-env`, `COVER_LLM_API_KEY`, `COVER_GMAIL_*`, `COVER_SERIAL_LOOKUP_TOKEN*`, TLS key files). Never print or paste real credentials into chat/issues/docs.
4. **Local UI has no auth** - keep it on `127.0.0.1`. `cover app` / `COVER.cmd` always starts a loopback-only local server inside a standalone app window with an isolated browser profile; `make_server`/`cover web` now **refuse non-loopback binds in local mode** unless the explicit `--allow-insecure-bind` flag is passed (intended only for an isolated container publishing only to `127.0.0.1`). Hosted mode (`cover web --hosted`) adds auth/sessions/TLS/per-user isolation; production hosting still requires backups/restore test, DPDP export/delete UI, RBAC/ops, monitoring and edge hardening (`docs/DEPLOYMENT.md`).
5. **No OTP/UPI PIN/card/password requests**, no telemetry; processed PDFs/OCR run in isolated subprocesses with limits, or a locked-down Docker worker with `COVER_SANDBOX_MODE=docker` (not a full VM/seccomp multi-tenant sandbox).

## Hosted mode tenant isolation & access controls (hardened 2026-12-31)
- **Per-user data directories:** each hosted account owns `<users-dir>/<user-id>/cover.db`, `<users-dir>/<user-id>/documents/` and `<users-dir>/<user-id>/policy_submissions/`. All web routes open only the session user's Store; deadline/review/request/submission IDs are database-scoped and guessing another account's ID returns 404/400. `cover auth delete-user <email> --delete-db` removes only that account's directory (never other users' data or shared legacy folders). `tests/test_security.py` verifies A/B DB + document + policy-submission isolation, cross-user deadline probing denial, and selective cleanup.
- **Passwords & sessions:** PBKDF2-HMAC-SHA256 with per-user random salt and **600,000 iterations**; passwords 8-256 chars; opaque 32-byte URL-safe session tokens stored server-side only as SHA-256 hashes with 7-day expiry; login rotates the session token; password change/deletion invalidates sessions; unknown-email logins run a fixed dummy PBKDF2 verification to reduce timing-based account enumeration.
- **Cookies:** `HttpOnly`, `SameSite=Lax`, `Secure` automatically under TLS or behind a TLS reverse proxy with `--secure-cookies`, `Max-Age=7d`, cleared with `Max-Age=0` on sign-out. Hosted pages/data are sent with `Cache-Control: no-store`.
- **CSRF / cross-origin protection:** same-origin POST check compares `Origin`/`Referer` netloc to `Host`; `Sec-Fetch-Site` values other than `same-origin`/`none` are rejected. `SameSite=Lax` blocks cross-site cookie POSTs for non-browser/legacy cases. Non-browser clients without `Origin` are still allowed (tests/CLI HTTP clients); the only GET state change is sign-out (session deletion only).
- **Brute-force / abuse throttles:** in-process login throttle (10 failed attempts per IP+email per 5 minutes; 50 failed attempts per IP per 5 minutes) and registration throttle (30 attempts per IP per hour); HTTP 429 with `Retry-After`. Registration can be disabled with `--no-registration`. Throttles reset on restart and are per-process (use reverse-proxy/edge rate limits for multi-worker production).
- **HTTP hardening:** CSP `default-src 'none'; style-src 'unsafe-inline'; img-src 'self' data:; form-action 'self'; base-uri 'none'; frame-ancestors 'none'`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `Permissions-Policy`, COOP/CORP same-origin, HSTS when TLS/secure cookies, no Python version in `Server` header, 1 MB POST body cap (`413` + connection close on excess), 30 s socket timeout, and generic hosted `500 internal error` responses (no exception/SQL/path leakage). Templates use Jinja autoescape and contain no JavaScript; CSP also sets `script-src` to none implicitly via `default-src 'none'`.
- **Input/URL safety:** policy `source_url` must be `http(s)` (validator error, not warning); user-entered merchant websites are normalized to safe `http(s)` URLs only (dangerous schemes/control chars/quotes rejected); inline/unsafe HTML is autoescaped. Claim override POSTs must match the deadline's line item/kind, and hosted audit records use the authenticated account email as actor rather than a client-supplied string.
- **Document/file safety:** `Store.archive_document` validates 64-hex SHA-256 + extension allowlist, creates files with `O_EXCL`/0600, rejects symlinks, and keeps archives under the DB's `documents/` directory. Hosted auth DB, user DBs (and WAL/SHM), documents, Gmail OAuth token (atomic write), sync bundles/logs/leases, reminder JSONL sink, claim packet/email/manifest/appeal files, `.ics` exports and policy submissions use owner-only file permissions (0600/0700, best effort on POSIX; Windows relies on OS account ACLs).
- **Network privacy:** optional remote LLM and serial-lookup endpoints must use HTTPS unless they are loopback/local (`127.0.0.1`/`localhost`/`::1`); default HTTP helpers disable redirects so bearer tokens/serial numbers are not forwarded to redirect targets. Gmail OAuth uses loopback `127.0.0.1` + CSRF `state`; token file is gitignored and 0600.

## If GitHub secret scanning / a user reports an exposed secret
1. **Identify the secret**: your own credential vs a third-party key embedded in a captured merchant page. Do not use the key to test it.
2. **If it belongs to your account/provider: revoke & rotate immediately** (assume compromise). Google API keys: Google Cloud Console → APIs & Services → Credentials → delete/rotate + add referrer/API restrictions. Then check billing/usage for abuse.
   - If it is a **merchant's own public page key** (e.g. Croma's Google Maps JS key embedded in their HTML), it is not in your Google account; you cannot rotate it. Remove it from your repo/history and, in GitHub, resolve/dismiss the alert as a third-party/public key; optionally notify the merchant.
3. **Redact working tree + fixtures**:
   - Apply `scripts/redaction.py` to the affected snapshot and any fixture copy (`fixtures/policy_snapshots/verified/...`, `cover/_data/fixtures/...`).
   - Recompute `verification/snapshots/manifest.json` `bytes`/`sha256` for the affected snapshot; note redaction in manifest `note` and docs (`docs/POLICY_VERIFICATION.md`, `docs/COMPLETED.md`). Policy rules import the snapshot hash at import time (no YAML hash change needed unless declared).
   - Update docs hash prefixes if mentioned.
4. **Purge from git history** (once present in any commit, a new commit is not enough):
   - Rewrite history with `git filter-repo` (if installed) or `git filter-branch --tree-filter ... --tag-name-filter cat -- --all` to replace the secret in all commits/tags.
   - Delete `refs/original/*`, expire reflogs, `git gc --prune=now`.
   - Force-push branch and tags (`git push --force-with-lease origin main`, `git push --force origin refs/tags/v0.1.0`).
   - Verify **every commit** is clean: e.g. loop `git grep -n -I -E "<pattern>" <commit>` over `git rev-list --all` and scan the working tree.
   - GitHub may cache old commit objects temporarily; if the alert still points at the old SHA, contact GitHub support to purge cached views and mark the alert resolved after confirming rotation/removal.
5. **Prevent recurrence**: ensure the capture/fetch helper was used (auto-redaction); add tests; run `python -m pytest tests/test_no_secrets.py -q`; run full DoD; append a session row in `docs/COMPLETED.md` describing the incident without including the secret value.

## Current protections
- `tests/test_no_secrets.py`: scans repo files for Google API/OAuth, AWS, GitHub, Slack, Stripe patterns and private-key blocks; tests `scripts/redaction.py` idempotency/query-param redaction.
- `tests/test_security.py` (7 tests): hosted per-user policy-submission isolation + authenticated reviewer attribution; cross-user deadline/override denial + audit actor; security headers/CSP/cookie flags/cross-site rejection/oversized body; login throttle + generic hosted 500s; local non-loopback bind refusal + archive/file permission hardening; URL/policy source validation; HTTPS-or-loopback enforcement for remote LLM/serial endpoints.
- `scripts/capture_policy_dom.py`: redacts embedded page secrets before writing HTML/text/manifest.
- `scripts/fetch_policy_evidence.py`: redacts static and rendered snapshots before hashing/writing; writes back sanitized rendered files if a secret is found.
- Secret scan rule in CI: full `python -m pytest -q` runs `tests/test_no_secrets.py`.
- Local runtime state/DBs ignored via `.gitignore`; sync bundles/logs/leases and `gmail_token.json`, `policy_submissions/`, `*.ics` are ignored too.

## Remaining hosted production security hardening (not yet built/operated)
- OS-level ACLs on Windows and encrypted disks/volumes; `chmod` hardening is POSIX-only best effort.
- Managed TLS termination/reverse proxy config (TLS 1.2+/HSTS at edge), WAF/edge rate limits, network egress allowlists.
- RBAC/operator-admin roles, MFA/password reset/session-management UI, email verification, persistent/distributed rate limiting and abuse monitoring.
- Automated encrypted backups + restore drills, backup deletion propagation, DPDP consent/export/delete endpoints/UI, retention policy.
- Structured security audit/log monitoring and tamper-evident offsite retention; dependency/container scanning; independent security review/penetration test before public self-serve.
- Secret manager integration (env vars only today), key rotation procedures, incident contact/runbook.
