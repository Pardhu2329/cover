# COVER — Completed Work Log

> Append-only log of finished work with date and evidence. Open tasks live in `TODO.md`; build order and gates in `ROADMAP.md`; implemented/prototype/proposed matrix in `STATUS.md`.
> Convention: every entry needs a date and a verifiable artifact (file path, test module, report, command).

---

## 2026-12-29 — Phase 0: Foundations & documentation (DONE)

| ID | Item | Evidence |
|---|---|---|
| M0-01 | Chose project name **COVER** — Coverage Obligations, Versioned Evidence & Reminders | `README.md` |
| M0-02 | Wrote ordered build plan with phases, exit gates, sequencing principles, claim→deliverable map | `docs/ROADMAP.md` |
| M0-03 | Created open-task queue | `docs/TODO.md` |
| M0-04 | Created this completed-work log | `docs/COMPLETED.md` |
| M0-05 | Archived full design interrogation Q&A (Round 1: 30 questions; Round 2: 20 questions, incl. numbering notes) | `docs/DESIGN_QA.md` |
| M0-06 | Project README with name meaning, core principle, doc index, deferred scope | `README.md` |
| M0-07 | Flattened project root to `P:\projects\cover` (docs directly inside, no nested folder) and replaced every legacy working-name mention with COVER | repo tree; case-insensitive search for old name = 0 matches |

---

## 2026-12-30 — Phase 1: Kernel — policy-versioned deadline engine (DONE, tag `v0.1.0`)

| ID | Item | Evidence |
|---|---|---|
| P1-01 | Repo scaffolding: `pyproject.toml` (Python ≥3.11, console script `cover`), package, pytest, CI workflow (`.github/workflows/ci.yml`), `.gitignore`, MIT `LICENSE`; editable install verified | `pyproject.toml`, `cover --version` |
| P1-02 | Domain schema v1 with explicit migration runner (`schema_migrations`): orders, line_items, delivery_events, documents, policy_versions, entitlements, deadline_versions, correction_events, policy_change_events, review_items, reminders, reminder_sends, claims, audit_events + `current_deadlines` view | `cover/store.py`, `tests/test_kernel_policies.py` |
| P1-03 | Policy pack YAML import/validation: dimensions, precedence, effective windows, citation spans, snapshot SHA-256, `verified_on` + `ttl_days`; 7 synthetic demo versions in `fixtures/policy_pack/core.yaml`; idempotent re-import | `cover/policies.py`, `tests/test_kernel_policies.py::test_import_idempotent_and_versions` |
| P1-04 | Rule resolver: dimension matching, specificity/precedence rank, promo specificity, `RESOLVED / NEEDS_CONFIRMATION / CONFLICT / UNRESOLVED`, stale-policy abstention, conflict candidates, full rule trace | `cover/policies.py`, `tests/test_kernel_policies.py` (10 tests) |
| P1-05 | Deadline derivation engine (pure functions): per-line-item `RETURN/REPLACEMENT/WARRANTY`, delivery-anchor precedence, order-date fallback flagged estimated, delivery-conflict earliest-date rule, pin date → effective policy version, deterministic re-derivation, pinning without recompute | `cover/deadlines.py`, `tests/test_deadlines.py` (11 tests) |
| P1-06 | Overrides (append-only `USER_CONFIRMED` version + reason/evidence, requires reason), audit events, bitemporal policy correction: dry-run preview, apply (new policy version + superseding deadline versions + correction event + notices + pending reminder cancellation), old rows/traces untouched, corrections scoped to affected pinned deadlines only | `cover/corrections.py`, `tests/test_corrections.py` (6 tests), `tests/test_deadlines.py::test_override_appends_version_and_audit` |
| P1-07 | Entitlements (manufacturer/seller/extended/adp/paid_plan) + coverage windows (`purchase` vs `after_base`) + incident eligibility matrix with clause quotes + recommended claim ordering (defect vs accidental/liquid/wear/theft; ADP never first for defects; expired/excluded reasons) | `cover/entitlements.py`, `tests/test_entitlements.py` (8 tests) |
| P1-08 | Semantic policy change pipeline on local HTML fixtures: boilerplate stripping, rule-field extraction + blockquote/clause anchor, redesign-same-content → no change event, editorial vs material change, extraction failure → review item (no phantom event), approve/reject workflow → new immutable version with effective date, pins untouched, multi-change/reversal timeline (v1→v2→v3→v4) | `cover/monitor/semantic.py`, `tests/test_monitor.py` (8 tests) |
| P1-09 | Click CLI with 30+ commands (purchase, ingest, deadline, policy, entitlement, reminder, claim, reviews, audit, eval, demo, web, status) | `cover/cli.py`, `tests/test_cli.py` (8 tests) |
| P1-10 | Acceptance demos with assertions: `cover demo kernel` (Q17) and `cover demo policy-change` (Q13) pass all checks; README quickstart | `cover/demo.py`, `tests/test_demos.py`, `cover demo kernel` output |

