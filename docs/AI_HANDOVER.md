# COVER — AI handover & continuation guide

**Repository:** https://github.com/Pardhu2329/cover (branch `main`, remote `origin`) · **Updated:** 2026-12-31 · **Version:** `v0.1.0` reference implementation
**Purpose of this file:** give this + `docs/EXPLAINER.md` + `docs/DEPLOYMENT.md` to any AI coding agent so it can continue COVER without breaking its honesty/evidence guarantees. It covers **what is done**, **what remains**, and **exact playbooks** for finishing each remaining part smoothly. **Whole-project completion gates + smooth deployment in 3 modes: [`docs/DEPLOYMENT.md`](DEPLOYMENT.md).**

---

## 0. Copy-paste prompt for a new AI agent

> Read `docs/EXPLAINER.md`, `docs/AI_HANDOVER.md`, `docs/DEPLOYMENT.md`, `STATUS.md`, `docs/TODO.md`, `docs/POLICY_VERIFICATION.md` and `docs/POLICY_PACKS.md` first. Summarize the current state in 5 bullets, then work on the item I name (or the top AI-executable item in section 6 of `AI_HANDOVER.md`). Follow the non-negotiable rules in section 2. Never invent a policy, a deadline, a warranty duration, an accuracy number or a citation. After changes, run the Definition of Done in section 4, update every doc listed in section 5, append a session row to `docs/COMPLETED.md`, and commit with a clear message. If a merchant page is blocked or lacks a stated rule/anchor, document it as pending in `docs/POLICY_VERIFICATION.md` instead of guessing.

Then tell it the target task (e.g. "Do 7.2 sample more Myntra descriptors" or "Do 7.3 JioMart category annexure mapping"). Human-only remaining checklist: `docs/HUMAN_STEPS.md`.

---

## 1. What COVER is (short version; full version in `docs/EXPLAINER.md`)

- **COVER = Coverage Obligations, Versioned Evidence & Reminders.**
- Local-first tool that turns online-shopping invoices/emails into **return / replacement / warranty deadlines** backed by **real merchant policies** (verbatim citation + archived snapshot HTML + SHA-256 + verified date + TTL), reminds the user before deadlines close, and builds claim evidence packets.
- **One core rule: no silent guessing.** Missing/unknown/stale/conflicting policy or missing facts → abstain / review item / flagged conservative estimate, never a made-up date.
- **Not** an LLM wrapper, not legal advice, not a merchant/insurer, not a public hosted service yet (self-hostable hosted mode code exists via `cover web --hosted`, but production hosting/ops are not built).
- **Runtime stack:** Python 3.11+ (tested 3.13), stdlib `sqlite3` (schema v6, hand-written migrations), Click CLI, Jinja2 + stdlib `http.server` local UI, PyMuPDF, PyYAML, requests + BeautifulSoup. **No runtime LLM, no JS build step, no telemetry.**
- **Verified public pack today:** 34 cite-backed rules across **12 verified merchants** (Amazon.in 6 tags, Flipkart 9 tags incl. explicit no-returns, BigBasket 2, Blinkit 4, Myntra 5 product-page descriptor tags, Croma 1 product-page tag = 27 tags; plus 7 merchant-wide rules: Pai International, Reliance Digital, Bajaj Electronics, DMart Ready, Vijay Sales, Croma, Nykaa) · **15 Tier-2 apps pending** in the 27-app merchant registry.
- **Latest model/ops additions:** schema v6 seller/fulfilment dimension (`fulfilment` on line items + policies, parser labels, `cover product set-fulfilment`, uncertainty flagging — no verified rule uses it yet); real verified watchlist (`fixtures/policy_pack/watchlist.verified.yaml`, 22 static cite-backed rules, citation-mode checks) + scheduled `.github/workflows/policy-watch.yml` with durable cached DB/snapshots/artifacts; `docs/HUMAN_STEPS.md` for human-only work.

---

## 2. Non-negotiable rules (do not break)

1. **Evidence or abstention.** A rule may exist only with: a public page URL, a verbatim `citation` from the archived snapshot, `snapshot_path` + SHA-256 computed at import, `verified_on`, `ttl_days` (currently 30). If you cannot quote it, leave it pending.
2. **Never invent/guess** a policy window, a start anchor, a warranty duration, a product-page tag, or a "nearest tag". Return pages establish return/replacement windows, **not** brand warranty terms.
3. **Verified vs synthetic must stay separate.**
   - `fixtures/policy_pack/verified_public.yaml` + `fixtures/policy_snapshots/verified/` = real evidence, for real use (verified-only DB → uncovered merchants abstain).
   - `fixtures/policy_pack/core.yaml` + `fixtures/eval_corpus/` + demo emails = **synthetic demo/test data**; never edit them to represent real policy and never load both packs into a real users' DB (fake Myntra/fallbacks leak).
