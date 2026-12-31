# COVER — AI handover & continuation guide

**Repository:** https://github.com/Pardhu2329/cover (branch `main`, remote `origin`) · **Updated:** 2026-12-30 · **Version:** `v0.1.0` reference implementation
**Purpose of this file:** give this + `docs/EXPLAINER.md` + `docs/DEPLOYMENT.md` to any AI coding agent so it can continue COVER without breaking its honesty/evidence guarantees. It covers **what is done**, **what remains**, and **exact playbooks** for finishing each remaining part smoothly. **Whole-project completion gates + smooth deployment in 3 modes: [`docs/DEPLOYMENT.md`](DEPLOYMENT.md).**

---

## 0. Copy-paste prompt for a new AI agent

> Read `docs/EXPLAINER.md`, `docs/AI_HANDOVER.md`, `docs/DEPLOYMENT.md`, `STATUS.md`, `docs/TODO.md`, `docs/POLICY_VERIFICATION.md` and `docs/POLICY_PACKS.md` first. Summarize the current state in 5 bullets, then work on the item I name (or the top AI-executable item in section 6 of `AI_HANDOVER.md`). Follow the non-negotiable rules in section 2. Never invent a policy, a deadline, a warranty duration, an accuracy number or a citation. After changes, run the Definition of Done in section 4, update every doc listed in section 5, append a session row to `docs/COMPLETED.md`, and commit with a clear message. If a merchant page is blocked or lacks a stated rule/anchor, document it as pending in `docs/POLICY_VERIFICATION.md` instead of guessing.

Then tell it the target task (e.g. "Do 7.2 Croma product-page 7-day tag" or "Do 7.4 seller/fulfilment dimension").

---

## 1. What COVER is (short version; full version in `docs/EXPLAINER.md`)

