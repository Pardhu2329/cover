# COVER — Completion & Deployment Playbook

**Repo:** https://github.com/Pardhu2329/cover · **Updated:** 2026-12-31 · **Version:** `v0.1.0` reference implementation
**Read with:** `docs/EXPLAINER.md` (what/how it works), `docs/AI_HANDOVER.md` (exact code playbooks), `docs/HUMAN_STEPS.md` (human-only checklist), `docs/SECURITY.md` (secrets/incident response), `STATUS.md`, `docs/TODO.md`, `docs/BETA_PLAN.md`.
**Purpose:** what "the whole project is complete" means, the ordered path to get there, and how to deploy smoothly in each mode — from today's operator-assisted local beta to a hosted self-serve service.

> **Honest framing:** COVER is **beta-ready today as a local, operator-assisted tool**. All **Phase 4 code items were implemented 2026-12-31** and SMTP/Telegram/IMAP were live-verified, but it is **not yet a public self-serve hosted product**: production hosting/backups/monitoring and shared Postgres scale adapter are not built, DPDP export/delete UI is absent, WhatsApp receipt-intake bot is not built, OCR engines and live Meta/Google OAuth/LLM/serial-provider credentials are not configured, and there is no real-user accuracy evidence. This playbook separates "can deploy now" from "must build/verify before public launch".

---

## 0. The two milestones (what "complete" means)

| Milestone | Meaning | Required gates | Status today |
|---|---|---|---|
| **M1 — Operator-assisted beta** | You run COVER locally on your machine; users send invoices by WhatsApp/Telegram; you set tags, send reminders/`.ics`, collect feedback | Verified pack loaded; 5–8 testers onboarded; reminders delivered; feedback + waitlist demand collected; real receipts/holdout started | **Ready to start now** (beta kit + `docs/HUMAN_STEPS.md` exist, verified pack 34 rules / 27 tags / 12 verified merchants / 15 pending, schema v6 fulfilment, verified watchlist workflow, 211 tests) |
| **M2 — Public self-serve launch** | Users sign up themselves on a hosted or installable app, ingest their own receipts, receive automatic reminders | All gates A–E below | **Not ready** — Phase 4 code implemented 2026-12-31; launch gates A–E (real evidence, live credentials, production ops/compliance) remain open |

### Launch gates for M2 (all must be green before public self-serve)
| Gate | What must be true | Where it lives |
|---|---|---|
| **A. Evidence & policy ops** | Verified rules for top Tier-1+Tier-2 merchants; TTL fresh (<30 days); scheduled policy watcher with durable DB/retention; seller/fulfilment + non-returnable marketplace tags handled; no guessed policies | P2-13 residual, P2-12, `docs/POLICY_VERIFICATION.md` |
| **B. Real-world validation** | Consented real holdout corpus evaluated; calibration gates usable or auto-accept disabled; pilot report with real counts; claim-outcome evidence (or explicitly unclaimed) | P2-11, P2-14, P3-06/P3-08/P3-09 |
| **C. Channels & intake** | Live SMTP + Telegram verified (WhatsApp if promised); automatic outbox worker; WhatsApp/Telegram receipt intake or OCR (or an honest alternative operator flow); tag-capture UX for non-technical users; Telugu UI if promised | P3-12, P4-01/03/04 |
| **D. Hosted platform & compliance** | Auth + TLS + per-user isolation (hosted SQLite mode exists; shared Postgres scale adapter optional/future) + encrypted document archive + backups/restore test; DPDP-safe consent, export & deletion UI; rate limits/CSP/CSRF; monitoring/alerts; secrets management; no unauthenticated exposure | P4-05, P4-06 |
| **E. Release & operations** | Docker build smoke + image; CI/CD gates; release/tag/changelog; rollback tested; support + incident runbook; pricing/terms if any; landing/onboarding | P3-10, CI |

**No gate can be skipped by claiming it in docs.** If a gate is not met, disable that mode (e.g., review-only mode) and say so.

---

## 1. What is done today (one-screen recap)

