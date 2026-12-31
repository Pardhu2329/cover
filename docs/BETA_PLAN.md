# Beta launch plan, pilot/holdout kit, and deferred Phase 4 queue

**Whole-project completion & deployment:** see [`docs/DEPLOYMENT.md`](DEPLOYMENT.md) (gates A–E, ordered stages, operator-assisted beta / self-host / hosted production deployment, CI/CD & rollback).
**Status agreed 2026-12-30, updated 2026-12-31:** the reference implementation (`v0.1.0`, 197 tests) is code-complete for a beta. No real receipts/holdout corpus are available yet, and the user will suggest the app to real users after a beta/full launch. Phase 4 work is deferred until the Go monthly allowance resets (**Jan 1, 2027**) or a top-up adds credits (current credits: $0.00, auto-recharge off).

## What "beta" still needs (in order)

1. **Verified public policy pack + `product_policy_tag` + fulfilment dimensions** — **done for Tier-1 + eight Tier-2 merchants**: Amazon.in (6 tags incl. explicit `amazon_non_returnable`), Flipkart (9 tags incl. explicit `flipkart_no_returns` "No returns"), BigBasket (2), Blinkit (4 complaint-window tags), **Myntra (5 observed product-page descriptors: 7/14/30-day returns+exchanges and 7/14-day exchange-only)**, **Croma (1 product-page tag `croma_brand_replacement_7` "7 Days Brand Replacement")** = **27 tags** + **Pai International** (4-day damaged/DOA before installation), **Reliance Digital** (5-day damaged/defective/DOA/wrong), **Bajaj Electronics** (7-day defective/damaged/DOA/wrong replacement), **DMart Ready** (7 days from invoice date, refund only), **Vijay Sales** (explicit non-returnable), **Croma** (48-hour damaged-product replacement request, 2 days from delivery — merchant-wide), **Nykaa** (15-day return/exchange from delivery for eligible Indian orders; caveats) = **7 merchant-wide rules** = **34 rules** (`fixtures/policy_pack/verified_public.yaml`, migration v3, `cover tags` chooser, `cover product set-policy-tag`; see `docs/POLICY_VERIFICATION.md`). Loaded verified pack → **12 verified / 15 pending**. Invoice-date anchor (`start_anchor: invoice_date`, schema v5 `orders.invoice_date`), explicit non-returnable outcome (`return_type: none` → `NON_RETURNABLE`, no deadline/reminder) and **schema v6 seller/fulfilment dimension** (`fulfilment` on line items/policies, parser labels, `cover product set-fulfilment`; no verified rule uses it yet) are implemented. Real verified watchlist (`watchlist.verified.yaml`, 22 static rules) + scheduled workflow with durable state added. Pending: additional Myntra descriptors not observed, JioMart (rendered snapshot captured; needs anchor/category/tag mapping), Ajio, Meesho, Tira/Purplle, Zepto/Instamart/Flipkart Minutes, Tata Cliq, brand stores, expiry refresh of 30-day TTL snapshots (earliest after 2027-01-29). Keep the synthetic demo pack labelled synthetic.
   **Tier-2 directory + waitlist pages + added pop-up (done, schema v4):** all 23 Tier-2 apps are in the merchant registry (`cover merchants`, `/merchants`); pending apps show orange/red `POLICY PENDING`; requesting any pending/unlisted website creates a wait page `/requests/<id>` whose component stays orange/red (auto-refresh 30s) until verified coverage is imported, then turns green and shows a dismissible pop-up on every page. CLI `cover request-website NAME`, `cover requests`, `cover requests-seen`.
   **Telugu community launch kit:** `docs/BETA_TELUGU_LAUNCH.md` (bilingual invite, operator onboarding, tag cheat-sheet, feedback form, 2-week plan) + `docs/beta/index.html` (shareable page) + `docs/MARKET_TELUGU.md` (most/least bought categories + platform matrix).
