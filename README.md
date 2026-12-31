# COVER

**C**overage **O**bligations, **V**ersioned **E**vidence & **R**eminders

> Know your coverage. Prove your claim. Beat the deadline.

**Repository:** https://github.com/Pardhu2329/cover · **New AI/developer?** Read [`docs/AI_HANDOVER.md`](docs/AI_HANDOVER.md) (current state + remaining-work playbooks), [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) (whole-project completion gates + smooth deployment in 3 modes) and [`docs/EXPLAINER.md`](docs/EXPLAINER.md) (plain-language what & why).

COVER is a privacy-first, evidence-backed tracker for purchase entitlements: return windows, replacement windows, manufacturer/seller/extended warranties and accidental-damage/protection plans. It turns receipts, invoices and emails into **versioned, provenance-carrying deadlines**, reminds you before they close, and assembles a **claim evidence packet** when something fails.

**Core design principle:** *no silent guessing*. Every deadline is a decision record — `value + rule + policy version + source snapshot + confidence + status`. Missing facts, conflicts, stale policies and low-confidence parses become explicit review items (abstention) instead of guessed dates.

> **Honesty first.** This is a working reference implementation (`v0.1.0`, 211 passing tests, runnable demos). The **demo** policy pack and evaluation corpus are synthetic; a separate **verified public pack** (`fixtures/policy_pack/verified_public.yaml`) encodes **27 product-page tags (Amazon.in 6 incl. explicit non-returnable, Flipkart 9 incl. explicit no-returns, BigBasket 2, Blinkit 4, Myntra 5 observed descriptors incl. 30-day, Croma 7-day brand replacement) + 7 merchant-wide rules (Pai International, Reliance Digital, Bajaj Electronics, DMart Ready, Vijay Sales non-returnable, Croma damaged-product 48h, Nykaa 15-day return/exchange)** = 34 rules from live/browser-rendered snapshots fetched 2026-12-30/31 (remaining Tier-2 apps like AJIO/Meesho/JioMart/Tata Cliq/quick-commerce are in the merchant directory as **policy pending** with request → wait-page → added pop-up flow; brand warranty durations are not asserted by return-policy pages). Real-user pilot evidence and claim-approval impact are **not measured yet**. See [`STATUS.md`](STATUS.md), [`docs/POLICY_VERIFICATION.md`](docs/POLICY_VERIFICATION.md), [`docs/EXPLAINER.md`](docs/EXPLAINER.md) and [`docs/DESIGN_QA.md`](docs/DESIGN_QA.md).

---

## Screenshots

| Dashboard | Review queue |
|---|---|
| ![Dashboard](docs/screenshots/dashboard.png) | ![Review queue](docs/screenshots/reviews.png) |
| **Deadline detail** | **Policy library** |
| ![Deadline detail](docs/screenshots/deadline.png) | ![Policy library](docs/screenshots/policies.png) |

![COVER UI walkthrough](docs/screenshots/demo.gif)

