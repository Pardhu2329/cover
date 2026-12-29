# COVER — Status: implemented vs prototype vs proposed

**As of:** 2026-12-30 · **Version:** 0.1.0 (reference implementation)
**Verification:** 100 tests pass (`python -m pytest -q`); all acceptance demos pass (`cover demo all`); evaluation report generated at `reports/eval_report.md`.

Legend: **Implemented** = working code covered by tests/CLI/web · **Prototype/manual** = works but not fully automatic/operational · **Proposed** = design only, no code.

## Implemented (code + tests)

| Area | What works | Evidence |
|---|---|---|
| Policy pack as versioned data | YAML import, immutable versions (policy_key+version), dimensions (merchant, category, seller type, channel, region, promo), effective windows, citation + snapshot hash + verified_on/TTL, precedence | `cover/policies.py`, `tests/test_kernel_policies.py` |
| Rule resolver | Dimension matching, specificity/precedence ordering, `RESOLVED / NEEDS_CONFIRMATION / CONFLICT / UNRESOLVED`, stale-policy abstention, conservative earliest date for conflicts, full rule trace | `cover/policies.py`, `tests/test_kernel_policies.py` |
| Deadline derivation | Per-line-item deadlines (RETURN / REPLACEMENT / WARRANTY), delivery-anchor precedence, order-date fallback flagged as estimated, delivery-conflict flag, pinning by order date, deterministic results. If a deadline was provisionally anchored on the order date and a confirmed delivery event arrives later, superseding versions are appended automatically (audited, supersedes_id set, provisional review resolved, pending reminders cancelled); deadlines already anchored on a real delivery date stay pinned on conflicting later delivery email | `cover/deadlines.py`, `cover/ingestion/pipeline.py`, `tests/test_deadlines.py`, `tests/test_ingestion.py::test_later_delivery_email_auto_resolves_estimated_deadline_and_keeps_history` |
| Immutable deadline versions + overrides + audit | Append-only `deadline_versions`, current view via max `version_seq`, user overrides append new `USER_CONFIRMED` version, full audit events, reason/evidence required | `cover/deadlines.py`, `cover/corrections.py`, `tests/test_deadlines.py`, `tests/test_corrections.py` |
| Bitemporal corrections | Dry-run diff → approve → new corrected policy version + superseding deadline versions, notices include old/new date + reminders already sent, pending reminders cancelled, all old rows preserved | `cover/corrections.py`, `tests/test_corrections.py` |
| Entitlements + eligibility matrix | Typed entitlements (manufacturer, seller, extended, ADP, paid plan), scope/exclusions/window math, concurrent vs after-base anchoring, incident → eligible/excluded/needs_review matrix with clause quotes, recommended claim order | `cover/entitlements.py`, `tests/test_entitlements.py` |
| Order creation helpers | Orders, line items, delivery events, serial attachment, field fill without overwrite | `cover/orders.py` |
| Sandboxed PDF validation/extraction | Size/page/header caps, active-content marker rejection (`/JavaScript`, `/OpenAction`, `/EmbeddedFile`, `/XFA`, …), parsing in isolated subprocess with timeout + stripped env | `cover/ingestion/sandbox.py`, `cover/ingestion/_pdf_worker.py`, `tests/test_ingestion.py` |
| Deterministic extraction | Email (`.eml`) + PDF text extraction, merchant detection, email classification, order/invoice/date/total/seller/line-item regex parsers, category keyword classifier, per-field confidence + evidence snippets | `cover/ingestion/parsers.py`, `cover/ingestion/pipeline.py`, `tests/test_ingestion.py` |
| Arithmetic cross-check | Line-item sum × qty is compared to invoice total; a mismatch with no tax/GST/discount/shipping adjustment line raises review item `total_mismatch` (adjusted invoices are not falsely flagged) | `cover/ingestion/parsers.py`, `cover/ingestion/pipeline.py`, `tests/test_ingestion.py::test_total_mismatch_flags_review_unless_adjustments_present` |
| Clustering & dedupe | Merchant+order_ref clustering across confirmation/delivery/invoice; invoice_no fallback when order id missing; email+attachment sha256 dedupe; item dedupe; delivery event dedupe; conflict/duplicate-invoice reviews | `cover/ingestion/pipeline.py`, `tests/test_ingestion.py` |
| Offline mailbox archive ingest | `.mbox` archives (e.g. Gmail Takeout) ingested message-by-message with identical clustering/dedupe/deadline behaviour; one bad message cannot abort the mailbox; CLI `cover ingest-mailbox` with `--limit`/`--json` | `cover/ingestion/pipeline.py:ingest_mbox`, `cover/cli.py`, `tests/test_ingestion.py::test_mbox_archive_ingestion_clusters_and_dedupes`, `tests/test_cli.py::test_ingest_mailbox_cli` |
| Document archive (file-backed DBs) | Original PDFs (standalone or email attachments) and `.eml` bytes archived byte-for-byte under a `documents/` folder next to the DB, keyed by SHA-256; claim packets append archived invoice/plan PDFs unchanged and manifest records hashes | `cover/store.py:archive_document`, `cover/ingestion/pipeline.py`, `tests/test_claims.py::test_email_attachment_invoice_is_archived_and_appended_to_packet` |
| Abstention / review queue | Missing order id/date, unknown merchant, category unknown, unsupported item layout, order-date conflict, unsafe document, flagged deadline statuses → `review_items`; stale reviews auto-resolved when later docs fill gaps | `cover/ingestion/pipeline.py`, `cover/deadlines.py`, `tests/test_ingestion.py` |
| Policy change monitor (core) | Boilerplate-stripped semantic extraction; layout-only redesign creates **no** event; editorial vs material diff; extraction failure → review item, no phantom change; review approve/reject creates new version with future effective date; existing deadlines untouched; repeated observation of the same pending change reuses the existing event (`deduplicated=True`) instead of duplicating | `cover/monitor/semantic.py`, `tests/test_monitor.py`, `tests/test_demos.py` (`Q13`) |
| Policy watchlist runner | `cover policy watch --watchlist <yaml>` runs checks for every entry (local snapshot or HTTP(S) URL), turns fetch failures into review items + audit, dedupes pending events, relative source paths resolved against watchlist dir; example watchlist at `fixtures/policy_pack/watchlist.example.yaml`, runnable from cron/Task Scheduler/GitHub Actions (no built-in daemon) | `cover/monitor/semantic.py:run_watchlist`, `cover/cli.py`, `tests/test_monitor.py::test_watchlist_runner_dedupes_pending_changes_and_flags_fetch_failures`, `tests/test_cli.py` |
| Evaluation harness | Labelled corpus ingestion, per-doc outcomes auto_correct / flagged_correctly / flagged_unexpected / silent_wrong, per-field precision + Wilson LB + coverage, end-to-end deadline checks, calibration bins + isotonic calibrator, gates with `insufficient_sample` honesty | `cover/evaluation/harness.py`, `cover/evaluation/metrics.py`, `tests/test_evaluation.py`, `reports/eval_report.md` |
| Reminder outbox + worker | T-3/T-1/DUE schedule, idempotency keys, atomic claim CAS + lease, catch-up of overdue reminders, lease-expiry retries, provider-idempotent sender option, JSONL sink, send ledger + audit; RFC 5545 `.ics` export of current deadlines with -P3D/-P1D VALARM alarms (`cover reminder ics`); `SmtpSender` adapter with deterministic Message-ID per idempotency key (unit-tested via injected fake SMTP; live mailbox test pending) | `cover/reminders.py`, `tests/test_reminders.py` (`test_build_ics_export_contains_deadlines_and_alarms`, `test_smtp_sender_adapter_deterministic_message_id`) |
| Crash fault-injection matrix (Q14) | Stages a–e simulated with crash hooks; lost = 0 at every stage; duplicates only in documented post-send/pre-commit window (stage c), removed by provider idempotency; third run no-op; seeded randomised crash test over 12 scenarios; two separate worker connections racing on one DB send each due reminder exactly once | `cover/reminders.py:run_fault_injection_demo`, `tests/test_reminders.py` (incl. randomised crash test and `test_two_workers_racing_claim_each_reminder_exactly_once`), `tests/test_demos.py` |
| Claim packet generator (Q15) | Entitlement selection + rationale, cover pages, original invoice appended unchanged (hash recorded), plan/warranty doc appended, manifest JSON, email draft, checklist, refusal → appeal draft with clause + escalation channels | `cover/claims.py`, `tests/test_claims.py`, `tests/test_demos.py` |
| CLI | 30+ commands: init, status, purchase, ingest, deadline (list/show/override/recompute), policy (import/list/show/check/events/review/correct), entitlement, reminder, claim, reviews, resolve-review, audit, eval, demo, web | `cover/cli.py`, `tests/test_cli.py` |
| Web UI (local reference) | Dashboard, deadline detail + override form, review queue with resolve, policy change approve/reject, policies + freshness badges, audit page | `cover/web.py`, `cover/templates/`, `tests/test_web.py` |
| Scripted demos | `cover demo kernel|policy-change|crash|claim|all` with assertions | `cover/demo.py`, `tests/test_demos.py` |