- **Reference implementation v0.1.0**, 211 tests / 31 modules, 5 self-asserting demos, `cover policy validate` OK (34 rules, 0 warnings), 22 archived evidence snapshots.
- **Verified public pack** (real snapshots/citations, verified_on 2026-12-30/31, TTL 30d, schema v6): Amazon.in (6 tags incl. explicit non-returnable), Flipkart (9 tags incl. explicit no-returns), BigBasket (2), Blinkit (4 complaint windows), Myntra (5 product-page descriptors incl. 30-day), Croma (1 product-page 7-day brand replacement tag + 48h damaged merchant-wide rule), Pai International, Reliance Digital, Bajaj Electronics, DMart Ready (invoice-date anchor), Vijay Sales (explicit `NON_RETURNABLE`), Nykaa (15-day return/exchange merchant-wide; caveats) = **34 rules (27 tags + 7 merchant-wide) across 12 verified merchants**; 15 Tier-2 merchants pending in the 27-app directory.
- **Kernel:** versioned policies (incl. `product_policy_tag` + `fulfilment` dimensions), resolver with abstention/conflicts, immutable deadline versions/traces, overrides, bitemporal corrections, entitlements + eligibility matrix, claim packets, reminders outbox (crash-safe), ICS/SMTP/Telegram adapters (fake-tested), semantic policy monitor runner with citation-mode checks + real verified watchlist workflow, evaluation harness + gates, sandboxed PDF ingestion, deterministic parsers, catalogue/corrections, plan T&C draft parser.
- **Web UI:** dashboard, review queue, deadline detail + override, policy library, audit, `/merchants` directory, `/requests`, dedicated wait pages (orange/red → green), added-merchant pop-up.
- **Beta kit:** market brief, bilingual launch kit, shareable `docs/beta/index.html`, pilot/holdout kit, explainer, AI handover, rendered-capture helper, **`docs/HUMAN_STEPS.md`** human-only checklist.

**Not done:** real receipts/pilot, claim impact, shared Postgres adapter, WhatsApp receipt-intake bot/live WhatsApp credentials, serial provider live ownership lookup, live LLM provider verification (optional fallback code complete), live OCR engine installation/verification, live Gmail OAuth consent/forwarding-address ingestion, scheduled workflow enablement on GitHub, residual Tier-2 rules, TTL refresh (earliest stale after **2027-01-29/30**). **Docker build smoke done 2026-12-31** (image `cover:v0.1.0`, container `intelligent_shaw`, web HTTP 200). **Live SMTP, Telegram and IMAP fetch verified 2026-12-31**; **WhatsApp Cloud API notification sender adapter built** (fake-tested; live needs Meta credentials).

---

## 2. Completion roadmap (ordered path to M2)

Sizes are relative ("S" = hours, "M" = days, "L" = multiple days/weeks); no calendar promises.

### Stage 0 — Operate the operator-assisted beta (NOW, human-led; AI can support)
- Run P3-14: `cover --db telugu_beta.db init --pack fixtures/policy_pack/verified_public.yaml`; share invite + `docs/beta/index.html`; onboard 5–8 testers (1–2 orders each); deliver `.ics`/operator reminder text; route missing apps to `/merchants`; collect feedback + waitlist demand; write `docs/PILOT_REPORT.md`.
- **Exit:** real tester feedback + ≥10 tracked items + identified demand for Tier-2 apps + first real (consented, anonymised) receipts.
- **Why first:** everything below is easier with real user evidence; and it costs only your time, no hosted infra.