**Desktop-style app mode:** double-click **`COVER.cmd`** on Windows or run **`cover app`** — COVER opens in a standalone Edge/Chrome app window (no tabs or address bar, isolated profile) on a loopback-only local server. The browser/server command `cover web` remains available for browser-tab use and TLS hosted mode. See [Quickstart](#quickstart).

---

## Quickstart

Requires Python 3.11+ (tested on 3.13). Dependencies: `click`, `PyYAML`, `Jinja2`, `PyMuPDF`, `requests`, `beautifulsoup4`.

```bash
python -m pip install -e ".[dev]"

# 1. Initialise the database and import the demo policy pack
cover init --pack fixtures/policy_pack/core.yaml

# 2. Ingest demo emails/invoices (synthetic fixtures; --as-of keeps the demo policy pack fresh)
cover ingest fixtures/emails --as-of 2026-12-30
cover deadline list

# 3. Open COVER as a desktop-style app window (Edge/Chrome --app; no tabs/address bar)
cover app
#    Windows shortcut: double-click COVER.cmd (same: `cover app --db cover.db`)

#    Optional browser-tab / server mode (still local loopback; use --hosted for accounts)
cover web

#    Optional: portable calendar backup (alarms fire in your phone/cloud calendar)
cover reminder ics --out deadlines.ics

# 4. Run the measurement harness and scripted acceptance demos
cover eval --corpus fixtures/eval_corpus --out reports --as-of 2026-12-30
cover demo all --out demo_output
```

Manual purchase entry (JSON) instead of ingestion — save this as `purchase.json`:

```json
{
  "merchant": "amazon_in",
  "order_ref": "404-1234567-1234567",
  "ordered_at": "2026-12-12",
  "delivered_at": "2026-12-14",
  "items": [
    {"name": "Sony WH-1000XM5 Wireless Headphones", "category": "audio_headphones",
     "seller_type": "marketplace", "price": 24990, "sku": "B09XS7JWHH"}
  ]
}
```

```bash
cover purchase add --json purchase.json --as-of 2026-12-30
# -> RETURN due 2026-12-21 [RESOLVED] amazon_in:audio_headphones@v1
#    WARRANTY due 2027-12-14 [RESOLVED] amazon_in:audio_headphones@v1
```

> The demo policy pack was authored with `verified_on: 2026-12-01` and `ttl_days: 365`; after 2027-12-01 those rules become `STALE` by design and resolutions abstain. Commands above pass `--as-of 2026-12-30` so demos are reproducible regardless of the wall clock.

---

## What actually works today

- **Versioned policy engine** — policy-as-immutable-data with dimensions (`merchant`, `category`, `seller_type`, `fulfilment`, `channel`, `region`, `promo_tag`, `product_policy_tag`), effective windows, precedence, citation spans, snapshot hashes, `verified_on + ttl_days` staleness. Resolver returns `RESOLVED | NEEDS_CONFIRMATION | CONFLICT | UNRESOLVED` with a full rule trace; conflicts use the earliest deadline conservatively; stale rules abstain.
- **Per-line-item deadline derivation** — one invoice → many products → independent deadlines (`RETURN`, `REPLACEMENT`, `WARRANTY`). Delivery anchor precedence (confirmed email/carrier → user → order-date fallback, flagged `estimated`); conflicting delivery dates use the earliest and flag `NEEDS_CONFIRMATION`. If a deadline was provisionally anchored on the order date and a confirmed delivery event arrives later, fresh superseding versions are appended automatically (audited, old provisional versions kept, pending reminders for superseded versions cancelled); deadlines already anchored on a real delivery date stay pinned when a conflicting later delivery email arrives.
- **Immutable deadline versions, overrides, audit** — never `UPDATE`/`DELETE` deadline rows. Overrides and corrections append a new `version_seq` with `supersedes_id`; the current deadline is a view; audit events record actor/reason/evidence.
- **Bitemporal corrections** — dry-run preview (old → new dates, reminders already sent) → apply atomically appends a corrected policy version + new deadline versions with transparent notices; old rows, traces and sent reminders stay queryable; pending reminders for superseded deadlines are cancelled.
- **Entitlements & overlapping coverage** — manufacturer / seller / extended / ADP / paid-plan records with scope, exclusions, terms and `purchase` vs `after_base` anchors; an incident (defect/accidental/liquid/wear/theft) produces an eligibility matrix with clause quotes and a recommended claim order (e.g. never spend ADP on a manufacturing defect; expired seller warranty excluded).
- **Deterministic extraction + optional LLM fallback (opt-in, reviewed)** — `.eml` and `.pdf` files/directories, offline mailbox archives (`.mbox`, e.g. Gmail Takeout via `cover ingest-mailbox`), read-only **IMAP** sync (`cover ingest-imap`, stdlib `imaplib`, password via env var) and **Gmail API OAuth** read-only sync (`cover gmail-auth` loopback + `cover ingest-gmail`, token in gitignored `gmail_token.json`; needs Google Cloud OAuth client credentials): sandboxed PDF validation + subprocess/Docker extraction (limits, timeout, active-content rejection), deterministic merchant parsers (Amazon.in, Flipkart + generic labeled fallback; Myntra merchant detection), category keyword classifier, per-field confidence + evidence snippets; clustering by `(merchant, order_ref)` with `(merchant, invoice_no)` fallback; SHA-256 document dedupe, line-item dedupe, delivery-event dedupe; arithmetic cross-check of line items vs invoice total (mismatch without a GST/tax/discount/shipping adjustment → `total_mismatch` review); byte-for-byte document archive under `documents/` next to a file-backed DB; unknown/unsafe/unsupported inputs become review items instead of guesses. Optional **LLM fallback** (`cover ingest --llm-fallback` / `cover entitlement add-from-doc --llm-fallback`, configured with `COVER_LLM_API_URL`/`COVER_LLM_MODEL`/`COVER_LLM_API_KEY`) uses an OpenAI-compatible endpoint only when deterministic parsing misses fields: strict JSON validation, dates/bounds/arithmetic/clause-substring cross-checks, untrusted-data prompt/no tools, never overwrites deterministic values, caps confidence at 0.55, and always creates a human review + audit; plan docs stay draft. **No LLM is called unless explicitly enabled/configured.**
- **Multi-device sync (P4-06)** — `cover sync export/import` append-only content-addressed event bundles with idempotent import (sidecar event log), deterministic deadline recompute for affected orders, override propagation and single-sender TTL lease (`<db>.sync.lock`). File-bundle transport (no cloud relay); peers must share the policy pack.
- **Hosted multi-user mode (P4-05)** — `cover web --hosted --auth-db cover_auth.db --users-dir cover_users` adds `/login`, `/register`, `/logout`, `/healthz`, PBKDF2-SHA256 (600k iterations) password hashing, hashed session tokens with expiry, HttpOnly/SameSite cookies (Secure under TLS/reverse proxy), same-origin + `Sec-Fetch-Site` POST protection, login/registration throttles, security headers/CSP, and one user-isolated private directory per account (`<users-dir>/<user-id>/{cover.db,documents/,policy_submissions/}`) auto-initialized with the 34-rule verified pack. Optional native HTTPS via `--tls-cert cert.pem --tls-key key.pem`; `--no-registration`; admin CLI `cover auth create-user/list-users/delete-user` (`--delete-db` removes only that account's directory). Storage is per-user SQLite (shared Postgres adapter remains future scale work). Security details/limits: [`docs/SECURITY.md`](docs/SECURITY.md).
- **Receipt-image OCR (optional engine)** — `cover ingest receipt.png` (PNG/JPEG/WEBP) validates image bytes, runs OCR in an isolated subprocess with timeout/stripped env, archives the image as `receipt_image`, parses OCR text deterministically, and **always** creates an `ocr_extraction_used` human review (+ `ocr_no_text` if blank) + audit. Engines are optional extras: `pip install ".[ocr]"` + Tesseract binary, or `pip install ".[ocr-paddle]"`; without an engine COVER raises a clear error, never invents text.
- **Product catalogue & remembered corrections** — optional catalogue (`fixtures/catalog/products.yaml`, managed via `cover catalog ...`) normalizes products by signal precedence: remembered correction → exact SKU → exact GTIN → model match → fuzzy name **only when it agrees with the keyword classifier** (disagreement is flagged `product_signal_disagreement`) → keyword → flagged unknown. `cover product correct` fixes a line item, remembers the mapping for that merchant + SKU/name, resolves related review items and appends recomputed deadlines (old versions preserved, pending reminders superseded).
- **Automatic plan entitlements** — warranty/protection lines on an invoice ("1 Year Extended Warranty", "2 Years Accidental Damage Protection", "Protection Plan", "AppleCare+", "Seller Warranty") become typed Entitlements on the product line item instead of bogus products: kind + term parsed, ambiguity flagged, unknown term → review item (no invented months), SKU/name matching targets the right product on multi-product invoices.
- **Plan T&C document parser (draft-first)** — `cover entitlement add-from-doc --line-item <id> --file plan.pdf` extracts coverage kind, term (digits/words, years/months), provider, scope/exclusions and a clause quote from a standalone plan PDF/text into a **draft** Entitlement that is always `needs_review` with a review item until a human runs `cover entitlement confirm <id>` (optionally correcting fields). Missing kind/term raises a clear error, never an invented term.
- **Policy-pack validation & contributor workflow** — `cover policy validate <yaml>` checks schema, citations, snapshot existence + declared SHA-256, duplicate `(key, version)`, zero-length rules and non-http(s) sources; `docs/POLICY_PACKS.md` documents the evidence rules and review workflow. `.github/workflows/policy-watch.yml` runs the real verified watchlist (`fixtures/policy_pack/watchlist.verified.yaml`, 22 static cite-backed rules across Amazon.in/Flipkart/BigBasket/Blinkit/Bajaj Electronics/Vijay Sales) on a daily schedule with citation-mode checks and durable cached DB + snapshot artifacts; missing citations become pending `citation_missing` events for human review, never auto-applied.
- **Verified public policy pack + `product_policy_tag` + seller/fulfilment dimension** — live Amazon.in & Flipkart pages (snapshotted 2026-12-30/31) state the **product-display-page policy prevails**, so verified rules are keyed by product-page tag (`amazon_replacement_7`, `amazon_returnable_30`, `amazon_non_returnable`, `flipkart_replacement_7`, `flipkart_service_centre_7`, …), with precedence above category rules and **no fallback when the tag is unknown** (abstain → review item). Amazon's explicit **non-returnable** tag resolves from the verbatim returns-policy quote *"Products marked as \"non-returnable\" on the product detail page cannot be returned."* to a versioned `NON_RETURNABLE` outcome (no due date/reminder); Flipkart's observed product-page **"No returns"** descriptor is likewise encoded as `flipkart_no_returns` (→ `NON_RETURNABLE`; replacement/damaged remedies not asserted). BigBasket (appliance/electronics 7-day) and Blinkit (24–72h complaint windows) are verified by tag; **Myntra** product-page descriptors observed on live product pages (7/14-day returns+exchanges, 7/14-day exchange-only, and 30-day returns+exchanges from watch straps) are verified tags; **Croma** product pages show **"7 Days Brand Replacement"** (`croma_brand_replacement_7`, 7 days replacement-only) alongside the merchant-wide 48-hour damaged clause. **Merchant-wide** verified rules (no tag) cover Pai International (4-day damaged/DOA, before demo/installation), Reliance Digital (5-day damaged/defective/DOA/missing/wrong from delivery), Bajaj Electronics (7-day defective/damaged/DOA/wrong replacement), DMart Ready (7-day refund-only **from invoice date**), Vijay Sales (**explicit non-returnable** after delivery), Croma (explicit **48-hour damaged-product replacement** request window) and **Nykaa** (15-day return/exchange from delivery for Indian orders; page also mentions "15 business days" in a later clause so 15 calendar days is conservative; exclusions/promo caveats documented). Policies may use `start_anchor: invoice_date` (flagged order-date estimate fallback when missing) and `return_type: none`. Product-page descriptors do not state a start event; the delivery-date anchor is documented as an implicit assumption where used. **Schema v6** adds a `fulfilment` dimension to policy versions and line items (`amazon_fulfilled` / `seller_fulfilled` / `flipkart_fulfilled` / `*`), parser detection (`Fulfilled by Amazon`, `Seller Fulfilled`, `Flipkart Assured`; conflicting labels → unknown), purchase JSON `"fulfilment"` and `cover product set-fulfilment`; no verified rule uses it yet (ready for evidence-backed fulfilment-specific rules). `cover product set-policy-tag --line-item ID --tag TAG` sets the tag fact and appends recomputed deadlines (old versions preserved, pending reminders cancelled); the synthetic demo pack stays untouched for deterministic tests/eval.
- **Tier-2 merchant directory + waitlist pages + added pop-up** — schema v4 adds `merchant_registry` (Tier-1 + 23 Tier-2 apps Telugu shoppers use + any user-requested website) and `merchant_requests`. Web UI `/merchants` lists verified merchants (green) and pending/requested apps (orange/red), with a request form; each request gets its own wait page `/requests/<id>` whose `WAITING FOR POLICY` component stays **orange/red** (auto-refreshing every 30s) until verified policy coverage is imported, then turns **green** and raises a dismissible **pop-up** (`#added-popup`) on every page. Dashboard banner + sidebar badge show waiting requests; `no_policy` review items link to prefilled requests. CLI: `cover merchants`, `cover request-website NAME`, `cover requests`, `cover requests-seen`.
- **Semantic policy monitor** — HTML → boilerplate-stripped policy model → diff. Redesign with identical text emits **no** change event (layout-only audit note); editorial and material changes create pending `PolicyChangeEvent`s for human review; extraction failures create a review item, never a phantom change. Approval creates a new immutable version with a future effective date; existing purchases stay pinned. Supports local snapshot files and bounded HTTP(S) fetch. A watchlist runner (`cover policy watch --watchlist ...`) checks many versions per pass, reuses an existing pending event for the same observed snapshot instead of duplicating it, and turns fetch failures into review items — suitable for cron/Task Scheduler/GitHub Actions (no built-in daemon).
- **Evaluation harness** — labelled corpus → per-document bucket (`auto_correct`, `flagged_correctly`, `flagged_unexpected`, `silent_wrong`), per-field precision/coverage + Wilson 95% lower bound, end-to-end deadline checks, confidence calibration bins + isotonic calibrator, and safety gates that report `insufficient_sample` on small/synthetic corpora; exports `reports/calibration.json` with `usable_for_auto_accept` only when n, accuracy and zero-silent-error criteria are met (a clearly-marked preview artifact on synthetic data).
- **Durable reminder outbox** — T-3 / T-1 / DUE scheduling at 09:00, atomic claim with lease, idempotency key `(deadline_version, reminder_type, channel)`, catch-up of overdue reminders after downtime, lease-expiry retries, provider-idempotency option, JSONL sink, send ledger. An RFC 5545 `.ics` export (`cover reminder ics`) provides a portable all-day calendar fallback with -P3D/-P1D alarms, and an `SmtpSender` adapter (STARTTLS, login, deterministic `Message-ID` per idempotency key) is wired into `cover reminder run --smtp-host ...` (unit-tested with a fake SMTP; live mailbox smoke test pending). Fault-injection matrix proves **lost = 0** at every crash stage; the single documented at-least-once window (crash after send before commit) is the only place a duplicate can occur with a non-idempotent sender (a seeded randomised crash test covers 12 further scenarios). A **Telegram Bot API** sender (`TelegramSender`, token from env var) is available through `cover reminder run --telegram-token-env VAR --telegram-chat-id ID` (live Telegram delivery verified 2026-12-31). Live **SMTP** send also verified 2026-12-31 via send ledger (Gmail App Password; T-3/T-1 `sent`); **IMAP** live fetch verified (5 messages fetched; ordinary non-invoice emails correctly flagged `needs_review`). A **WhatsApp Cloud API** sender (`WhatsAppSender`) is available through `cover reminder run --whatsapp-token-env VAR --whatsapp-phone-number-id ID --whatsapp-to 91XXXXXXXXXX` (fake-HTTP unit-tested; live send needs Meta Business/Cloud API credentials + approved 24h/template window).
- **Claim evidence packets** — cover pages with product/order facts, incident, eligibility matrix, quoted clauses, recommended order, draft claim email and checklists; original invoice and plan/warranty PDF appended **unchanged** (including invoices ingested as email attachments, archived byte-for-byte), SHA-256 manifest; refusal records outcome and drafts an appeal citing the clause + escalation options (India: National Consumer Helpline, e-Daakhil, RBI Ombudsman; informational, not legal advice).
- **CLI + desktop-style app window + scripted demos** - 40+ CLI commands; redesigned Jinja2 UI (dark sidebar, hero dashboard, stat cards, review cards, policy cards with freshness badges, deadline timeline + override form, audit trail); `cover app` / `COVER.cmd` opens it in a standalone Edge/Chrome **app window** with an isolated profile and no tabs/address bar (optional `pip install ".[desktop]"` uses a native `pywebview` window when no Chromium app browser is found), while the loopback server never binds externally. Fast local rendering: merchant counts use SQL aggregates (no per-merchant N+1 queries), repeated registry seeding/checkpoint per request removed, and dashboard context is computed once; exact calculation safeguards use `Decimal` integer-paise money conversion and calendar month-end/leap-year clamping. `cover demo kernel|policy-change|crash|claim|all` are self-asserting acceptance demos. Wheel and sdist include bundled fixtures so `cover init`, `cover demo` and `cover eval` work from any directory after `pip install`.

Not implemented (design/backlog — see [`STATUS.md`](STATUS.md) and [`docs/TODO.md`](docs/TODO.md)): live OCR engine installation/verification (adapter implemented; optional extra needed), live Gmail OAuth consent/forwarding-address ingestion (OAuth loopback + read-only Gmail ingest code complete; needs Google Cloud client credentials), WhatsApp receipt-intake bot/live Meta credentials (notification adapter exists, fake-tested), shared Postgres adapter (hosted mode uses auth + per-user isolated SQLite), hosted production operations (domain/TLS cert, automated backups/restore test, DPDP export/delete UI, monitoring/rate limits), built-in scheduler daemon for the policy watchlist (real verified watchlist + scheduled GitHub Action with durable cache, plus cron/Task Scheduler), real holdout corpus, real-user pilot. Default extraction is deterministic/no-LLM; optional LLM fallback code exists but needs your endpoint/key (`COVER_LLM_API_URL`/`COVER_LLM_MODEL`) and has no live provider configured in this repo.

---

## Quick tour of evidence & results

| Evidence | Result |
|---|---|
| Test suite (`python -m pytest -q`) | **211 passed** across 31 test modules (policy resolver, deadlines, corrections, entitlements, catalog, ingestion, IMAP, monitor, evaluation, reminders, claims, plan parser, fulfilment dimension, verified pack, merchants/waitlist, CLI, demos, web, packaging, secret scan, hosted security/tenant isolation) |
| Verified pack | `fixtures/policy_pack/verified_public.yaml`: **34 cited rules** = **27 product-page tag rules** (6 Amazon.in: replacement 7/10, returnable 10/30, exchange 10, explicit `amazon_non_returnable`; 9 Flipkart (incl. explicit `flipkart_no_returns` "No returns"); 2 BigBasket; 4 Blinkit complaint-window tags; 5 Myntra observed descriptors: `myntra_return_7` 7 days returns/exchanges, `myntra_exchange_7` 7 days exchange-only, `myntra_return_14` 14 days returns/exchanges, `myntra_exchange_14` 14 days exchange-only, `myntra_return_30` 30 days returns/exchanges; 1 Croma `croma_brand_replacement_7` "7 Days Brand Replacement" 7 days replacement-only) + 7 merchant-wide rules: Pai International (`paiinternational:general_damaged_doa_4d`: 4 days, damaged/DOA only, before installation), Reliance Digital (`reliancedigital:general_return_5d`: 5 days from delivery, damaged/defective/DOA/missing/wrong only), Bajaj Electronics (`bajajelectronics:general_replacement_7d`: 7 days from delivery, defective/damaged/DOA/wrong), DMart Ready (`dmart_ready:general_return_7d_invoice`: 7 days from **invoice date**, refund only, exclusions), Vijay Sales (`vijaysales:general_non_returnable`: explicit `NON_RETURNABLE`, no due date/reminder), Croma (`croma:general_damaged_replacement_2d`: 48 hours/2 days from delivery, damaged-product replacement request only), Nykaa (`nykaa:general_return_15d`: 15 days from delivery, refund/return/exchange for eligible Indian orders; page also refers to 15 business days — encoded 15 calendar days is conservative; exclusions/promo caveats), validated clean, snapshots under `fixtures/policy_snapshots/verified/` (22 archived evidence snapshots); `cover tags [--merchant]` lists the 27 usable tags/rules/citations; `tests/test_verified_pack.py` (16 tests) covers tag resolution, missing/unknown tag abstention, merchant-wide rules (incl. invoice-date anchor + non-returnable + Croma 48h + Croma product tag + Nykaa 15d), Amazon non-returnable, Flipkart no-returns, Myntra product-page tags (incl. 30-day), precedence over demo rules, re-tagging/history and CLI |
| Tier-2 directory + waitlist | Schema v4 `merchant_registry` seeds **27 merchants** (4 Tier-1 + 23 Tier-2: Myntra, AJIO, Meesho, Nykaa, Tira, Purplle, Tata Cliq, JioMart, Zepto, Swiggy Instamart, Flipkart Minutes, Croma, Reliance Digital, Vijay Sales, Bajaj Electronics, Pai International, DMart Ready, Snapdeal, Decathlon, IKEA, Apple Store, Samsung Shop, brand stores); loaded verified pack → **12 verified / 15 pending**. Request pages `/merchants`, `/requests`, `/requests/<id>`; orange/red waiting component → green added state + `#added-popup` dismissed via `POST /requests/notify/dismiss`; CLI `cover merchants | request-website | requests | requests-seen`; `tests/test_merchants.py` (8 tests) |
| Telugu beta kit | `docs/MARKET_TELUGU.md` (TS/AP most & least bought categories with sources, platform coverage matrix), `docs/BETA_TELUGU_LAUNCH.md` (bilingual invite, operator onboarding, tag cheat-sheet, feedback form, 2-week plan), shareable `docs/beta/index.html` |
| Demos (`cover demo all`) | Kernel Q17, policy-change Q13, crash matrix Q14, claim workflow Q15: **all checks PASS** |
| Hardening additions | Email-attachment/PDF byte archive + claim packet append, line-items vs invoice-total arithmetic check, RFC 5545 ICS export (alarms + folding), SMTP sender adapter with deterministic Message-ID (fake-SMTP unit test), Telegram sender adapter (fake-HTTP unit test), offline `.mbox` mailbox ingestion, IMAP ingestion (fake-server tests), auto-supersede of provisional estimated deadlines when a confirmed delivery arrives, policy watchlist runner (pending-event dedupe + fetch-failure reviews), seeded two-worker claim race, product catalogue normalization + remembered corrections, automatic plan-entitlement detection, heuristic plan T&C parser with mandatory human confirmation, policy-pack validator + contribution guide, `product_policy_tag` dimension + verified Amazon.in/Flipkart public policy pack, calibration artifact export, self-contained wheel + sdist build (fresh-venv smoke from outside the repo), demo GIF + screenshots |
| Evaluation report ([`reports/eval_report.md`](reports/eval_report.md)) | Synthetic corpus, 8 docs: **4 auto-correct, 4 correctly flagged, 1 unexpected flag: 0, silent wrong: 0**; expected deadline checks: 9 total → 8 auto-correct, 1 flagged (Myntra general rule), 0 silent wrong. All auto-accept gates: `insufficient_sample` (minimum n = 300/200 per segment) — the harness measures honestly and does **not** claim real-world accuracy from synthetic data. |
| Crash fault-injection matrix | 5 crash stages × restart: lost reminders = 0, all due reminders sent; duplicates only at `c_send_before_commit` (1 retry with same idempotency key); provider idempotency removes even that |
| Claim packet demo | 4-page PDF = 2 cover pages + original invoice (1 pg) + warranty card (1 pg), manifest with matching SHA-256; defect month 8 → `manufacturer > extended`, ADP excluded; accidental month 5 → `adp`; refusal → appeal draft created |

### Architecture

```
 .eml / .pdf / JSON facts
        │
        ├─► sandboxed validation + subprocess PDF text (size/page/time limits, active-content rejection)
        ├─► deterministic parsers (evidence snippets + raw confidence)
        └─► Order / LineItem / DeliveryEvent / Document   (clustered & deduped, review items on gaps/conflicts)
                 │
 policy_pack.yaml│          policy snapshot HTML
        ▼        ▼                  ▼
 PolicyVersion (immutable, citation + snapshot hash + TTL)   semantic monitor ──► PolicyChangeEvent ──► human review ──► new PolicyVersion (effective later)
        │                                                                                       (old purchases stay pinned)
        ▼
 Resolver (dimensions → specificity/precedence → abstain/conflict/stale)
        │
        ▼
 DeadlineVersion (immutable, versioned, rule_trace) ──► current_deadlines view ──► CLI / web UI / eval
        │
        ├─► Reminder outbox (T-3/T-1/DUE; atomic claim + lease; idempotency key; catch-up) ──► JSONL sink / pluggable sender
        ├─► Overrides & bitemporal corrections (append new versions; notices; audit)
        └─► Entitlements → eligibility matrix → Claim packet PDF + manifest + email draft → refusal appeal draft
```

### Module map

| Path | Role |
|---|---|
| `cover/store.py` | SQLite schema v6 (migrations v1→v6; v5 adds `orders.invoice_date`, v6 adds `fulfilment` to line items + policy versions), append-only audit + review items, `current_deadlines` view |
| `cover/merchants.py` | Tier-1/Tier-2 merchant registry, waitlist requests, sync on verified policy import, unseen-added pop-up notifications, coverage summary |
| `cover/policies.py` | Policy pack import/validation, immutable versions, resolver with dimensions/precedence/conflict/staleness |
| `cover/deadlines.py` | Delivery anchor resolution, draft computation, persistence, `compute_deadlines_for_order` |
| `cover/corrections.py` | Overrides, pending-reminder cancellation, bitemporal policy correction (dry-run / apply) |
| `cover/entitlements.py` | Entitlement records, coverage windows, incident eligibility matrix, claim ordering |
| `cover/plan_parser.py` | Heuristic plan-document parser → draft entitlement (`needs_review`) + human `confirm_entitlement` |
| `cover/catalog.py` | Product catalogue import/add, signal-precedence normalization, remembered corrections + targeted deadline recompute |
| `cover/orders.py` | Order/line-item creation, serial attachment, manual purchase JSON ingestion (incl. `fulfilment`, `invoice_date`), `set_fulfilment` |
| `cover/ingestion/` | `sandbox.py` (validation + subprocess worker), `parsers.py` (deterministic extraction + plan-line detection + fulfilment labels), `pipeline.py` (eml/pdf/mbox → facts, dedupe, auto-entitlements, reviews), `imap.py` (read-only IMAP fetch + ingest) |
| `cover/paths.py` + `cover/_data/` | Repo fixtures vs bundled wheel data resolution (synced by `scripts/sync_bundled_data.py`) |
| `cover/monitor/semantic.py` | Semantic HTML extraction, diff classification, `check_policy_source`, `run_watchlist` (incl. `version_ids` + citation-mode fallback), `review_policy_event` |
| `cover/evaluation/` | `metrics.py` (Wilson LB, reliability bins, isotonic calibrator, gates), `harness.py` (corpus evaluation + reports) |
| `cover/reminders.py` | Scheduling, atomic claim/lease worker, crash hooks, `RecordingSink`/`JsonlFileSink`, fault-injection matrix |
| `cover/claims.py` | Evidence packet PDF builder (PyMuPDF), manifest/email draft, outcome recording, appeal draft |
| `cover/demo.py` | Self-asserting demos for Q13/Q14/Q15/Q17 |
| `cover/cli.py` | Click CLI (`cover ...`) |
| `cover/web.py` + `cover/templates/` | Stdlib HTTP + Jinja2 local reference UI (dashboard, reviews, policies, audit, merchants directory, waitlist pages `/requests/<id>`, added pop-up) |
| `fixtures/` | Synthetic policy snapshots + `policy_pack/core.yaml`, demo emails/invoices, eval corpus + manifest |
| `scripts/build_fixtures.py` | Regenerates all synthetic fixtures deterministically |
| `reports/` | Committed evaluation report (`eval_report.md` / `.json`) generated by the harness |
| `docs/` | `ROADMAP.md`, `TODO.md`, `COMPLETED.md`, `DESIGN_QA.md`; root `STATUS.md` |

---

## CLI cheat sheet

```text
cover init --pack fixtures/policy_pack/core.yaml
cover ingest fixtures/emails --as-of 2026-12-30 [--llm-fallback]   # optional validated LLM fallback only if configured
cover ingest-mailbox takeout.mbox --as-of 2026-12-30            # offline mailbox archive
cover ingest-imap --host imap.gmail.com --user me@gmail.com --search "SINCE 01-Dec-2026"   # password via COVER_IMAP_PASSWORD env var
cover sync export --out sync_bundle.json --owner device-a | sync import --in sync_bundle.json --owner device-b --as-of 2026-12-31
cover gmail-auth                                                      # OAuth loopback (COVER_GMAIL_CLIENT_ID/SECRET env; save gitignored gmail_token.json)
cover ingest-gmail --query "from:amazon.in" --limit 5 --as-of 2026-12-31   # read-only Gmail API ingest via .eml pipeline
cover purchase add --json purchase.json --as-of 2026-12-30
cover purchase list | purchase show <order-id-or-ref> | purchase attach-serial <line-item> <serial>
cover product verify-serial --line-item <id> --serial <imei-or-serial> [--provider checksum|http] [--model ...] [--json]

cover catalog import fixtures/catalog/products.yaml | catalog list
cover catalog add --name "..." --category laptops --sku ... --model ...
cover product normalize --name "SONY wh1000xm5 headset" --sku b09xs7jwhh
cover product correct --line-item <id> --category laptops --product-name "..." [--as-of YYYY-MM-DD]
cover product set-policy-tag --line-item <id> --tag amazon_replacement_7 [--as-of YYYY-MM-DD]
cover product set-fulfilment --line-item <id> --fulfilment amazon_fulfilled|seller_fulfilled|flipkart_fulfilled [--as-of YYYY-MM-DD]
cover tags [--merchant amazon_in|flipkart|bigbasket|blinkit|myntra|croma] [--json]   # list verified product-page tags + citations
cover merchants [--tier 1|2] [--status verified|pending] [--json]      # all Tier-1 + Tier-2 apps + coverage status
cover request-website Myntra --website https://www.myntra.com --note "sarees"   # creates wait page /requests/<id> (orange/red)
cover requests [--state waiting|added] [--json]                        # waitlist (WAITING vs ADDED; NEW = pop-up pending)
cover requests-seen [<request-id>]                                     # dismiss added-merchant pop-up(s)
cover product corrections

# verified public pack (27 product-page tags incl. 5 Myntra descriptors, Amazon non-returnable, Flipkart no-returns + Croma 7-day brand replacement, plus 7 merchant-wide rules; separate from synthetic demo pack)
cover policy validate fixtures/policy_pack/verified_public.yaml
cover --db verified.db init --pack fixtures/policy_pack/verified_public.yaml
cover --db verified.db policy watch --watchlist fixtures/policy_pack/watchlist.verified.yaml   # 22 static cite-backed rules; citation mode
cover --db verified.db purchase add --json examples/verified_purchase.json --as-of 2027-01-10
#   -> RETURN due 2027-01-14 [RESOLVED] amazon_in:tag_amazon_replacement_7@v1
cover --db verified.db purchase show VERIFIED-DEMO-1   # copy the line item id from the JSON
cover --db verified.db product set-policy-tag --line-item li_... --tag amazon_returnable_30 --as-of 2027-01-10
#   -> new version due 2027-02-06 on tag_amazon_returnable_30@v1 (old version kept, history audited)

cover deadline list [--all] | deadline show <deadline-id> | deadline override --line-item ... --kind RETURN --due ... --reason ...
cover deadline recompute <order-id> --as-of 2026-12-30

cover policy validate <yaml> | policy import <yaml> | policy list | policy show <version-id>
cover policy check <version-id> --new-source <html-or-url> [--effective-from YYYY-MM-DD]
cover policy events [--pending] | policy review <event-id> --approve|--reject [--effective-from ...]
cover policy watch --watchlist fixtures/policy_pack/watchlist.example.yaml
cover policy submit your_pack.yaml --submitted-by "Your Name" --note "source + caveats"   # validates + queues pending review
cover policy submissions [--state pending_review|approved|rejected] [--json]
cover --db verified.db policy review-submission SUBMISSION_ID --approve --import-to-db --reviewer "Your Name" --note "checked"
cover policy correct <version-id> --reason ... --return-days 9 [--apply]

cover entitlement add --line-item ... --kind manufacturer --provider Apple --term-months 12 --clause "..."
cover entitlement add-from-doc --line-item ... --file plan.pdf [--llm-fallback]   # draft → needs_review
cover entitlement confirm <entitlement-id> [--term-months ... --kind ... --scope ... --exclusions ...]
cover entitlement list --line-item ... | entitlement check --line-item ... --incident defect --month 8

cover reminder schedule [--now ISO] | reminder list [--state ...] | reminder run [--now ISO] [--sink outbox.jsonl | --smtp-host ... | --telegram-token-env VAR --telegram-chat-id ID] | reminder ics --out deadlines.ics

cover claim create --line-item ... --incident defect --month 8 --description "..." --out claims
cover claim list | claim outcome <claim-id> --outcome submitted|approved|refused|unknown [--reason ...]

cover reviews | resolve-review <review-id> | audit [--entity id]
cover eval --corpus fixtures/eval_corpus --out reports --as-of 2026-12-30
cover demo kernel | policy-change | crash | claim | plan | all --out demo_output
cover app [--db cover.db] [--port 8765] [--browser EDGE_OR_CHROME_EXE] [--profile-dir DIR] [--no-window]   # standalone app window (Windows: double-click COVER.cmd)
cover web [--host 127.0.0.1 --port 8765]   # local browser-tab/server mode (no auth; loopback-only by default; non-loopback refused unless --allow-insecure-bind)
cover web --hosted --host 127.0.0.1 --port 8765 --auth-db cover_auth.db --users-dir cover_users   # multi-user auth + per-user isolated DB/docs/submissions; add --tls-cert/--tls-key for HTTPS
cover auth create-user --email you@example.com --password ... | auth list-users | auth delete-user you@example.com [--delete-db] [--users-dir cover_users]
cover status
```

---

## Design defenses in brief

The adversarial questions (30 + 20) and answers live in [`docs/DESIGN_QA.md`](docs/DESIGN_QA.md). The mechanisms they describe are implemented as follows:

- **Policy evidence & versioning** — every `policy_versions` row has `source_url`, `citation`, `snapshot_sha256`, `snapshot_path`, `verified_on`, `ttl_days`; versions are immutable and keyed by `(policy_key, version)`; purchases resolve the version in force at order date.
- **Pinning, correction, audit** — policy upgrades affect only new purchases; corrections are bitemporal (dry-run → apply), append new deadline versions, never modify old rows, and surface which reminders were already sent. The kernel demo (`cover demo kernel`) asserts this.
- **Abstention over guessing** — missing category with more-specific rules → `NEEDS_CONFIRMATION` + conservative date + review item; missing delivery → order-date fallback flagged `estimated`; conflicting delivery/ policy → earliest date + flag; stale or missing policy → `UNRESOLVED`, no deadline, review item; unseen invoice layout → review item, no line items.
- **Confidence** — raw confidences are reported to the harness and binned against observed correctness; isotonic calibration is implemented; the product UI/CLI shows qualitative evidence and provenance (matched policy, snippet, status) rather than uncalibrated certainty. Segment gates with minimum n cannot be passed by synthetic data.
- **Reminders** — at-least-once delivery with idempotency keys; the only duplicate window is crash after provider send before local commit, and the provider-idempotent sender path removes it. Catch-up handles machine-off; leases handle crashed workers.
- **Claims** — the packet is an evidence aid, not a guarantor. Packet effectiveness on approval rates is an unproven hypothesis to measure in a pilot (Q29); the packet text says so.

---

## Security, privacy & honest limitations

- **Local-first by default**: SQLite file, no telemetry; network calls happen only for explicit commands/integrations you invoke (policy fetch/check, reminders via SMTP/Telegram/WhatsApp, IMAP/Gmail ingestion, optional serial-lookup or LLM fallback adapters, Gmail OAuth loopback). Email-archived PDFs/EMLs and the SQLite DB live on your machine — do not commit `cover.db` or the `documents/` archive folder (see `.gitignore`); delete them together for full removal. Hosted accounts keep `<users-dir>/<user-id>/{cover.db,documents/}`; `cover auth delete-user <email> --delete-db` removes only that account's directory (backups are separate).
- **PDF sandboxing:** PDF bytes are pre-scanned (size, `%PDF-` header, active-content markers) then parsed with timeout/page caps in a stripped-env subprocess by default; set `COVER_SANDBOX_MODE=docker` to run the worker in a locked-down Docker container (`--network none --read-only --cap-drop ALL --security-opt no-new-privileges --pids-limit 64 --memory 256m`, input mounted read-only, `COVER_SANDBOX_IMAGE` default `cover:v0.1.0`) — live-tested with the local image; Docker failures raise instead of silently falling back. Still not a full seccomp/VM multi-tenant sandbox.
- **Prompt injection**: default extraction has no LLM, so email/PDF text cannot steer a model. The optional `--llm-fallback` path treats document text as untrusted data, uses a no-tools strict-JSON prompt, validates schema/dates/arithmetic/clause quotes deterministically, caps confidence at 0.55, never overwrites deterministic values, and always requires human review + audit.
- **Web UI** binds `127.0.0.1` by default and has **no authentication in local mode** — non-loopback local binds are refused unless you explicitly pass `--allow-insecure-bind` (only for isolated container use, never public exposure). For network/hosted use, `cover web --hosted` adds multi-user auth/sessions, per-user isolated DB/documents/submissions directories, same-origin/`Sec-Fetch-Site` protection, throttles, security headers/CSP and optional TLS (P4-05); put it behind a TLS reverse proxy (`--secure-cookies`) or pass `--tls-cert/--tls-key`, set backups/change defaults, and treat production deployments (shared Postgres scale adapter, RBAC/MFA, automated backups/restore, DPDP export/delete UI, monitoring/edge rate limits) as operator hardening still to do.
- **Security hardening (2026-12-31):** hosted tenant isolation fixes (per-user policy submissions + documents, cross-user ID denial), PBKDF2 600k + dummy-hash timing defense, login/registration throttles, strict CSP/security headers, 1 MB body cap, generic hosted 500s, local bind guard, owner-only POSIX permissions (0600/0700) for DB/WAL/auth DB/docs/Gmail token/sync/claims/ICS/outbox/submissions, document archive hash/ext/symlink validation, URL/policy `http(s)` enforcement, and HTTPS-or-loopback enforcement for remote LLM/serial endpoints. Full details, tests and remaining production limits: [`docs/SECURITY.md`](docs/SECURITY.md).
- **Synthetic data**: `fixtures/policy_pack/core.yaml`, policy snapshots and emails/invoices are authored for tests/demos (the snapshots say so). Policy values (return windows, warranty durations) are **not** verified live merchant rules; re-verify before real use.
- **Not legal/financial advice**: claim drafts, appeal drafts and escalation links are informational.
- **Real-world evidence pending**: consented real holdout corpus, pilot with real users, confirmed savings, and claim approval impact are open items in [`docs/TODO.md`](docs/TODO.md).

---

## Documentation index

- [`docs/AI_HANDOVER.md`](docs/AI_HANDOVER.md) — **AI handover & continuation guide**: current state, non-negotiable rules, Definition of Done, step-by-step playbooks for every remaining part, platform pitfalls, copy-paste prompt for any AI
- [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) — **completion & deployment playbook**: launch gates for self-serve, ordered roadmap to finish the whole project, 3 deployment modes (operator-assisted beta today, single-user self-host, future hosted production), CI/CD release + rollback checklists, privacy/security checklist, risks
- [`docs/SECURITY.md`](docs/SECURITY.md) — secrets & incident response: no credentials/snapshots leaks (auto-redaction in capture/fetch scripts + `tests/test_no_secrets.py`), how to revoke/rotate/purge history if a secret is reported, hosted security checklist
- [`docs/EXPLAINER.md`](docs/EXPLAINER.md) — **what COVER is and why every choice was made** (plain-language explainer + question bank to answer any question)
- [`STATUS.md`](STATUS.md) — implemented vs prototype vs proposed, with evidence and limitations
- [`docs/ROADMAP.md`](docs/ROADMAP.md) — ordered build plan, exit gates, sequencing principles
- [`docs/TODO.md`](docs/TODO.md) — remaining open work (real holdout, pilot, scheduler, Phase 4 proposals)
- [`docs/COMPLETED.md`](docs/COMPLETED.md) — append-only completed log with evidence
- [`docs/DESIGN_QA.md`](docs/DESIGN_QA.md) — full adversarial design Q&A (Round 1: 30, Round 2: 20)
- [`reports/eval_report.md`](reports/eval_report.md) — generated evaluation report (harness output, never hand-edited)
- [`reports/calibration.json`](reports/calibration.json) — calibration artifact (preview: `usable_for_auto_accept=false` until real holdout n≥300)
- [`docs/screenshots/`](docs/screenshots) — dashboard, review queue, deadline detail, policy library (+ `demo.gif`)
- [`docs/POLICY_PACKS.md`](docs/POLICY_PACKS.md) — policy-pack schema, evidence rules, contribution workflow & `cover policy validate` checks
- [`docs/POLICY_VERIFICATION.md`](docs/POLICY_VERIFICATION.md) — live review of Amazon.in / Flipkart / BigBasket / Blinkit / Myntra product-page descriptors / Pai International / Reliance Digital / Bajaj Electronics / DMart Ready / Vijay Sales / Croma policy pages + other Tier-2 probes (2026-12-30) + what a verified pack needs
- [`docs/HUMAN_STEPS.md`](docs/HUMAN_STEPS.md) — **what YOU need to do**: complete step-by-step checklist for human-only items (GitHub secret alert, Telugu beta, real holdout receipts, scheduled watcher, Docker/PyPI, live SMTP/Telegram/IMAP, Phase 4 hosting decisions)
- [`docs/BETA_PLAN.md`](docs/BETA_PLAN.md) — beta checklist, pilot/holdout kit, Phase 4 status + external/live residuals, Go-allowance guardrails
- [`docs/MARKET_TELUGU.md`](docs/MARKET_TELUGU.md) — Telangana & Andhra Pradesh buying patterns, platforms/apps list, policy coverage status
- [`docs/BETA_TELUGU_LAUNCH.md`](docs/BETA_TELUGU_LAUNCH.md) — Telugu community beta kit (invite copy, onboarding, tag cheat-sheet, feedback form, 2-week plan) + [`docs/beta/index.html`](docs/beta/index.html) shareable page

## License

MIT — see [`LICENSE`](LICENSE).