4. **Never edit an existing policy version.** Versions are immutable; add a new `version` with new `effective_from` for policy changes/corrections (or `cover policy correct ... --apply` for mis-reads which appends a correction + new version + notices).
5. **Snapshots are required and hash-checked.** `cover policy validate <yaml>` must pass. Never write a fake `snapshot_sha256` (validator recomputes).
6. **No bypassing access controls.** Only public pages reachable without login/captcha; respect robots/ToS. Sites returning 403/SSL/JS-only stay pending. Use headless Chrome on public pages only.
7. **No unproven claims.** No real-world accuracy, saved-money, or claim-approval claims until real data exists; synthetic eval gates correctly report `insufficient_sample`. Do not present Phase 4 proposed items as implemented.
8. **Local-first privacy & secret hygiene.** No telemetry/cloud upload; no OTP/UPI PIN/card/password requests; local UI binds `127.0.0.1` by default and has **no auth** — do not expose it publicly; hosted mode adds auth/TLS/per-user isolation but production hardening is still required; secrets only via env vars. **Evidence snapshots are public: merchant HTML can embed third-party API keys (e.g. Croma's Google Maps JS key). `scripts/redaction.py` auto-redacts in `capture_policy_dom.py`/`fetch_policy_evidence.py`; `tests/test_no_secrets.py` fails the build if a key appears. Never paste a real key/token into git, docs, tests or chat; read `docs/SECURITY.md` before handling a leak (revoke/rotate if yours → redact → rewrite git history → force push → verify all commits clean).**
9. **Append-only history.** Deadline versions, audit events, documents and policy versions are never UPDATE/DELETE; `current_deadlines` is a SQL view. Corrections/overrides append.
10. **Keep docs in sync in the same commit.** Every change to counts (rules/tags/verified/pending/tests/snapshots) must be mirrored in the docs and test constants listed in section 5. Append a session entry to `docs/COMPLETED.md`.
11. **Re-sync bundled data** after any fixture change: `python scripts/sync_bundled_data.py`; `tests/test_packaging.py` fails otherwise.
12. **Windows/cmd ergonomics.** The user runs commands in `cmd.exe` (`cd /d P:\projects\cover`, no `<placeholder>` angle brackets in runnable examples). Use `python -m pytest -q` etc. Do not commit DBs/PDF archives (`.gitignore` covers `*.db`, `documents/`, `demo_output/`, etc.).
13. **Commit after each verified step.** The user's Go allowance can run out; small committed increments lose nothing. On 2026-12-31 the user explicitly asked to complete Phase 4; all P4-01..P4-11 code items were implemented, with external credential/engine/production residuals tracked in `STATUS.md`/`TODO.md`.

---

## 3. Current state (what is done)

**Repo state at this handover:** branch `main`, all work through Session 33 committed & pushed to `origin/main`; tag `v0.1.0` at `e7c0be7`; clean tree.
**Verification:** **211 tests pass** across 31 modules; **5 scripted demos pass** (`cover demo all`); `cover policy validate fixtures/policy_pack/verified_public.yaml` → **OK: 34 versions across 34 policies, 0 warnings**; evidence manifest has **22 snapshots**.

### 3.1 Verified public policy pack (real evidence, verified_on 2026-12-30/31, TTL 30 days)

| Merchant | Type | Rules / tags | Snapshot(s) |
|---|---|---|---|
| **Amazon.in** | product-page tags (6) | `amazon_replacement_7`, `amazon_replacement_10`, `amazon_returnable_10`, `amazon_returnable_30`, `amazon_exchange_10`, `amazon_non_returnable` (explicit `return_type: none` → `NON_RETURNABLE`) | `amazon_in_returns_policy.html`, `amazon_in_replacement_policy.html` |
| **Flipkart** | product-page tags (9) | `flipkart_replacement_7`, `flipkart_replacement_10`, `flipkart_refund_replacement_10`, `flipkart_exchange_10`, `flipkart_refund_2`, `flipkart_refund_7`, `flipkart_refund_replacement_7`, `flipkart_service_centre_7`, `flipkart_no_returns` (explicit "No returns" product-page descriptor → `NON_RETURNABLE`) | `flipkart_returns_policy.html`, `flipkart_product_no_returns.html` |
| **BigBasket** | product-page tags (2) | `bigbasket_appliance_7d`, `bigbasket_electronics_7d` (7 days, refund; installation/OTP conditions) | `bigbasket_faq.html` |
| **Blinkit** | complaint-window tags (4) | `blinkit_consumable_3d`, `blinkit_general_1d`, `blinkit_freebie_missing_3d`, `blinkit_wrong_order_1d` (72h/24h raise-complaint windows, not change-of-mind returns) | `blinkit_faq.html` |
| **Myntra** | product-page descriptor tags (5) | `myntra_return_7` ("Easy 7 days returns and exchanges"), `myntra_exchange_7` ("Easy 7 days exchanges", exchange-only), `myntra_return_14` ("Easy 14 days returns and exchanges"), `myntra_exchange_14` ("Easy 14 days exchanges", exchange-only), `myntra_return_30` ("Easy 30 days returns and exchanges", 30 days) | `myntra_product_saree_return7.html`, `myntra_product_makeup_exchange7.html`, `myntra_product_bedsheet_return14.html`, `myntra_product_beauty_exchange14.html`, `myntra_product_watchstrap_return30.html` |
| **Croma** | product-page tag (1) + merchant-wide (damaged clause) | `croma_brand_replacement_7` ("7 Days Brand Replacement", 7 days, replacement-only, delivery-date assumption documented) + `croma:general_damaged_replacement_2d` — 48 hours / 2 days from delivery, damaged-product replacement request only (the policy-page 7-day category table has no stated start event; untagged Croma items fall back to the 48h rule flagged `NEEDS_CONFIRMATION`) | `croma_product_realme_pad_replacement7.html`, `croma_cancellation_return.html` |
| **Nykaa** | merchant-wide | `nykaa:general_return_15d` — 15 days from delivery, refund/return/exchange for eligible Indian orders; page also says "15 business days" in later clauses (15 calendar days encoded as conservative earlier deadline); excludes customized products/personal-care appliances/used/altered/missing packaging/free products/international/special promos | `nykaa_cancellation_policy.html` |
| **Pai International** | merchant-wide | `paiinternational:general_damaged_doa_4d` — 4 days, damaged-on-delivery/DOA only, before demo/installation; change-of-mind not applicable | `paiinternational_return_policy.html` |
| **Reliance Digital** | merchant-wide | `reliancedigital:general_return_5d` — 5 days from delivery, damaged/defective/DOA/missing/wrong only; 24h report for physical damage/missing | `reliancedigital_cancellation_return.html` |
| **Bajaj Electronics** | merchant-wide | `bajajelectronics:general_replacement_7d` — 7 days from delivery, defective/damaged/DOA/wrong; demo/installation alternate noted (delivery anchor conservative) | `bajaj_electronics_policy.html` |
| **DMart Ready** | merchant-wide | `dmart_ready:general_return_7d_invoice` — 7 days **from invoice date** (`start_anchor: invoice_date`), refund only, exclusions | `dmart_ready_refund_policy.html` |
| **Vijay Sales** | merchant-wide explicit non-returnable | `vijaysales:general_non_returnable` — `return_type: none`, after accepting delivery no returns/refunds → `NON_RETURNABLE` (no due date/reminder) | `vijaysales_faqs.html` |

**Total:** 34 rules = 27 product-page tags + 7 merchant-wide rules, across 12 verified merchants.
**Evidence not encoded:** JioMart rendered policy snapshot `verification/snapshots/jiomart_cancellation_return_rendered.html` (892,469 bytes, manifest entry present) is archived for the next category-mapping pass; no rule encoded because the page has category annexure windows but no clear return-window start anchor yet. New rules `amazon_non_returnable`, `flipkart_no_returns`, `myntra_return_30`, `croma_brand_replacement_7`, `nykaa:general_return_15d` use `verified_on: 2026-12-31`; older rules use `2026-12-30`. Nykaa official policy was captured live on 2026-12-31 (browser-rendered, 2 embedded Google keys redacted) and encoded merchant-wide; Nykaa Fashion (nykaafashion.com, 7 days from delivery) is a separate domain not in the registry — pending; AJIO/Tata Cliq/Instamart are product-page/category driven, Zepto capture was a third-party article, Meesho legal page is a JS shell, JioMart lacks a clear anchor, Flipkart Minutes has no official return policy page found — all pending, no guesses.
**Pending (15 of 27 registry merchants):** AJIO, Meesho, Tira, Purplle, Tata Cliq, JioMart, Zepto, Swiggy Instamart, Flipkart Minutes, Snapdeal, Decathlon, IKEA, Apple Store India, Samsung Shop, brand stores. They appear orange/red in `/merchants`; users can request them → `/requests/<id>` wait page → green + pop-up when a verified rule for that merchant is imported.

### 3.2 Implemented capabilities (working + tested)

- **Kernel:** policy-as-versioned-data (dimensions: merchant, category, seller_type, **fulfilment**, channel, region, promo_tag, **product_policy_tag**; `precedence`; effective windows; citation/snapshot/TTL), resolver (`RESOLVED | NEEDS_CONFIRMATION | CONFLICT | UNRESOLVED`, conservative earliest date on conflicts, stale abstention), per-line-item deadlines (RETURN/REPLACEMENT/WARRANTY) with delivery/invoice/order anchor logic, immutable `deadline_versions` + `current_deadlines` view, overrides, bitemporal corrections, audit trail.
- **Policy model extensions (schema v3/v5/v6):** `product_policy_tag`; `start_anchor: invoice_date` (invoice date stored/extracted, flagged order-date fallback); explicit non-returnable (`return_type: none` → `NON_RETURNABLE`, `due_date NULL`, no reminders); merchant-wide rules via wildcard tag + `precedence: 95`; coverage = tagged OR precedence-95 rule; `cover tags [--merchant] [--json]` chooser (27 tags). **Schema v6** adds `fulfilment` (`line_items.fulfilment`, `policy_versions.fulfilment DEFAULT '*'`), resolver matching/specificity/uncertainty (`fulfilment_unknown`), parser labels, purchase JSON and `cover product set-fulfilment`; no verified rule uses it yet.
- **Merchant registry + waitlist (schema v4):** 27 seeded merchants (`cover/merchants.py`), custom requested websites, `merchant_requests` state `waiting → added`; web `/merchants` (green verified / orange-red pending + request form), `/requests`, dedicated `/requests/<id>` wait page (orange/red pulsing `WAITING FOR POLICY`, auto-refresh 30s → green `ADDED · POLICY VERIFIED`), `#added-popup` modal on every page until dismissed; dashboard banner + sidebar badges; `no_policy` review cards link to prefilled request form. CLI: `cover merchants`, `cover request-website`, `cover requests`, `cover requests-seen`.
- **Ingestion:** `.eml`, `.pdf`, `.mbox` archive, read-only IMAP (live Gmail fetch verified 2026-12-31; fake-server unit tests), sandboxed PDF validation + subprocess text extraction, deterministic parsers with evidence snippets + confidences, line-item/email dedupe + order clustering (merchant+order_ref, invoice_no fallback), invoice arithmetic cross-check, byte-for-byte archive (`documents/`), plan/warranty auto-entitlement detection, plan T&C draft parser with mandatory human confirm, catalogue normalization + remembered corrections.
- **Reminders:** durable outbox T-3/T-1/DUE, atomic claim + lease, idempotency key, catch-up, fault-injection matrix (lost=0; documented duplicate window only), two-worker race test, JSONL sink, `.ics` export, `SmtpSender` + `TelegramSender` adapters (both live-verified 2026-12-31: SMTP T-3/T-1 `sent`; Telegram T-3 delivered); `WhatsAppSender` Cloud API adapter with injected-HTTP tests (live requires Meta credentials).
- **Claims:** evidence packet PDF with cover pages + original invoice/warranty docs appended unchanged + SHA-256 manifest + email draft + checklist + refusal appeal draft.
- **Policy monitor:** semantic HTML diff (redesign-with-same-text → no event; editorial/material → pending `PolicyChangeEvent`; extraction failure → review item), approve/reject → new immutable version; single-pass watchlist runner `cover policy watch` (no daemon) with `version_ids` lists and citation-mode full-page citation checks (`citation_present` → `no_change`; `citation_missing` → pending event, deduped, never auto-applied); real verified watchlist `fixtures/policy_pack/watchlist.verified.yaml` (22 static cite-backed rules) and scheduled `.github/workflows/policy-watch.yml` with durable cached DB/snapshots/artifacts. Rendered/JS pages still need periodic `scripts/capture_policy_dom.py` recapture.
- **Evaluation:** labelled corpus harness, per-doc buckets, field precision + Wilson lower bound, confidence calibration bins/isotonic calibrator, gates (`insufficient_sample` on synthetic n=8), `reports/eval_report.md/json`, `reports/calibration.json` (preview `usable_for_auto_accept=false`).
- **Packaging:** self-contained wheel + sdist with bundled fixtures (`cover/_data/fixtures`, synced by `scripts/sync_bundled_data.py`), fresh-venv smoke tested; browser UI screenshots + demo GIF; friendly 404/stale-link page; Docker image `cover:v0.1.0` built and smoke-verified (container `intelligent_shaw`: web HTTP 200, CLI tags + validate inside container) 2026-12-31.
- **Telugu beta kit:** `docs/MARKET_TELUGU.md` (market/category research + sources), `docs/BETA_TELUGU_LAUNCH.md` (bilingual invite, onboarding, tag cheat-sheet, feedback form, 2-week plan), `docs/beta/index.html` static shareable page, `docs/BETA_PLAN.md` (pilot/holdout kit + Phase 4 status/residuals).
- **Explainer + handover:** `docs/EXPLAINER.md` (what/why/Q&A bank), `docs/AI_HANDOVER.md` (this), `scripts/capture_policy_dom.py` (rendered-DOM evidence capture helper).

### 3.3 Explicitly NOT done / do not claim

- No real receipts/holdout corpus (`P2-11`); evaluation is synthetic; accuracy/dollar-savings/claim-approval impact unmeasured (`P2-14`, `P3-06`, `P3-08`, `P3-09`).
- Telugu community beta not started (`P3-14`): kit ready; needs a human operator to share/onboard (`docs/HUMAN_STEPS.md`).
- Live SMTP/Telegram/IMAP delivery: **SMTP send, Telegram delivery and IMAP fetch all live-verified 2026-12-31**; Gmail API OAuth/ingest and WhatsApp Cloud API sender code implemented + fake-HTTP tested (live Google Cloud/Meta credentials pending); WhatsApp receipt-intake bot, bounce handling and invoice-specific IMAP search confirmation remain unbuilt/untested.
- Scheduled verified watchlist workflow is in the repo but has not been enabled/run on GitHub yet; rendered/JS pages are not auto-watched (manual recapture cadence); no built-in daemon.
- No verified rule uses the new seller/fulfilment dimension yet (schema/model/tests ready; needs evidence-backed quotes).
- Phase 4 code items implemented 2026-12-31: OCR, LLM fallback, Gmail API OAuth/ingest, WhatsApp Cloud API notification adapter, hosted multi-user auth/sessions/per-user isolated SQLite/TLS, multi-device file-bundle sync, serial/IMEI validation + HTTP lookup adapter, community policy portal, browser capture extension, Docker locked-down PDF sandbox (live Meta/Google/provider/LLM/OCR credentials/engines pending; shared Postgres adapter not built; PyPI publish optional).
- Security hardening 2026-12-31: per-user policy-submission isolation + authenticated actor attribution, PBKDF2 600k + dummy-hash timing defense, login/registration throttles, strict CSP/security headers/generic hosted 500s/1 MB POST cap, local non-loopback bind refusal, owner-only POSIX file perms (0600/0700) for DB/WAL/docs/auth DB/Gmail token/sync/claims/ICS/outbox/submissions, archive hash/ext/symlink validation, `http(s)` policy/merchant URL validation, HTTPS-or-loopback + no-redirect remote LLM/serial endpoints. Details/tests/remaining production limits in `docs/SECURITY.md` and `tests/test_security.py` (7 tests).
- Local web UI has no auth and binds 127.0.0.1 (never expose local mode publicly); hosted mode (`cover web --hosted`) adds auth/sessions/TLS/per-user isolated directories (`<users-dir>/<user-id>/{cover.db,documents/,policy_submissions/}`) plus security hardening (`docs/SECURITY.md`).

---

## 4. Definition of Done (run before claiming any change is done)

From `P:\projects\cover`:

```bat
python -m pytest -q
python scripts/sync_bundled_data.py
cover policy validate fixtures/policy_pack/verified_public.yaml
cover demo all --out C:\Users\PARDHU\AppData\Local\Temp\opencode\cover_demo_check
python -m pytest tests/test_packaging.py -q
```

Checklist:
- [ ] All tests pass (currently **211**); update counts if you added tests.
- [ ] `cover policy validate` → **OK: 34 versions across 34 policies, 0 warnings** (your change may raise counts; update).
- [ ] Bundled data synced; packaging test passes.
- [ ] All 5 demos still pass.
- [ ] New rules: citation appears verbatim in the archived snapshot text (check with script or test), snapshot hash computed at import.
- [ ] Docs updated per section 5 + `docs/COMPLETED.md` session row appended.
- [ ] `git status` clean after commit; commit message is clear.
- [ ] No DB/secrets/personal docs committed (`.gitignore`).

Test count command (PowerShell): `python -m pytest --collect-only -q` (or `python -m pytest -q`).

---

## 5. Repository map & where numbers live

### 5.1 Code
| Path | Role |
|---|---|
| `cover/store.py` | SQLite schema v6 (migrations v1→v6; v5 adds `orders.invoice_date`, v6 adds `fulfilment` to line items + policy versions), append-only helpers, `current_deadlines` view |
| `cover/policies.py` | Policy YAML import/validate, immutable versions, resolver (incl. `fulfilment` dimension), `tag_vocabulary`, `verified_merchant_rules`, `is_non_returnable` |
| `cover/deadlines.py` | Delivery/invoice/order anchor resolution, deadline drafts/persistence, `compute_deadlines_for_order`, `recompute_line_item_deadlines`, `NON_RETURNABLE` |
| `cover/corrections.py` | Overrides, pending-reminder cancellation, bitemporal policy corrections |
| `cover/orders.py` | Order/line-item creation, purchase JSON (accepts `product_policy_tag`, `invoice_date`, `fulfilment`), `set_policy_tag`, `set_fulfilment`, serial attach |
| `cover/serial_lookup.py` | Serial/IMEI Luhn+format validation, offline checksum adapter + optional generic HTTP lookup adapter, `verify_line_item_serial` (audit/review honesty) |
| `cover/llm_fallback.py` | Optional OpenAI-compatible LLM fallback for invoice fields (P4-02) + plan T&C terms (P4-08): strict JSON validation, prompt-injection-resistant untrusted-data prompt, no tools, date/bounds/arithmetic/quote-substring cross-checks, deterministic values never overwritten, 0.55 confidence cap, always human-reviewed; plan docs stay draft |
| `cover/ingestion/ocr.py` + `_ocr_worker.py` | Sandboxed receipt-image OCR (P4-01; PNG/JPEG/WEBP validation, isolated subprocess timeout/stripped env, optional PaddleOCR/Tesseract engines, injectable engine for tests) |
| `cover/ingestion/gmail_api.py` | Gmail API OAuth loopback + refresh-token read-only client + `ingest_gmail` (raw messages through .eml pipeline; token file gitignored) |
| `cover/app.py` | Desktop-style app mode: starts loopback-only server, auto-initializes empty DB with verified pack, opens standalone Edge/Chrome `--app` window with isolated profile (optional pywebview native window / default-browser fallback), free-port fallback | `COVER.cmd` | Windows double-click launcher for `cover app --db cover.db` |
| `cover/auth.py` | Hosted auth store: PBKDF2-SHA256 600k password hashing, dummy-hash timing defense, hashed session tokens/expiry, user CRUD (separate SQLite auth DB), `AttemptThrottle`, isolated per-user path helpers (`hosted_user_dir`/`hosted_user_db_path` → `<users-dir>/<user-id>/cover.db` + private `documents/`/`policy_submissions/`) |
| `cover/sync.py` | Append-only fact sync bundles (export/import, idempotence/tamper checks), deterministic deadline recompute, override propagation, single-sender TTL lease |
| `cover/policy_portal.py` | Policy-pack submission validation/copy, pending-review queue, human approve/reject + optional import/audit |
| `extension/` | Manifest V3 Chrome/Edge policy-page capture extension (local JSON download; no network calls) |
| `cover/merchants.py` | Registry (TIER1/TIER2 lists), request waitlist, sync to `added`, unseen added notifications, coverage summary |
| `cover/catalog.py` | Catalogue normalization + remembered corrections |
| `cover/entitlements.py` | Entitlement records + incident eligibility matrix + claim order |
| `cover/plan_parser.py` | Heuristic plan T&C parser → draft entitlement + human confirm |
| `cover/ingestion/` | `sandbox.py`, `_pdf_worker.py`, `parsers.py` (incl. `invoice_date`, fulfilment labels), `pipeline.py`, `imap.py` |
| `cover/monitor/semantic.py` | Policy semantic extraction/diff, watchlist runner (incl. `version_ids`, citation-mode fallback), review events |
| `cover/reminders.py` | Outbox scheduling/claim/lease, senders (JSONL/SMTP/Telegram), ICS, fault injection |
| `cover/claims.py` | Claim packet PDF builder, outcome, appeal |
| `cover/evaluation/` | metrics + harness |
| `cover/web.py` + `cover/templates/` | Local web UI (`base`, `dashboard`, `reviews`, `policies`, `deadline`, `audit`, `merchants`, `requests`, `wait`, `not_found`) |
| `cover/cli.py` | Click CLI (`cover ...`; 45+ commands) |
| `cover/demo.py` | Self-asserting demos (kernel/policy-change/crash/claim/plan) |
| `cover/merchants.py` | (see above) |
| `cover/paths.py` + `cover/_data/` | Repo fixtures vs bundled wheel data (`scripts/sync_bundled_data.py`) |

### 5.2 Evidence / fixtures / docs
- `fixtures/policy_pack/verified_public.yaml` — verified real rules (edit/add versions here).
- `fixtures/policy_pack/core.yaml` — **synthetic** demo pack (don't touch for real rules).
- `fixtures/policy_snapshots/verified/` — snapshots referenced by verified pack.
- `verification/snapshots/` — raw/render evidence (`*.html.gz` static, `*.html` rendered, `*.txt`, `manifest.json`).
- `scripts/fetch_policy_evidence.py` — static fetch + `SOURCES` + `RENDERED` list (reproducible manifest).
- `scripts/capture_policy_dom.py` — headless Chrome/Playwright rendered capture for JS pages/product pages (see 7.2).
- `fixtures/emails/`, `fixtures/eval_corpus/`, `fixtures/catalog/`, `reports/` — synthetic demo/eval/catalogue + committed synthetic report.
- `docs/` — `EXPLAINER.md`, `AI_HANDOVER.md`, `DEPLOYMENT.md`, `SECURITY.md`, `HUMAN_STEPS.md`, `STATUS.md` (root), `TODO.md`, `COMPLETED.md`, `POLICY_VERIFICATION.md`, `POLICY_PACKS.md`, `MARKET_TELUGU.md`, `BETA_TELUGU_LAUNCH.md`, `BETA_PLAN.md`, `DESIGN_QA.md`, `ROADMAP.md`, `beta/index.html`, `screenshots/`.
- `fixtures/policy_pack/watchlist.verified.yaml` — real static verified watchlist (22 rules; citation mode); `watchlist.example.yaml` remains the synthetic example.
- `scripts/redaction.py` — auto-redacts embedded keys/tokens in captured HTML; used by capture/fetch scripts; `tests/test_no_secrets.py` scans repo for secrets (2 tests).
- Tests: `tests/` 31 files, 211 tests (including `tests/test_hosted.py` 4 tests, `tests/test_security.py` 7 tests, `tests/test_app.py` 6 tests and `tests/test_sync.py` 4 tests). Counts are hardcoded in `tests/test_verified_pack.py` (rows 34, validate 34, tagged 27, generic 7, Myntra 5-tag dict incl. 30-day, Flipkart no-returns, Nykaa generic rule, CLI tags 27, "Imported 34 policy versions") and `tests/test_merchants.py` (verified dict counts: amazon 6, flipkart 9, bigbasket 2, blinkit 4, myntra 5, pai/reliance/bajaj/dmart/vijay/nykaa 1 each, croma 2; 12 verified / 15 pending).
- Scripts: `build_fixtures.py`, `fetch_policy_evidence.py`, `capture_policy_dom.py`, `make_demo_gif.py`, `sync_bundled_data.py`.
- Workflows: `.github/workflows/ci.yml` (tests/demos/eval), `.github/workflows/policy-watch.yml` (real verified watchlist, citation mode, durable cached DB/snapshots + artifact).

### 5.3 Where the numbers must be updated
Search for these strings after any change: `34 rules`, `34 cited`, `27 product-page`, `27 tags`, `12 verified`, `15 pending`, `211 tests` (or `211 passed`), `22 snapshots`, `schema v6`, and specific counts in tests.

| File | What mentions current state |
|---|---|
| `README.md` | intro honesty block (tests, rules, verified/pending), feature bullets (verified pack + Croma/Myntra), evidence table (tests, verified pack, Tier-2 counts, `test_verified_pack.py` count), CLI examples/comments, docs index |
| `STATUS.md` | verification line (tests), verified pack row, Tier-2/waitlist row, policy pack content row, proposed-only notes |
| `docs/TODO.md` | "Last updated" summary line, next-up order, P2-13 residual, P3-14, P2-12/13 etc. |
| `docs/BETA_PLAN.md` | status tests count, item 1 (rules/tags/verified/pending), item 2 (Myntra tags, merchant-wide list), deferred queue |
| `docs/BETA_TELUGU_LAUNCH.md` | version+tests line, beta scope table, tag cheat-sheet rows, note, Day 5–7/8–11, go/no-go, remaining gap list |
| `docs/MARKET_TELUGU.md` | platform table rows, tag chooser paragraph, waitlist paragraph, full-power items 1–2 |
| `docs/POLICY_VERIFICATION.md` | status line, snapshot table + file note, per-merchant findings, probe table, pack build section (rules/tests/coverage), residual, out-of-coverage |
| `docs/POLICY_PACKS.md` | conventions (tags, merchant-wide, invoice_date, non-returnable, conditional clauses, rendered capture) |
| `docs/EXPLAINER.md` | status table, trust table, count-sensitive Q&A (Myntra/Croma/verified-merchants), 60-sec pitch |
| `docs/beta/index.html` | hero chips, verified merchants/tag rows, pending list count |
| `docs/COMPLETED.md` | append a new dated session row (don't rewrite old entries) |
| `tests/test_verified_pack.py` / `tests/test_merchants.py` / `tests/test_fulfilment.py` | hardcoded counts & expected rule sets / fulfilment dimension tests |
| `docs/AI_HANDOVER.md` | this file's section 3 table + counts |
| `docs/HUMAN_STEPS.md` | human-only checklist (update when a human-blocked item is completed or counts/URLs change) |

---

## 6. Remaining work — priority queue

| Priority | ID | Work | Who / needs | Notes |
|---|---|---|---|---|
| P0 (human) | **P3-14** | Run Telugu community beta: share invite + `docs/beta/index.html`, onboard 5–8 users operator-assisted (`telugu_beta.db` verified pack), track orders, deliver reminders, collect feedback + waitlist demand, write `docs/PILOT_REPORT.md` | **You/operator** (AI cannot message people) | Kit ready; waits for beta invite sent |
| P0 (needs data) | **P2-11** | Consented, anonymised real invoice holdout corpus → `cover eval --corpus ... --out reports/holdout`; publish; no tuning | Needs real users/receipts | Unblocks real accuracy claims; kit in `BETA_PLAN.md` |
| P1 (AI) | **P2-13a** | **DONE (2026-12-31)** — Croma product-page tag `croma_brand_replacement_7` ("7 Days Brand Replacement") captured & encoded; untagged Croma items flagged `NEEDS_CONFIRMATION` against the 48h generic rule | Done | See 3.1 |
| P1 (AI) | **P2-13b** | **JioMart category annexure mapping** (7/10-day returns; 5-day electronics defect/DOA; 24h damage; Annexure II/III non-returnable) | AI, live web / captured rendered snapshot | See 7.3; rendered policy snapshot captured but not encoded (no clear start anchor) |
| P2 (AI) | **P2-13c** | **Tata Cliq product-page tag vocabulary** (FAQ says product page prevails; electronics 7-day non-installable; Home & Furniture 7-day exceptions) | AI, live web | See 7.3 |
| P2 (AI) | **P2-13d** | **Myntra additional descriptors** — 30-day (`myntra_return_30`) captured 2026-12-31; still sample more categories for other observed descriptors/non-returnable wording (only observed tags) | AI, live web | See 7.2 |
| P2 (AI) | **P2-13e** | **DONE (2026-12-31)** — Seller/fulfilment dimension (schema v6, resolver, parser labels, purchase JSON, `cover product set-fulfilment`, 4 tests); no verified rule uses it yet | Done | See 7.4; add fulfilment-specific rules only with verbatim quotes |
| P2 (AI) | **P2-13f** | **DONE (2026-12-31)** — Non-returnable marketplace product-page tags: Amazon `amazon_non_returnable` (returns-policy quote) + Flipkart `flipkart_no_returns` (observed rendered product page "No returns") → `NON_RETURNABLE`; damaged/replacement remedy paths stay documented caveats | Done | See 7.5 |
| P2 (AI) | **P2-13g** | Other Tier-2: AJIO/Meesho/Tira/Purplle (blocked/erratic), Zepto/Instamart/Flipkart Minutes (quick commerce; Flipkart Minutes has no official return page found), brand stores (Apple/Samsung/Xiaomi/OnePlus/boAt), Snapdeal/Decathlon/IKEA | AI + manual browser if needed | See 7.3 |
| P2 (AI/ops) | **P2-12** | **Real verified policy watcher** — DONE in code: `watchlist.verified.yaml` (22 static cite-backed rules), citation-mode monitor checks, `.github/workflows/policy-watch.yml` daily with durable cached DB/snapshots/artifact. Remaining human: enable/run workflow on GitHub; rendered product pages need manual recapture cadence | AI done + human enable/ops | `docs/HUMAN_STEPS.md` §4 |
| P2 (time) | **TTL refresh** | Verified snapshots `verified_on` 2026-12-30/31, `ttl_days 30` → earliest stale **2027-01-29** (new rules 2027-01-30). Re-fetch/re-capture, diff hashes; if text material changed add **new version** (not edit); update docs | AI, live web | See 7.6; `cover policy watch` handles static citation presence, JS pages need rendered capture |
| P2 (data) | **P2-14** | Usable calibration artifact from real holdout → auto-accept routing | Needs P2-11 | Currently synthetic preview unusable by design |
| P2 (creds) | **P3-12 / P4-03 / P4-04** | Live **SMTP** (T-3/T-1 sent ledger, 2026-12-31), **Telegram** (T-3 delivered, 2026-12-31) and **IMAP fetch** (5 emails; non-invoice flagged `needs_review`, 2026-12-31) **verified**; **WhatsApp Cloud API sender adapter** and **Gmail API OAuth/ingest** code implemented + fake-HTTP tested (`WhatsAppSender`, `cover gmail-auth`/`ingest-gmail`); live WhatsApp needs Meta credentials, live Gmail OAuth needs Google Cloud client ID/secret; bounce handling untested | Done except live WhatsApp/Gmail OAuth/bounce | SMTP/IMAP/Telegram adapters live-smoke done; WhatsApp/Gmail fake-tested |
| P3 (human) | **P3-06 / P3-08 / P3-09** | Real pilot metrics, retrospective, claim-workflow outcome study | Human pilot | Don't claim until data exists |
| P3 (ops) | **P3-10** | **Docker build smoke DONE (2026-12-31)** — image `cover:v0.1.0`, container `intelligent_shaw` serves web HTTP 200, tags + validate pass inside; remaining only optional PyPI publish | Done / optional PyPI | Wheel/sdist built + fresh-venv smoke passed |
| P4 (code complete 2026-12-31; live/ops residuals) | **P4-01..11 + security** | **ALL P4 code items implemented 2026-12-31: P4-01 OCR adapter, P4-02/08 LLM fallback, P4-03 Gmail OAuth/ingest, P4-04 WhatsApp adapter, P4-05 hosted auth/per-user isolated SQLite+documents+submissions/TLS, P4-06 file-bundle sync, P4-07 serial lookup adapters, P4-09 community portal, P4-10 browser extension, P4-11 Docker PDF sandbox**; security hardening (tenant isolation, auth throttles, CSP/headers, file perms, URL/HTTPS checks) | Live Meta/Google/provider/LLM/OCR credentials/engines, shared Postgres adapter and production hardening (RBAC/MFA/backups/DPDP UI/monitoring/pen test) remain external/future | See 7.11, 7.12 and `STATUS.md` |

Also unclaimed small UX task from earlier planning: product-page screenshot → tag suggestion/capture UI; Telugu UI labels (UI English today); bilingual reminder templates.

---

## 7. Step-by-step playbooks for remaining parts

### 7.1 Add a new verified policy (rule + evidence) — general recipe

1. **Collect evidence.**
   - Static page works with requests: add source to `SOURCES` in `scripts/fetch_policy_evidence.py`, run `python scripts/fetch_policy_evidence.py`. (It saves `<slug>.html.gz`, `<slug>.txt`, updates `manifest.json` for all SOURCES/RENDERED.)
   - JS-only/403 page or product page: use the new helper:
     ```bat
     python scripts/capture_policy_dom.py --url URL --slug merchant_page_rendered --merchant merchant --label "..." --citation "verbatim sentence" --fixture merchant_page.html --wait 5
     ```
     It saves `verification/snapshots/<slug>.html/.txt`, upserts manifest, copies fixture (`fixtures/policy_snapshots/verified/<fixture>`), exits 1 if citation not present. Add a matching `RENDERED` entry (slug/url/merchant/label/file) in `scripts/fetch_policy_evidence.py` so re-running the fetch script preserves the manifest entry.
   - Note: `scripts/fetch_policy_evidence.py` `RENDERED` entries use files already in `verification/snapshots/` (it does not re-capture automatically). Keep `.html` filenames matching.
2. **Add the YAML rule** to `fixtures/policy_pack/verified_public.yaml` under `policies:`.
   - **Product-page tag rule:**
     ```yaml
     - key: merchant:tag_merchant_xxx
       merchant: merchant
       product_policy_tag: merchant_xxx
       precedence: 95
       versions:
         - version: 1
           effective_from: "YYYY-MM-DD"        # actual verification date
           return_days: 7
           return_type: refund                  # refund | replacement_only | none
           start_anchor: delivery_date          # delivery_date | order_date | invoice_date
           source_url: "https://..."
           citation: "Verbatim descriptor/clause from the page"
           snapshot_path: ../policy_snapshots/verified/<fixture>.html
           verified_on: "YYYY-MM-DD"
           ttl_days: 30
     ```
   - **Merchant-wide rule:** omit `product_policy_tag` (defaults `*`), keep `precedence: 95`, same version fields. Used when official page states a merchant-level policy. State caveats in comments + docs.
   - **Explicit non-returnable:** `return_type: none`, no `return_days`/`replacement_days`/`warranty_months`; resolves to `NON_RETURNABLE` no due date/no reminders. Do not encode as 0 days.
   - **Invoice-date anchor:** `start_anchor: invoice_date`; needs `"invoice_date"` in purchase JSON or extracted from invoice docs; missing → flagged fallback (`invoice_date_missing_estimated`).
   - **Conditional clause caution:** a clause for one condition only (e.g. Croma damaged 48h) can be a conservative merchant-wide rule only if citation + caveat + pending wider windows are clearly documented.
   - **No warranty durations** unless the page explicitly warrants them (return pages don't).
   - Update the header comment block listing tags/rules.
3. **Validate + smoke test**:
   ```bat
   cover policy validate fixtures/policy_pack/verified_public.yaml
   ```
   Import in a scratch DB and check resolution (e.g. `cover --db tmp.db init --pack fixtures/policy_pack/verified_public.yaml`, `cover --db tmp.db tags --merchant ...`, or add a test).
4. **Tests:** extend `tests/test_verified_pack.py` (resolution/date/citation/abstention cases) and update all hardcoded counts. Extend `tests/test_merchants.py` verified dict/tag_count/rule_count/coverage summary if the merchant changes from pending → verified. Run targeted tests.
5. **Bundled data + full DoD** (section 4).
6. **Docs** per section 5: `POLICY_VERIFICATION.md` (new section with verbatim quotes + caveats + snapshot row + probe table row), `MARKET_TELUGU.md` row, `POLICY_PACKS.md` if new convention, `EXPLAINER.md`, `BETA_TELUGU_LAUNCH.md` cheat-sheet + invite line if relevant, `README`, `STATUS`, `TODO`, `BETA_PLAN`, `docs/beta/index.html`, append `COMPLETED`.
7. Commit.

### 7.2 Product-page descriptor tags (Myntra / Croma style)

- Live sampling pattern: open category/search URL in headless Chrome, get first product link with `/buy`, navigate, wait ~4s, inspect:
  - visible descriptor lines (e.g. `Easy 7 days returns and exchanges`, `7 Days Brand Replacement`, `Easy 14 days exchanges` + "cannot be returned");
  - embedded JSON `returnPeriod` where present.
- Use `scripts/capture_policy_dom.py --url <actual product URL> --slug ... --merchant ... --label ... --citation "<descriptor>" --fixture ... --wait 6`.
- **Only encode descriptors actually observed.** Unknown wording stays untagged → `no_policy`; never map to nearest tag.
- **Anchor rule:** product descriptors state duration but not start event; Myntra uses `start_anchor: delivery_date` documented as assumption (FAQ says days from delivery/pickup at delivery address). For new merchants, look for explicit anchor wording; if absent, document assumption/caveat or leave pending.
- **Croma 7-day tag (DONE 2026-12-31):** `croma_brand_replacement_7` encoded from rendered realme Pad product page citation "7 Days Brand Replacement" (`return_days: 7`, `replacement_only`, delivery anchor documented as assumption; product-page exclusions caveat: software/activation/installation/carry-in service-centre processes not over-promised). Untagged Croma items resolve the 48h generic damaged rule flagged `NEEDS_CONFIRMATION` because a more specific product-page rule exists.
- **Myntra samples (partially done):** captured 5 descriptors (`myntra_return_7`, `myntra_exchange_7`, `myntra_return_14`, `myntra_exchange_14`, and new **`myntra_return_30`** "Easy 30 days returns and exchanges" from watch straps, 2026-12-31). Additional not-yet-observed descriptor values (e.g. 10/15-day, explicit non-returnable descriptor) may be sampled; encode only observed wording with captured snapshot. Ambiguous generic "Items like innerwear..." wording without a positive descriptor stays untagged.

### 7.3 Remaining Tier-2 merchants — notes per platform

All pages are public; use static fetch when it works, rendered capture when not. Save evidence; encode only explicit rules with quote + anchor. Keep pending otherwise.

- **Croma (done / residual):** official `/cancellation-and-return` rendered snapshot captured; 48h damaged clause `croma:general_damaged_replacement_2d` and product-page 7-day brand replacement tag `croma_brand_replacement_7` are encoded. Policy-page 7-day category table has no stated start event and stays unencoded; product-page delivery anchor is an assumption documented in docs/tests. Exclusions: software issues, buyer's remorse/used/activated, gift items, installation by authorised brand center, carry-in service-centre process for mobiles/laptops/tablets/accessories.
- **JioMart:** rendered policy snapshot now captured (`jiomart_cancellation_return_rendered.html`, 892,469 bytes, manifest entry; citation of policy text captured; auto-redaction ran on page). Not encoded yet: Annexure I (Scheduled/Quick orders): Home & Lifestyle 7 days; Sports/Fitness/Bags/Toys 7 days; Handloom/Handicraft 7 days; Pet care 7 days; Fashion & Accessories 10 days; Lingerie/innerwear 10; Footwear 10; Belts/Wallets/Bags 10; Watches 7; Eyewear 7; Fashion Jewellery 7; Crafts of India sarees/dupattas/footwear 7; Electronics installation-not-required 5 days defect/DOA & 24h damage; Installation required TVs/large appliances: technician visit/return rules (no stated day window in excerpt). Annexure II non-returnable categories (groceries, dairy, staples, packaged foods, beverages, home care, personal care, furniture, etc.; 24h contact for damaged/missing/wrong on non-returnable). Annexure III local shops all non-returnable (24h issues). Also 24h for undelivered-marked-delivered. *Why still pending:* no clear return-window start anchor found; product pages likely display a return tag — sample them and encode product-page descriptors if observed (tag dimension), otherwise leave pending rather than assume anchor/category mapping. (Full probe of JioMart product links via search didn't yield product pages in headless run; use direct product URLs or user browser samples.)
- **Tata CLiQ:** Terms captured earlier: Returns Policy (product page prevails), Electronics Return Policy (`https://www.tatacliq.com/terms/electronics-return-policy`: non-installable 7 days from delivery; headphones/accessories/kitchen appliances 7 days; large appliances category; non-returnable list), Home & Furniture Return Policy (`/terms/furniture-return-policy`: 7 days from delivery for damaged/defective/wrong/missing; change of mind not eligible), Replacement Policy. Needs product-page descriptor vocabulary/sampling; encode tags only for observed wording; category rules by exact categories possible but product page prevails (so prefer tag capture).
- **AJIO / Meesho / Nykaa:** AJIO/Meesho remain blocked/JS-shell (HTTP 403 / legal page JS shell); Nykaa was captured live via headless Chrome 2026-12-31 and encoded merchant-wide (`nykaa:general_return_15d`, 15 days from delivery; caveats). Tira SSL error; Purplle policy captured — damaged must be reported the day you receive it, incorrect items replaced, others case-by-case; no fixed day window → pending; don't encode same-day as fixed window unless anchor/rule explicit. Nykaa Fashion (`nykaafashion.com`, 7 days from delivery) is a separate domain not in the registry — pending.
- **Zepto / Swiggy Instamart / Flipkart Minutes:** quick commerce; `/return-policy` on Zepto 404/JS; not probed for Instamart/Minutes. Capture official help pages with rendered script; if category complaint windows stated (like Blinkit), encode careful tags with citations/conditions; otherwise pending.
- **Brand stores (Apple India, Samsung Shop, Xiaomi/OnePlus/boAt etc):** warranty/repair policies often brand-specific; entitlements can track manually now. If adding, follow evidence rules; don't assert warranty months from return pages.
- **Snapdeal/Decathlon/IKEA:** 404/timeout/low priority; retry or note pending.
- Remember `cover/merchants.py` has TIER2 list already; when a merchant flips to verified via precedence-95 rule/tag, `/merchants` shows green, requests flip to added + pop-up; `tests/test_merchants.py` expected dict & counts must update.

### 7.4 Seller/fulfilment dimension — IMPLEMENTED (schema v6, 2026-12-31)

- **Why:** Amazon replacement policy says *"Fulfilled by Amazon items, Prime eligible items and few Seller Fulfilled items are eligible for free replacements."*, *"Items within return window and in stock (exact same item) with same seller are eligible for free replacement."*, out-of-stock same seller → only refund; Seller-Fulfilled may need same seller. Flipkart: seller-provided scheme. The model now supports fulfilment-scoped rules; the verified pack does **not** yet encode a fulfilment-conditioned rule because the existing return-window rules don't assert different windows per fulfilment.
- **What is built:** schema v6 `line_items.fulfilment` + `policy_versions.fulfilment TEXT NOT NULL DEFAULT '*'`; dimension in `EDITABLE_POLICY_FIELDS`, `normalize_policy_row`, `_dim_match`, `_specificity` (`fulfilment_exact`), `_rank_tuple`, `_compatible_ignoring`, uncertainty loop (`fulfilment_unknown` when fact missing and a more specific rule exists), conflict bucket now ignores only effective_from/version; corrections/monitor approvals preserve it; `deadlines.py` facts include `line_item.get("fulfilment")`. Parsers detect explicit `Fulfilled by Amazon(.in)` / `Seller Fulfilled` / `Flipkart Assured|Flipkart Fulfilled|F-Assured` (unique label only; conflicting labels → None + no evidence), pipeline stores it; `add_line_item`, `add_purchase_from_dict` (top-level or item `"fulfilment"`), `set_fulfilment` + `cover product set-fulfilment` (normalizes spaces/hyphens, appends recomputed deadlines, resolves related fulfilment review items, audits). Tests in `tests/test_fulfilment.py` (4 tests).
- **Adding fulfilment-specific verified rules later:** include a `fulfilment:` value on the policy group or version (e.g. `amazon_fulfilled`, `seller_fulfilled`) and a verbatim citation that explicitly makes that distinction; keep generic rules with `*`. Remember `_dim_match` requires exact fact match when value is not `*`; missing fact → conservative wildcard fallback flagged `NEEDS_CONFIRMATION`/`fulfilment_unknown`. Do not assert "same seller/exact item/out of stock" conditions the schema cannot represent (no seller_id/stock dimensions) without documenting the limitation.

### 7.5 Non-returnable marketplace product-page tags (Amazon / Flipkart)

- Amazon snapshot quote: *"Products marked as \"non-returnable\" on the product detail page cannot be returned."* → **`amazon_non_returnable` DONE 2026-12-31** (`return_type: none`, no days, `precedence: 95`, `start_anchor: delivery_date` (not used for NON_RETURNABLE), snapshot `../policy_snapshots/verified/amazon_in_returns_policy.html`, `verified_on: 2026-12-31`, `ttl_days: 30`). Resolves to versioned `NON_RETURNABLE`, no due date/reminder/review; documented caveat: Amazon's non-returnable policy type also mentions damaged/defective/wrong delivery remedies and a 5-day contact window, not encoded in this generic tag.
- Flipkart **`flipkart_no_returns` DONE 2026-12-31** — rendered product pages showed **"No returns"** as the visible policy line (XYXX men brief, Dettol hand sanitizer, dry-fruits grocery samples; books showed "7 Days Replacement"). Snapshot `verification/snapshots/flipkart_product_no_returns_rendered.html` (1,021,476 bytes, SHA-256 `3d7bc3501d2ccab8…`) → fixture `../policy_snapshots/verified/flipkart_product_no_returns.html`; `return_type: none`, no days, `precedence: 95`, citation "No returns", `verified_on: 2026-12-31`, TTL 30d. Caveat: replacement/damaged/defective/wrong-item remedies are not asserted by this tag (verify with Flipkart support); Flipkart's static watchlist has only the 8 policy-table rules, this product-page tag is rendered evidence refreshed manually.
- Other Flipkart non-returnable-specific wordings (if ever displayed) can be added only if explicitly observed with a captured snapshot; don't stretch "No returns" beyond its wording.

### 7.6 30-day TTL refresh / re-verify snapshots (deadline: after 2027-01-29)

- Verified rules have `verified_on: 2026-12-30` (older rules) or `2026-12-31` (Amazon/Flipkart non-returnable, Myntra 30-day, Croma product tag, Nykaa return 15d), `ttl_days: 30` → older rules stale after **2027-01-29**, newer after 2027-01-30, and resolver abstains (`policy_stale`) until re-verified.
- Refresh:
  1. `python scripts/fetch_policy_evidence.py` for static sources (`SOURCES` + `RENDERED` entries; rendered list just re-hashes existing files — static pages refetched).
  2. Re-capture rendered pages with `scripts/capture_policy_dom.py` (Pai, Reliance Digital, DMart, Croma, Myntra product samples) — check each page's wording still matches; if text materially changed add a **new policy version** (new `version`, new `effective_from`, updated snapshot_path/citation/verified_on; keep old version), don't edit old versions.
  3. If only wrapper/design changes with identical policy text, you may add a new version with same rule + refreshed snapshot/verified_on? Policy versions are immutable; approved practice: add new version if citation/snapshot changed, and note in COMPLETED. Update `verified_on` only via new version. `cover policy correct` is for mis-reads.
  4. Update tests/doc counts; `cover policy validate`; tests.
- `cover policy watch --watchlist fixtures/policy_pack/watchlist.verified.yaml` does citation-presence checks for static verified pages (missing citation → pending `citation_missing` event, never auto-applied); JS/product pages still need rendered capture or manual re-verification.

### 7.7 P2-11 holdout corpus + P2-14 calibration

- Follow `docs/BETA_PLAN.md` holdout kit: explicit consent, anonymise, manifest schema (`file`, `expected.outcome`, fields, optional `deadlines`), keep out of parser tuning; even 20–50 gives directional numbers, gates require ≥300 per field segment / ≥200 policy resolution; zero silent errors + ≥99% observed accuracy for `usable_for_auto_accept`.
- Run: `cover eval --corpus path\to\holdout --out reports/holdout --as-of YYYY-MM-DD` (and `--pack`, `--corpus` flags exist). Publish generated report/calibration; don't hand-edit report.
- `docs/PILOT_REPORT.md` + update gates/roadmap after pilot. Until then never claim real accuracy.

### 7.8 P2-12 deployed policy watcher

- **Done in code (2026-12-31):** `fixtures/policy_pack/watchlist.verified.yaml` lists 22 static cite-backed verified rules across Amazon.in (6), Flipkart (8), BigBasket (2), Blinkit (4), Bajaj Electronics (1), Vijay Sales (1), all with `mode: citation`. `check_policy_source(..., citation_fallback=True)` checks the verbatim citation against normalized full visible page text: present → `no_change` (+ audit), missing → pending `citation_missing` event (deduped; human review required). `run_watchlist` supports `version_ids` lists. `.github/workflows/policy-watch.yml` runs daily/workflow_dispatch: restores cached DB/snapshots, imports verified pack idempotently, runs watchlist, prints pending events, saves cache + artifact. `read_source` accepts up to 10 MB / 20 s with an honest UA; verified locally: all 22 `no_change`.
- **Remaining (human/ops):** enable/run the workflow on GitHub (or schedule locally via Task Scheduler: init + watch). Rendered/JS pages (Pai, Reliance Digital, DMart, Croma, Myntra product samples) are not in the static watchlist; refresh them periodically with `scripts/capture_policy_dom.py` before TTL. Fetch failures create review items; never auto-apply events.

### 7.9 Live channel smoke tests (P3-12 / P4-03 / P4-04)

- `.ics` export is offline; `cover reminder run` supports JSONL, SMTP (`--smtp-host ... --smtp-user ... --smtp-password` etc. — check `cover reminder run --help`), Telegram (`--telegram-token-env VAR --telegram-chat-id ID`).
- Live SMTP **verified 2026-12-31** with Gmail App Password/STARTTLS: ledger `sent` for T-3 (attempts=1) and T-1 (attempts=2, succeeded on retry); never commit creds. Bounce handling not exercised.
- Telegram **verified 2026-12-31**; BotFather token + chat ID via env; real T-3 delivered. Note Telegram has no idempotency key (retry duplicate risk).
- IMAP **verified 2026-12-31**: authenticated and fetched 5 messages (matched 58 for `SINCE 01-Dec-2026`); all 5 were ordinary inbox emails and correctly flagged `needs_review`. For invoice extraction test use `--search "FROM amazon.in"` or `"SUBJECT invoice"`; Gmail API OAuth/ingest code exists (fake-HTTP tested) but live consent needs Google Cloud credentials; forwarding-address ingestion remains unbuilt.

### 7.10 P3-14 Telugu beta run (human + AI support)

- Init verified-only DB: `cover --db telugu_beta.db init --pack fixtures/policy_pack/verified_public.yaml`
- Share `docs/beta/index.html` + Telugu/English invite from `docs/BETA_TELUGU_LAUNCH.md`.
- Operator flow: collect invoice/screenshot + product page tag; `cover --db telugu_beta.db tags --merchant X`; `purchase add --json ...`; `cover product set-policy-tag --line-item ID --tag TAG`; `cover reminder ics --out user.ics` or reminders; missing app → `/merchants` request wait page; feedback form; track confirmed saves vs would-have-missed (separate); write `docs/PILOT_REPORT.md`.
- AI can help prepare order JSONs, review pilots, summarize feedback; cannot send invites/onboard people.

### 7.11 Phase 4 (code implemented 2026-12-31; live credentials/engines/production ops remain)

**Whole-project completion stages and smooth deployment (operator-assisted beta today → self-host → hosted production with auth/Postgres/TLS/workers/backups/DPDP checklist, CI/CD + rollback, go/no-go gates): see [`docs/DEPLOYMENT.md`](DEPLOYMENT.md).** Stage order there: Stage 0 operator beta now → Stage 1 evidence/model completion → Stage 2 real-world validation → Stage 3 self-serve readiness → Stage 4 launch & operate.

Order in `docs/BETA_PLAN.md` / `TODO.md`:
1. **P2-13 residual** Tier-2 policies + seller/fulfilment + non-returnable tags + TTL refresh.
2. **P4-02 LLM fallback extraction** — strict JSON schema, no tools/side effects, prompt-injection defenses, deterministic cross-checks (totals, labels), everything confidence-flagged + reviewable; never source of policy/deadline; privacy/consent for sending invoices to model.
3. **P4-01 OCR** — sandboxed worker (PaddleOCR), page/size limits, review/confidence; no direct trust of OCR numbers.
4. **Live channel tests** (SMTP/Telegram/IMAP) — user credentials.
5. **P4-05 hosted mode** — auth, TLS, **per-user isolated SQLite DB + per-user `documents/`** implemented 2026-12-31 (`cover web --hosted` + `/login`/`/register`/`/logout`, `cover auth` admin CLI, optional `--tls-cert/--tls-key` or reverse-proxy `--secure-cookies`, same-origin POST check); each account lives in `<users-dir>/<user-id>/cover.db` + `documents/` and `auth delete-user <email> --delete-db` removes only that user's directory; local mode remains no-auth on loopback. Shared Postgres adapter behind `Store`/repository layer, DPDP export/delete UI and hosted backups/production deploy remain future.
6. **P4-06 sync** (append-only events, deterministic recompute, single-sender lease) **DONE 2026-12-31** as file-bundle sync (`cover sync export/import`; content-addressed idempotent events + lease; no cloud relay/server), **P4-04 WhatsApp notification adapter DONE (live needs Meta credentials; receipt-intake bot not built)**, **P4-07 serial/IMEI lookup DONE**, **P4-09 community portal DONE**, **P4-10 browser extension DONE**, **P4-11 Docker PDF sandbox DONE**, **P4-03 Gmail OAuth/ingest DONE (live Google creds needed)**.

### 7.12 Security / tenant-isolation hardening (2026-12-31)

- **Tenant isolation is non-negotiable:** every hosted route must open only the session user's `<users-dir>/<user-id>/cover.db`; per-user `documents/` and `policy_submissions/` live under that directory; never read `submissions_dir` shared in hosted mode. `cover/auth.py:hosted_user_dir` validates user IDs; `cover/web.py:_store_for_request`, `_submissions_dir`, `_actor`.
- **Auth:** PBKDF2-SHA256 600k iterations + per-user salt; unknown-email dummy hash; opaque 32-byte session tokens stored as SHA-256 hashes with expiry; login rotates session; `AttemptThrottle` login/registration limits; `--no-registration`; cookies HttpOnly/SameSite=Lax/Secure.
- **HTTP:** `cover/web.py` security headers/CSP (`end_headers`), no Python version, Origin/Referer + `Sec-Fetch-Site` check, 1 MB body cap/413, 30s timeout, generic hosted 500s. Templates autoescape and contain no JavaScript.
- **Files/network:** `cover/util.py:harden_private_dir/harden_private_file` (0600/0700 best effort POSIX); applied to Store DB/WAL/documents/archive, AuthStore DB, hosted user dirs, Gmail token, sync bundles/logs/leases, reminder JSONL sink, claims outputs, `.ics`, policy submissions. `Store.archive_document` validates hash/ext/exclusive create/symlink. Remote LLM/serial endpoints require HTTPS unless loopback and default HTTP helpers disable redirects. Local no-auth web refuses non-loopback binds unless `--allow-insecure-bind`.
- **Tests:** `tests/test_security.py` (7 tests) + `tests/test_hosted.py` (4). Full-hosted production hardening (OS ACLs/disk encryption, RBAC/MFA/password reset, encrypted backups/restore drills, DPDP UI, edge rate limits/WAF, monitoring, dependency scan, independent pen test) is tracked in `docs/SECURITY.md` and `docs/TODO.md`; do not claim production-grade hosted security without them.

### 7.13 Desktop app mode + performance/accuracy (2026-12-31)

- **App experience:** `cover app` / `COVER.cmd` → `cover/app.py:run_app` → `start_app_server` (always `127.0.0.1`, verified pack auto-init if DB empty, free-port fallback) + `launch_app_window` (Edge/Chrome `--app=URL`, isolated profile, no tabs/address bar, `--disable-background-mode`, `--disable-extensions`; optional `.[desktop]` pywebview; default browser only fallback). CLI: `cover app [--db ... --port ... --browser ... --profile-dir ... --no-window]`.
- **Performance:** `merchants.ensure_registry` reads existing slugs once and inserts only missing rows; `list_merchants` uses aggregate `GROUP BY` queries instead of per-merchant N+1 queries; `Store.migrate` seeds registry only when empty and `Store.close` no longer runs a WAL checkpoint per request; `render_dashboard` passes one `coverage_summary` into `_base_ctx`. Benchmark: ~14-30 ms local HTTP page requests in this workspace.
- **Accuracy:** `util.money_to_cents` uses `Decimal` ROUND_HALF_UP to integer paise; `orders.add_purchase_from_dict` and `ingestion.parsers.parse_money_to_cents` use it; add_months clamps month-end/leap-year; `tests/test_app.py` (6 tests) covers exact money/date math, decimal invoice totals, 100-order aggregate counts + dashboard speed + deterministic recompute, app server verified-pack init, standalone window command/launcher, CLI/app launcher. Do not revert exact money/date math to floats.

---

## 8. Common pitfalls / platform notes

- **Windows / cmd.exe:** user's terminal is cmd (`cd /d P:\projects\cover`); avoid `<...>` placeholders in runnable commands (cmd treats `<`/`>` as redirection). PowerShell in tool calls is fine for file edits; `python` commands with quotes must avoid broken escaping (use `python -c "..."` simple or temp scripts under `C:\Users\PARDHU\AppData\Local\Temp\opencode\`).
- **Unicode output:** `cover` reconfigures stdout to utf-8; `python -c` on Windows may default cp1252 → use `sys.stdout.reconfigure(encoding='utf-8', errors='replace')`.
- **Playwright/Chrome for rendered captures:** Playwright Python is installed locally; no bundled Chromium binary, so pass system Chrome path (`C:\Program Files\Google\Chrome\Application\chrome.exe` or Edge) — `scripts/capture_policy_dom.py` auto-detects. If running elsewhere: `pip install playwright`, pass `--chrome` or install browsers (`playwright install chromium`).
- **Sites block scripted fetch** (403/SSL/JS) — don't retry aggressively; use rendered capture or leave pending.
- **Never commit raw merchant HTML without redaction** — pages embed API keys/analytics tokens. Use `scripts/capture_policy_dom.py` / `scripts/fetch_policy_evidence.py` (both call `scripts/redaction.py`); run `python -m pytest tests/test_no_secrets.py -q`. If a key already leaked into commits, follow `docs/SECURITY.md` (rotate if yours, redact, rewrite history, force push, verify every commit with `git grep` across `git rev-list --all`).
- **Line endings:** git warns LF→CRLF on Windows; harmless. Don't reformat whole files.
- **Tests with hardcoded counts:** adding a rule/merchant flips several assertions in `test_verified_pack.py` (rows, validate, tagged/generic, Myntra dict, `Imported N policy versions`, `tags --json` length) and `test_merchants.py` (verified dict counts, coverage summary). Update them all and docs counts. `test_fulfilment.py` covers schema v6 fulfilment behaviour and imports the verified pack expecting 34 versions.
- **Bundled fixtures:** any change under `fixtures/` must be followed by `python scripts/sync_bundled_data.py`; `test_packaging.py` compares byte-for-byte.
- **DB files in repo root** (`cover.db`, `stage.db`, `telugu_beta.db`, `popup_demo.db`) are gitignored local artefacts; don't commit. `demo_output/`, `build/`, `dist/`, `documents/` gitignored too.
- **GitHub remote:** `origin` = `https://github.com/Pardhu2329/cover.git`; branch `main`. Push only with the user's git credentials (`git push -u origin main`). The remote currently has a placeholder initial commit (`# cover`) with unrelated history; if push is rejected as non-fast-forward, ask the user before running `git push --force-with-lease origin main`. `gh` CLI is NOT authenticated in this environment (use the user's credential manager); never force-push without confirming.
- **No live credentials in repo**; use env vars only.

---

## 9. Good first tasks for a new AI (small → bigger)

1. Read docs and run the Definition of Done to confirm state (5 min).
2. **Sample additional Myntra descriptors** (rendered capture; see 7.2) and quick-commerce policies (see 7.3).
3. **JioMart category/descriptor mapping** (rendered policy snapshot already captured; sample product pages for return tags; see 7.3).
4. **Tata Cliq / Zepto / Instamart / Flipkart Minutes policy sampling** with rendered capture (see 7.3).
5. **Fulfilment-specific rules only if verbatim quote supports them** (schema v6 dimension already built; see 7.4).
6. **TTL refresh** when near/after 2027-01-29 (see 7.6).
7. Run the beta (human) and collect sound real holdout (see 7.7/7.10 and `docs/HUMAN_STEPS.md`) — the only path to real accuracy/claim claims.
8. Enable/run the scheduled policy-watch workflow on GitHub (human; see 7.8).

**Remember: COVER's value is honest, cited evidence. If unsure, abstain and document — never guess.**