### Stage 1 — Evidence & coverage completion (AI-executable, S; see AI_HANDOVER §7)
1. **Croma product-page tag — DONE (2026-12-31):** `croma_brand_replacement_7` ("7 Days Brand Replacement") captured & encoded; policy-page 7-day table still has no stated start event (untagged Croma falls back to 48h damaged rule flagged `NEEDS_CONFIRMATION`).
2. **Non-returnable marketplace tags — DONE (2026-12-31):** Amazon `amazon_non_returnable` (verbatim returns-policy quote) and Flipkart `flipkart_no_returns` (observed product-page descriptor "No returns") both encoded → `NON_RETURNABLE`; damaged/defective/replacement remedy paths remain documented caveats.
3. **Myntra extra descriptors — expanded (2026-12-31):** `myntra_return_30` ("Easy 30 days returns and exchanges", watch straps) encoded; sample remaining categories and encode only observed wording.
4. **JioMart category annexure mapping** (rendered snapshot captured 2026-12-31, no clear anchor yet; sample product-page tags) + **Tata Cliq** product-page tag vocabulary; **Swiggy Instamart / Flipkart Minutes / Zepto** official policy capture; brand stores as feasible.
5. **Seller/fulfilment dimension — DONE (2026-12-31):** schema v6 + parser labels + purchase JSON + `cover product set-fulfilment` + tests; no verified rule uses it yet (add only with verbatim quotes). **Product-page tag capture UX** support (operator manual today).
6. **P2-12 policy watcher — implemented (2026-12-31):** real verified watchlist (22 static cite-backed rules, citation-mode checks), durable cached DB/snapshots + scheduled workflow `.github/workflows/policy-watch.yml`; human must enable/run workflow on GitHub; rendered pages remain manual recapture.
7. **TTL refresh (deadline 2027-01-29/30):** re-fetch/re-capture every verified snapshot; versions are immutable — add a new version with refreshed snapshot/verified_on when required; if text changed add new rule version with new effective date; never edit old rows.
- **Exit:** top 15–20 Telugu-shopper apps covered or explicitly pending; `cover policy validate` clean; TTL fresh; watcher producing review events; full DoD green.

### Stage 2 — Real-world validation (human + AI, M–L)
1. **P2-11 real holdout corpus** (consented, anonymised, kept out of tuning): even 20–50 gives directional numbers; gates require ≥300/segment for auto-accept. Run `cover eval --corpus ... --out reports/holdout --as-of ...`, publish report/calibration.
2. **P3-06/P3-08 pilot evaluation:** confirmed saves vs self-reported prevented misses (kept separate), missed-deadline incidents, review-queue rate, overrides/reasons, time saved; update gates/policy pack/roadmap.
3. **P3-09 claim-workflow outcomes:** alternating evidence packet vs user-written claim (consented); record approval/time-to-resolution; don't claim improvement before data.
4. **P2-14 usable calibration artifact** if sample/accuracy/zero-silent-error gates pass; feed into auto-accept routing; otherwise keep manual/review-only.
- **Exit:** published pilot + holdout reports with honest numbers; go/no-go decision for self-serve.

### Stage 3 — Self-serve readiness (Phase 4 code implemented 2026-12-31 at user request; Stage 2 real-world validation + production ops/compliance still required before M2)
1. **Hosted platform (P4-05):** auth/sessions, per-user isolated SQLite DBs (each `<users-dir>/<user-id>/{cover.db,documents/}`), same-origin POST check, optional TLS `--tls-cert/--tls-key` or reverse proxy with `--secure-cookies`, and admin `cover auth create-user/list-users/delete-user --delete-db` are **implemented**. Remaining scale/production work: shared Postgres adapter behind `Store`/repository layer (optional future scale), object storage/files for documents, rate limits/CSP/HSTS, production backups with restore test, DPDP export/delete UI + consent records, monitoring/alerts, secrets management.
2. **Intake (P4-04/P4-03/P4-01):** WhatsApp/Telegram receipt submission (Meta Business API or bot), Gmail OAuth/forwarding address (OAuth loopback + read-only Gmail API ingest code implemented; needs Google Cloud OAuth client credentials; forwarding address not built), sandboxed OCR for paper bills (OCR adapter/pipeline implemented; install engine extra for live OCR); all extraction confidence-flagged, wrong/unsure → review.
3. **Notifications:** live SMTP + Telegram **verified 2026-12-31**; **WhatsApp Cloud API sender adapter implemented** (`WhatsAppSender`, CLI `--whatsapp-token-env`; fake-tested; live needs Meta Business/Cloud API credentials + 24h/template window); automatic outbox worker (cron/worker/queue), WhatsApp receipt-intake bot, Telugu reminder templates/UI still open.
4. **Optional LLM fallback (P4-02/P4-08) IMPLEMENTED:** strict JSON schema, no tools/side effects, prompt-injection defenses, deterministic cross-checks, confidence cap, always human-reviewed; opt-in `--llm-fallback`; never the source of policy/deadline or an unreviewed auto-accept. Live provider needs your endpoint/key (`COVER_LLM_API_URL`, `COVER_LLM_MODEL`, optional `COVER_LLM_API_KEY`); default stays deterministic/no-LLM.
5. **UX/polish:** self-serve onboarding, Telugu UI labels, product-page screenshot tag helper, help/FAQ, privacy notice/consent screens, support contact, pricing/terms if charging.
6. **Packaging (P3-10):** Docker build smoke DONE (`cover:v0.1.0`, container `intelligent_shaw`, web HTTP 200, CLI tags/validate inside); remaining: image registry, compose deployment (app + Postgres + worker + reverse proxy + volumes), PyPI/private package if needed, release checklist.
- **Exit:** all M2 gates A–E green.

