# COVER — Build Roadmap & Work Order

This is the authoritative **order of work**. Open tasks are mirrored in `TODO.md`; finished work with evidence is logged in `COMPLETED.md`. Design claims and their limits are recorded in `DESIGN_QA.md`. **AI/developer handover with exact playbooks:** [`docs/AI_HANDOVER.md`](AI_HANDOVER.md). **Whole-project completion gates & smooth deployment:** [`docs/DEPLOYMENT.md`](DEPLOYMENT.md). Repo: https://github.com/Pardhu2329/cover.

> **Implementation status (2026-12-30):** Phase 0 complete. **Phase 1 complete.** **Phase 2** reference implementation complete on a synthetic corpus — real consented holdout and deploying/scheduling the policy watcher against real URLs remain open. **Phase 3** complete except the real-user pilot. **Phase 4** only offline `.mbox` + read-only IMAP ingestion, Telegram sender and heuristic plan-T&C draft parsing/validation are started; everything else proposed. Details: `STATUS.md`, `COMPLETED.md`, `TODO.md`.

Rows marked `[claim: Qn]` refer to questions in `DESIGN_QA.md`.

## Sequencing principles

1. **Kernel first.** The policy-versioned deadline engine with provenance, abstention and audit is the claimed contribution (`Q17`, `Q19`). It has zero external dependencies and is provable with fixtures.
2. **Facts before automation.** Manual/CSV/JSON facts come before email/PDF ingestion. Extraction never blocks kernel progress.
3. **Eval before scale.** The holdout evaluation harness and safety gates land before OCR, LLM fallback, or more merchants.
4. **Never silent.** Any segment that cannot meet the accuracy gates ships in review-only / manual-confirmation mode.
5. **Actions key on immutable versions.** Reminders and claims are only built after immutable `deadline_version` rows, overrides and audit exist — idempotency keys depend on them.
6. **Convenience last.** OCR, LLM extraction, Gmail API, WhatsApp, hosted mode and sync stay proposed until MVP gates pass. *(Historical sequencing rule: on 2026-12-31 the user explicitly asked to complete Phase 4 early, so these were implemented as opt-in/self-hostable code; real-user MVP gates and live external credentials/ops remain open.)*

---

## Phase 0 — Foundations & documentation (DONE)

Choose name and meaning; establish roadmap, todo, completed, Q&A archive, README.
**Exit:** all docs exist and are consistent.

---

## Phase 1 — Kernel: policy-versioned deadline engine (Weeks 1–2) → tag `v0.1` — **DONE 2026-12-30**

Order of work:

1. **P1-01 Repo scaffolding** — `pyproject.toml`, Python 3.11+, package `cover`; baseline stack: SQLite via stdlib `sqlite3` + explicit migration runner, Click CLI, pytest; CI workflow (`.github/workflows/ci.yml`) runs tests, demos and eval on Python 3.11–3.13. *(Deviation from original plan: no SQLAlchemy/Alembic/Typer — recorded in COMPLETED.md.)*
2. **P1-02 Domain model & schema v1** — `Order`, `LineItem`, `DeliveryEvent`, `DocumentRef`, `PurchasePin`, `Policy`, `PolicyVersion`, `Rule`, `Entitlement`, `DeadlineVersion` (immutable), `Override`, `CorrectionEvent`, `AuditEvent`. Migrations in Alembic.
3. **P1-03 Policy pack format v0 (YAML)** — dimensions (merchant, category/model, seller type, channel, region, promo window, purchase-date effective range), citation spans, `verified_on`, TTL, precedence level, start-anchor semantics, conflict records.
4. **P1-04 Rule resolver** — dimension match + specificity and precedence order (transaction evidence > product/category-specific > general page > fallback); outcomes `RESOLVED | NEEDS_CONFIRMATION | CONFLICT | UNRESOLVED`; conservative fallback = earliest plausible window, labelled; deterministic trace stored.
5. **P1-05 Deadline derivation engine (pure functions)** — per line item; delivery-anchor precedence (delivery email > carrier/user > order-date fallback, flagged); purchase pinning; returns vs replacement vs warranty deadlines; unit + property tests (determinism, no deadline without provenance).
6. **P1-06 Overrides, audit & bitemporal corrections** — append-only versions; dry-run diff → approve → new `DeadlineVersion` + correction notice; old versions, audit records and sent-reminder links never mutated; tests assert policy upgrade cannot change existing rows.
7. **P1-07 Entitlement model + eligibility matrix v0** — types (manufacturer, seller, extended, ADP, paid plan), coverage scope/exclusions, start anchors (concurrent vs after base warranty), incident → eligible/needs-review/excluded matrix with clause quotes + recommended claim order.
8. **P1-08 Policy change pipeline on local HTML fixtures** (`Q7`, `Q8`, `Q13`) — semantic extraction → material diff → `PolicyChangeEvent` → review/approve → new `PolicyVersion` + archived snapshot hash; redesign-with-same-content produces **no** change event; multiple-change timeline with effective intervals; extraction failure → review item / `VERIFY_REQUIRED`, never a phantom change.
9. **P1-09 CLI** — `cover purchase add|show`, `cover deadline list|show`, `cover override`, `cover audit`, `cover policy sync|review|approve`, `cover correct`, `cover demo kernel`.
10. **P1-10 Acceptance demos + docs** — `Q13` transcript (policy change → new purchase only, old records untouched), `Q17` kernel demo, determinism property test; README quickstart.

