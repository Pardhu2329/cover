# COVER — what it is and why every choice was made (plain-language explainer)

**Repo:** https://github.com/Pardhu2329/cover · **Companions for AI/developers:** [`docs/AI_HANDOVER.md`](AI_HANDOVER.md) (current state, rules, step-by-step playbooks) · [`docs/DEPLOYMENT.md`](DEPLOYMENT.md) (completion gates + deployment modes)

> **Read this when you need to explain COVER to anyone** — a friend, a beta tester, a developer, an investor, or a skeptic. Every section answers a "what?" or a "why this instead of that?" in plain words. Short quotable answers are at the end.

**30-second answer:** COVER is a local-first, evidence-backed reminder tool for online shopping. Send it an invoice or order email; it works out the **return / replacement / warranty deadline** from the merchant's actual policy (with a citation and an archived snapshot), reminds you before the deadline closes, and assembles a claim evidence packet if something fails. If the merchant or product-page policy isn't verified, it **says so and abstains** — it never guesses a date.

---

## 1. What the project is about

**Name:** **C**overage **O**bligations, **V**ersioned **E**vidence & **R**eminders.
**Tagline:** *Know your coverage. Prove your claim. Beat the deadline.*

### The problem it solves
1. Online shoppers in India (especially in Telangana & Andhra Pradesh) buy phones, electronics, clothes, appliances and groceries across many apps — Amazon.in, Flipkart, Myntra, BigBasket, Blinkit, Reliance Digital, Bajaj Electronics, Pai International, DMart Ready, Vijay Sales, etc.
2. Return/replacement windows are short (often 2–10 days) and **different for every merchant and every product page**. Policies also change. People miss the window and lose money.
3. When a product fails, the claim depends on **when you reported it and which clause applies** — having a quoted policy, snapshot and a deadline makes the claim stronger.
4. Warranty / extended-warranty / protection plans are buried in invoices and PDFs, and overlapping coverage is confusing (manufacturer vs seller vs plan).
5. Most tools either guess a generic "7-day return" or ask you to trust a chatbot. COVER's answer is: **show the evidence or admit it doesn't know.**

### What COVER does (the flow)
```
Invoice / email / PDF / manual JSON
        │  deterministic parsers (no LLM) + sandboxed PDF text extraction
        ▼
Order + Line item + Delivery date + Invoice date + Documents   (SQLite, local file)
        │  policy resolver (versioned policy pack + your product-page tag)
        ▼
Deadline Version  (RETURN / REPLACEMENT / WARRANTY; due date, status, rule trace, citation, snapshot hash)
        │
        ├─► Reminders (T-3 days / T-1 day / due day; .ics calendar, outbox, SMTP/Telegram adapters)
        ├─► Claim evidence packet (PDF with original invoice unchanged + plan docs + SHA-256 manifest + email draft + appeal draft)
        ├─► Local web UI / CLI (dashboard, review queue, policy library, audit trail, merchants directory, waitlist pages)
        └─► Review queue whenever anything is uncertain (abstain, don't guess)
```
Real example: an Amazon.in order delivered **2027-01-07** whose product page says *"7 days Replacement only"* → tag `amazon_replacement_7` → **RETURN deadline 2027-01-14 [RESOLVED]**, trace cites *"This item is eligible for free replacement, within 7/ 10 days of delivery…"* from the archived Amazon page.

### What COVER explicitly refuses to do
- It does **not** invent a deadline when the merchant policy or product-page tag is unknown → it abstains (`no_policy`, review item, no due date).
- It does **not** turn "non-returnable" into a 0-day deadline → it records **`NON_RETURNABLE`** (no due date, no reminder).
- It does **not** silently assume a missing date → it marks the deadline **`NEEDS_CONFIRMATION`** and shows the estimate note.
- It does **not** ask for OTPs, UPI PINs, card numbers, CVV or passwords; local-first storage, no telemetry.
- It does **not** claim real-world accuracy or claim-approval impact that hasn't been measured (synthetic evaluation + gates `insufficient_sample`).

### Who it is for right now
The **Telugu-community beta** (Telangana & Andhra Pradesh) — operator-assisted first: users share invoices/screenshots over WhatsApp/Telegram; the operator runs COVER locally, sets the product-page tag from the user's screenshot, and sends reminders. Full market brief: `docs/MARKET_TELUGU.md`; launch kit: `docs/BETA_TELUGU_LAUNCH.md`; shareable page: `docs/beta/index.html`.

### What exists today (honest snapshot)
| Thing | Status |
|---|---|
| Reference implementation `v0.1.0`, Python 3.11+ (tested 3.13), CLI + **desktop-style app window** (`cover app` / `COVER.cmd`) + loopback UI | **Working, tested** — **211 tests** across 31 modules, 5 scripted demos pass; app mode opens Edge/Chrome `--app` with no tabs/address bar (optional `.[desktop]` pywebview) |
| Verified public policy pack (`fixtures/policy_pack/verified_public.yaml`) | **34 cited rules = 27 product-page tags + 7 merchant-wide rules** across **12 verified merchants**; 15 Tier-2 apps pending in the directory; 22 archived snapshots in `verification/snapshots/manifest.json`; fixtures in `fixtures/policy_snapshots/verified/` |
| Demo pack (`fixtures/policy_pack/core.yaml`) | **Synthetic** — only for deterministic tests/eval/demos; never mix into a real DB |
| Real receipts / real-user pilot / claim-impact study | **Not collected yet** (user has no receipts; beta not run yet) |
| Live SMTP / Telegram / IMAP / WhatsApp / OCR / hosted login | **SMTP, Telegram and IMAP live-verified 2026-12-31**; **WhatsApp Cloud API sender adapter built** (fake-tested; live needs Meta credentials); **sandboxed OCR adapter built** (optional PaddleOCR/Tesseract engine extra needed for live OCR); **hosted multi-user auth/sessions/per-user SQLite/TLS implemented** (optionally HTTPS) | Live OCR engine/WhatsApp Meta credentials still external; hosted shared Postgres adapter not built |

---

## 2. The single principle behind every decision: "No silent guessing"

Every design choice in COVER comes from one rule: **when the tool cannot back a number with verified evidence, it must say "I don't know" instead of producing a plausible-looking date.** This is called **abstention**.

| Situation | What COVER does | Why |
|---|---|---|
| Verified merchant + matching product-page tag | `RESOLVED` deadline with rule trace, citation, source URL, snapshot hash, verified date | Evidence supports the date |
| Verified merchant, **no tag** set | `UNRESOLVED` (`no_policy`) → review item, **no deadline** | Amazon/Flipkart pages say the product-page policy prevails; without the tag a generic window would be a guess |
| Tag not in the verified vocabulary | `UNRESOLVED` (`no_policy`) | Never pick the "nearest" tag (7 vs 10 vs 30 days is a real difference) |
| Merchant has no verified policy | `no_policy` review item + the review card links to a **request/wait page** (orange/red until added) | Missing coverage is shown as a waitlist request, not a fake fallback |
| Policy is **stale** (older than `verified_on + ttl_days`) | `UNRESOLVED` (`policy_stale`), review item, no deadline | A page that hasn't been re-checked recently isn't trusted silently; re-verify snapshots before TTL (30 days here) |
| Two policies tie at the same specificity with different rules | `CONFLICT`; shows **earliest** due date conservatively and a review item | Missing a deadline costs more than an early reminder; a human verifies |
| A fact needed for a more specific rule is missing (category, tag, fulfilment, seller, etc.) | `NEEDS_CONFIRMATION` with a conservative general rule; review item | Honest uncertainty instead of pretending the general rule is exact |
| Delivery date missing | Estimate from order date, status `NEEDS_CONFIRMATION`, note "anchor estimated…", review item | Conservative early reminder + explicit flag |
| Invoice date missing (for invoice-anchored rules, e.g. DMart Ready) | Estimate from order date, flagged `invoice_date_missing_estimated`, review item | Same principle at the invoice anchor |
| Policy explicitly says **non-returnable** (e.g. Vijay Sales after delivery) | Versioned `RETURN` record with **`due_date = NULL`, status `NON_RETURNABLE`**, no reminder, no review | "No return window" is a real answer, not a 0-day deadline and not "no policy" |
| Extraction confidence low / layout unknown / unsafe PDF | Review item (`category_unknown`, `unsupported_merchant`, `no_line_items_extracted`, `unsafe_document`…) | Human decides; never silently parse junk |