2. **Product-page tag capture UX** — user enters/selects the product-page policy tag (e.g. "7 days replacement", "10 days returnable", Myntra "Easy 7 days returns and exchanges") or stores a product-page screenshot; resolver prefers it over category rules and abstains when missing. `cover tags --merchant myntra` lists the 5 verified Myntra descriptor tags; other descriptors stay untagged → abstain until verified. Merchants with verified merchant-wide rules (Pai International, Reliance Digital, Bajaj Electronics, DMart Ready, Vijay Sales, Croma damaged, Nykaa return 15d) need no tag (Croma also has a verified product-page 7-day tag that outranks its 48h wildcard); remaining Tier-2 apps wait in `/merchants` → `/requests/<id>` until verified policy coverage is added (pop-up on addition). Optional `fulfilment` fact on Amazon/Flipkart orders can be set via purchase JSON or `cover product set-fulfilment`.
3. **Pilot/holdout kit** — consent text, anonymisation checklist, labelled manifest schema, evaluation runbook (below).
4. **Beta packaging** — `v0.2.0-beta` version, changelog, install instructions, Docker build smoke (**done 2026-12-31**: `cover:v0.1.0`, container `intelligent_shaw`), optional private PyPI/wheel distribution.
5. **Privacy note** — local-first DB + `documents/` archive; no telemetry; how to export/delete; no auth on local web UI.

## Holdout corpus kit (for when real receipts exist)

Target: consented, anonymised invoices kept **out of parser tuning**; gate minimums are ≥ 300 per field segment / ≥ 200 for policy resolution, but even 20–50 gives honest directional numbers.

- **Consent:** explicit opt-in from the receipt owner; purpose limited to accuracy evaluation; right to withdraw/delete; do not donate third-party personal data.
- **Anonymise:** remove/black out name, address, phone, email, last-4 card, GSTIN, order-tracking links, QR codes; keep merchant, dates, amounts, line item names, SKUs, invoice/order IDs if needed (pseudonymise IDs consistently).
- **Layout:** `fixtures/eval_corpus/docs/<file>` + `fixtures/eval_corpus/manifest.json` entries with `file`, `expected.outcome` (`auto`/`flagged`), fields (`merchant`, `order_id`, `ordered_at`, `delivered_at`, `total_cents`, `line_items[...]`), optional `deadlines` expectations.
- **Run:** `cover eval --corpus path/to/holdout --out reports/holdout --as-of YYYY-MM-DD`; publish the generated report and calibration artifact (`usable_for_auto_accept` only flips true at n ≥ 300, 0 silent errors, ≥ 99% observed accuracy).
- **Pilot metrics:** confirmed saves vs self-reported prevented misses (never merged), missed-deadline incidents, review-queue rate, user overrides and reasons, time saved.

## Deferred Phase 4 queue (start after Go reset / top-up)

Pick in this order unless a job target says otherwise:

1. **P2-13 residual** — remaining Tier-2 policies (additional Myntra product-page descriptors, JioMart anchor/category/tag mapping from rendered snapshot, Ajio, Meesho, Tira/Purplle, Zepto, Instamart, Flipkart Minutes, Tata Cliq product-page vocabulary, brand stores), fulfilment-specific rule values only if a verbatim quote supports them, refresh verified snapshots before 30-day TTL (including browser-rendered Pai, Reliance Digital, DMart Ready, Croma and Myntra product-page snapshots).
2. **LLM fallback extraction** behind a strict JSON schema with prompt-injection defenses and deterministic cross-checks (P4-02).
3. **OCR for paper bills** in the sandboxed worker (P4-01).
4. **Live channel smoke tests** — SMTP, Telegram (already adapter-tested), IMAP with a real app password (P3-12, P4-03, P4-04).
5. **Hosted mode skeleton** — auth + Postgres adapter behind the repository layer (P4-05) if beta users need multi-device/web access.
6. **Remaining external/live items**: WhatsApp receipt-intake bot + live Meta credentials, serial provider live credentials, OCR engine install, live LLM/Gmail OAuth credentials, shared Postgres scale adapter (P4-06 file-bundle sync, P4-10 capture extension, P4-11 Docker sandbox, P4-05 hosted auth/per-user SQLite/TLS, P4-01/02/03/04/07/08/09/10/11 code implemented 2026-12-31).

## Billing guardrails for the next session

- Go plan: 5-hour / weekly / monthly windows with resets; `Credits $0.00` is the pay-as-you-go wallet, separate from Go allowance.
- Keep work within Go allowance; when a window runs out, either wait for the reset (monthly renews Jan 1, 2027) or add credits + enable "Use balance"/auto-recharge.
- Prefer small, scoped prompts for Phase 4 features and commit after each verified step so an allowance cut-off never loses work.