**Phase 1 exit gate:** passed — 100 tests pass overall (91 at v0.1.0 + 9 hardening/feature additions below); invariants asserted (no deadline without provenance, policy upgrade does not mutate existing deadline rows, deterministic facts+policy ⇒ identical deadlines, correction preserves history).

---

## 2026-12-30 — Phase 2: Fact automation, evaluation & policy monitoring (synthetic corpus; real holdout + scheduler open)

| ID | Item | Evidence |
|---|---|---|
| P2-01 | Sandboxed document validation/extraction: size cap 5 MB, page cap 20, `%PDF-` header check, rejection of `/JavaScript`, `/JS`, `/OpenAction`, `/AA`, `/Launch`, `/EmbeddedFile`, `/XFA`, `/RichMedia`, `/AcroForm`; parsing in isolated subprocess (`python -m cover.ingestion._pdf_worker`) with 15 s timeout, stripped env, page check; corrupt/encrypted rejected; SHA-256 document dedupe | `cover/ingestion/sandbox.py`, `cover/ingestion/_pdf_worker.py`, `tests/test_ingestion.py` (security tests) |
| P2-02 | Deterministic parsers: merchant detection (sender domain/text: amazon_in, flipkart, myntra), email classification, order id / invoice no / order date / delivery date / total / seller / line-item extraction with evidence snippets + raw confidence; category keyword classifier (laptops, audio_headphones, mobile_phones); generic fallback; 5 synthetic demo emails + 2 PDF invoices | `cover/ingestion/parsers.py`, `fixtures/emails/`, `tests/test_ingestion.py` |
| P2-04 | Clustering/dedupe pipeline: `(merchant, order_ref)` clustering across confirmation/delivery/invoice, invoice-no fallback when order id missing, duplicate invoice-no conflict flag, item dedupe by SKU/name, delivery dedupe, email-document linking, auto-resolve stale missing-date/no-item reviews when later docs fill gaps, idempotent re-ingest (`no_changes`) | `cover/ingestion/pipeline.py`, `tests/test_ingestion.py` (12 tests) |
| P2-05 | Evaluation harness & gates: labelled corpus runner, per-doc buckets (`auto_correct`, `flagged_correctly`, `flagged_unexpected`, `silent_wrong`), per-field precision/coverage + Wilson 95% LB, end-to-end deadline checks, confidence calibration bins, isotonic calibrator, gates with `insufficient_sample` honesty, adversarial silent-error accounting test | `cover/evaluation/metrics.py`, `cover/evaluation/harness.py`, `tests/test_evaluation.py` (7 tests) |
| P2-06 | Review queue + minimal web UI (stdlib `http.server` + Jinja2): dashboard, deadline detail + override form, review queue with resolve, pending policy event approve/reject, policies with freshness badges, audit page; real HTTP tests incl. POST actions and 400/404 | `cover/web.py`, `cover/templates/`, `tests/test_web.py` |
| P2-07 | Demo policy pack: 3 merchants (amazon_in general/audio_headphones v1+v2/laptops; flipkart general/mobile_phones; myntra general), citations + snapshots + freshness TTL, `UNRESOLVED`/stale flows (pack content is synthetic and marked as unverified demo data) | `fixtures/policy_pack/core.yaml`, `fixtures/policy_snapshots/`, `tests/test_kernel_policies.py` |
| P2-08 | Policy monitor core: semantic extraction, redesign vs change, editorial/material/extraction-failure classification, pending events, review approve/reject → new version + effective date, bounded HTTP(S) fetch or local snapshot read, no rewrite of existing records (core done; scheduling/ops remain P2-12, verified live pack remains P2-13) | `cover/monitor/semantic.py`, `tests/test_monitor.py`, `tests/test_demos.py::test_policy_change_demo_q13` |
| P2-10 | First evaluation report generated and committed; README/STATUS publish baseline numbers honestly (synthetic n=8: 4 auto-correct, 4 correctly flagged, 0 silent wrong; gates `insufficient_sample`) | `reports/eval_report.md`, `reports/eval_report.json`, `cover eval ...` |

