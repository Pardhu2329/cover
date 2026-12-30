# COVER — TODO (open work)

> Finished work is logged in `COMPLETED.md` (append-only, with evidence). Status matrix: `STATUS.md`. Build order and exit gates: `ROADMAP.md`.
> **Last updated:** 2026-12-30 — reference implementation `v0.1.0` + hardening + UI redesign + roadmap pushes (attachment archive, arithmetic cross-check, ICS export, SMTP + Telegram adapters, `.mbox` + IMAP ingestion, auto-supersede of provisional deadlines, policy watchlist runner + scheduled workflow scaffold, two-worker race test, product catalogue + remembered corrections, automatic plan entitlements, plan T&C draft parser + confirm workflow, policy-pack validator + contribution guide, calibration artifact export, bundled self-contained wheel + sdist, redesigned web UI with screenshots + demo GIF, friendly 404 page, `cover demo plan`, `product_policy_tag` dimension + verified public pack v1 **22 rules = 19 tags across Amazon.in/Flipkart/BigBasket/Blinkit + 3 merchant-wide rules (Pai International, Reliance Digital, Bajaj Electronics)**, `cover tags` chooser, Telugu market brief + Telugu beta launch kit + shareable beta page, schema v4 **Tier-2 merchant directory (27 apps) + waitlist request pages (`/merchants`, `/requests/<id>`) with orange/red waiting component, green added state and added-merchant pop-up** + CLI `merchants/request-website/requests/requests-seen`, refreshed live/browser-rendered evidence/snapshots); **148 tests pass**; all demos pass. Remaining items below are the honest gaps between this reference implementation and a production, evidence-backed product.

**Next up for beta (in order):** P3-14 run the Telugu community beta per `docs/BETA_TELUGU_LAUNCH.md` (operator-assisted, 5–8 users first; pending Tier-2 apps now have request→wait-page→pop-up flow) → P2-13 residual Tier-2 platform policies (Myntra, Ajio, Meesho, Nykaa, JioMart, Zepto/Instamart/Flipkart Minutes, Croma, Vijay Sales — product-page tags or missing anchor/category matrix; see `docs/MARKET_TELUGU.md` and `docs/POLICY_VERIFICATION.md`) → P2-11 holdout corpus from beta receipts → P2-12 deployed watcher → hosted mode/auth (P4-05) + WhatsApp/OCR intake (P4-04/P4-01) for self-serve launch → live SMTP/Telegram/IMAP smoke tests → P2-14.

---

## Phase 2 residuals — evidence & operations

- [ ] **P2-11** Collect a consented, anonymised **real invoice holdout corpus** (no tuning on it) of adequate size (gate minimums: ≥ 300 per field segment; ≥ 200 for policy resolution), re-run `cover eval`, publish results. Until then, every auto-accept gate correctly reports `insufficient_sample` and claims remain unproven.
- [ ] **P2-12** Deploy and schedule the policy watchlist runner against real verified URLs with persistent DB on durable storage and a snapshot retention policy. *(Single-pass runner `cover policy watch` and a scheduled GitHub Actions scaffold `.github/workflows/policy-watch.yml` exist; the workflow currently uses the demo watchlist and recreates the DB per run, and there is no built-in daemon.)*
- [ ] **P2-13 (residual)** Verified public pack v1 is **done** for Amazon.in (5 tags), Flipkart (8), BigBasket (2), Blinkit (4 complaint-window tags) = 19 tags + **3 merchant-wide rules** (Pai International 4-day damaged/DOA; Reliance Digital 5-day damage/defect/DOA return; Bajaj Electronics 7-day defective/damaged/DOA/wrong replacement) = 22 rules in `fixtures/policy_pack/verified_public.yaml` + `cover tags` chooser + `cover merchants` directory (**7 verified / 20 pending**). Residual: remaining Tier-2 platforms — Myntra (product-details page sets return/exchange period; FAQ JSON quote captured), Ajio, Meesho, Nykaa/Tira/Purplle, JioMart (category annexure table needs category/tag mapping), Zepto/Swiggy Instamart/Flipkart Minutes, Croma (7-day table captured but anchor not explicitly stated), Tata Cliq (product page prevails; category pages captured), DMart Ready (7 days from invoice date — needs invoice-date anchor), Vijay Sales (no post-delivery returns; explicit non-returnable state), brand stores (see `docs/POLICY_VERIFICATION.md`; users can request on `/merchants` and wait on `/requests/<id>` with orange/red indicator + pop-up when added); seller/fulfilment dimension; explicit non-returnable state; re-verify snapshots before 30-day TTL (`python scripts/fetch_policy_evidence.py`; Pai & Reliance rendered HTML need fresh headless-browser captures).
- [ ] **P2-14** Produce a *usable* per-segment calibration artifact from real holdout data and feed it into auto-accept routing; expand merchants/categories and recalibrate after corrections. *(Artifact export + `usable_for_auto_accept` gate implemented; synthetic preview is `n=43`, unusable by design.)*