## Prototype / manual / partial

| Item | Reality | Next step (TODO) |
|---|---|---|
| Policy monitor scheduling | Single-pass watchlist runner exists (`cover policy watch`), but there is **no built-in daemon/scheduler**, no snapshot retention policy, and the example watchlist targets a synthetic snapshot rather than real verified merchant URLs | P2-12, P2-13 |
| Policy pack content | `fixtures/policy_pack/core.yaml` is **synthetic demo policy data** (amazon_in, flipkart, myntra + categories). It has not been verified against live merchant policy pages; every rule must be re-verified and `verified_on` updated before real use | P2-13 |
| Real holdout evidence | Evaluation corpus is **synthetic (8 docs)**. Harness works; gates correctly report `insufficient_sample`; no real invoices collected yet | P2-11, P2-14 |
| Extraction coverage | Deterministic regex parsers tuned to fixture-style layouts for amazon_in/flipkart + generic labeled fallback; unusual layouts are flagged (`no_line_items_extracted`), not parsed. Myntra merchant detection works but no fashion category classifier (flagged `category_unknown`, general rule applied) | P2-11, P2-14 |
| Calibration in product flow | Calibration bins + isotonic calibrator implemented and reported; product auto-accept policy is still threshold/segment based and not yet fed by a stored per-segment calibration artifact | P2-14 |
| Web UI security | Local/reference UI only: no authentication, HTTP only, binds 127.0.0.1 by default | Hosted mode (P4-05) |
| Product catalogue normalization | Keyword category classifier + SKU/name dedupe only; no GTIN/model/fuzzy catalogue agreement rules or remembered per-SKU corrections | P2-17 |
| Automatic entitlement detection | Entitlements are entered explicitly via `cover entitlement add` / API; invoice line-item keywords (extended warranty/ADP) are not auto-detected yet | P2-18 |
| SMTP live verification | `SmtpSender` is unit-tested with an injected fake SMTP factory; no live mailbox/provider send, bounce handling, or real provider idempotency-API behaviour has been exercised | P3-12 |
| Installed-wheel packaging | Wheel builds (`pip wheel . --no-deps --no-build-isolation`) and installs in a fresh venv (system site-packages); CLI `--version`/`init` and Jinja template render verified. Not done yet: bundling fixture/demo data in the wheel (demos currently need repo fixtures), sdist build, PyPI publish, demo GIF | P3-10 |
| Docker packaging | `Dockerfile` provided; image is **not built or smoke-tested** in CI | P3-10 |