### Stage 4 — Launch & operate (ongoing)
- Soft launch to beta testers first → public Telugu community launch → monitor review queue, reminder failures, policy staleness, ingest errors; keep policy watcher on schedule; re-verify TTL; collect feedback continuously; incident runbook. Phase 4 extras (sync P4-06, serial lookup P4-07, community portal P4-09, browser extension P4-10, Docker PDF sandbox P4-11) are code implemented 2026-12-31 and can be adopted progressively as live credentials/ops permit.

---

## 3. Smooth deployment guide (3 modes)

### Mode A — Operator-assisted beta (deploy TODAY, local machine)
**Prereqs:** Windows (cmd) or Linux/macOS; Python 3.11+ (tested 3.13); Git optional; internet only for policy checks/capture.

```bat
cd /d P:\projects\cover
python -m pip install -e ".[dev]"          :: or: pip install dist\cover-0.1.0-py3-none-any.whl
python -m pytest -q
cover --db telugu_beta.db init --pack fixtures/policy_pack/verified_public.yaml
cover --db telugu_beta.db tags
cover app --db telugu_beta.db --port 8765
```
- A standalone **COVER app window** opens (Edge/Chrome `--app`, no tabs/address bar; `COVER.cmd` double-click launches default `cover.db`). Share `docs/beta/index.html` (file or GitHub Pages) + invite copy from `docs/BETA_TELUGU_LAUNCH.md`. Browser-tab mode remains `cover --db telugu_beta.db web --host 127.0.0.1 --port 8765`.
- Operator onboarding per user: consent → invoice/screenshot + product-page tag → `cover purchase add --json ...` or ingest → `cover product set-policy-tag --line-item ID --tag TAG` → `cover reminder ics --out user.ics` / reminder text → route missing apps to `/merchants` → feedback.
- **Safety rules:** local UI has **no auth** — keep it on `127.0.0.1`; **never port-forward/expose 8765** publicly. Keep `telugu_beta.db` + `documents/` private; never commit (gitignored). Use one DB per operator (or per tester for easy deletion); in local mode there is no per-user delete command — deleting a tester's data = remove their dedicated DB + `documents/` manually (hosted mode adds `cover auth delete-user <email> --delete-db`, which removes only that account's `<users-dir>/<user-id>/` directory; production DPDP export/delete UI is still Gate D).
- **Backups:** stop writes or use SQLite backup; copy `telugu_beta.db` (+ `-wal`/`-shm` if present) and `documents/` folder to a safe offline location; test restore by opening a copy.
- **Reminders:** `cover --db telugu_beta.db reminder schedule`; `cover --db telugu_beta.db reminder run --sink outbox.jsonl` (or `--smtp-*`/`--telegram-*` once credentials verified); `.ics` for phone calendar alarms. Run daily via Task Scheduler/cron; catch-up handles downtime.
- **Exit/offboard:** delete DB + `documents/` + `.cover_snapshots/` if policy snapshots stored locally; remove WhatsApp group data on request.