**Exit gate Phase 1**
- All kernel tests green in CI.
- Invariants proven by tests: no deadline without provenance; policy/rule changes never mutate existing deadline rows; identical facts + identical policy ⇒ identical deadline.
- `cover demo kernel` runs reproducibly from a clean checkout.
- Tag `v0.1`.

---

## Phase 2 — Fact automation, evaluation & policy monitoring (Weeks 2–4) → tag `v0.2` — **REFERENCE IMPLEMENTATION DONE (synthetic corpus); real holdout + deployed schedule open**

Order of work:

1. **P2-01 Sandboxed document parsing (`Q10`)** — PDF intake with size/type/page limits, isolated subprocess, active-content marker rejection; SHA-256 storage + byte-for-byte archive under `documents/` for file-backed DBs; attachment hash dedupe.
2. **P2-02 Deterministic parsers** — 2–3 merchants (e.g., Amazon.in, Flipkart + one more) from fixtures, plus generic fallback; extraction schema with per-field confidence + evidence snippet; arithmetic cross-check (line totals vs invoice total).
3. **P2-03 Product normalization** — **done**: catalogue entries (SKU/GTIN/model/fuzzy), signal-precedence rules, disagreement flag `product_signal_disagreement`, remembered per-merchant corrections + deadline recompute (`cover/catalog.py`, `tests/test_catalog.py`).
4. **P2-04 Order clustering & dedupe (`Q17 round 1` / entity resolution)** — `(merchant, order_id)` → `(merchant, invoice_no)` → fuzzy composite; confirmation/shipping/delivery/invoice emails become events + documents under one `Order`; conflicts shown, never silently resolved. Offline `.mbox` mailbox archives (e.g. Gmail Takeout) are ingested message-by-message via the same pipeline.
5. **P2-05 Evaluation harness & gates (`Q6`, `Q10-trailing`, `Q23`)** — labelled-corpus runner + report per merchant × field: auto-correct / flagged→review / silent-wrong / abstain, `n`, precision, Wilson lower bound, calibration bins, isotonic calibrator, calibration artifact export (`calibration.json`, `usable_for_auto_accept` gate); safety gates report `insufficient_sample` on small data. **Done + evaluated on the synthetic corpus; collecting a consented real holdout of adequate size remains TODO P2-11, feeding a usable artifact into routing is P2-14.**
6. **P2-06 Review queue + minimal web UI** — stdlib `http.server` + Jinja2 forms (replacing planned FastAPI/HTMX): deadline timeline, deadline detail + override form, review queue (resolve items, approve/reject policy events), policies with freshness badges, audit view.
7. **P2-07 Policy pack v1** — 2–3 merchants × common categories; citations, effective dates, dimensions, TTL/stale badges, `UNRESOLVED` flow (link + user paste/screenshot confirmation).
8. **P2-08 Live policy monitor (`Q7`, `Q8`, `Q9 round 1`, `Q10 round 1`)** — boilerplate stripping, semantic model diff, redesign-vs-change classification, extraction failure → review alert (no phantom change), review via CLI/UI, immutable versions + archived snapshot hash, multi-change timeline, no automatic rewrite of pinned purchases. **Core + single-pass `cover policy watch` runner done; deploying/scheduling against real URLs is TODO P2-12.**
9. **P2-09 Entitlement detection from invoice line items** — **done**: invoice warranty/protection plan lines are auto-detected as typed Entitlements on the product line item (kind + term parsed; unknown term → review; ambiguous target flagged); unknown plan PDFs are never guessed. Manual `cover entitlement add` remains for standalone plan documents.
10. **P2-10 First evaluation report** — commit report, publish baseline numbers in README (processed / manual intervention / silent-wrong), mark unsupported segments clearly.