## Phase 3 residuals — real-world validation, delivery channels, packaging

- [ ] **P3-14** Run the **Telugu community beta** per `docs/BETA_TELUGU_LAUNCH.md`: share `docs/beta/index.html` + bilingual invite, onboard 5–8 users operator-assisted on a verified-only DB (`telugu_beta.db`), track 10–20 orders across Amazon/Flipkart/BigBasket/Blinkit tags + Pai International/Reliance Digital/Bajaj Electronics merchant-wide rules, deliver reminders, route missing-app requests to `/merchants` wait pages, collect feedback form + Tier-2 merchant demand, write `docs/PILOT_REPORT.md`. *(Kit ready including Tier-2 directory/waitlist/pop-up; not yet shared/run — needs the operator/you.)*
- [ ] **P3-06** Run a pilot with 3–5 real users: onboarding baseline survey; record confirmed saves vs self-reported prevented misses (kept separate), missed-deadline incidents, review-queue rate, override reasons.
- [ ] **P3-08** Pilot evaluation & retrospective: publish real metrics, update the Q6 gates and policy pack, prioritise Phase 4.
- [ ] **P3-09** Claim-workflow evidence: use real consented product documents + collect outcomes to test the Q29 hypothesis (alternating packet vs user-written claims; approval rate, time-to-resolution). Do not claim improvement before data exists.
- [ ] **P3-10** Remaining release packaging: Docker image build + smoke test (Dockerfile provided; Docker daemon was not running on the build machine), optional PyPI publish. *(Wheel + sdist built; fixtures/catalogue/eval corpus bundled in `cover/_data/fixtures`; fresh-venv install outside the repo ran `cover init`, `cover demo all` — all pass — and `cover eval`; demo GIF generated at `docs/screenshots/demo.gif` via `scripts/make_demo_gif.py`.)*
- [ ] **P3-12** Live SMTP/provider smoke test: `SmtpSender` is unit-tested only with an injected fake SMTP; verify against a real mailbox/provider (STARTTLS/login/bounce handling, Message-ID dedupe behaviour).

## Phase 4 — Proposed / partially started (do NOT present unstarted items as implemented)

- [ ] **P4-01** OCR for paper bills (sandboxed, PaddleOCR)
- [ ] **P4-02** LLM fallback extraction with strict JSON schema + prompt-injection defenses + deterministic cross-checks
- [ ] **P4-03** Gmail API OAuth / forwarding-address ingestion, and a live IMAP smoke test with a real mailbox. *(Offline Gmail Takeout `.mbox` import and read-only IMAP sync are implemented and tested with fakes; no OAuth flow, no live mailbox login in this repo.)*
- [ ] **P4-04** WhatsApp notification channel + live Telegram Bot API smoke test. *(Telegram sender + CLI implemented and tested with injected HTTP; no live bot send yet.)*
- [ ] **P4-05** Hosted multi-user mode (Postgres, auth, TLS) — SQLite stays local-first
- [ ] **P4-06** Multi-device sync (append-only events, deterministic recompute, single-sender lease)
- [ ] **P4-07** Manufacturer serial/IMEI lookup adapters (best-effort verification)
- [ ] **P4-08** Deep plan T&C understanding / LLM extraction. *(Heuristic draft parser + mandatory human confirmation implemented; documents without recognisable kind/term are refused, never guessed.)*
- [ ] **P4-09** Community policy-pack portal / operational review process. *(Validator CLI + `docs/POLICY_PACKS.md` contribution guide implemented.)*
- [ ] **P4-10** Checkout-snapshot browser extension + more merchants/categories
- [ ] **P4-11** OS-level container/seccomp sandbox around parsing workers (current sandbox = validation + subprocess + limits)

## Ongoing

- [ ] **O-01** Keep `TODO.md`, `COMPLETED.md`, `STATUS.md` and README claims in sync with code in the same commit
- [ ] **O-02** Verify each phase exit gate before promoting any Phase 4 item
- [ ] **O-03** Never present a proposed/prototype item as implemented; re-run `python -m pytest -q`, `cover demo all`, `cover eval` before release
- [ ] **O-04** After changing anything under `fixtures/`, run `python scripts/sync_bundled_data.py` (packaging test fails if `cover/_data/fixtures` drifts)