**Partial / not done in Phase 2 (tracked in TODO):** real consented holdout corpus (P2-11), autonomous monitor scheduler (P2-12), live policy verification (P2-13), persisted calibration artifact (P2-14), full product catalogue normalization (P2-17), automatic entitlement detection from invoice lines (P2-18). P2-09 is therefore only manual/CLI today. *(Email-attachment archiving P2-15 and arithmetic cross-check P2-16 were completed in the hardening pass below.)*

---

## 2026-12-30 — Phase 3: Reminders, claims (DONE except real-user pilot)

| ID | Item | Evidence |
|---|---|---|
| P3-01 | Reminder outbox + worker: T-3/T-1/DUE schedule at 09:00, idempotency key `(deadline_version, reminder_type, channel)`, atomic CAS claim `pending→sending` with lease, catch-up of overdue reminders, lease-expiry takeover, sender-failure → back to pending with error, send ledger, `RecordingSink` + `JsonlFileSink`, payload with citation/verification warning | `cover/reminders.py`, `tests/test_reminders.py` (10 tests) |
| P3-02 | Crash fault-injection matrix (Q14) at stages a–e + provider-idempotent sender variant: lost = 0 at every stage; duplicates only in documented post-send/pre-commit window (stage c, same idempotency key) and removed by provider idempotency; third run no-op; plus a seeded randomised crash test across 12 stage/occurrence/sender scenarios | `cover/reminders.py:run_fault_injection_demo`, `tests/test_reminders.py` (incl. `test_randomized_crash_injection_only_duplicates_in_documented_window`), `tests/test_demos.py::test_crash_demo_q14`, `cover demo crash` |
| P3-03 | Correction & policy-change notices: new-version notices include old→new date, reason, reminders already sent, past-date warning; CLI/web review + override flows; pending reminders of superseded versions cancelled | `cover/corrections.py`, `tests/test_corrections.py`, `cover/web.py` |
| P3-04 | Claim packet generator: selected entitlement + rationale, cover pages (facts, eligibility matrix with clause quotes, draft email, attachment/portal checklists, evidence-limits statement), original invoice + plan/warranty PDF appended unchanged, SHA-256 manifest, email draft; refusal outcome + appeal draft (clause + refusal + escalation channels, "not legal advice") | `cover/claims.py`, `tests/test_claims.py` (4 tests) |
| P3-05 | End-to-end claim demo (Q15) with overlapping laptop entitlements: defect month 8 → manufacturer > extended (ADP excluded, seller expired); accidental month 5 → ADP; refusal → appeal draft; generated 4-page packet (2 cover + invoice + warranty card) | `cover/demo.py:run_claim_demo`, `tests/test_demos.py::test_claim_demo_q15`, `cover demo claim` |
| P3-07 | Packaging/docs: `STATUS.md` implemented/prototype/proposed matrix, README with architecture + evidence + quickstart, CI workflow, `LICENSE`, `.gitignore`, Dockerfile (not built in CI), deterministic fixture builder `scripts/build_fixtures.py`; no demo GIF yet | `STATUS.md`, `README.md`, `.github/workflows/ci.yml`, `Dockerfile` |

**Not done in Phase 3 (tracked in TODO):** real-user pilot (P3-06), pilot evaluation (P3-08), claim-outcome evidence (P3-09), remaining release packaging (P3-10), live SMTP smoke test (P3-12). *(ICS export P3-11, the SMTP adapter half of P3-12, the multi-worker race test P3-13 and part of P3-10 were completed in the hardening pass below.)*

---

## 2026-12-30 — Post-v0.1 hardening pass (DONE)