The **review queue** is therefore a feature, not an error bin. `cover reviews`, web `/reviews`.

---

## 3. Why this data model

### The entities (what is stored)
| Entity | What it means | Why it exists |
|---|---|---|
| `orders` | Merchant, order ref, invoice no, order date, **invoice date**, total | One purchase; invoice date was added (schema v5) for pages that say "from the date of the invoice" |
| `line_items` | One product line: name, category, seller type, **fulfilment**, price, SKU/GTIN/model/serial, **product_policy_tag** | Deadlines are **per item**, not per order — one invoice can mix a phone (7-day) and a fridge (10-day); fulfilment is an optional fact (e.g. `amazon_fulfilled`, `seller_fulfilled`) for rules that distinguish it |
| `delivery_events` | Append-only delivery signals with source (`email`, `carrier`, `invoice`, `merchant`, `user`), confirmed flag | Delivery date is the anchor for most return windows; conflicts kept, never overwritten |
| `documents` | SHA-256 of every email/PDF, original bytes archived byte-for-byte under `documents/` | Evidence for claims; dedupe; reproducibility |
| `policy_versions` | Immutable policy rows: dimensions (incl. `fulfilment`), rules (`return_days`, `return_type`, `replacement_days`, `warranty_months`, `start_anchor`), `precedence`, `product_policy_tag`, `effective_from`, citation, source URL, snapshot path/hash, `verified_on`, `ttl_days` | Policy-as-data with evidence and freshness |
| `deadline_versions` | Append-only computed deadline versions: kind, due date, status, policy version used, confidence, `basis`, **`rule_trace` JSON**, version sequence, `supersedes_id`, notice | Every number is a decision record; history is never edited |
| `current_deadlines` (view) | Newest version per line item + kind | "Current" is derived, not updated in place |
| `entitlements` | Manufacturer / seller / extended / ADP / paid-plan coverage with term, scope, exclusions, clause, document | Warranty/plan tracking separate from return windows |
| `claims` | Claim packet state, incident, eligibility, packet paths, outcome/appeal | Claim evidence + outcome learning |
| `review_items` | Open questions for a human: reason, payload, state | Abstention queue |
| `reminders` + `reminder_sends` | T-3/T-1/DUE outbox with lease, idempotency key, attempts, send ledger | Crash-safe reminders |
| `policy_change_events` | Detected page changes awaiting approve/reject | Never auto-apply a policy change |
| `catalog_entries` + `product_corrections` | Product catalogue + remembered per-merchant corrections | Normalise products now and next time |
| `merchant_registry` + `merchant_requests` | Tier-1/Tier-2 merchants (27 seeded), user requests with state `waiting → added`, seen timestamp | Coverage directory + waitlist + added pop-up |
| `audit_events` | Actor, action, entity, details (append-only) | Who did what, when, why |
| `schema_migrations` | Applied schema versions | Explicit, inspectable migration history |

### Why these model choices (instead of the obvious alternatives)

**Why append-only immutable versions instead of `UPDATE`ing a deadline/policy row?**
- Audit and provenance: every change (a better delivery date, a corrected policy, a user override, a re-tag) is a new version with `supersedes_id`; old rows are queryable.
- Pinning: a purchase resolves the policy in force at order date; a later policy change never silently rewrites an existing deadline. Corrections are **bitemporal** (valid time + record time) with a dry-run/notice showing old → new and reminders already sent.
- "Current" is a SQL view (`max version_seq per line item + kind`), so nothing is mutated in place.
- *Instead of:* `UPDATE deadline SET due_date=…` — loses history, makes disputes and debugging impossible, breaks audit promises.

**Why policy-as-versioned-data (YAML pack) instead of hard-coded rules or an LLM answering?**
- A rule is a row with a citation, source URL, snapshot file and hash, `verified_on`, TTL, effective window and precedence; it can be validated (`cover policy validate`), diffed, versioned and contributed to.
- Any number in the app can be traced back to a verbatim quote in an archived page.
- `Instead of`: hardcoded `if merchant == 'amazon': return 7` (no evidence, no freshness, no history) or asking an LLM (non-deterministic, unauditable, hallucination risk).

**Why `product_policy_tag` as a policy dimension?**
- Real Amazon.in/Flipkart pages explicitly say: **the product display page's Return/Replacement policy prevails**. There is no single Amazon window. So the fact "this product page said `7 days Replacement only`" is part of the purchase; the resolver matches the tag as a dimension with its own specificity slot above category/promo/seller.
- Customer changes the tag → `cover product set-policy-tag` appends recomputed deadline versions (old kept, pending reminders cancelled, `no_policy` review resolved).
- *Instead of:* category-only rules (would invent a window) or one global merchant default (wrong for most products).

**Why merchant-wide rules (wildcard tag, precedence 95) for some merchants?**
- Some official pages state a general merchant-level policy (Pai International 4-day damaged/DOA, Reliance Digital 5-day damage/defect/DOA/wrong, Bajaj Electronics 7-day defective/damaged/DOA/wrong, DMart Ready 7 days from invoice date, Vijay Sales explicit non-returnable, Croma damaged-product 48-hour replacement request). Requiring an invented "tag" there would be dishonest. Croma's 48-hour clause is a damaged-on-delivery-only clause; its 7-day defective/wrong table has no stated start event, so only the explicit conservative 48-hour window is encoded and the caveat is documented.
- They use `product_policy_tag: '*'` and `precedence: 95`; the same precedence as tagged rules. A merchant counts as **verified** when it has a verified tag rule **or** a precedence-95 merchant-wide rule (the synthetic demo pack uses precedence 20/80 and no tags, so importing the demo pack never marks anyone verified).
- *Instead of:* forcing product-page tag capture where no product-page variation exists.

**Why numeric precedence + explicit specificity slots?**
- Ranking is deterministic and auditable: exact tag > exact category > promo > seller > channel > region > region?, then precedence, then effective date/version. Conflicts are found when the top rank/fingerprint ties with different rules.
- *Instead of:* "last rule wins" or ambiguous match order.

**Why explicit non-returnable (`return_type: none`) instead of a 0-day deadline or "no policy"?**
- "Non-returnable" is a meaningful policy answer: there is no return window (e.g. Vijay Sales after delivery). Encoding it as `0 days` would produce a fake overdue deadline; falling through to `no_policy` would wrongly imply COVER doesn't know.
- Implementation: validation accepts `return_type: none` with no days; resolution creates a versioned `RETURN` record with `due_date = NULL` and status **`NON_RETURNABLE`**, trace with citation/source/hash, no reminder, no review. The scheduler and `.ics` skip deadlines without a date. A manual override can still add a user-confirmed date if a merchant grants an exception.
- *Instead of:* `return_days: 0` (noisy false deadlines) or silently dropping it.

**Why `start_anchor: invoice_date` with flagged fallback?**
- DMart Ready's page says *"within 7 days from the date of the invoice"*. Using the delivery or order date would be wrong. Schema v5 stores `orders.invoice_date`, parsed from invoice documents (`Invoice Date` / `Date of Invoice`) or accepted in purchase JSON.
- If the invoice date is unknown, the resolver falls back to the order date but **flags** it (`NEEDS_CONFIRMATION`, review reason `invoice_date_missing_estimated`) — conservative and explicit.
- *Instead of:* pretending invoice date = delivery date, or refusing to compute anything for missing invoice dates.

