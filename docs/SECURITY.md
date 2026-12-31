# COVER — Security, secrets & incident response

**Repo:** https://github.com/Pardhu2329/cover · **Updated:** 2026-12-31

## Golden rules
1. **Never commit** a `*.db`, `documents/` receipts/PDFs, `.env`, tokens, API keys, private keys, or real personal invoices. `.gitignore` covers local state; `tests/test_no_secrets.py` scans committed files for common secret patterns.
2. **Evidence snapshots are public.** Merchant pages often embed third-party keys (for example a Google Maps JS API key inside a `<script src="https://maps.googleapis.com/maps/api/js?key=...">` tag). Raw rendered/static HTML must be sanitized before it enters git.
   - `scripts/redaction.py` replaces known key/token/private-key/query-param patterns with `REDACTED_SECRET_*` placeholders while preserving the rest of the page (citations stay intact).
   - Both `scripts/capture_policy_dom.py` and `scripts/fetch_policy_evidence.py` run redaction automatically before writing snapshots/fixtures or manifest hashes.
   - If a new kind of embedded secret is encountered, add a pattern to `scripts/redaction.py` and a test to `tests/test_no_secrets.py`.
3. **Secrets only via environment variables** at runtime (`COVER_IMAP_*`, `COVER_SMTP_*`, `COVER_TELEGRAM_CHAT_ID` + token env var named by `--telegram-token-env`, `COVER_CHROME_PATH` for local capture). Never print or paste real credentials into chat/issues/docs.
4. **Local web UI has no auth** — keep `cover web` on `127.0.0.1`. Do not expose port 8765 publicly. Hosted mode (`cover web --hosted`) adds auth/sessions/TLS/per-user isolated SQLite+documents directories (P4-05), but production hosting still requires backups/restore test, rate limits/CSP, DPDP export/delete UI and monitoring (`docs/DEPLOYMENT.md`).
5. **No OTP/UPI PIN/card/password requests**, no telemetry; processed PDFs are isolated in a subprocess with limits (not a full OS sandbox yet — P4-11).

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
- `scripts/capture_policy_dom.py`: redacts embedded page secrets before writing HTML/text/manifest.
- `scripts/fetch_policy_evidence.py`: redacts static and rendered snapshots before hashing/writing; writes back sanitized rendered files if a secret is found.
- Secret scan rule in CI: full `python -m pytest -q` runs `tests/test_no_secrets.py`.
- Local runtime state/DBs ignored via `.gitignore`.

## Operational checklist for hosted mode (future)
- Secret manager / env vars only; rotate on schedule and after any exposure; never bake into images.
- TLS/HSTS/CSP/CSRF/rate limits; auth/session security; least privilege; audit access; encrypted backups + restore drills; consent/export/delete endpoints; incident contact. See `docs/DEPLOYMENT.md` §3 Mode C and §7.