| ID | Item | Evidence |
|---|---|---|
| P2-15 | Original PDF attachments from emails + `.eml` bytes archived byte-for-byte under `documents/` next to a file-backed DB (deduped by SHA-256); claim packets append email-attached invoices unchanged and manifest hashes match | `cover/store.py:archive_document`, `cover/ingestion/pipeline.py`, `tests/test_claims.py::test_email_attachment_invoice_is_archived_and_appended_to_packet` |
| P2-16 | Arithmetic cross-check: line-item sum × qty vs invoice total; mismatch without tax/GST/discount/shipping adjustment → review item `total_mismatch`; adjusted invoices not falsely flagged | `cover/ingestion/parsers.py`, `cover/ingestion/pipeline.py`, `tests/test_ingestion.py::test_total_mismatch_flags_review_unless_adjustments_present` |
| P3-11 | RFC 5545 `.ics` export of current deadlines (all-day events, -P3D/-P1D VALARM alarms, status/policy metadata, escaping + 75-octet line folding) + CLI `cover reminder ics --out ...` | `cover/reminders.py:build_ics`, `tests/test_reminders.py::test_build_ics_export_contains_deadlines_and_alarms`, `tests/test_cli.py` |
| P3-12 (adapter) | `SmtpSender` adapter (STARTTLS, login, deterministic `Message-ID` + `Idempotency-Key` headers, recipient list) wired into `cover reminder run --smtp-host ...`; unit-tested with an injected fake SMTP factory. **Live mailbox smoke test still open** | `cover/reminders.py:SmtpSender`, `cover/cli.py`, `tests/test_reminders.py::test_smtp_sender_adapter_deterministic_message_id` |
| P4-03 (partial) | Offline mailbox archive ingestion: `.mbox` files (e.g. Gmail Takeout) parsed message-by-message through the same clustering/dedupe/attachment/deadline pipeline; one bad message cannot abort the archive; CLI `cover ingest-mailbox` (`--limit`, `--json`) | `cover/ingestion/pipeline.py:ingest_mbox`, `cover/cli.py`, `tests/test_ingestion.py::test_mbox_archive_ingestion_clusters_and_dedupes`, `tests/test_cli.py::test_ingest_mailbox_cli` |
| P1-05 / P2-04 refinement | Auto-supersede provisionally estimated deadlines when a confirmed delivery event arrives later (order-confirmation-first flow): new versions appended with `supersedes_id` (recompute now sets `supersedes_id` generally), provisional review items resolved, pending reminders for superseded versions cancelled, audit `deadline.auto_recomputed`; old provisional rows preserved; deadlines anchored on a real delivery date stay pinned on conflicting later delivery emails | `cover/ingestion/pipeline.py`, `cover/deadlines.py`, `tests/test_ingestion.py::test_later_delivery_email_auto_resolves_estimated_deadline_and_keeps_history` |
| P3-13 | Two separate worker processes/connections racing on one DB: seeded barrier test asserts every due reminder is sent exactly once in total, no per-sink duplicates, all due rows `sent`, `reminder_sends = 3`, future reminders untouched | `tests/test_reminders.py::test_two_workers_racing_claim_each_reminder_exactly_once` |
| P3-10 (partial) | Built wheel (`pip wheel . --no-deps --no-build-isolation`), installed into a fresh venv with system site-packages, verified `cover --version`, `cover --db test.db init` (no pack in cwd) and Jinja template render from installed package. Remaining: bundle fixtures/demo data into wheel, sdist, Docker smoke, GIF | `dist/cover-0.1.0-py3-none-any.whl` (build artifact, gitignored), fresh-venv smoke transcript; `Dockerfile` |
| P2-12 (runner) | Single-pass policy watchlist runner: `cover policy watch --watchlist <yaml>` checks every entry (local snapshot or HTTP(S)), resolves relative sources against watchlist dir, turns fetch errors into review items + audit, reuses existing pending change events for the same base version + snapshot hash (`deduplicated=True`), never auto-approves or touches deadlines. Example watchlist shipped; scheduling/deployment against real URLs remains TODO P2-12 | `cover/monitor/semantic.py:run_watchlist`, `check_policy_source` dedupe, `cover/cli.py`, `fixtures/policy_pack/watchlist.example.yaml`, `tests/test_monitor.py::test_watchlist_runner_dedupes_pending_changes_and_flags_fetch_failures`, `tests/test_cli.py` |

Suite after hardening: **100 tests pass**.

---

## Implementation decisions vs original plan (2026-12-30)

| Plan said | Built | Reason |
|---|---|---|
| SQLAlchemy 2 + Alembic | stdlib `sqlite3` + explicit `MIGRATIONS` list + `schema_migrations` table + repository-style `Store` | zero extra runtime deps, transparent append-only guarantees; SQL stays isolated for a future Postgres adapter |
| Typer CLI | Click CLI | already available; no extra dependency |
| FastAPI + Jinja/HTMX | stdlib `http.server` + Jinja2 forms | zero extra runtime deps; local reference UI only (no auth) |
| Policy version + Git commit on approval | immutable `PolicyVersion` rows + archived snapshot path + SHA-256 (operator commits snapshots) | avoids side-effect git calls from library code |
| WeasyPrint/ReportLab packets | PyMuPDF packet builder | lets original invoice PDF pages be appended unchanged and hashed |
| Live scheduled monitor | semantic diff + review workflow callable via CLI/UI; fetch supports local files and HTTP(S) | scheduler/ops remains P2-12 |

## Code status honesty note

No OCR, no LLM, no email API/IMAP/Gmail, no hosted mode, no multi-device sync, no ICS export, no real email sending — all listed as prototype/proposed in `STATUS.md` and `TODO.md`. The evaluation corpus and policy pack are synthetic; gate status is `insufficient_sample`; real-user evidence is pending.