**Why keep delivery-date anchoring when a product page only says "7 days" (Myntra descriptors)?**
- Myntra product pages show *"Easy 7 days returns and exchanges"*, *"Easy 7 days exchanges"* (exchange-only), *"Easy 14 days returns and exchanges"* and *"Easy 14 days exchanges"* (exchange-only) but don't state the start event. Myntra's FAQ itself talks about days from delivery and pickup from the delivery address. COVER encodes delivery date as the anchor **and documents this as an assumption** in the pack header and verification doc — it does not hide it. Only those four observed descriptors are tags; any other Myntra wording stays untagged and abstains.
- *Instead of:* silently claiming the page says "from delivery" or leaving popular fashion products with no coverage at all.

**Why `rule_trace` JSON on every deadline?**
- It stores the facts used (merchant, category, seller_type, channel, region, promo_tag, product_policy_tag, pin_date), candidate policy versions + specificity ranks, the chosen policy version, anchor decision (date/source/estimated/conflict/notes), formula, uncertainties, status reason, citation, source URL, snapshot SHA-256, verified_on. The web deadline page prints it; tests assert it.
- *Instead of:* a number without provenance.

**Why pin to `ordered_at`?**
- The policy that governs is the one in force when the order was placed (and the deadline anchors on delivery). Future policy changes apply only to new purchases; corrections to past mis-reads are explicit bitemporal correction events. Prevents silently moving a user's deadline when a page changes.

**Why entitlements separate from deadline policies?**
- Return windows and warranty/plan coverage are different things: a return window applies after delivery; a warranty or paid plan has a term in months, scope/exclusions, concurrent vs after-base anchoring, and incident eligibility (defect vs accidental vs liquid). Stores their own documents/clauses; produces an eligibility matrix + recommended claim order (e.g. never spend ADP on a manufacturing defect).

**Why claims as PDF packets with original files appended unchanged?**
- Disputes need the actual invoice/warranty document + policy quotes; COVER appends the original PDFs byte-for-byte (including email attachments archived by SHA-256), writes a SHA-256 manifest, email draft and checklist; refusals produce an appeal draft citing the clause + escalation options.

**Why reminders in an outbox with idempotency keys + leases?**
- At-least-once delivery with crash safety: `(deadline_version, reminder_type, channel)` idempotency key; atomic claim via CAS + lease for two workers; catch-up after downtime; retries on lease expiry; send ledger. Fault-injection demo shows **lost = 0** at every crash stage; the only duplicate window is crash after external send before local commit, removed when the provider supports idempotency. `.ics` is a portable fallback if the machine is off.
- *Instead of:* a loop that sends once and forgets — a crash would lose the reminder or duplicate it.

---

## 4. Why this architecture (stack and boundaries)

| Layer | Choice | Why this instead of that | Deferred alternative |
|---|---|---|---|
| Language | **Python 3.11+** (tested 3.13) | Best fit for PDF parsing (PyMuPDF), HTML (BeautifulSoup), tests, CLI and web in one compact codebase; easy for contributors and the AI workspace; no build step | A JS/Node stack would need separate parser toolchain; Go/Java heavier |
| Storage | **stdlib SQLite** (`sqlite3`, WAL, foreign keys, custom migrations) | Local-first single-user app: zero ops, one file, backup = copy, offline, no auth/database server; repository code isolates SQL. **Hosted mode (P4-05) uses auth + one isolated private directory per user** (`<users-dir>/<user-id>/{cover.db,documents/,policy_submissions/}`) with owner-only permissions (0600/0700 best effort POSIX) | **Shared Postgres adapter** for very large hosted deployments remains future; per-user SQLite chosen for zero-ops self-host |
| ORM/migrations | **No SQLAlchemy/Alembic**; thin `Store` wrapper + explicit `MIGRATIONS` list (v1→v6) in `cover/store.py` | Only a handful of tables; schema is small, transparent, and reproducible; no hidden magic; fewer deps; migrations are inspectable | If schema grows or hosted Postgres arrives, SQL isolation makes an adapter feasible |
| CLI | **Click** | Already available; group of ~45 commands; clean help, options, testing with `CliRunner` | Typer adds a dependency on Click anyway |
| UI / desktop app | **Jinja2 templates + stdlib `http.server`** (`ThreadingHTTPServer`), launched as a **standalone app window** by `cover app` / `COVER.cmd` (Edge/Chrome `--app=` + isolated profile, no tabs/address bar; optional `.[desktop]` `pywebview` native window; default-browser fallback only if none found) | Local-first, zero runtime web framework/JS build chain; the loopback server is an internal UI engine, not a public website; **app mode always binds `127.0.0.1` only**. **Hosted mode (P4-05)** stays browser-based (`cover web --hosted`) and adds `/login`/`/register`/`/logout`, PBKDF2-SHA256 600k users, hashed sessions, per-user isolated DB+documents+submissions, same-origin/Sec-Fetch CSRF checks, throttles, security headers/CSP, optional TLS `--tls-cert/--tls-key` | FastAPI/React SPA unnecessary; shared Postgres adapter not built (per-user SQLite) |
| Styling | **Hand-written CSS in `base.html`** (no Tailwind/CDN/React) | Offline, zero build tooling, fully inspectable; colour semantics are consistent and tests read the HTML; works in a local browser without network | A design framework would add build/runtime network assumptions and hide semantics |
| PDF extraction / OCR | **PyMuPDF** in a subprocess (`_pdf_worker.py`) + optional **receipt-image OCR** (`ocr.py`/`_ocr_worker.py`, PaddleOCR or Tesseract via optional extras) | Reliable text extraction, page limits, allowed page append for claim packets; sandbox validates size/header/markers first and runs parsing isolated with timeout + stripped env. **Docker locked-down worker mode implemented 2026-12-31** (`COVER_SANDBOX_MODE=docker`: no network, read-only root FS, cap-drop ALL, no-new-privileges, pids/memory limits, read-only input mount; live-tested on `cover:v0.1.0`). **OCR (P4-01) implemented** for PNG/JPEG/WEBP receipts/images via isolated OCR worker; results always flagged `ocr_extraction_used` review | **OCR engine not installed live in repo** (install Tesseract/PaddleOCR extras); default PDF remains local subprocess; full VM/seccomp multi-tenant isolation beyond Docker defaults is future |
| Parsing | **Deterministic regex/label parsers** + evidence snippets + confidences | Deterministic, auditable, offline, no per-request cost, no hallucination; low-confidence/unknown layouts become review items | **Optional LLM fallback (P4-02) implemented** behind strict JSON schema, untrusted-data prompt/no tools, deterministic date/arithmetic cross-checks, confidence cap 0.55, never overwrites deterministic fields, always creates review + audit; default remains deterministic/no-LLM; live provider requires env endpoint/key |
| Policy packs | **YAML files + validator + local review portal** | Human-readable, diffable, version-controlled; `cover policy validate` checks schema/citation/snapshot/hash; `cover policy submit` copies pack/snapshots to a pending review queue; web `/contribute` + CLI require human approve/reject (never auto-approve; approval can import + audit) | A hosted multi-tenant policy editor/CMS with accounts is not built; submissions are local files |
| Ingestion | **`.eml`, `.pdf`, `.mbox` archive, read-only IMAP, Gmail API OAuth** | Works offline from Gmail Takeout or any mailbox export; IMAP uses `imaplib` with env-var password. **Live Gmail IMAP fetch verified 2026-12-31**. Gmail API OAuth loopback + read-only ingest implemented (`cover gmail-auth`, `cover ingest-gmail`; token in gitignored `gmail_token.json`; fake-HTTP tested) | **Forwarding-address ingestion** not built; live Gmail OAuth needs your Google Cloud client credentials |
| Reminder delivery | **Outbox + JSONL sink + `.ics` + SMTP/Telegram adapters** | Crash-safe local outbox always works; `.ics` fires in the user's own phone/cloud calendar; **live Telegram delivery and live SMTP send verified 2026-12-31** (T-3/T-1 `sent` ledger); **WhatsApp Cloud API sender adapter built** (`WhatsAppSender`, fake-tested; live needs Meta credentials) | **Automatic worker/cron + WhatsApp live credentials/template + bounce handling** pending |
| Evaluation | **Custom harness** with buckets, Wilson lower bounds, calibration bins/isotonic, gates | Small pure-Python metrics; no pandas/sklearn; gates honestly report `insufficient_sample` on synthetic data | Real holdout corpus P2-11; usable calibration P2-14 |
| Merchant coverage | **Code-seeded registry + DB waitlist** (`cover/merchants.py`, schema v4) | 27 known apps + custom websites; deterministic and offline; waiting requests flip to added when a verified policy is imported | A CMS would add ops overhead without value now |
| Secrets | Env vars (`COVER_IMAP_PASSWORD`, Telegram token env, SMTP args) | Never store passwords/tokens in the repo or DB | Secret manager/OS keyring optional later |
| Packaging | **Self-contained wheel + sdist** with bundled `cover/_data/fixtures`; **Docker image `cover:v0.1.0` built & smoke-verified** (container `intelligent_shaw`: web HTTP 200, tags + validate inside) | `pip install .` then `cover init/demo/eval` work from any directory; fresh-venv smoke tested; Docker web/CLI smoke verified 2026-12-31 | Optional PyPI publish |