**Exit gate Phase 2**
- `cover eval` produces the report; every auto-accept segment meets gates or is disabled.
- `Q7`/`Q8` fixtures green; `Q13` green on real HTML snapshots.
- Real accuracy numbers published — no invented stats.

---

## Phase 3 — Reminders, claims, pilot (Weeks 5–7) → tag `v0.3` / MVP `v1.0` — **DONE EXCEPT REAL-USER PILOT (P3-06 / P3-08 open)**

Order of work:

1. **P3-01 Reminder outbox + worker** — durable rows, atomic claim + lease, idempotency key `(deadline_version, reminder_type, channel)`, catch-up sweep on startup, T-3 / T-1 / DUE schedule; pluggable sender with JSONL sink + `SmtpSender` adapter and deterministic Message-ID; `.ics` calendar export with alarms (`cover reminder ics`).
2. **P3-02 Fault-injection suite (`Q14`)** — kill worker at stages (a) before claim, (b) after claim before send, (c) after send before commit, (d) after sent commit, (e) mid-batch; assert lost = 0 always; duplicates = 0 except the documented post-send/pre-commit window handled with provider idempotency keys / labelled duplicates; randomized runs in CI.
3. **P3-03 Correction & policy-change notices (`Q2`)** — user-facing what-changed / why / old→new / reminders already sent; urgent path when a corrected deadline moves earlier; "potentially missed due to correction" state.
4. **P3-04 Claim packet generator (`Q15`, `Q28`, `Q29`)** — evidence manifest PDF (original invoice unchanged + quoted terms with page refs + serial/photo slots + drafted claim email + portal checklist); entitlement selection rationale; refusal → appeal draft + escalation guide; claim outcome log. Do not claim improved approval rate without pilot evidence.
5. **P3-05 End-to-end claim demo (`Q15`)** — real consented product documentation with overlapping entitlements (manufacturer + extended + ADP + seller).
6. **P3-06 Pilot with 3–5 users** — onboarding baseline survey; metrics: confirmed saves vs self-reported prevented misses (kept separate), missed-deadline incidents, review-queue rate, override reasons.
7. **P3-07 Packaging & polish** — Dockerfile, seeded demo fixtures, README with screenshots + demo GIF + architecture diagram, `STATUS.md` implemented/prototype/proposed matrix, self-contained wheel + sdist (bundled fixtures via `cover/paths.py` + `scripts/sync_bundled_data.py`), fresh-venv smoke outside repo. *(Docker image build + web/CLI smoke DONE 2026-12-31: `cover:v0.1.0`, container `intelligent_shaw`, HTTP 200; optional PyPI publish remains TODO P3-10.)*
8. **P3-08 Pilot evaluation + retrospective** — update gates/policy pack, prioritize Phase 4.

**Exit gate Phase 3**
- `Q14` crash matrix green; `Q15` reproducible; pilot report with real counts; every README claim linked to a test or report.

---

## Phase 4 — Implemented 2026-12-31 (external-credential/live-engine/future-scale notes)