### Mode B — Single-user self-host (available today, tech-savvy testers)
- `python -m venv .venv && .venv\Scripts\activate` (cmd) → `pip install -e .` → `cover init --pack fixtures/policy_pack/verified_public.yaml` → **`cover app`** (standalone desktop-style app window; or double-click `COVER.cmd`; optional `pip install ".[desktop]"` for native pywebview) or `cover web` for browser-tab mode on `127.0.0.1`.
- **Remote access?** Local mode has no auth and is loopback-only. For multi-user self-host use `cover web --hosted` with auth/per-user isolated SQLite DBs and either native TLS (`--tls-cert/--tls-key`) or a TLS reverse proxy (`--secure-cookies`); change defaults, restrict registration or disable it, back up auth DB + users dir, and do not expose local mode. Shared Postgres/backups/DPDP UI/monitoring production hardening still needs an operator deployment.
- Environment variables (built today): `COVER_DB` (DB path), `COVER_IMAP_HOST`, `COVER_IMAP_USER`, `COVER_IMAP_PASSWORD` (for `cover ingest-imap`), `COVER_SMTP_HOST`, `COVER_SMTP_USER`, `COVER_SMTP_PASSWORD`, `COVER_SMTP_FROM`, `COVER_SMTP_TO` (for `cover reminder run --smtp-*`), `COVER_TELEGRAM_CHAT_ID` + any env var named by `--telegram-token-env` (e.g. `COVER_TELEGRAM_TOKEN`) for `cover reminder run --telegram-*`; `COVER_CHROME_PATH` for `scripts/capture_policy_dom.py`.
- **Docker (smoke verified 2026-12-31):** `docker build -t cover:v0.1.0 .`; `docker run --rm -v cover-data:/data cover:v0.1.0 init --pack fixtures/policy_pack/verified_public.yaml`; `docker run --rm -v cover-data:/data -v "%CD%\fixtures:/app/fixtures:ro" -p 127.0.0.1:8765:8765 cover:v0.1.0 web --host 0.0.0.0 --port 8765 --allow-insecure-bind` (0.0.0.0 inside container; host publish restricted to loopback; `--allow-insecure-bind` is required because the local UI has no auth). Verified: container `intelligent_shaw` serving HTTP 200, tags + validate pass inside; container includes repo `fixtures/`/`scripts/` and mounted fixtures.
- **Wind-down / data export:** copy DB + `documents/`; no telemetry is sent anywhere.