### Why no LLM (AI model) at runtime?
This is the question people ask most. Three interpretations answered:

1. **"Why didn't you use an LLM to read receipts or policies?"** — Because the value of COVER is *verifiable precision*: an LLM can produce a confident but wrong date or quote, cannot easily be audited, and would send private invoices to a third party. COVER's default path is deterministic parsers + reviewed data packs + abstention. An **optional LLM fallback (P4-02/08)** is now implemented for missing invoice/plan fields only: opt-in via `--llm-fallback`, configured with your own OpenAI-compatible endpoint/key, untrusted-data prompt with no tools, strict JSON validation, date/bounds/arithmetic/clause-substring cross-checks, never overwrites deterministic values, caps confidence at 0.55, and always creates a human review item + audit; plan documents stay draft until confirmed. It is an *assistant*, never the source of a deadline or policy rule.
2. **"Which AI model does the app use?"** — **None.** The runtime product has no ML model. It is rules + code + SQLite. So it works offline and the same way every time.
3. **"Which AI model did you use to build this?"** — The coding assistant in this OpenCode workspace ran on the configured Go model (`deepseek-v4.1-flash` via OpenCode Go). That is a **build-time tool choice of the workspace**, not a COVER runtime dependency or product feature. COVER doesn't call any model to produce deadlines. If "model" means the **data model**, see section 3.

