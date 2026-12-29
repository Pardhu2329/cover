# COVER — TODO (open work)

> Finished work is logged in `COMPLETED.md` (append-only, with evidence). Status matrix: `STATUS.md`. Build order and exit gates: `ROADMAP.md`.
> **Last updated:** 2026-12-30 — reference implementation `v0.1.0` complete; 91 tests pass; all demos pass. Remaining items below are the honest gaps between this reference implementation and a production, evidence-backed product.

**Next up (in order):** P2-11 (consented real holdout corpus) → P2-13 (verify live policy pack) → P2-12 (scheduled monitor) → P3-06/P3-08 (real-user pilot) → P3-12/P3-11 (real delivery channels) → P2-15..P2-18.

---

## Phase 2 residuals — evidence, operations, extraction depth

- [ ] **P2-11** Collect a consented, anonymised **real invoice holdout corpus** (no tuning on it) of adequate size (gate minimums: ≥ 300 per field segment; ≥ 200 for policy resolution), re-run `cover eval`, publish results. Until then, every auto-accept gate correctly reports `insufficient_sample` and claims remain unproven.
- [ ] **P2-12** Autonomous scheduled policy monitor runner (cron / systemd timer / GitHub Action) that runs `check_policy_source` for watched versions, stores fetched snapshots, and queues review events. Current monitor is CLI/UI-triggered only.
- [ ] **P2-13** Verify real merchant policy pages and replace the synthetic demo values in `fixtures/policy_pack/core.yaml` (with dated snapshots, citations, `verified_on`); the shipped pack is explicitly demo data.
- [ ] **P2-14** Store a per-segment calibration artifact produced from real holdout data and feed it into auto-accept routing; expand merchants/categories and recalibrate after corrections.
- [ ] **P2-15** Archive PDF attachments from emails to a document store on disk so claim packets can append originals from email-ingested invoices too (standalone PDF ingestion already stores the source path).
- [ ] **P2-16** Arithmetic cross-check: line-item sum (+ tax/shipping) vs invoice total; mismatch → review item.
- [ ] **P2-17** Product catalogue normalization: GTIN/SKU/model precedence + fuzzy name matching with independent-signal agreement, remembered user corrections per SKU/merchant (currently SKU/name dedupe + keyword category + flag fallback).
- [ ] **P2-18** Auto-detect entitlements from invoice line items (extended warranty / ADP / protection-plan keywords, seller-warranty notes) with review flags; unknown plan docs never guessed.

## Phase 3 residuals — real-world validation, delivery channels, packaging

- [ ] **P3-06** Run a pilot with 3–5 real users: onboarding baseline survey; record confirmed saves vs self-reported prevented misses (kept separate), missed-deadline incidents, review-queue rate, override reasons.
- [ ] **P3-08** Pilot evaluation & retrospective: publish real metrics, update the Q6 gates and policy pack, prioritise Phase 4.
- [ ] **P3-09** Claim-workflow evidence: use real consented product documents + collect outcomes to test the Q29 hypothesis (alternating packet vs user-written claims; approval rate, time-to-resolution). Do not claim improvement before data exists.
- [ ] **P3-10** Release packaging: build wheel/sdist, smoke-test clean install in a fresh venv, Docker build smoke test (Dockerfile provided, not built in CI), optional PyPI publish, optional demo GIF.
- [ ] **P3-11** ICS calendar export for deadlines (portable fallback when the machine is off; the reminder worker catches up on restart only).
- [ ] **P3-12** Real delivery channel adapter (SMTP or email API with provider idempotency keys + deterministic `Message-ID`); the worker is tested against `JsonlFileSink`/`RecordingSink` only today.
- [ ] **P3-13** Extend fault-injection coverage to larger reminder batches / multiple workers racing for the same reminder (seeded multi-scenario crash test exists; single-process lease semantics covered).

## Phase 4 — Proposed only (not started; do NOT present as implemented)

- [ ] **P4-01** OCR for paper bills (sandboxed, PaddleOCR)
- [ ] **P4-02** LLM fallback extraction with strict JSON schema + prompt-injection defenses + deterministic cross-checks
- [ ] **P4-03** Gmail API OAuth / IMAP / forwarding-address ingestion (today: `.eml`/`.pdf` files only)
- [ ] **P4-04** WhatsApp / Telegram notification channels
- [ ] **P4-05** Hosted multi-user mode (Postgres, auth, TLS) — SQLite stays local-first
- [ ] **P4-06** Multi-device sync (append-only events, deterministic recompute, single-sender lease)
- [ ] **P4-07** Manufacturer serial/IMEI lookup adapters (best-effort verification)
- [ ] **P4-08** Unstructured plan T&C parser (structured → human-reviewed) — entitlements are entered explicitly today
- [ ] **P4-09** Community policy-pack workflow with source-URL validation
- [ ] **P4-10** Checkout-snapshot browser extension + more merchants/categories
- [ ] **P4-11** OS-level container/seccomp sandbox around parsing workers (current sandbox = validation + subprocess + limits)

## Ongoing

- [ ] **O-01** Keep `TODO.md`, `COMPLETED.md`, `STATUS.md` and README claims in sync with code in the same commit
- [ ] **O-02** Verify each phase exit gate before promoting any Phase 4 item
- [ ] **O-03** Never present a proposed/prototype item as implemented; re-run `python -m pytest -q`, `cover demo all`, `cover eval` before release