## Proposed only (design in docs/DESIGN_QA.md, no code)

- OCR for paper bills (P4-01)
- LLM fallback extraction + prompt-injection hardening (P4-02)
- Gmail API/OAuth, IMAP, forwarding address (P4-03) — only `.eml`/`.pdf` file ingestion exists today
- WhatsApp / Telegram channels (P4-04)
- Hosted multi-user mode + Postgres + auth (P4-05)
- Multi-device sync + deterministic recompute protocol (P4-06)
- Manufacturer serial/IMEI lookup adapters (P4-07)
- Unstructured plan T&C parser (P4-08) — entitlements are entered via CLI/API with clause text
- Community policy-pack workflow (P4-09)
- Checkout-snapshot browser extension (P4-10)
- OS-level sandbox/container isolation for parsing (P4-11) — current sandbox is input validation + subprocess isolation with timeouts, **not** a security container
- Real-user pilot + metrics instrumentation (P3-06/P3-08) — not run; confirmed-savings and claim-approval-impact claims remain **unproven hypotheses** (Q27, Q29)
- Real merchant policy verification operations (Q7) — no ops team; demo pack only

## Honest one-paragraph summary

COVER is a working reference implementation of a **provenance-and-audit engine that abstains instead of guessing**: policy-as-versioned-data with dimensions/precedence/pinning, immutable deadline versions with overrides and bitemporal corrections, eligibility reasoning over overlapping entitlements, an idempotent reminder outbox proven under fault injection, and evidence packet assembly. It is **not** yet a production product: the policy pack and evaluation corpus are synthetic, real-user/pilot evidence is absent, claim-packet effectiveness is unmeasured, and all convenience integrations (email APIs, OCR, LLM, hosted sync) remain proposals.