- **COVER = Coverage Obligations, Versioned Evidence & Reminders.**
- Local-first tool that turns online-shopping invoices/emails into **return / replacement / warranty deadlines** backed by **real merchant policies** (verbatim citation + archived snapshot HTML + SHA-256 + verified date + TTL), reminds the user before deadlines close, and builds claim evidence packets.
- **One core rule: no silent guessing.** Missing/unknown/stale/conflicting policy or missing facts → abstain / review item / flagged conservative estimate, never a made-up date.
- **Not** an LLM wrapper, not legal advice, not a merchant/insurer, not a hosted service yet.
- **Runtime stack:** Python 3.11+ (tested 3.13), stdlib `sqlite3` (schema v5, hand-written migrations), Click CLI, Jinja2 + stdlib `http.server` local UI, PyMuPDF, PyYAML, requests + BeautifulSoup. **No runtime LLM, no JS build step, no telemetry.**
- **Verified public pack today:** 29 cite-backed rules across **11 verified merchants** (Amazon.in 5 tags, Flipkart 8, BigBasket 2, Blinkit 4, Myntra 4 product-page descriptor tags = 23 tags; plus 6 merchant-wide rules: Pai International, Reliance Digital, Bajaj Electronics, DMart Ready, Vijay Sales, Croma) · **16 Tier-2 apps pending** in the 27-app merchant registry.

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
8. **Local-first privacy & secret hygiene.** No telemetry/cloud upload; no OTP/UPI PIN/card/password requests; local UI binds `127.0.0.1` by default and has **no auth** — do not expose it publicly; secrets only via env vars. **Evidence snapshots are public: merchant HTML can embed third-party API keys (e.g. Croma's Google Maps JS key). `scripts/redaction.py` auto-redacts in `capture_policy_dom.py`/`fetch_policy_evidence.py`; `tests/test_no_secrets.py` fails the build if a key appears. Never paste a real key/token into git, docs, tests or chat; read `docs/SECURITY.md` before handling a leak (revoke/rotate if yours → redact → rewrite git history → force push → verify all commits clean).**
9. **Append-only history.** Deadline versions, audit events, documents and policy versions are never UPDATE/DELETE; `current_deadlines` is a SQL view. Corrections/overrides append.
10. **Keep docs in sync in the same commit.** Every change to counts (rules/tags/verified/pending/tests/snapshots) must be mirrored in the docs and test constants listed in section 5. Append a session entry to `docs/COMPLETED.md`.
11. **Re-sync bundled data** after any fixture change: `python scripts/sync_bundled_data.py`; `tests/test_packaging.py` fails otherwise.
12. **Windows/cmd ergonomics.** The user runs commands in `cmd.exe` (`cd /d P:\projects\cover`, no `<placeholder>` angle brackets in runnable examples). Use `python -m pytest -q` etc. Do not commit DBs/PDF archives (`.gitignore` covers `*.db`, `documents/`, `demo_output/`, etc.).
13. **Commit after each verified step.** The user's Go allowance can run out; small committed increments lose nothing. Before Jan 1, 2027 user deferred major Phase 4 work until Go resets/top-up.

---

## 3. Current state (what is done)

**Repo state at this handover:** branch `main`, last commit `dd01e65` (pushed to `origin/main`, replacing the remote's placeholder `# cover` initial commit with `--force-with-lease`), tag `v0.1.0`, clean tree.
**Verification:** **154 tests pass** across 19 modules; **5 scripted demos pass** (`cover demo all`); `cover policy validate fixtures/policy_pack/verified_public.yaml` → **OK: 29 versions across 29 policies, 0 warnings**; evidence manifest has **17 snapshots**.

### 3.1 Verified public policy pack (real evidence, 2026-12-30, TTL 30 days)

| Merchant | Type | Rules / tags | Snapshot(s) |
|---|---|---|---|
| **Amazon.in** | product-page tags (5) | `amazon_replacement_7`, `amazon_replacement_10`, `amazon_returnable_10`, `amazon_returnable_30`, `amazon_exchange_10` | `amazon_in_returns_policy.html`, `amazon_in_replacement_policy.html` |
| **Flipkart** | product-page tags (8) | `flipkart_replacement_7`, `flipkart_replacement_10`, `flipkart_refund_replacement_10`, `flipkart_exchange_10`, `flipkart_refund_2`, `flipkart_refund_7`, `flipkart_refund_replacement_7`, `flipkart_service_centre_7` | `flipkart_returns_policy.html` |
| **BigBasket** | product-page tags (2) | `bigbasket_appliance_7d`, `bigbasket_electronics_7d` (7 days, refund; installation/OTP conditions) | `bigbasket_faq.html` |
| **Blinkit** | complaint-window tags (4) | `blinkit_consumable_3d`, `blinkit_general_1d`, `blinkit_freebie_missing_3d`, `blinkit_wrong_order_1d` (72h/24h raise-complaint windows, not change-of-mind returns) | `blinkit_faq.html` |
| **Myntra** | product-page descriptor tags (4) | `myntra_return_7` ("Easy 7 days returns and exchanges"), `myntra_exchange_7` ("Easy 7 days exchanges", exchange-only), `myntra_return_14` ("Easy 14 days returns and exchanges"), `myntra_exchange_14` ("Easy 14 days exchanges", exchange-only) | `myntra_product_saree_return7.html`, `myntra_product_makeup_exchange7.html`, `myntra_product_bedsheet_return14.html`, `myntra_product_beauty_exchange14.html` |
| **Pai International** | merchant-wide | `paiinternational:general_damaged_doa_4d` — 4 days, damaged-on-delivery/DOA only, before demo/installation; change-of-mind not applicable | `paiinternational_return_policy.html` |
| **Reliance Digital** | merchant-wide | `reliancedigital:general_return_5d` — 5 days from delivery, damaged/defective/DOA/missing/wrong only; 24h report for physical damage/missing | `reliancedigital_cancellation_return.html` |
| **Bajaj Electronics** | merchant-wide | `bajajelectronics:general_replacement_7d` — 7 days from delivery, defective/damaged/DOA/wrong; demo/installation alternate noted (delivery anchor conservative) | `bajaj_electronics_policy.html` |
| **DMart Ready** | merchant-wide | `dmart_ready:general_return_7d_invoice` — 7 days **from invoice date** (`start_anchor: invoice_date`), refund only, exclusions | `dmart_ready_refund_policy.html` |
| **Vijay Sales** | merchant-wide explicit non-returnable | `vijaysales:general_non_returnable` — `return_type: none`, after accepting delivery no returns/refunds → `NON_RETURNABLE` (no due date/reminder) | `vijaysales_faqs.html` |
| **Croma** | merchant-wide (damaged clause) | `croma:general_damaged_replacement_2d` — 48 hours / 2 days from delivery, damaged-product replacement request only (7-day defective/wrong table lacks a stated anchor → not encoded) | `croma_cancellation_return.html` |

**Total:** 29 rules = 23 product-page tags + 6 merchant-wide rules, across 11 verified merchants.
**Pending (16 of 27 registry merchants):** AJIO, Meesho, Nykaa, Tira, Purplle, Tata Cliq, JioMart, Zepto, Swiggy Instamart, Flipkart Minutes, Snapdeal, Decathlon, IKEA, Apple Store India, Samsung Shop, brand stores. They appear orange/red in `/merchants`; users can request them → `/requests/<id>` wait page → green + pop-up when a verified rule for that merchant is imported.

### 3.2 Implemented capabilities (working + tested)

- **Kernel:** policy-as-versioned-data (dimensions: merchant, category, seller_type, channel, region, promo_tag, **product_policy_tag**; `precedence`; effective windows; citation/snapshot/TTL), resolver (`RESOLVED | NEEDS_CONFIRMATION | CONFLICT | UNRESOLVED`, conservative earliest date on conflicts, stale abstention), per-line-item deadlines (RETURN/REPLACEMENT/WARRANTY) with delivery/invoice/order anchor logic, immutable `deadline_versions` + `current_deadlines` view, overrides, bitemporal corrections, audit trail.
- **Policy model extensions (schema v3/v5):** `product_policy_tag`; `start_anchor: invoice_date` (invoice date stored/extracted, flagged order-date fallback); explicit non-returnable (`return_type: none` → `NON_RETURNABLE`, `due_date NULL`, no reminders); merchant-wide rules via wildcard tag + `precedence: 95`; coverage = tagged OR precedence-95 rule; `cover tags [--merchant] [--json]` chooser (23 tags).
- **Merchant registry + waitlist (schema v4):** 27 seeded merchants (`cover/merchants.py`), custom requested websites, `merchant_requests` state `waiting → added`; web `/merchants` (green verified / orange-red pending + request form), `/requests`, dedicated `/requests/<id>` wait page (orange/red pulsing `WAITING FOR POLICY`, auto-refresh 30s → green `ADDED · POLICY VERIFIED`), `#added-popup` modal on every page until dismissed; dashboard banner + sidebar badges; `no_policy` review cards link to prefilled request form. CLI: `cover merchants`, `cover request-website`, `cover requests`, `cover requests-seen`.
- **Ingestion:** `.eml`, `.pdf`, `.mbox` archive, read-only IMAP (fake-tested), sandboxed PDF validation + subprocess text extraction, deterministic parsers with evidence snippets + confidences, line-item/email dedupe + order clustering (merchant+order_ref, invoice_no fallback), invoice arithmetic cross-check, byte-for-byte archive (`documents/`), plan/warranty auto-entitlement detection, plan T&C draft parser with mandatory human confirm, catalogue normalization + remembered corrections.
- **Reminders:** durable outbox T-3/T-1/DUE, atomic claim + lease, idempotency key, catch-up, fault-injection matrix (lost=0; documented duplicate window only), two-worker race test, JSONL sink, `.ics` export, `SmtpSender` + `TelegramSender` adapters (fake-tested only — no live sends).
- **Claims:** evidence packet PDF with cover pages + original invoice/warranty docs appended unchanged + SHA-256 manifest + email draft + checklist + refusal appeal draft.
- **Policy monitor:** semantic HTML diff (redesign-with-same-text → no event; editorial/material → pending `PolicyChangeEvent`; extraction failure → review item), approve/reject → new immutable version; single-pass watchlist runner `cover policy watch` (no daemon; GitHub Actions scaffold `.github/workflows/policy-watch.yml` still demo watchlist).
- **Evaluation:** labelled corpus harness, per-doc buckets, field precision + Wilson lower bound, confidence calibration bins/isotonic calibrator, gates (`insufficient_sample` on synthetic n=8), `reports/eval_report.md/json`, `reports/calibration.json` (preview `usable_for_auto_accept=false`).
- **Packaging:** self-contained wheel + sdist with bundled fixtures (`cover/_data/fixtures`, synced by `scripts/sync_bundled_data.py`), fresh-venv smoke tested; browser UI screenshots + demo GIF; friendly 404/stale-link page; Dockerfile present (build smoke pending).
- **Telugu beta kit:** `docs/MARKET_TELUGU.md` (market/category research + sources), `docs/BETA_TELUGU_LAUNCH.md` (bilingual invite, onboarding, tag cheat-sheet, feedback form, 2-week plan), `docs/beta/index.html` static shareable page, `docs/BETA_PLAN.md` (pilot/holdout kit + deferred Phase 4 queue).
- **Explainer + handover:** `docs/EXPLAINER.md` (what/why/Q&A bank), `docs/AI_HANDOVER.md` (this), `scripts/capture_policy_dom.py` (rendered-DOM evidence capture helper).

### 3.3 Explicitly NOT done / do not claim

- No real receipts/holdout corpus (`P2-11`); evaluation is synthetic; accuracy/dollar-savings/claim-approval impact unmeasured (`P2-14`, `P3-06`, `P3-08`, `P3-09`).
- Telugu community beta not started (`P3-14`): kit ready; needs a human operator to share/onboard.
- Live SMTP/Telegram/IMAP delivery not exercised (fake-tested only; need user credentials); WhatsApp channel not built.
- No deployed scheduled watcher with durable DB/retention (`P2-12`); runner is single-pass.
- Phase 4 not built: OCR, LLM fallback extraction, Gmail API OAuth, WhatsApp, hosted multi-user/auth/Postgres/TLS, multi-device sync, serial lookup, browser extension, OS-level sandbox; Docker build smoke + PyPI publish optional.
- No auth on local web UI; binds 127.0.0.1 by default.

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
- [ ] All tests pass (currently **152**); update counts if you added tests.
- [ ] `cover policy validate` → **OK: 29 versions across 29 policies, 0 warnings** (your change may raise counts; update).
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
| `cover/store.py` | SQLite schema v5 (migrations v1→v5; v5 adds `orders.invoice_date`), append-only helpers, `current_deadlines` view |
| `cover/policies.py` | Policy YAML import/validate, immutable versions, resolver, `tag_vocabulary`, `verified_merchant_rules`, `is_non_returnable` |
| `cover/deadlines.py` | Delivery/invoice/order anchor resolution, deadline drafts/persistence, `compute_deadlines_for_order`, `recompute_line_item_deadlines`, `NON_RETURNABLE` |
| `cover/corrections.py` | Overrides, pending-reminder cancellation, bitemporal policy corrections |
| `cover/orders.py` | Order/line-item creation, purchase JSON (accepts `product_policy_tag`, `invoice_date`), `set_policy_tag`, serial attach |
| `cover/merchants.py` | Registry (TIER1/TIER2 lists), request waitlist, sync to `added`, unseen added notifications, coverage summary |
| `cover/catalog.py` | Catalogue normalization + remembered corrections |
| `cover/entitlements.py` | Entitlement records + incident eligibility matrix + claim order |
| `cover/plan_parser.py` | Heuristic plan T&C parser → draft entitlement + human confirm |
| `cover/ingestion/` | `sandbox.py`, `_pdf_worker.py`, `parsers.py` (incl. `invoice_date`), `pipeline.py`, `imap.py` |
| `cover/monitor/semantic.py` | Policy semantic extraction/diff, watchlist runner, review events |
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
- `docs/` — `EXPLAINER.md`, `AI_HANDOVER.md`, `DEPLOYMENT.md`, `SECURITY.md`, `STATUS.md` (root), `TODO.md`, `COMPLETED.md`, `POLICY_VERIFICATION.md`, `POLICY_PACKS.md`, `MARKET_TELUGU.md`, `BETA_TELUGU_LAUNCH.md`, `BETA_PLAN.md`, `DESIGN_QA.md`, `ROADMAP.md`, `beta/index.html`, `screenshots/`.
- `scripts/redaction.py` — auto-redacts embedded keys/tokens in captured HTML; used by capture/fetch scripts; `tests/test_no_secrets.py` scans repo for secrets (2 tests).
- Tests: `tests/` 18 files, 154 tests. Counts are hardcoded in `tests/test_verified_pack.py` (rows 29, validate 29, tagged 23, generic 6, myntra_tags dict, CLI tags 23, "Imported 29 policy versions") and `tests/test_merchants.py` (verified dict counts, 11 verified / 16 pending).
- Scripts: `build_fixtures.py`, `fetch_policy_evidence.py`, `capture_policy_dom.py`, `make_demo_gif.py`, `sync_bundled_data.py`.
- Workflows: `.github/workflows/ci.yml` (tests/demos/eval), `.github/workflows/policy-watch.yml` (demo watchlist scaffold — not real URLs).

### 5.3 Where the numbers must be updated
Search for these strings after any change: `29 rules`, `29 cited`, `23 product-page`, `23 tags`, `11 verified`, `16 pending`, `154 tests` (or `154 passed`), `17 snapshots`, and specific counts in tests.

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
| `tests/test_verified_pack.py` / `tests/test_merchants.py` | hardcoded counts & expected rule sets |
| `docs/AI_HANDOVER.md` | this file's section 3 table + counts |

---

## 6. Remaining work — priority queue

| Priority | ID | Work | Who / needs | Notes |
|---|---|---|---|---|
| P0 (human) | **P3-14** | Run Telugu community beta: share invite + `docs/beta/index.html`, onboard 5–8 users operator-assisted (`telugu_beta.db` verified pack), track orders, deliver reminders, collect feedback + waitlist demand, write `docs/PILOT_REPORT.md` | **You/operator** (AI cannot message people) | Kit ready; waits for beta invite sent |
| P0 (needs data) | **P2-11** | Consented, anonymised real invoice holdout corpus → `cover eval --corpus ... --out reports/holdout`; publish; no tuning | Needs real users/receipts | Unblocks real accuracy claims; kit in `BETA_PLAN.md` |
| P1 (AI) | **P2-13a** | **Croma product-page 7-day tag** — product pages show *"7 Days Brand Replacement"*; sample live Croma product pages, verify descriptor + snapshot, add tag (e.g. `croma_brand_replacement_7`), resolve 7-day defective/wrong window properly | AI, live web | See 7.2; current Croma rule only covers 48h damaged clause |
| P1 (AI) | **P2-13b** | **JioMart category annexure mapping** (7/10-day returns; 5-day electronics defect/DOA; 24h damage; non-returnable Annexure II/III) | AI, live web / captured policy | See 7.3 |
| P2 (AI) | **P2-13c** | **Tata Cliq product-page tag vocabulary** (FAQ says product page prevails; electronics 7-day non-installable; Home & Furniture 7-day exceptions) | AI, live web | See 7.3 |
| P2 (AI) | **P2-13d** | **Myntra additional descriptors** (sample more categories for 10/15/30-day, non-returnable wording; only observed tags) | AI, live web | See 7.2 |
| P2 (AI) | **P2-13e** | **Seller/fulfilment dimension** (Amazon/Flipkart same-seller/exact-item/Prime/Seller-Fulfilled replacement eligibility) | AI, code | See 7.4; schema v6 migration |
| P2 (AI) | **P2-13f** | **Non-returnable marketplace product-page tags** (Amazon/Flipkart "Non-Returnable") | AI, code using existing snapshots | See 7.5; quick win (no new network needed) |
| P2 (AI) | **P2-13g** | Other Tier-2: AJIO/Meesho/Nykaa/Tira/Purplle (blocked/erratic), Zepto/Instamart/Flipkart Minutes (quick commerce), brand stores (Apple/Samsung/Xiaomi/OnePlus/boAt), Snapdeal/Decathlon/IKEA | AI + manual browser if needed | See 7.3 |
| P2 (AI/ops) | **P2-12** | Deployed policy watcher against real URLs, durable DB, snapshot retention, real watchlist; schedule in GitHub Actions/Task Scheduler | AI + repo secrets/schedule | `.github/workflows/policy-watch.yml` scaffold is demo-only |
| P2 (time) | **TTL refresh** | All verified snapshots `verified_on 2026-12-30`, `ttl_days 30` → stale after **2027-01-29**. Re-fetch/re-capture, diff hashes; if text material changed add **new version** (not edit); update docs | AI, live web | See 7.6; `cover policy watch` only handles static pages, JS pages need rendered capture |
| P2 (data) | **P2-14** | Usable calibration artifact from real holdout → auto-accept routing | Needs P2-11 | Currently synthetic preview unusable by design |
| P2 (creds) | **P3-12 / P4-03 / P4-04** | Live SMTP/Telegram/IMAP smoke tests | Needs user secrets/env vars | Adapters fake-tested only |
| P3 (human) | **P3-06 / P3-08 / P3-09** | Real pilot metrics, retrospective, claim-workflow outcome study | Human pilot | Don't claim until data exists |
| P3 (ops) | **P3-10** | Docker build smoke (Docker daemon unavailable at build time), optional PyPI publish | Needs Docker | Wheel/sdist built + fresh-venv smoke passed |
| P4 (deferred) | **P4-01..11** | OCR; LLM fallback; Gmail OAuth; WhatsApp; hosted mode (auth/TLS/Postgres); sync; serial lookup; deep T&C; community portal; browser extension; OS sandbox | Only after Go reset/top-up or user says go; pilot gates | See 7.11 and `STATUS.md` |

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
- **Next target — Croma 7-day tag:** Croma product pages show **"7 Days Brand Replacement"** in search snippets; sample a Croma product page (e.g. phone/laptop/TV) with headless Chrome, capture the exact descriptor + product URL, add `croma_brand_replacement_7` (return_days 7, replacement_only, delivery anchor if defensible/document as assumption) OR verify Croma FAQ/product page gives anchor; keep 48h damaged clause caveat. Check exclusion list (software/carry-in/activation) not over-promised.
- **Next Myntra samples:** categories not yet sampled: men's footwear/sneakers? watches/fashion? home & living, luggage, kids, ethnic sets/kurtas, innerwear etc. — look for 10/15/30-day, "Easy 10 days returns", non-returnable wording. Encode only observed with captured snapshot.

### 7.3 Remaining Tier-2 merchants — notes per platform

All pages are public; use static fetch when it works, rendered capture when not. Save evidence; encode only explicit rules with quote + anchor. Keep pending otherwise.

- **Croma (finish):** official `/cancellation-and-return` rendered snapshot captured (`croma_cancellation_return_rendered.html`). Already encoded: 48h damaged clause (`croma:general_damaged_replacement_2d`). Missing: 7-day replacement window for defective/wrong (table shows 7 days for phones/laptops/tablets/desktops/cameras/TVs/appliances/accessories; page text says "within the applicable return window" but no start event; product pages may state "7 Days Brand Replacement"). Sample product pages thoroughly; don't invent anchor. Exclusions: software issues, buyer's remorse/used/activated, gift items, installation by authorised brand center, carry-in service-centre process for mobiles/laptops/tablets/accessories.
- **JioMart:** full policy captured earlier (`https://www.jiomart.com/page/cancellation-return-refund-policy`); page is client-rendered — capture rendered snapshot if not already in manifest (current manifest has static `jiomart_return_policy` only; capture full policy DOM). Annexure I (Scheduled/Quick orders): Home & Lifestyle 7 days; Sports/Fitness/Bags/Toys 7 days; Handloom/Handicraft 7 days; Pet care 7 days; Fashion & Accessories 10 days; Lingerie/innerwear 10; Footwear 10; Belts/Wallets/Bags 10; Watches 7; Eyewear 7; Fashion Jewellery 7; Crafts of India sarees/dupattas/footwear 7; Electronics installation-not-required 5 days defect/DOA & 24h damage; Installation required TVs/large appliances: technician visit/return rules (no stated day window in excerpt). Annexure II non-returnable categories (groceries, dairy, staples, packaged foods, beverages, home care, personal care, furniture, etc.; 24h contact for damaged/missing/wrong on non-returnable). Annexure III local shops all non-returnable (24h issues). Also 24h for undelivered-marked-delivered. *Approach:* JioMart product pages likely display a return tag; sample them and encode product-page descriptors if observed (tag dimension), otherwise consider merchant-wide explicit non-returnable only if per-product mapping is honest; category-based rules via `category` dimension may work with explicit mapping, but start anchor must be defensible. Don't guess.
- **Tata CLiQ:** Terms captured earlier: Returns Policy (product page prevails), Electronics Return Policy (`https://www.tatacliq.com/terms/electronics-return-policy`: non-installable 7 days from delivery; headphones/accessories/kitchen appliances 7 days; large appliances category; non-returnable list), Home & Furniture Return Policy (`/terms/furniture-return-policy`: 7 days from delivery for damaged/defective/wrong/missing; change of mind not eligible), Replacement Policy. Needs product-page descriptor vocabulary/sampling; encode tags only for observed wording; category rules by exact categories possible but product page prevails (so prefer tag capture).
- **AJIO / Meesho / Nykaa:** blocked (HTTP 403 / 503 / SSL error on Tira). Don't bypass; either manual browser capture by user or leave pending. Nykaa/Tira/Purplle beauty: Purplle policy captured — damaged must be reported the day you receive it, incorrect items replaced, others case-by-case; no fixed day window → pending; don't encode same-day as fixed window unless anchor/rule explicit.
- **Zepto / Swiggy Instamart / Flipkart Minutes:** quick commerce; `/return-policy` on Zepto 404/JS; not probed for Instamart/Minutes. Capture official help pages with rendered script; if category complaint windows stated (like Blinkit), encode careful tags with citations/conditions; otherwise pending.
- **Brand stores (Apple India, Samsung Shop, Xiaomi/OnePlus/boAt etc):** warranty/repair policies often brand-specific; entitlements can track manually now. If adding, follow evidence rules; don't assert warranty months from return pages.
- **Snapdeal/Decathlon/IKEA:** 404/timeout/low priority; retry or note pending.
- Remember `cover/merchants.py` has TIER2 list already; when a merchant flips to verified via precedence-95 rule/tag, `/merchants` shows green, requests flip to added + pop-up; `tests/test_merchants.py` expected dict & counts must update.

### 7.4 Seller/fulfilment dimension (Amazon / Flipkart replacement constraints)

- **Why:** Amazon replacement policy says *"Fulfilled by Amazon items, Prime eligible items and few Seller Fulfilled items are eligible for free replacements."*, *"Items within return window and in stock (exact same item) with same seller are eligible for free replacement."*, out-of-stock same seller → only refund; Seller-Fulfilled may need same seller. Flipkart: seller-provided scheme. Current pack models return window only, not replacement eligibility by fulfilment/seller.
- **Design suggestion:** schema **v6** migration adds `fulfilment TEXT NOT NULL DEFAULT '*'` (values e.g. `amazon_fulfilled`, `seller_fulfilled`, `flipkart_fulfilled`, `*`) to `policy_versions` and `line_items`; add `fulfilment` to resolver facts/dimensions (`_dim_match`, specificity slot after seller_type / before channel?); add to `normalize_policy_row`, `EDITABLE_POLICY_FIELDS`, import defaults, monitor/corrections preserve it; purchase JSON accepts `"fulfilment"` and parser detects "Fulfilled by Amazon"/"Seller Fulfilled"/"Flipkart Assured" with confidence + evidence (unknown → None); CLI `cover product set-fulfilment --line-item ID --fulfilment ...` maybe; `deadlines.py` facts includes `line_item.get("fulfilment")`; tests: wildcard matches, exact fulfilment rule outranks wildcard, missing fact uncertainty (`fulfilment_unknown`) only if specific rules present; docs (EXPLAINER data model, POLICY_PACKS conventions, POLICY_VERIFICATION caveat becomes modeled; README/STATUS/COMPLETED; update row counts if new policy rule versions added). Keep backward compatibility with existing tests (new column default `*`).
- Add verified rules only if quotes support them (e.g. Amazon replacement eligibility rules with fulfilment dimension; citations from already-archived amazon replacement snapshot). Don't set a rule for seller-fulfilled same-seller condition without an exact quote; document.

### 7.5 Non-returnable marketplace product-page tags (Amazon / Flipkart)

- Existing snapshots quote: Amazon Returns Policy: *"Products marked as \"non-returnable\" on the product detail page cannot be returned."* and lists `Non-Returnable` policy type with *"damaged/defective/wrong delivery gets refund or free replacement; 5-day contact window for damaged/defective non-returnable products"* (see `docs/POLICY_VERIFICATION.md`).
- Add tags e.g. `amazon_non_returnable`, `flipkart_non_returnable`/`flipkart_no_returns` with `return_type: none`, no days, `precedence: 95`, `start_anchor: delivery_date` (not used for NON_RETURNABLE), citation exact quote, snapshot existing paths (`../policy_snapshots/verified/amazon_in_returns_policy.html`, `../policy_snapshots/verified/flipkart_returns_policy.html`), `verified_on`/`effective_from` date of verification, `ttl_days 30`.
- Resolution gives `NON_RETURNABLE` record, no due date/reminder/review; UI already renders it. Tests: tag resolves `NON_RETURNABLE`, unknown tag abstains; update counts (tags 23 → 25 etc.), docs/tag cheat-sheet/EXPLAINER. Keep damaged/defective exception path as documented caveat (or future separate conditional rule) — don't silently promise it.
- Flipkart snapshot has category tables incl. No Returns categories; verify exact quote for a non-returnable product-page tag before adding; if not a clear quote, only encode Amazon.

### 7.6 30-day TTL refresh / re-verify snapshots (deadline: after 2027-01-29)

- All verified rules have `verified_on: 2026-12-30`, `ttl_days: 30` → stale after 2027-01-29 and resolver abstains (`policy_stale`) until re-verified.
- Refresh:
  1. `python scripts/fetch_policy_evidence.py` for static sources (`SOURCES` + `RENDERED` entries; rendered list just re-hashes existing files — static pages refetched).
  2. Re-capture rendered pages with `scripts/capture_policy_dom.py` (Pai, Reliance Digital, DMart, Croma, Myntra product samples) — check each page's wording still matches; if text materially changed add a **new policy version** (new `version`, new `effective_from`, updated snapshot_path/citation/verified_on; keep old version), don't edit old versions.
  3. If only wrapper/design changes with identical policy text, you may add a new version with same rule + refreshed snapshot/verified_on? Policy versions are immutable; approved practice: add new version if citation/snapshot changed, and note in COMPLETED. Update `verified_on` only via new version. `cover policy correct` is for mis-reads.
  4. Update tests/doc counts; `cover policy validate`; tests.
- `cover policy watch --watchlist` compares semantic text for static snapshot/HTTP pages; JS pages need rendered capture path or manual re-verification.

### 7.7 P2-11 holdout corpus + P2-14 calibration

- Follow `docs/BETA_PLAN.md` holdout kit: explicit consent, anonymise, manifest schema (`file`, `expected.outcome`, fields, optional `deadlines`), keep out of parser tuning; even 20–50 gives directional numbers, gates require ≥300 per field segment / ≥200 policy resolution; zero silent errors + ≥99% observed accuracy for `usable_for_auto_accept`.
- Run: `cover eval --corpus path\to\holdout --out reports/holdout --as-of YYYY-MM-DD` (and `--pack`, `--corpus` flags exist). Publish generated report/calibration; don't hand-edit report.
- `docs/PILOT_REPORT.md` + update gates/roadmap after pilot. Until then never claim real accuracy.

### 7.8 P2-12 deployed policy watcher

- Current: `cover policy watch --watchlist fixtures/policy_pack/watchlist.example.yaml` single pass; `.github/workflows/policy-watch.yml` scaffold uses demo watchlist & recreates DB per run.
- Build: a real watchlist YAML pointing at verified static URLs (with `version_id` anchors), durable DB (artifact/cache), snapshot retention policy, scheduled workflow/cron/Task Scheduler; events go to review queue (never auto-apply); fetch failures become review items. For rendered/JS pages, extend watcher to capture rendered DOM (can reuse Playwright logic) or document manual re-verify cadence.
- Tests for dedupe/failure exist; extend if changing watchlist runner.

### 7.9 Live channel smoke tests (P3-12 / P4-03 / P4-04)

- `.ics` export is offline; `cover reminder run` supports JSONL, SMTP (`--smtp-host ... --smtp-user ... --smtp-password` etc. — check `cover reminder run --help`), Telegram (`--telegram-token-env VAR --telegram-chat-id ID`).
- Live SMTP: user's provider creds via env; verify STARTTLS/login, Message-ID determinism, bounce handling; never commit creds.
- Telegram: BotFather token + chat ID via env; verify real send; note Telegram has no idempotency key (retry duplicate risk).
- IMAP: `cover ingest-imap --host imap.gmail.com --user ... --search "SINCE 01-Dec-2026"` with `COVER_IMAP_PASSWORD` env (Gmail app password). Live tests not in repo.

### 7.10 P3-14 Telugu beta run (human + AI support)

- Init verified-only DB: `cover --db telugu_beta.db init --pack fixtures/policy_pack/verified_public.yaml`
- Share `docs/beta/index.html` + Telugu/English invite from `docs/BETA_TELUGU_LAUNCH.md`.
- Operator flow: collect invoice/screenshot + product page tag; `cover --db telugu_beta.db tags --merchant X`; `purchase add --json ...`; `cover product set-policy-tag --line-item ID --tag TAG`; `cover reminder ics --out user.ics` or reminders; missing app → `/merchants` request wait page; feedback form; track confirmed saves vs would-have-missed (separate); write `docs/PILOT_REPORT.md`.
- AI can help prepare order JSONs, review pilots, summarize feedback; cannot send invites/onboard people.

### 7.11 Phase 4 (deferred — only after Go reset/top-up or explicit user request; pilot gates first)

**Whole-project completion stages and smooth deployment (operator-assisted beta today → self-host → hosted production with auth/Postgres/TLS/workers/backups/DPDP checklist, CI/CD + rollback, go/no-go gates): see [`docs/DEPLOYMENT.md`](DEPLOYMENT.md).** Stage order there: Stage 0 operator beta now → Stage 1 evidence/model completion → Stage 2 real-world validation → Stage 3 self-serve readiness → Stage 4 launch & operate.

Order in `docs/BETA_PLAN.md` / `TODO.md`:
1. **P2-13 residual** Tier-2 policies + seller/fulfilment + non-returnable tags + TTL refresh.
2. **P4-02 LLM fallback extraction** — strict JSON schema, no tools/side effects, prompt-injection defenses, deterministic cross-checks (totals, labels), everything confidence-flagged + reviewable; never source of policy/deadline; privacy/consent for sending invoices to model.
3. **P4-01 OCR** — sandboxed worker (PaddleOCR), page/size limits, review/confidence; no direct trust of OCR numbers.
4. **Live channel tests** (SMTP/Telegram/IMAP) — user credentials.
5. **P4-05 hosted mode** — auth, TLS, Postgres adapter behind `Store`/repository layer, DPDP-safe consent/deletion, backups; web UI currently local-only/no auth.
6. **P4-06 sync** (append-only events, deterministic recompute, single-sender lease), **P4-04 WhatsApp** (Meta Business API/consent), **P4-07 serial/IMEI lookup**, **P4-09 community policy portal**, **P4-10 browser extension/checkout snapshot + more merchants**, **P4-11 OS-level sandbox**, **P4-03 Gmail OAuth**.

---

## 8. Common pitfalls / platform notes

- **Windows / cmd.exe:** user's terminal is cmd (`cd /d P:\projects\cover`); avoid `<...>` placeholders in runnable commands (cmd treats `<`/`>` as redirection). PowerShell in tool calls is fine for file edits; `python` commands with quotes must avoid broken escaping (use `python -c "..."` simple or temp scripts under `C:\Users\PARDHU\AppData\Local\Temp\opencode\`).
- **Unicode output:** `cover` reconfigures stdout to utf-8; `python -c` on Windows may default cp1252 → use `sys.stdout.reconfigure(encoding='utf-8', errors='replace')`.
- **Playwright/Chrome for rendered captures:** Playwright Python is installed locally; no bundled Chromium binary, so pass system Chrome path (`C:\Program Files\Google\Chrome\Application\chrome.exe` or Edge) — `scripts/capture_policy_dom.py` auto-detects. If running elsewhere: `pip install playwright`, pass `--chrome` or install browsers (`playwright install chromium`).
- **Sites block scripted fetch** (403/SSL/JS) — don't retry aggressively; use rendered capture or leave pending.
- **Never commit raw merchant HTML without redaction** — pages embed API keys/analytics tokens. Use `scripts/capture_policy_dom.py` / `scripts/fetch_policy_evidence.py` (both call `scripts/redaction.py`); run `python -m pytest tests/test_no_secrets.py -q`. If a key already leaked into commits, follow `docs/SECURITY.md` (rotate if yours, redact, rewrite history, force push, verify every commit with `git grep` across `git rev-list --all`).
- **Line endings:** git warns LF→CRLF on Windows; harmless. Don't reformat whole files.
- **Tests with hardcoded counts:** adding a rule/merchant flips several assertions in `test_verified_pack.py` (rows, validate, tagged/generic, Myntra dict, `Imported N policy versions`, `tags --json` length) and `test_merchants.py` (verified dict counts, coverage summary). Update them all and docs counts.
- **Bundled fixtures:** any change under `fixtures/` must be followed by `python scripts/sync_bundled_data.py`; `test_packaging.py` compares byte-for-byte.
- **DB files in repo root** (`cover.db`, `stage.db`, `telugu_beta.db`, `popup_demo.db`) are gitignored local artefacts; don't commit. `demo_output/`, `build/`, `dist/`, `documents/` gitignored too.
- **GitHub remote:** `origin` = `https://github.com/Pardhu2329/cover.git`; branch `main`. Push only with the user's git credentials (`git push -u origin main`). The remote currently has a placeholder initial commit (`# cover`) with unrelated history; if push is rejected as non-fast-forward, ask the user before running `git push --force-with-lease origin main`. `gh` CLI is NOT authenticated in this environment (use the user's credential manager); never force-push without confirming.
- **No live credentials in repo**; use env vars only.

---

## 9. Good first tasks for a new AI (small → bigger)

1. Read docs and run the Definition of Done to confirm state (5 min).
2. **Non-returnable marketplace tags** using existing Amazon/Flipkart snapshots (no network; fast; see 7.5).
3. **Croma 7-day product-page descriptor sampling + tag** (live capture; see 7.2/7.3).
4. **Myntra extra descriptor sampling** (live capture; see 7.2).
5. **Seller/fulfilment dimension** (schema v6, see 7.4).
6. **JioMart category/descriptor mapping** (see 7.3).
7. **TTL refresh** when near/after 2027-01-29 (see 7.6).
8. Run the beta (human) and collect sound real holdout (see 7.7/7.10) — the only path to real accuracy/claim claims.

**Remember: COVER's value is honest, cited evidence. If unsure, abstain and document — never guess.**