- **P4-01** OCR for paper bills *(sandboxed OCR adapter + image ingest implemented 2026-12-31; optional PaddleOCR/Tesseract engine install needed for live OCR; always reviewed)*
- **P4-02** LLM fallback extraction *(optional `--llm-fallback` implemented 2026-12-31 with strict JSON validation, cross-checks, review/audit; live provider credentials needed; default deterministic)*
- **P4-08** Deep plan T&C understanding *(heuristic + optional validated LLM fallback implemented 2026-12-31; always draft; live provider credentials needed)* (strict schema, prompt-injection defenses, cross-checks)
- **P4-03** Gmail API OAuth / forwarding-address ingestion *(installed-app OAuth loopback + read-only Gmail API client + `cover gmail-auth`/`cover ingest-gmail` implemented 2026-12-31; live OAuth needs Google Cloud client ID/secret; forwarding-address ingestion not built)*
- **P4-04** WhatsApp notification channel + live Telegram Bot API smoke test *(Telegram live-verified 2026-12-31; WhatsApp Cloud API notification adapter `WhatsAppSender` built + fake-tested 2026-12-31; live WhatsApp needs Meta credentials; receipt-intake bot not built)*
- **P4-05** Hosted multi-user mode (Postgres, auth, TLS) — SQLite stays local-first *(2026-12-31: `cover web --hosted` auth/PBKDF2 600k sessions/per-user isolated `<users-dir>/<user-id>/{cover.db,documents/,policy_submissions/}`/TLS `--tls-cert/--tls-key`/same-origin+Sec-Fetch checks/throttles/security headers/admin `cover auth` CLI with selective `delete-user --delete-db` implemented; shared Postgres adapter not built; see `docs/SECURITY.md`)*
- **P4-06** Multi-device sync (`Q9`): append-only content-addressed file bundles, deterministic recompute, single-sender lease *(implemented 2026-12-31: `cover sync export/import`; file-bundle transport only, no cloud relay; peers need same policy pack)*
- **P4-07** Manufacturer serial/IMEI lookup adapters (best-effort) *(offline Luhn/format validation + generic HTTP lookup adapter implemented 2026-12-31; live provider credentials needed)*
- **P4-08** Deep plan T&C understanding / LLM extraction *(heuristic draft parser + optional validated LLM fallback implemented 2026-12-31; always draft/needs_review; live provider credentials needed)*
- **P4-09** Community policy-pack portal / operational review process *(local CLI + web `/contribute` submission/review portal implemented 2026-12-31; hosted multi-tenant submission site/SSO not built)*
- **P4-10** Checkout-snapshot browser extension + additional merchants/categories *(Manifest V3 local capture extension implemented 2026-12-31 in `extension/`; more merchant/category rules still need evidence capture)*
- **P4-11** Advanced sandboxing / fraud hardening *(Docker locked-down PDF worker implemented 2026-12-31 via `COVER_SANDBOX_MODE=docker`; full seccomp/VM multi-tenant isolation remains future)*

---

## Claim → deliverable map

| Claim from DESIGN_QA | Delivered by |
|---|---|
| Policy versioning, pinning, precedence, conflicts (Q1, Q6, Q8 round 1) | P1-03, P1-04, P1-08, P2-08 |
| Bitemporal corrections keep audit + honest reminders (Q2) | P1-06, P3-03 |
| Overlapping entitlements eligibility matrix (Q3) | P1-07, P2-09, P3-05 |
| Calibrated confidence, no false trust (Q5) | P2-02, P2-03, P2-05 |
| Benchmarks / unsafe thresholds (Q6) | P2-05, P2-10 |
| Redesign vs real policy change (Q7) | P1-08, P2-08 |
| Multiple changes during return period (Q8) | P1-03, P1-08, P2-08 |
| Policy change demo (Q13 round 2) | P1-08, P1-10 |
| Crash recovery / no lost or duplicate reminders (Q14 round 2) | P3-01, P3-02 |
| Claim workflow with real docs (Q15 round 2) | P3-04, P3-05 |
| Timeline discipline (Q16 round 2) | Phase gates + this ordering |
| Minimal kernel (Q17 round 2) | Phase 1 |
| Implemented vs proposed honesty (Q18 round 2) | P1-10, P3-07 (`STATUS.md`) |

## Ongoing rules

- **O-01** Keep `TODO.md` / `COMPLETED.md` current: when a task finishes, remove it from TODO, add it to COMPLETED with date + evidence link.
- **O-02** A phase's exit gate must pass before any Phase 4 item is started.
- **O-03** Never present a proposed item as implemented; update `STATUS.md` in the same commit as code.

---

## Implementation decisions vs original plan (2026-12-30)

| Plan said | Built | Reason |
|---|---|---|
| SQLAlchemy 2 + Alembic | stdlib `sqlite3` + explicit `MIGRATIONS` list + `schema_migrations` + repository-style `Store` | fewer runtime deps, transparent append-only guarantees; SQL isolated for a future Postgres adapter |
| Typer CLI | Click CLI | already available |
| FastAPI + Jinja/HTMX | stdlib `http.server` + Jinja2 forms | zero extra deps; local UI no auth, hosted mode adds auth/sessions/per-user isolation on the same stack |
| Policy version + Git commit | immutable `PolicyVersion` rows + snapshot path + SHA-256 (operator commits) | no side-effect git calls from library code |
| WeasyPrint/ReportLab packets | PyMuPDF packet builder | appends original invoice PDF bytes unchanged and hashes them |
| Live scheduled monitor | semantic diff + review + single-pass `cover policy watch` watchlist runner; bounded HTTP(S) or local snapshot fetch | deployed scheduling against real verified URLs remains P2-12 |

Open gaps introduced by the build are tracked in `TODO.md` (P2-11 … P2-14, P3-06 … P3-12, P4-01 … P4-11).