### Mode C — Hosted multi-user production (hosted mode code exists; prod deploy + shared Postgres/DPDP UI not built)
> Implemented 2026-12-31: `cover web --hosted` with PBKDF2-SHA256 600k auth/sessions, per-user isolated `<users-dir>/<user-id>/{cover.db,documents/,policy_submissions/}`, TLS/reverse-proxy support, same-origin + `Sec-Fetch-Site` protection, login/registration throttles, strict CSP/security headers, generic hosted 500s, 1 MB body cap, local bind guard, owner-only POSIX file perms and HTTPS-or-loopback remote LLM/serial endpoints (see `docs/SECURITY.md`); multi-device file-bundle sync. Still future/operator: shared Postgres adapter, managed domain/TLS certificates, RBAC/MFA/password reset, automated encrypted backups/restore test, DPDP consent/export/delete UI, monitoring/alerts, edge rate limiting/WAF, Windows ACLs/disk encryption and independent pen test.
**Target topology (proposal):**
```
Internet ──► reverse proxy (TLS/HSTS, WAF/rate limits, auth at edge optional)
                 │
                 ▼
          app server (auth + sessions + CSRF/CSP, upload limits, tenant isolation)
             │        │            │
             ▼        ▼            ▼
          Postgres  document store  worker/cron (reminder outbox sender, IMAP/WhatsApp intake, policy watcher, OCR queue)
                         │
                         ▼
             observability: structured logs, metrics, alerts; encrypted backups
```
**Already implemented for hosted mode (2026-12-31):** PBKDF2-SHA256 600k auth + dummy-hash timing defense + hashed sessions, login/register/logout, sign-out, per-user isolated private directories `<users-dir>/<user-id>/{cover.db,documents/,policy_submissions/}`, same-origin + `Sec-Fetch-Site` POST check, login/registration throttles, strict CSP/security headers/nosniff/no-store, generic hosted 500s, 1 MB body cap/30s timeout, owner-only POSIX file perms (0600/0700), optional TLS or reverse-proxy secure cookies, admin user create/list/delete (`--delete-db` deletes only that user's directory), `--no-registration`, public `/healthz`, file-bundle multi-device sync; local no-auth web refuses non-loopback binds unless `--allow-insecure-bind`. See `docs/SECURITY.md`.

**Still to build/operate before public hosted production:** shared Postgres scale adapter (optional; per-user SQLite works for small self-host) and migrations; RBAC/operator-admin roles; CSP/HSTS + rate limits/abuse controls; background worker/leases (outbox leases exist) for reminders/policy watch/OCR; encrypted object/volume storage; automated backups + restore test; DPDP consent record + export/delete endpoints/UI; monitoring/alerts/admin runbooks; CI/CD staging deploy.

**Deployment steps once built (recommended order):**
1. Provision host/VM or container platform; domain + TLS certificate (Caddy/Let's Encrypt or managed TLS); firewall only 443/80.
2. Provision managed Postgres (or container with persistent volume) + encrypted backups/PITR; object storage/volume for documents.
3. Store secrets in a secret manager/env (never in image/repo): DB creds, auth/OAuth secrets, SMTP/IMAP/WhatsApp/Telegram tokens, encryption keys.
4. Build immutable image tagged by release; run DB migrations (additive; backup first); seed **verified** policy pack (`verified_public.yaml`) — never demo `core.yaml` in production.
5. Start web/app + worker (reminder sender, policy watcher, intake/OCR as available); configure cron for `policy watch` and reminder schedule/run or a worker loop.
6. Configure health checks, structured logs, metrics/alerts: failed reminders, pending policy events, stale policies, review queue growth, ingest failures, auth failures.
7. Smoke test staging: sign-up/login/reset, upload invoice (review path), set tag, see deadline, reminder dry-run, consent/export/delete, waitlist request, admin review queue, policy event approval, backup restore.
8. Progressive rollout: beta users first → monitor → public. Rollback: previous image + restore pre-deploy backup (migrations are additive/forward; rollback = restore + previous code); document it.
9. Post-launch: weekly policy refresh/TTL monitoring, monthly restore test, incident runbook (leaked secret, bad policy version → corrections, failed sends, outage), privacy request SLA, feedback loop.

**DPDP/privacy & security checklist for hosted (informational, not legal advice):**
- Consent notice in English + Telugu: what is stored (merchant, dates, products, amounts, invoice files, contact), purpose (deadline reminders/claims), retention period, who can access, withdrawal/deletion process, contact.
- Minimise data: don't collect OTPs/UPI PINs/card numbers/passwords/bank statements; allow redacted invoices; separate sensitive fields; encrypt at rest & in transit; encrypted backups.
- User rights: export their data; delete account/orders/documents; deletion propagates to backups per policy; audit deletion event.
- Roles: user sees only their data; operator/admin support access logged; audit trail for overrides/policy changes.
- Security: OWASP basics (auth, session fixation/rotation, CSRF, XSS/CSP, SQLi via parameterised queries, upload sandbox, path traversal, SSRF for policy fetch allowlist, rate limits, dependency scanning, secret scanning, least-privilege), periodic restore tests.
- Incident response: contact + notification procedure; kill-switch/disabling of channels; data-breach escalation.

---

## 4. CI/CD & release checklist

**Existing:** `.github/workflows/ci.yml` — on push/PR: Python 3.11–3.13 matrix; `pytest -q`; `cover demo all`; synthetic `cover eval` (must report `insufficient_sample`). `.github/workflows/policy-watch.yml` — daily/workflow_dispatch verified policy watch: restores cached watch DB/snapshots, imports `verified_public.yaml`, runs `fixtures/policy_pack/watchlist.verified.yaml` (22 static cite-backed rules, citation mode), prints pending events, saves cache + 30-day artifact. Enable/run it once on GitHub (human); rendered/JS pages need manual recapture via `scripts/capture_policy_dom.py`.

**Before every release/commit:**
```bat
python -m pytest -q
python scripts/sync_bundled_data.py
cover policy validate fixtures/policy_pack/verified_public.yaml
cover demo all --out C:\Users\PARDHU\AppData\Local\Temp\opencode\cover_demo_check
python -m pytest tests/test_packaging.py -q
```
**To add to CI/CD (recommended):** Docker build + smoke job (`docker build`, init verified pack, run `cover tags`/`cover status`), wheel/sdist build + fresh-venv install smoke, secret scanning, dependency audit, release workflow on tags, deploy staging/prod with manual approval; optionally publish to GitHub Pages for `docs/beta/index.html` (no personal data) and PyPI (optional).

**Release steps (once hosting exists):** freeze features → DoD green → validate pack & TTL fresh → bump version/changelog → tag `vX.Y.Z` → build image/wheel → backup DB → run migrations → deploy → smoke tests (health/login/ingest/tag/deadline/reminder dry-run/export/delete/review) → monitor → announce. **Rollback plan:** previous image + pre-deploy backup; additive migrations keep old code compatible where possible; test rollback before launch.

---

## 5. Master completion checklist (copy into issue tracker)

### Evidence & policy
- [ ] Tier-1 pack fresh (TTL < 30d, re-verified); verified watchlist workflow enabled and producing review events with durable DB/retention (P2-12)
- [ ] Tier-2 coverage for top Telugu-shopper apps or documented pending; product-page descriptors (Myntra 5 tags, Croma 7-day tag, JioMart/Tata Cliq remaining) + merchant-wide rules (AI_HANDOVER §7)
- [ ] Schema v6 seller/fulfilment dimension DONE; Amazon `amazon_non_returnable` and Flipkart `flipkart_no_returns` product-page tags DONE
- [ ] Snapshot/citation/hash/TTL rules enforced in CI (`cover policy validate`)
### Validation
- [ ] Real holdout corpus (consented, anonymised) evaluated; gates/calibration usable or review-only (P2-11/P2-14)
- [ ] Telugu pilot completed; metrics + retrospective + `docs/PILOT_REPORT.md` (P3-06/P3-08/P3-14)
- [ ] Claim-outcome study done or claim explicitly unmeasured (P3-09)
### Channels & intake
- [x] Live SMTP + Telegram verified (P3-12/P4-04) 2026-12-31 (SMTP T-3/T-1 `sent`; Telegram T-3 delivered); live IMAP fetch verified 2026-12-31 (5 non-invoice messages flagged `needs_review`); **WhatsApp notification adapter implemented (fake-tested; live needs Meta Business/Cloud API credentials/template window)**; bounce handling optional
- [ ] Automatic reminder worker/cron in production
- [ ] Self-serve receipt intake: WhatsApp/Telegram bot and/or OCR for paper bills; Gmail OAuth (P4-01/P4-03/P4-04)
- [ ] Product-page screenshot → tag capture UX; Telugu UI labels/templates
### Platform & security
- [x] Hosted multi-user mode auth/sessions/per-user isolated SQLite/TLS implemented (P4-05) 2026-12-31 (`cover web --hosted`, `/login`/`/register`/`/logout`, `cover auth create-user/list-users/delete-user --delete-db`, per-user `<users-dir>/<user-id>/{cover.db,documents/,policy_submissions/}`, optional `--tls-cert/--tls-key` or `--secure-cookies`); shared Postgres adapter not built
- [x] Security hardening 2026-12-31: tenant-isolation fixes (per-user submissions, cross-user ID denial, authenticated audit actor), PBKDF2 600k + throttles, CSP/headers/CSRF/Sec-Fetch/body cap/generic 500s, local bind guard, owner-only POSIX perms, archive path validation, policy/merchant URL validation, HTTPS-or-loopback remote LLM/serial endpoints (`tests/test_security.py`, 7 tests)
- [ ] Hosted production deploy with real domain/TLS cert, backups/restore test, DPDP consent/export/delete UI, monitoring, RBAC/MFA/password reset, edge rate limits/WAF, Windows ACL/disk encryption and independent security review
- [ ] Consent/export/delete endpoints + privacy notice (EN+TE); DPDP-style retention policy
- [ ] Backups with restore test; monitoring/alerts; rate limits/CSP/CSRF; secrets management; rollback runbook
### Release & operations
- [x] Docker build smoke DONE (image `cover:v0.1.0`, container `intelligent_shaw`, web HTTP 200, CLI tags/validate inside); compose deploy + CI/CD deploy gates + optional PyPI still optional (P3-10)
- [ ] Support contact + incident runbook + feedback loop; pricing/terms if any
- [x] Serial/IMEI validation + optional HTTP lookup adapter implemented (P4-07; offline Luhn/format + provider endpoint config); live manufacturer/ownership provider credentials still needed
- [x] Docker PDF sandbox mode implemented (P4-11) 2026-12-31: `COVER_SANDBOX_MODE=docker`, locked-down container flags, live test on `cover:v0.1.0`
- [x] Community policy-pack review portal implemented (P4-09) 2026-12-31: CLI `policy submit/submissions/review-submission` + web `/contribute` approve/import/reject with audit (local workflow, never auto-approved)
- [x] Browser policy-capture extension implemented (P4-10) 2026-12-31 in `extension/` (MV3 local JSON capture; manual load unpacked)
- [ ] Launch go/no-go review signed; post-launch roadmap (shared Postgres adapter/scale hardening, DPDP UI)

---

## 6. Go/no-go for public self-serve (must all be true)
1. Evidence pack fresh + CI green (tests, validate, demos, packaging).
2. Real pilot results published; auto-accept disabled wherever gates don't pass; no unproven accuracy/claim claims.
3. Live channels verified; no silent reminder loss; outbox monitored.
4. Hosted security baseline (auth, TLS, per-user isolation verified, storage/backups tested, rate limits/CSP) + privacy consent/export/delete UI implemented.
5. Rollback tested; support/incident runbook ready; Telugu UI/onboarding available if promised.
If any is false: launch only the operator-assisted beta on a local verified DB, clearly labelled as such.

---

## 7. Risks & mitigations

| Risk | Mitigation |
|---|---|
| Merchant policies change / product pages differ | Snapshot + citation + TTL 30d; stale abstains; per-purchase pinning; policy watcher → review (never auto-apply); explicit pending list |
| Wrong rule/anchor shipped | `cover policy validate`; verbatim citation check; tests; one-rule reviews; corrections append new version + notices; never edit immutable versions |
| No real accuracy evidence | Holdout corpus + eval gates (`insufficient_sample` until n/accuracy/zero-silent-error met); pilot report; don't claim unmeasured impact |
| Reminder loss/duplicates | Durable outbox, leases/idempotency, crash matrix, `.ics` fallback, live channel smoke tests, provider idempotency where available |
| Privacy leak (invoices/OTPs) | Local-first, no OTP/card/password requests, operator consent, redaction, encryption, deletion/export, DPDP checklist; never commit data/secrets |
| Hosted exposure / no auth | Keep local mode on 127.0.0.1 (no auth by design) and never expose it publicly. Hosted mode (`cover web --hosted`) adds auth/sessions/per-user isolation; only expose it after TLS (`--tls-cert/--tls-key` or reverse proxy `--secure-cookies`), backups/restore test, and production hardening are in place |
| WhatsApp/LLM/OCR mistakes | Deterministic parsers first; OCR/LLM outputs confidence-flagged + reviewed; LLM no tools/no direct deadline authority; prompt-injection defenses |
| Go allowance / budget | Small committed increments; Phase 4 code was completed 2026-12-31 at the user's request, and local beta requires no hosting spend; hosting/external provider costs only after validation |

---

## 8. What the user can do right now (human-only steps)

**Complete human-only checklist with exact commands:** [`docs/HUMAN_STEPS.md`](HUMAN_STEPS.md).
1. **GitHub secret alert:** dismiss/resolve the third-party Croma Google key alert and request GitHub Support purge of cached old commit `c80ae45f` if desired (`docs/SECURITY.md`).
2. **Start the Telugu beta (Mode A)** — run the commands, send the invite, onboard 5–8 testers, collect feedback + consent for receipts.
3. **Collect consented anonymised invoices** for the holdout corpus (P2-11) — even 20–50 gives honest directional numbers.
4. **Enable/run `policy-watch.yml`** once on GitHub (Actions tab) or schedule locally.
5. **Live channel smoke tests are done** (SMTP/Telegram/IMAP verified 2026-12-31); optional: post-send verification of SMTP inbox receipt/duplicate check, invoice-specific IMAP search (`FROM amazon.in`), and PyPI publish. Docker smoke is already verified.
6. **Phase 4 status** — all P4-01..P4-11 code items were implemented and tested on 2026-12-31 at the user's request. Remaining human/external work: install OCR engine/configure LLM/Gmail OAuth/WhatsApp/serial provider credentials, run real receipts/pilot, decide hosted production provider/domain and operator hardening (backups/DPDP UI/monitoring), shared Postgres scale adapter only if needed, and enable `policy-watch.yml` on GitHub.

**AI-only next steps** (see `docs/AI_HANDOVER.md` §7/§9): remaining Myntra descriptors, JioMart/Tata Cliq/quick-commerce mapping from archived/captured pages, TTL refresh before 2027-01-29/30. Commit each verified step.

---

*This is engineering/deployment guidance, not legal advice. Merchant terms, statutory rights and privacy law compliance remain the operator's responsibility.*