### Why no hosted mode earlier? (now implemented self-hosted)
- **Hosted multi-user mode implemented (P4-05):** `cover web --hosted --auth-db cover_auth.db --users-dir cover_users` adds register/login/logout, PBKDF2 password hashing, hashed session tokens with expiry, HttpOnly/SameSite cookies, same-origin POST check, and one isolated SQLite DB per user initialized with the verified pack; optional HTTPS `--tls-cert/--tls-key` or reverse-proxy `--secure-cookies`; admin `cover auth create-user/list-users/delete-user`. Each account's data lives in its own directory: `<users-dir>/<user-id>/cover.db` plus `<users-dir>/<user-id>/documents/`; `cover auth delete-user <email> --delete-db` removes only that account's database/documents directory (not other users' data or backups).
- Storage is **per-user SQLite**, not a shared Postgres cluster; DPDP export/delete is manual per-user directory removal (`auth delete-user --delete-db`) + backup retention; legal/privacy review and production backups/monitoring remain operator responsibility.
- Beta is **operator-assisted** on a local DB: the operator runs COVER on their machine; local UI binds `127.0.0.1`, no network exposure. This keeps the beta honest and zero-ops.
- Multi-device sync (P4-06) is implemented as append-only content-addressed fact bundles (`cover sync export/import`) with idempotent sidecar event log, deterministic deadline recompute for affected orders, override propagation and a single-sender TTL lease; transport is file bundles, not a cloud relay/server.

### How is one user's data kept away from other users? (hosted security)
- **Tenant isolation:** every hosted route opens only the session user's `<users-dir>/<user-id>/cover.db`; that user's `documents/` archive and `policy_submissions/` queue live in the same private directory. Guessing another account's deadline/submission ID returns 404/400; `cover auth delete-user <email> --delete-db` removes only that account's directory, never other users' data. `tests/test_security.py` verifies A/B database/document/submission isolation and cross-user deadline probing denial.
- **Auth/session:** PBKDF2-HMAC-SHA256 600,000 iterations + per-user salt; 32-byte opaque session tokens stored only as SHA-256 hashes with 7-day expiry; login rotates the cookie token; `HttpOnly`, `SameSite=Lax`, `Secure` under TLS/reverse proxy; dummy-hash verification for unknown emails; in-process login/registration throttles; optional `--no-registration`.
- **Web/HTTP:** Jinja autoescape with no JavaScript, strict CSP (`default-src 'none'`, `frame-ancestors 'none'`, `form-action 'self'`), `X-Frame-Options: DENY`, `nosniff`, `no-referrer`, `no-store`, HSTS under TLS, Origin/Referer + `Sec-Fetch-Site` CSRF checks, 1 MB POST cap, 30s socket timeout, generic hosted `500` errors (no exception/path/SQL leakage). Local no-auth mode refuses non-loopback binds unless `--allow-insecure-bind` is explicitly passed for an isolated container.
- **Files/network:** DB/WAL/auth DB/documents/Gmail token/sync files/claim files/ICS/outbox JSONL/policy submissions use owner-only permissions (0600/0700, best effort POSIX; Windows relies on OS account ACLs); archived documents validate hash/extension, use exclusive creation and reject symlinks; remote LLM/serial endpoints must be HTTPS unless loopback and no-redirect HTTP defaults protect bearer tokens.
- **Tests/limits:** `tests/test_security.py` (7 tests) + `tests/test_hosted.py` (4 tests). Remaining production hardening (not yet built/operated): Windows ACL/disk encryption, encrypted backups/restore drills, DPDP export/delete UI, RBAC/MFA/password reset, persistent/distributed rate limits at edge, monitoring and independent security review — see `docs/SECURITY.md`.

### Is it fast, accurate, and an app (not a website)?
- **App, not a website:** run `cover app` (or double-click `COVER.cmd` on Windows) → COVER starts a **loopback-only** (`127.0.0.1`) internal UI server and opens it in a standalone **Edge/Chrome app window** (`--app=`, isolated profile, no tabs/address bar, no extensions/background mode). If Edge/Chrome is absent, `pip install ".[desktop]"` gives a native `pywebview` window; only as a last resort does it open the default browser. `cover web` remains for browser-tab/server use, and `cover web --hosted` is the self-hosted multi-user browser mode.
- **Speed / no lag:** local responses measured ~14-30 ms per page including local HTTP in the audit benchmark; dashboard with 100 orders renders well under the test budget. Optimizations: merchant status/counts use SQL aggregates instead of per-merchant N+1 queries, repeated registry INSERT seed packets are skipped, the per-request WAL checkpoint was removed, coverage summary is computed once per dashboard request, and no external assets/CDNs/JS are loaded. App mode picks a free loopback port if the requested one is busy.
- **No miscalculation:** all money is stored as integer paise/cents; rupee-string parsing now uses `Decimal` (e.g. `19.99 → 1999`, `1,299.50 → 129950`) instead of binary float rounding; calendar terms use exact date arithmetic with month-end/leap-year clamping (`31 Jan + 1 month → 28/29 Feb`); deadlines are deterministic on recomputation and covered by `tests/test_app.py` (exact money/date arithmetic, decimal invoice totals without false `total_mismatch`, 100-order dashboard correctness + deterministic recompute, app window/server tests).

### Why no OCR engine by default / WhatsApp intake / live ISP lookup?
- OCR for paper bills (P4-01) is implemented as a sandboxed adapter with `cover ingest receipt.png` and optional PaddleOCR/Tesseract engines; no engine is installed/live-verified in this repo, and beta can still use PDF/screenshot manual entry. When an engine is installed, OCR output always creates a human review + `ocr_extraction_used` flag; numbers are never trusted directly.
- WhatsApp notification sender (P4-04) is implemented as a Cloud API adapter (`WhatsAppSender`) with fake-HTTP tests; live delivery requires a Meta Business account, Cloud API phone number, access token and 24h customer-service window/approved template. Beta can still use `.ics`/Telegram/operator copy-paste; WhatsApp receipt-intake bot remains future work.
- Browser policy-capture extension (P4-10) is implemented in `extension/` (Manifest V3, local JSON download, no network calls; load unpacked in Chrome/Edge). Serial/IMEI verification (P4-07) has an offline Luhn/format checker + optional configured HTTP lookup adapter (`cover product verify-serial`); live manufacturer ownership lookup needs your provider endpoint/credentials and never invents data.

### Why is the policy monitor not a daemon?
- The single-pass runner (`cover policy watch --watchlist …`) can run from cron, Windows Task Scheduler or GitHub Actions; a built-in daemon with durable DB/retention is P2-12. No silent background process touching remote pages.

### Why the synthetic demo pack is separate from the verified pack?
- `core.yaml` is authored fake data for deterministic tests/demos/eval (e.g. "headphones: 7-day replacement only", a fake `myntra:general` 7-day rule). If it's loaded alongside the verified pack, untagged purchases can fall back to fake rules. So COVER keeps **two packs**:
  - `verified_public.yaml` — cite-backed, snapshot-hashed rules for real use (verified-only DB → uncovered merchants abstain).
  - `core.yaml` — synthetic demo/tests only; never use for real users.
- `cover` docs/templates call this out repeatedly; the tests assert verified tags outrank demo rules.

### Why numeric precedence 95 for verified rules?
- Demo rules use precedence 20/80; verified rules 95 so verified evidence outranks synthetic fallbacks when both packs are loaded. Coverage detection also uses precedence ≥ 95 + wildcard tag to mark a merchant verified (demo pack never counts).

### Why is TTL 30 days?
- Merchant pages change; monthly snapshots/citations are re-checked (or a new version is added). After `verified_on + ttl_days` the rule is stale → abstains to review instead of silently trusting an old page. Re-verify with `python scripts/fetch_policy_evidence.py` (static) + headless-Chrome rendered captures.

---

## 5. Why this style (visual, interaction, documentation)

### Visual language
- **Dark navy sidebar** over a **warm paper-cream canvas** with **teal** as the brand colour — calm, document-like, distinct from generic dashboards; feels like an evidence ledger rather than a shopping app.
- **Teal/green** = verified, resolved, fresh, good.
- **Amber** = warning / needs attention (stale policy, small badge counts).
- **Orange → red gradient** = **waiting** for policy coverage (wait page component, pending merchant cards, sidebar waitlist badge, dashboard waiting banner). It is deliberately loud so a user doesn't think their item is covered when it isn't.
- **Green added** = requested website now verified; green pop-up notifies until dismissed.
- **Violet** = flagged / needs human review (NEEDS_CONFIRMATION, CONFLICT, policy change events).
- **Blue** = informational deadlines (days left), warranty chips.
- **Grey muted** = pending/unresolved/non-returnable.
- Typography: clean system/Inter-style sans, tabular numbers for dates, monospace for IDs, policy keys, rule traces; cards with subtle shadows and clear hierarchy; responsive down to mobile widths.
- No external fonts/images/CDN — works offline.

### Wait page + added pop-up (the orange/red → green component)
- User story: someone shops on an app COVER doesn't cover yet (AJIO, JioMart, Meesho, an unlisted local store; or a Myntra product-page wording not in the 4 verified descriptors; or a Croma defective/wrong case outside the encoded damaged window). Instead of a dead-end "unsupported", they get a **request form**; the request gets its **own page `/requests/<id>`** with a big **orange/red `WAITING FOR POLICY`** component and a pulsing icon.
- The wait page auto-refreshes every 30 seconds; the sidebar waitlist badge and dashboard banner also stay orange/red. `no_policy` items in the review queue link to a prefilled request form (only for unverified merchants).
- When a verified policy for that merchant is imported, the same request flips to `added`: the component becomes **green `ADDED · POLICY VERIFIED`** with the verified rule/tag cards, and an **added-merchant pop-up modal** (`#added-popup`) appears on every page until dismissed (`Got it — dismiss` / `POST /requests/notify/dismiss` / `cover requests-seen`).
- *Why a pop-up rather than silent update?* The user asked to be notified when their requested website gets added; the pop-up + green state closes the loop.
- *Why the loud orange/red instead of a quiet grey?* To make "not covered, don't trust a date here" unmistakable.
- Pending/app requests live in DB (`merchant_requests`) with state `waiting | added`, timestamps `requested_at`, `added_at`, `seen_at`; custom websites are registered as pending merchants with `category: User-requested`.

### Friendly failure pages
- Unknown routes and stale deadline links (e.g. old DB deleted) show a styled page with "Go to dashboard / Review queue / Policy library" instead of a bare 404/broken link.
- Errors don't echo unsafe pages; request pages show a helpful "Coverage request not found".

### CLI style
- Commands read like plain English: `cover purchase add --json order.json`, `cover deadline list`, `cover product set-policy-tag --line-item … --tag …`, `cover merchants`, `cover request-website AJIO`, `cover requests`, `cover requests-seen`, `cover tags`.
- Every list command has `--json` for scripts; human output is compact with clear counts/summaries; copy-pasteable examples use **cmd.exe-safe syntax** (`cd /d P:\projects\cover`, no `<placeholder>` angle brackets in examples).
- No interactive hidden prompts; explicit flags; exit codes for CI (`policy validate`).

### Documentation style
- **Evidence-first and dated**: every status has a date, test count, snapshot hash/citation and an explicit "what is NOT true yet" section.
- **Append-only logs** (`docs/COMPLETED.md`), living status (`STATUS.md`), open work (`docs/TODO.md`), roadmap/design Q&A (`docs/DESIGN_QA.md`, `docs/ROADMAP.md`), policy provenance (`docs/POLICY_VERIFICATION.md`), market brief (`docs/MARKET_TELUGU.md`), beta kit (`docs/BETA_TELUGU_LAUNCH.md`).
- Honest labels: "synthetic demo data", "evidence captured, not encoded", "proposed only", "fake-tested only".
- Bilingual beta page/kit (Telugu + English); the app UI itself is English today — stated honestly as future work.

---

## 6. Why these product and strategy choices

**Why start with Telangana & Andhra Pradesh?**
- User's community; desk research in `docs/MARKET_TELUGU.md` (sources cited) shows what is bought most online: smartphones (38–40% festive GMV), electronics/accessories (Amazon Bazaar 4× YoY; mobile covers top), fashion — sarees, kurtis, fashion jewellery, watches (women's fashion 6×, men's watches 12×), home & kitchen (8×), appliances (AP 1-in-4 households >₹20k festive spend, renovation 31%, phones/electronics 27%), quick-commerce groceries; least online: furniture (~0.18%), medical equipment (~0.32%), recreational goods (~0.52%), fresh vegetables mostly offline, high-value jewellery offline. So beta targets the first list.
- Platform list prioritised: Amazon.in, Flipkart, BigBasket, Blinkit (Tier-1), then Myntra, AJIO, Meesho, Nykaa, Tira, Purplle, Tata Cliq, JioMart, Zepto, Swiggy Instamart, Flipkart Minutes, Croma, Reliance Digital, Vijay Sales, Bajaj Electronics, Pai International, DMart Ready, Snapdeal, Decathlon, IKEA, Apple Store, Samsung Shop, brand stores (Tier-2). All 27 are seeded in the merchant registry; **12 verified / 15 pending**.

**Why operator-assisted beta instead of self-serve launch?**
- The Phase 4 code exists (hosted auth/per-user SQLite/TLS, OCR adapter, WhatsApp notification adapter, sync, and other adapters), but production self-serve still lacks real-user validation, live external credentials/engines, production hosting/backups/monitoring and a DPDP consent/export/delete UI; there is still no WhatsApp receipt-intake bot and no OCR engine installed by default. Concierge beta via WhatsApp/Telegram lets 5–8 real users test the core value now: send invoice/screenshot → operator sets tag → reminders → feedback.
- Honestly stated in `docs/BETA_TELUGU_LAUNCH.md`.

**Why a waitlist + request pages?**
- User asked: add all Tier-2 apps; if we don't have policy for a website, give the requesting user a separate page to wait until the website is added, notify via pop-up when added, and show an orange/red component in the meantime. Implemented as schema v4 registry + requests + wait pages + pop-up. Uncovered purchases stay `no_policy`; nothing is guessed.

**Why invented-later / phase-gated items (Phase 4) rather than pretending?**
- Honesty and budget: the OpenCode Go monthly allowance was 62% used with reset **Jan 1, 2027** (credits $0.00, auto-recharge off); Phase 4 work was initially deferred until reset/top-up, then on **2026-12-31** the user explicitly asked to complete Phase 4, so all P4-01..P4-11 code items were implemented and tested incrementally with docs updated each step. External credentials/engines, shared Postgres scale adapter and real-world launch gates remain open.

---

## 7. What is real vs synthetic vs proposed (trust table)

| Thing | Status | Evidence / boundary |
|---|---|---|
| Verified public policy pack | **Real snapshots, citations, hashes** (fetched/captured 2026-12-30/31, TTL 30d, 22 archived snapshots) | `fixtures/policy_pack/verified_public.yaml` — 34 rules (27 tags + 7 merchant-wide), 12 verified merchants; `fixtures/policy_snapshots/verified/`; `verification/snapshots/` + `manifest.json`; `docs/POLICY_VERIFICATION.md` |
| Pending merchant policy requests | **Workflow real; rules not verified yet** | 15 pending apps in `/merchants` (orange/red) → `/requests/<id>` → pop-up on add; no deadlines guessed |
| Demo policy pack `core.yaml` | **Synthetic fake data** (7 rules across amazon_in/flipkart/myntra) | Used only for deterministic tests/demos/eval; do not import into a real DB |
| Evaluation corpus / emails / screenshots | **Synthetic** (8 docs; `reports/eval_report.md`) | Gates correctly report `insufficient_sample`; no accuracy claim from synthetic data |
| Tests / demos | **Real passing tests** — 211 tests, 5 demos | `python -m pytest -q`; `cover demo all` |
| Real customer receipts / holdout | **None yet** | User has no receipts; pilot/holdout kit in `docs/BETA_PLAN.md`; deferred |
| Real-user pilot / saved money / claim impact | **Unmeasured** | No claims of improvement; Q29 hypothesis untested |
| SMTP / Telegram / IMAP live sends | **All three live-verified 2026-12-31**: Telegram reminder delivered; SMTP send ledger shows T-3/T-1 `sent`; IMAP fetch authenticated and fetched 5 emails (non-invoice → `needs_review`). Gmail API OAuth code exists but live OAuth consent not exercised; WhatsApp Cloud API sender adapter built/fake-tested but not live-verified; bounce handling not exercised | `SmtpSender`, `TelegramSender`, `ingest_imap`; live smoke done; `WhatsAppSender` live needs Meta credentials |
| Hosted mode / sync / Phase 4 adapters | **All Phase 4 code items implemented 2026-12-31**: hosted multi-user auth/sessions/per-user SQLite/TLS, file-bundle multi-device sync, WhatsApp Cloud API sender, serial/IMEI validation + HTTP lookup, Docker PDF sandbox, community policy portal, browser capture extension, optional validated LLM fallback, sandboxed OCR adapter, Gmail API OAuth ingest | Live external credentials/engines (Meta, Google OAuth, LLM provider, OCR engine, serial provider) and shared Postgres adapter remain external/future |
| Docker image / PyPI | **Docker done** (image `cover:v0.1.0`, container `intelligent_shaw` web HTTP 200, CLI tags/validate verified 2026-12-31); **PyPI not done** (optional) | Sdist/wheel built, fresh-venv smoke passed |

---

## 8. Question bank — "If someone asks X, say Y"

### About the project
- **"What is COVER in one line?"** → "A local-first tool that tracks online-shopping return/replacement/warranty deadlines from real merchant policies with citations, reminds you before they close, and never guesses when a policy isn't verified."
- **"Is it a shopping app / coupon site?"** → No. It's a tracking and evidence tool for things you already bought; it doesn't sell products.
- **"Why would anyone need this? The app already shows return days."** → Apps show a product-page window and often change it; people forget deadlines, mix up 7 vs 10 vs 30 days, and lose receipts. COVER records it with proof and reminds you; and it tracks warranties/plans across invoices.
- **"Who is it for?"** → First: Telugu-community beta users in Telangana/Andhra Pradesh (operator-assisted); tech-savvy users can self-host via CLI/local web.
- **"Is it launched publicly?"** → Not yet. Beta kit is ready (`docs/BETA_TELUGU_LAUNCH.md`); beta still needs the operator to share the invite and onboard 5–8 users.
- **"What does it cost?"** → No pricing/business model implemented; this is a local reference implementation.
- **"What's the expansion of COVER?"** → Coverage Obligations, Versioned Evidence & Reminders.
- **"What is it not?"** → Not a merchant/insurer; not legal advice; not a claim guarantee; not an OTP/password collector.

### About evidence and honesty
- **"How do you know the policies are correct?"** → Every verified rule quotes a verbatim sentence from the merchant's public page, with the archived snapshot HTML, source URL, SHA-256 and `verified_on` date; `cover policy validate` checks snapshots/hashes; TTL is 30 days. If a page changes or goes stale, the rule abstains.
- **"What if a merchant's policy changes tomorrow?"** → The rule is pinned to the purchase (policy at order date stays), the semantic monitor can detect page changes for review, and after TTL the rule goes `policy_stale` and abstains until re-verified.
- **"Did you guess any policy?"** → No verified rule is guessed. Pages without an explicit rule/anchor (Croma's policy-page 7-day table start event, JioMart category matrix — rendered snapshot captured but anchor/category mapping pending — AJIO/Meesho/Nykaa blocked pages) are documented as pending and not encoded. Only verbatim observed rules are encoded (e.g. Croma product-page "7 Days Brand Replacement" and Amazon's non-returnable quote).
- **"Why does Myntra have 5 tags?"** → Myntra's product page sets the return/exchange period; we sampled live rendered product pages across 20+ categories and encoded only the observed descriptors: "Easy 7 days returns and exchanges" (`myntra_return_7`), "Easy 7 days exchanges" exchange-only (`myntra_exchange_7`), "Easy 14 days returns and exchanges" (`myntra_return_14`), "Easy 14 days exchanges" exchange-only (`myntra_exchange_14`), and "Easy 30 days returns and exchanges" (`myntra_return_30`, watch straps). Any other product-page wording stays untagged and abstains (`no_policy`); product pages don't state a start event, so delivery-date anchoring is documented as an assumption.
- **"Why does Croma have a 48-hour rule and a 7-day tag?"** → The official page explicitly says damaged products must raise a replacement request within 48 hours of order delivery; that clause is encoded as `croma:general_damaged_replacement_2d` (2 days from delivery, merchant-wide). Separately, a live Croma product page showed "7 Days Brand Replacement", encoded as the product-page tag `croma_brand_replacement_7` (7 days replacement-only; delivery-date anchor documented as an assumption). The policy page's 7-day table for defective/wrong still lacks a stated start event and stays unencoded; untagged Croma items fall back to the 48h rule flagged `NEEDS_CONFIRMATION`.
- **"What does NON_RETURNABLE mean?"** → The merchant's policy explicitly says there is no return window after delivery (e.g. Vijay Sales), or the product detail page marks the item non-returnable (e.g. Amazon `amazon_non_returnable`; Flipkart product page says "No returns" → `flipkart_no_returns`). COVER records this as a versioned outcome with no due date, no reminder, and no fake 0-day deadline; the citation is attached. Damaged/defective remedy paths are documented caveats, not asserted by these generic tags.
- **"What does NEEDS_CONFIRMATION mean?"** → A conservative deadline was computed from a general rule but a fact is missing or estimated (missing delivery/invoice date, missing category/tag/fulfilment/seller), so a human should verify it. Example: untagged Croma items fall back to the 48h damaged rule flagged because a product-page tag rule exists.
- **"What is `no_policy`?"** → The merchant or product-page tag isn't covered by the loaded verified pack; no deadline is created, a review item waits, and the review card points to a request page.
- **"Why orange/red on some apps?"** → Orange/red means "waiting for verified policy coverage"; the app isn't covered yet, its wait page stays orange/red until coverage is added, then turns green and shows a pop-up.
- **"Why do you say 'synthetic' for the demo pack?"** → `core.yaml` is authored fake test data (fixed demo rules). Real use must load `verified_public.yaml` only; mixing lets fake fallbacks produce dates.

### About accuracy / evaluation
- **"How accurate is it?"** → No real-world accuracy number is claimed yet. The synthetic eval corpus (8 docs) reports 4 auto-correct, 4 correctly flagged, 0 silent wrong, but the gates correctly say `insufficient_sample`; real accuracy needs a consented real invoice corpus (≥300 per segment for auto-accept gates, even 20–50 gives directional data).
- **"Why not claim 99% accuracy?"** → Because the data is synthetic and small; honesty gates are built into the eval harness. Real holdout is P2-11.
- **"What does `insufficient_sample` mean?"** → The harness refuses to mark calibration as usable for auto-accept when sample size/accuracy/silent-error criteria are unmet.
- **"Does it guarantee my claim will be approved?"** → No. The packet is an evidence aid (invoice + clause + policy snapshot + manifest + draft email); claim-approval impact is an unmeasured hypothesis (P3-09). Refused claims get an appeal draft citing the clause and escalation channels, informational only.
- **"What happens if the product arrives damaged?"** → Eligibility logic checks entitlements (seller/manufacturer/extended/ADP) and recommends claim order; verified merchant rules such as Pai/Reliance/Bajaj/Croma damaged windows may also apply depending on the merchant.

### About tech / architecture
- **"Why Python?"** → PDF (PyMuPDF), HTML (BeautifulSoup), CLI, web, tests in one small stack; no build step; easy to run on Windows.
- **"Why SQLite instead of Postgres?"** → Local-first, single user, one file, zero ops, offline. For hosted multi-user mode (P4-05) we use auth + one isolated SQLite DB per user rather than a shared Postgres cluster; a Postgres adapter behind the repository layer remains future scale work.
- **"Why no FastAPI / React / Tailwind?"** → Local server-rendered Jinja2 + stdlib `http.server` is enough for a dashboard/review UI; no JS build, no CDN, works offline, easy to test via real HTTP. `cover app` wraps it in a standalone Edge/Chrome app window (no tabs/address bar), so it behaves like a desktop app while keeping the zero-extra-dependency stack; hosted mode keeps the same stack and adds auth/sessions/per-user isolation. FastAPI/React remain unnecessary.
- **"Is COVER a website?"** → No. The default app experience is `cover app` / `COVER.cmd`: a standalone desktop-style window backed by an internal loopback-only server (with optional native pywebview). Browser mode exists for convenience, and hosted mode is for self-hosted multi-user accounts; there is no public COVER website/service.
- **"Why Click instead of Typer?"** → Already present, fewer dependencies; ~45 commands with `--json` and CliRunner tests.
- **"Why no ORM/Alembic?"** → Thin `Store` + explicit numbered migrations (v1→v6); small schema, transparent, inspectable; SQL kept isolated for a future Postgres adapter.
- **"Why no LLM in the app?"** → Default runtime is deterministic/offline: no key, no per-request cost, full auditability. An **optional LLM fallback** (`--llm-fallback`) now exists behind strict JSON validation, untrusted-data prompt/no tools, deterministic cross-checks, confidence cap and mandatory human review; it never sets policy or deadlines and needs your own endpoint/key (`COVER_LLM_API_URL`/`COVER_LLM_MODEL`). Without configuration COVER makes no LLM calls.
- **"Which AI model built it?"** → The coding assistant in this OpenCode workspace (DeepSeek V4.1 Flash via OpenCode Go); build-time tool only, not a COVER runtime dependency.
- **"How do you stop malicious PDFs?"** → Size/type/active-content pre-scan (`/JavaScript`, `/OpenAction`, `/EmbeddedFile`, …) then extraction in an isolated subprocess with timeout, page cap, stripped env (local default), or **Docker locked-down worker** with `COVER_SANDBOX_MODE=docker` (`--network none --read-only --cap-drop ALL --security-opt no-new-privileges`, resource limits, read-only input mount) — live-tested on `cover:v0.1.0`. Not a full VM/seccomp multi-tenant sandbox beyond Docker defaults.
- **"How do parsers work without AI?"** → Deterministic regex/label parsing with evidence snippets and confidences; unknown layouts become `no_line_items_extracted` review items; invoice arithmetic is cross-checked against total.
- **"Why are deadlines immutable?"** → Audit/provenance; every change appends a version with `supersedes_id` and audit events; corrections are bitemporal; current = SQL view.
- **"Why precedence 95 for verified rules?"** → Outranks synthetic demo rules (20/80) when both packs exist; also the marker for coverage counting (tagged rule or precedence-95 merchant-wide).
- **"Why merchant-wide rules instead of tags for some merchants?"** → Their official page states a merchant-level policy (Pai, Reliance, Bajaj, DMart, Vijay, Croma damaged); inventing tags would be dishonest. Where a product page also states a descriptor (Croma "7 Days Brand Replacement"), that product-page tag takes precedence by specificity.
- **"Why invoice_date?"** → DMart Ready's rule is "7 days from the date of the invoice"; schema v5 stores/extracts invoice date; missing invoice date substitutes order date but flags `NEEDS_CONFIRMATION`.
- **"Why is there a fulfilment dimension?"** → Amazon/Flipkart replacement eligibility can depend on who fulfils the order (Fulfilled by Amazon / Seller Fulfilled / Flipkart Assured) or seller-provided schemes. Schema v6 adds `fulfilment` to policy versions and line items, detects explicit labels, and lets rules target it; no verified rule uses it yet because no encoded rule asserts a different window by fulfilment with a verbatim quote. Missing fulfilment with a more specific rule present flags `NEEDS_CONFIRMATION` (`fulfilment_unknown`). Same-seller/exact-item/stock conditions remain documented caveats.
- **"Why fallbacks don't just use delivery date?"** → Delivery date is not the invoice date; if the policy says invoice date, using delivery would be a wrong rule. The fallback is flagged and conservative.
- **"Why is the waitlist page refreshing every 30s?"** → So it flips to green automatically when the operator imports the verified policy; no manual reload needed.
- **"Why does the pop-up appear on every page?"** → A user may be anywhere in the app when coverage is added; the modal guarantees they see it once until dismissed.
- **"Why is there no auth on the web UI?"** → Local mode still binds `127.0.0.1` with no auth by design and now refuses non-loopback binds unless `--allow-insecure-bind` is passed for container use. For network/hosted use, run `cover web --hosted` (P4-05): register/login/logout, PBKDF2-SHA256 600k passwords, hashed sessions, per-user isolated DB/documents/submissions, same-origin CSRF checks, throttles, security headers, optional TLS; never expose local mode publicly.
- **"Can another hosted user read my invoices or approvals?"** → No by design: sessions map to one user ID, every route opens only that user's DB, and documents/policy submissions are stored under that user's private directory; cross-user IDs return 404/400 and are covered by `tests/test_security.py`. Auth/session and HTTP hardening are described above; production deployment still needs TLS, backups/restore, DPDP export/delete UI, RBAC/MFA and independent security review.
- **"Are live channels tested?"** → No real credentials are committed in the repo; adapters are also tested with injected fakes. **SMTP, Telegram and IMAP were live-verified on 2026-12-31**: Telegram delivery, SMTP send ledger (T-3/T-1 sent), IMAP auth/fetch. Gmail API OAuth/ingest code and WhatsApp Cloud API sender code are implemented with fake-HTTP tests; live Gmail OAuth consent and live WhatsApp sends need user Google Cloud/Meta credentials. Bounce handling and a WhatsApp receipt-intake bot remain unbuilt.
- **"Why no Docker earlier?"** → Docker daemon wasn't running on the original build machine; it is now built and smoke-verified (`cover:v0.1.0`, container `intelligent_shaw`, web HTTP 200, tags/validate pass inside), alongside wheel/sdist + fresh-venv smoke. Only optional PyPI publish remains (P3-10).
- **"Why no OCR for paper bills?"** → OCR is now implemented as a sandboxed adapter (`cover ingest receipt.png`; optional PaddleOCR or Tesseract/pytesseract extras) that validates images, runs an isolated worker with timeout/stripped env, feeds OCR text through deterministic parsers, and always adds an `ocr_extraction_used` review. No OCR engine is installed in this repo by default; install `.[ocr]` + Tesseract or `.[ocr-paddle]` to use it. PDF/email/manual JSON remain the default tested path.
- **"Why no WhatsApp bot?"** → Notification sending is now implemented as a WhatsApp Cloud API adapter (`WhatsAppSender`, fake-tested; CLI `--whatsapp-token-env ...`); live sending needs Meta Business/Cloud API credentials, an approved phone number and 24h/template rules. A WhatsApp receipt-intake bot (users sending invoices to COVER) is still not built.
- **"Why is the monitor a runner, not a service?"** → Cron/Task Scheduler/GitHub Actions call `cover policy watch`; the real verified watchlist (`watchlist.verified.yaml`, 22 static rules in citation mode) + scheduled workflow with durable cached DB/snapshots exist, but there is no always-on daemon and rendered/JS pages still need manual periodic capture.
- **"Why can't I return at a store?"** → Policies can differ online vs offline; COVER encodes only the online/merchant pages it verified (e.g. DMart says app/website returns not at stores). Not a general legal rule.
- **"Why does the app show a deadline in the past?"** → COVER computes from the policy and shows overdue chips so you know the window closed; you can override with a user-confirmed date if the merchant extends.

### Hard / skeptical ones
- **"This is just a wrapper around an LLM, isn't it?"** → No — the runtime doesn't use an LLM at all. Deadlines come from versioned rules with citations and snapshot hashes; extraction is deterministic code; abstention is explicit.
- **"Why not just scrape all 20 apps?"** → Several pages block automated fetch (403/JS/SSL) and some policies are product-page driven/category matrices with no anchor; we captured what was legitimately reachable (citations + snapshots), encoded only what the page actually states, and put the rest in a waitlist with request pages. We don't bypass access controls or invent rules.
- **"Why only 12 verified merchants out of 27?"** → Verified = real citations + hashes + explicit rules; the rest stay orange/red pending with request→wait→pop-up. Adding a verified rule requires evidence, not optimism.
- **"How do I know a snapshot really existed?"** → Each policy row stores `snapshot_sha256` computed from the archived HTML file at import; `cover policy validate` recomputes; `verification/snapshots/manifest.json` lists fetch time, HTTP status, bytes and hashes; `docs/POLICY_VERIFICATION.md` quotes the exact sentences.
- **"Why should I trust TTL 30 days?"** → You shouldn't trust beyond it silently — that's the point: after 30 days the rule is `STALE` and abstains until re-verified; re-run the fetch script.
- **"What if your parser assigns the wrong product category?"** → It flags `category_unknown` or review items; remembered corrections (`cover product correct`) fix the line item and future same-SKU/merchant purchases, recomputing deadlines with history preserved.
- **"What if two documents disagree?"** → Delivery conflicts use earliest + flag; order/invoice date conflict raises review; duplicate invoices flagged; nothing overwritten.
- **"Why an earliest date on conflict?"** → Being reminded a bit early is safer than missing the window; the review flag tells a human to confirm.
- **"Why are old deadline versions kept?"** → Audit: you can see what was believed at each point, which policy version was used, and what reminders were sent before a correction.
- **"Why not cloud sync across devices?"** → Multi-device sync is implemented as local append-only file bundles (`cover sync export/import`) with deterministic recompute, idempotent event log and single-sender lease; no cloud relay/server is built, so you transfer the bundle file yourself. Local-first stays the default.
- **"What's the biggest risk?"** → Merchant policies changing / checkout terms differing from help pages; mitigated by snapshots, TTL, stale-abstain, per-purchase pinning, citations on every deadline, and reviews.
- **"What's unproven today?"** → Real accuracy on real receipts, real-user saved money, claim approval improvement, live WhatsApp/Gmail OAuth/LLM/OCR/serial-provider integrations, and production hosted usability. All listed as open items in `docs/TODO.md`.

### 60-second spoken pitch (memorise this)
> "COVER is a local-first tracker for online-shopping return, replacement and warranty deadlines. You send an invoice or order email; it extracts the order and dates, looks up the merchant's real policy — which we store as versioned evidence with a snapshot and a verbatim citation — and produces a deadline with its full rule trace, reminders, and a claim evidence packet if something fails. Its core rule is: never guess. If the merchant or product-page policy isn't verified, it abstains, puts the item in a review queue, and lets you request coverage on a waitlist page that stays orange/red until the policy is added. It works on a local SQLite database with a CLI and web UI; the verified pack today covers 12 merchants with 34 cited rules (27 product-page tags incl. Myntra descriptors, Amazon non-returnable, Flipkart no-returns and Croma 7-day brand replacement, plus 7 merchant-wide rules including Croma damaged-product 48h and Nykaa 15-day return/exchange), and the schema supports invoice-date and seller/fulfilment dimensions. Real receipts, real-user pilot and live notification integrations are the next steps."

### 10-second answer
> "COVER watches your return and warranty deadlines using cited merchant policies, reminds you before they close, and never guesses when a policy isn't verified."

---

## 9. Glossary (plain terms)

- **Policy version** — one immutable rule record (e.g. *Amazon 7 days replacement*) with its citation, source URL, archived snapshot hash, verified date and TTL.
- **Product policy tag** — the short label shown on a product page (e.g. `7 days Replacement only` → `amazon_replacement_7`); Amazon/Flipkart say the product page's policy prevails.
- **Merchant-wide rule** — a rule from the merchant's official page that applies to everything at that merchant without a tag (e.g. Reliance Digital 5 days).
- **Precedence** — numeric priority; 95 for verified public rules, 20/80 for synthetic demo rules.
- **Deadline version** — immutable computed result (kind, due date, status, policy used, rule trace). Current deadline = newest version for that line item and kind.
- **Rule trace** — JSON showing facts, candidate policies, anchor decision, formula, status reason, citation, snapshot hash.
- **Abstention** — deliberately *not* producing a date because evidence is missing/unknown/stale/conflicting; goes to the review queue.
- **`RESOLVED`** — verified policy matched and anchored to a real date.
- **`NEEDS_CONFIRMATION`** — computed conservatively but facts/dates are estimated or a more specific rule exists; verify.
- **`CONFLICT`** — two equally specific rules disagree; earliest date shown conservatively.
- **`UNRESOLVED`** — no applicable policy (`no_policy`) or stale (`policy_stale`); no deadline.
- **`USER_CONFIRMED`** — a human override with a reason/evidence appended as a new version (no policy citation claimed).
- **`NON_RETURNABLE`** — policy explicitly states no return window after delivery; due date null, no reminder.
- **`rule_trace` / `basis`** — provenance fields making every deadline explainable.
- **Waitlist request** — a user request for a missing website/app (`waiting` orange/red → `added` green + pop-up).
- **Tier-1 / Tier-2** — verified-first platforms (Amazon.in, Flipkart, BigBasket, Blinkit) and the wider set of apps Telugu shoppers use; all seeded in the registry.
- **Synthetic demo pack** — `core.yaml`, fake rules for tests only.
- **Verified pack** — `verified_public.yaml`, cite-backed real rules (TTL 30 days).
- **Holdout corpus** — real, consented, anonymised invoices kept aside for honest accuracy measurement (not collected yet).
