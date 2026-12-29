# COVER — Design Q&A (Defense Log)

**Project:** COVER — Coverage Obligations, Versioned Evidence & Reminders
**Purpose:** These are the adversarial design-review questions asked during planning, with the answers given. They are the source of truth for correctness claims, explicit non-claims, safety gates and MVP boundaries. Where the honest answer is "not built yet," it is recorded that way.

**Status legend:** the Q&A below was answered during design/planning (before code existed). For what is now **implemented vs prototype vs proposed**, see [`STATUS.md`](../STATUS.md) and [`TODO.md`](TODO.md). Questions and answers are preserved as given.

**Numbering notes**
- Round 1: the original question list repeated 24–30 and scrambled 17–23. Questions are kept in numeric order 1–11, 17–30; duplicates answered once. Q12–16 do not exist in Round 1.
- Round 2: Q4 is missing from the source list; the trailing question inside Q10 ("how many processed correctly / manual intervention / silently wrong") is captured as Q11–Q12.

---

# Round 1 — Return-window & warranty tracker (30 questions)

Two notes before the answers: (1) 24–30 were listed twice; answered once. (2) A few earlier claims were too loose (serial numbers "extracted from invoices", claim packets improving success). The answers below correct those.

**Core principle behind every answer:** COVER never claims a guarantee it can't back. Every deadline is a **decision record** — `value + rule used + policy version + source snapshot + confidence + status` — computed from an explicit facts model. When inputs are missing or conflicting, the system **abstains into a review/confirmation state instead of guessing**. Abstention is a feature, not a failure.

---

## Policy & deadline correctness

### Q1. How can your system guarantee that the return deadline is correct when the same merchant offers different return policies for different products, sellers, delivery locations and promotional periods?

No system can *guarantee* correctness against a merchant's live policy — the merchant is authoritative. What COVER does instead:

- The rule model is multi-dimensional: `policy(merchant, product category/model, seller type — merchant-fulfilled vs marketplace seller, delivery state/region, sales channel, promo/event window, membership tier, purchase-date range)`.
- Extraction captures those dimensions from the invoice/email (seller name, "fulfilled by", ship-to state, SKU/model, promo lines, membership hints).
- Output is a decision: deadline + rule trace + policy version + source URL + snapshot date + confidence. If a required dimension is missing or ambiguous → `NEEDS_CONFIRMATION` with a link/checklist, not a guessed date.
- If forced to estimate, use the **shortest plausible window** (so reminders fire early, never late) and label it "conservative — verify."
- Accuracy is measured on *rule selection* separately from date arithmetic.

### Q2. What happens when an invoice contains an incorrect product name, missing delivery date or multiple products with different warranty periods? How does your system prevent incorrect deadlines?

- The ledger is **per line item**, not per invoice. A product name becomes a canonical product (GTIN/SKU/model parse → catalog/fuzzy match). Low-confidence match → category-level fallback + flag, or user confirms once and the correction is remembered per SKU/merchant.
- Delivery date precedence: delivery-confirmation email → carrier/tracking signal → user-entered → **fallback to order date** (earlier ⇒ conservative), always labeled with which source was used and whether it was an assumption.
- Accessories, bundles, and "extra warranty on registration" become their own line items/conditional entitlements with their own dates.
- Invariant: no deadline exists without provenance; anything uncertain is visible and reviewable.

### Q3. You claim to extract serial numbers and IMEIs from invoices. What happens when those identifiers are not included in the invoice? How will you associate a physical product with its actual warranty?

Most invoices don't carry serials, so:

- Serial acquisition paths independent of invoices: photo of the box label, device Settings screen, barcode/IMEI scan (with format + Luhn validation), existing warranty card, or the merchant's order page.
- Warranty identity is an explicit **provenance chain**: `line item → physical unit (serial) → entitlement docs`. Linking is a one-tap user action (prompted when generating a claim packet or closing in on expiry). Unlinked items still get invoice/delivery-anchored deadlines, flagged "serial not linked."
- Manufacturer serial lookups (Apple coverage, Samsung, Dell/HP/Lenovo pages) exist as **optional verification adapters**, never required and never trusted blindly — they break and rate-limit.
- Default anchor is invoice/delivery date unless an activation or registration date is known.

### Q4. How will your system distinguish between a manufacturer's warranty, seller warranty, extended warranty, accidental damage protection and paid protection plans?

They are never collapsed into one date. Each is a typed **Entitlement** record: `type, provider (brand / marketplace seller / insurer / card), term, start anchor, coverage scope, exclusions, claim channel, evidence document`.

- Detection sources: invoice line items ("extended warranty", "protection plan", "ADP", brand care plans), plan T&C documents, warranty cards, registration emails.
- Structured plan docs are parsed into fields; unstructured docs are stored whole with **candidate clauses flagged for human review** — no silent interpretation.
- The UI shows a coverage matrix (what each plan covers, which to claim under). Seller warranty is explicit for marketplace/refurbished purchases where claims go back to the seller, not the brand.

### Q5. What happens when an email says an order was delivered, but the actual delivery happened on a different date?

- Keep an append-only **delivery event ledger** — merchant email, carrier scan, user confirmation, proof photo. Nothing is overwritten; conflicts are displayed.
- Default anchor = merchant/carrier-confirmed delivery date (that's what the merchant uses for eligibility). If the email conflicts with carrier or user report, use the **earliest plausible** date for reminder scheduling so nothing is missed, and prompt "confirm the date you actually received it."
- A user-reported later date becomes an override with evidence, and the UI warns that the merchant may compute from their recorded date. Claims always cite the merchant-recorded date plus supporting proof.

### Q6. How will you detect a return-policy change that occurs after the purchase but before the return deadline?

- Policy versions are **immutable** with effective and snapshot dates. Each purchase is **pinned** to the version in force at purchase/delivery (promo windows are modeled as date-bounded versions).
- Monitoring produces a `PolicyChangeEvent`. Existing deadlines are **not rewritten**; the user gets a notice: "Policy changed on 5 Jan; your 20 Dec purchase remains pinned to the old rule — verify here." If the new policy is more favorable, it's surfaced as "possible extension — verify," never applied silently. Recompute happens only on explicit re-evaluation or new facts, and is audited.
- A test asserts old deadlines are byte-identical after a policy pack upgrade.

### Q7. Your policy pack is manually maintained. Who is responsible for continuously verifying policies across all supported merchants and product categories?

A solo portfolio project has no ops team, and pretending to cover "all merchants" would be dishonest. Mitigations:

- Narrow, explicit coverage: top ~8–12 merchants × common categories, each rule carrying `verified_on` and source URL; the UI shows coverage.
- Automated fetch + normalized diff generates **proposed** rule updates; a human reviews in an admin view and bumps `verified_on` (YAML in Git → PR review = audit trail).
- TTL per rule: stale rules get a `STALE` badge and any deadline derived from them carries a "verify" marker.
- Open-source community corrections with required source URL. In a commercial version, this is a funded policy-ops role — that's the real cost of the product, and it is stated plainly.

### Q8. How will you determine which policy applies when the merchant's general help page contradicts the product-specific policy displayed during checkout?

A documented, deterministic precedence hierarchy: **transaction-specific evidence** (checkout snapshot if saved, order email text, invoice terms) > **product/category-specific policy** > **general returns page** > generic fallback. Specific beats general. Conflicts are recorded, both sources shown ("general page says 10 days; headphones page says 7-day replacement-only"), the earlier/more specific rule drives reminders, and the record is marked `CONFLICT — verify`. The rule trace is in the audit log.

### Q9. Suppose Amazon changes its return policy tomorrow. How will your application identify the change and update existing purchases without incorrectly modifying their deadlines?

- Daily fetch → text normalization → content-hash + structural checks → diff → `PolicyChangeEvent` with detected/effective dates (if published). If the page redesigns or fetch fails, mark the rule stale rather than guessing.
- Existing purchases stay pinned → untouched. New purchases pick the new version. Affected users are notified. Only an explicit "re-evaluate with current policy" creates a new deadline version.
- Covered by a simulation test: swap policy pack v3→v4, assert existing deadline rows unchanged.

### Q10. What happens when the policy page is unavailable, outdated or inaccessible? Will the application still generate a deadline?

No guessing presented as fact. Tiers:

- Fresh snapshot → use it.
- Stale snapshot within TTL → use it with a `STALE` badge and snapshot date.
- Beyond TTL or never fetched → `UNRESOLVED`: link to the policy, ask the user to paste text or screenshot, allow manual entry. A generic "confirm your return window now" reminder fires soon after delivery.
- Bot-protection/robots blocks are respected — fall back to manual/community review. Claim packets never cite unresolved rules as fact.

### Q11. How do you establish that a warranty duration extracted from a brand's website applies to the exact product model and country?

- Rule key = `brand + model family (mapped from GTIN/SKU/model) + country of sale/use + channel (authorized retailer vs marketplace/grey import)`. Always use the brand's country-specific site.
- Seller + ship-to country come from the receipt; if mapping is uncertain or the seller isn't recognizable → `NEEDS_CONFIRMATION`.
- A physical warranty card (OCR'd) is the strongest source and takes precedence over the website. Serial lookup is best-effort verification. Unsupported brands fall back to "enter it manually + upload the card."

---

## Data integrity & operations

### Q17. How will you prevent duplicate purchases when the same transaction appears in an order confirmation email, delivery email and invoice attachment?

- One `Order` entity; confirmation, shipping, delivery, and invoice all resolve to the same order ID and become **events/documents under it**, not new purchases.
- Identity resolution order: `(merchant, order_id)` → `(merchant, invoice_no)` → fuzzy composite `(normalized product, amount, date ± window)` → review queue if ambiguous.
- Attachment byte-hash/near-hash dedupe; email-thread clustering. Conflicts (same order ID, different amount) are shown, never silently resolved.

### Q18. What happens if your scheduler crashes or the computer remains switched off when a reminder is supposed to be sent?

- Reminders are durable rows in SQLite (`due_at`, `state`, `attempts`, idempotency key). On startup, the worker runs a **catch-up sweep**: anything due while offline fires immediately, labeled "due now (missed earlier)." Nothing is lost.
- Two reminders per deadline (T-3, T-1) plus a final-day one give multi-day tolerance.
- Honest local-only limitation: if the machine is off for the entire window, no email fires. Mitigation: export `.ics` calendar events (live in the user's phone/cloud calendar) and an optional hosted mode running the same schedule server-side. A heartbeat surfaces "missed runs" and overdue states in the UI.

### Q19. How will you guarantee that reminders are not sent twice after a scheduler restart?

- Outbox pattern + **atomic claim**: a single `UPDATE ... SET state='sending', lease=... WHERE state='pending'` (CAS) ensures only one worker sends; unique key `(deadline_version, reminder_type, channel)` prevents re-creating the same reminder.
- Honest limitation: exactly-once over plain SMTP is impossible if the process dies between claiming and sending. The design chooses **at-least-once** in that narrow crash window (a missed reminder is far worse than a rare duplicate), retries only after lease expiry, and uses provider idempotency keys where supported (email APIs). For the stated scenario — a normal restart — double-sends are prevented by the ledger.

### Q20. Why did you choose SQLite for an application that potentially handles thousands of purchases and multiple users? What is your migration strategy?

- Thousands of purchases/users is tiny for SQLite (millions of rows are routine). For the local-first single-user mode it's the right call: one file, zero ops, backup = copy, WAL + busy_timeout, one writer.
- For hosted multi-user concurrency, SQLite is no longer the right tool — **hosted mode uses Postgres**. That's a deliberate two-mode design, not an accident.
- Portability: SQLAlchemy + Alembic migrations (versioned, auto-backup before migrate), `schema_version` table, no SQLite-specific SQL in the core, repository layer, JSON/CSV export. SQLite stays for local-first/self-hosted; Postgres is a config switch.

### Q21. How will your system handle multiple products in one invoice when each product has a different return deadline?

- Order → N line items; each line item carries its own category, rule, warranty, and deadline; partial/split deliveries can be recorded per line; invoice-wide windows still apply per item unless a product-specific rule overrides. Reminders are grouped into one digest per order to avoid notification spam. Claim packets are per line item.

### Q22. How will you maintain an audit trail when users manually override automatically calculated deadlines?

- Deadlines are **derived and immutable by version**: recomputation inserts a new `deadline_version` row; the current value is the latest. Overrides are append-only records: `who, when, old value, new value, reason, evidence file, rule/policy version in force`. The UI shows "changed 21 Dec by you: 'merchant confirmed on call'" and supports revert (as another version). Exports include the audit trail.

### Q23. How will you test the application against unseen invoice formats rather than only the synthetic documents created by your own team?

Synthetic-only testing would be circular, so:

1. **Consented real holdout corpus** (self, friends, pilot users who opt in to donate anonymised invoices) kept strictly out of parser development → per-merchant and unseen-merchant accuracy reported.
2. **Public diversity**: structured e-invoice standards (India GST e-invoice JSON, Factur-X/ZUGFeRD, Peppol), public invoice templates, licensed datasets with license checks.
3. **Robustness fuzzing**: rotations, scans, noise, compression, multi-page splits, layout variants.
4. **Design for unknown formats**: deterministic parser → generic extractor → optional LLM with strict schema validation and confidence → review queue. An unseen format should degrade to "needs review," not a wrong deadline.
5. Key metrics: **silent-error rate** (wrong field/deadline with no warning — target near zero) reported separately from auto-resolution rate, plus confidence calibration.

---

## Value, honesty & measurement

### Q24. What makes COVER fundamentally different from a combination of Gmail search, Google Calendar reminders and a spreadsheet?

Gmail search only finds emails if you remember to search; Calendar needs you to already know the date; Sheets need manual upkeep and don't react to policy changes. COVER's actual product is the **decision layer between facts and actions**: parse → resolve the applicable policy version across all those dimensions → derive per-line-item deadlines anchored on delivery → remind at the right time → assemble evidence-backed claim packets → audit everything. Honest caveat: for one purchase a spreadsheet works fine; COVER's value grows with volume, merchant variety, and forgetfulness — so the demo must show that volume/messiness.

### Q25. Why would someone trust COVER with sensitive shopping emails instead of simply entering purchase dates and warranty information into an existing reminder application?

Trust is earned by architecture, not promises:

- **Privacy tiers**: fully manual/local mode (no mailbox access at all), forward-receipts-to-an-address mode (exposes only receipts), or IMAP local mode (parsing on the user's machine). Email access is an **automation tier**, not a requirement.
- Data minimization: read-only, only messages matching invoice/order queries are fetched; store extracted fields + chosen documents, not whole mailboxes; tokens in the OS keyring; local DB; no telemetry; open-source so claims are verifiable; one-click export/delete; Docker self-host.
- Manual entry is the honest on-ramp; email ingestion is the convenience that makes it worth using.

### Q26. What is the actual technical innovation here? Is it primarily document extraction, a notification scheduler, a policy database or an invoice management system?

Not a research breakthrough — extraction, storage, and calendars are commodities. The contribution is a **policy-versioned entitlement/deadline engine** with:
(a) provenance-tracked extraction with confidence and abstention, (b) policy-as-versioned-data with dimensions, precedence, conflict records, and purchase pinning, (c) per-line-item deadline derivation with conservative fallbacks, (d) an idempotent reminder outbox + full audit trail, (e) claim-packet assembly.
The innovation is correctness engineering and product framing ("abstain instead of guess"). On a resume: "policy-versioned deadline decision engine," not "AI."

### Q27. How will you demonstrate that COVER saves users money rather than merely reminding them about deadlines?

Instrument a funnel: reminder → user action ("start return" / "file claim") → confirmed outcome with amount recovered (refund, replacement value, repair cost covered) + a separate "would you have missed this without the reminder?" self-report. Never blur the two: report **confirmed saves** and **self-reported prevented misses** separately. At signup, a baseline survey asks about missed windows/lost receipts in the past year. Pilot: before/after missed-deadline count and recovered value over 4–6 weeks. "Potential value at risk" can be shown as exposure, explicitly not savings. Attribution is imperfect without a counterfactual — state that rather than overclaim.

### Q28. What happens when a user receives a defective product but the merchant refuses the claim despite the application generating a claim packet?

COVER is not a guarantor; refusals are sometimes legitimate. On refusal it records outcome + reason, compares it against the policy snapshot the deadline relied on (if the refusal contradicts the cited rule, it drafts an appeal quoting the source and date), guides escalation channels (India: National Consumer Helpline, e-Daakhil consumer forum, RBI Ombudsman for card/payment disputes), and routes any evidence that the rule was wrong back into the policy pack with an audit entry. Success metric = quality of evidence + best next action, not guaranteed payout.

### Q29. Does generating a claim packet actually improve the success rate of warranty claims? What evidence supports this claim?

There is **no evidence yet — it's a hypothesis to test.** What's defensible is that warranty/return processes generally require proof of purchase, order ID, and serials, and incomplete documentation causes back-and-forth. The pilot tests it: alternate claims (packet vs user-written) or before/after, measuring first-response acceptance, time-to-resolution, and approval rate — with the caveat that small samples are directional only. No improvement is claimed until that data exists.

### Q30. How will you measure the application's real-world accuracy and usefulness?

- **Accuracy:** field-level precision/recall on the consented holdout; rule-selection accuracy; deadline exact-match vs ground truth; **silent-error rate** (wrong and unflagged, target ≈0); abstention/review rate; confidence calibration; user-correction rate by merchant (reveals parser/policy gaps).
- **Usefulness:** activation (first receipt → first deadline), deadlines tracked, reminders acted on, returns/claims completed before deadline, confirmed savings, missed-deadline incidents, retention, time saved, claim resolution time, NPS.
- **Ops health:** policy staleness, override reasons (treated as rule-gap reports feeding corrections), review-queue backlog.
- Everything instrumented locally and only with consent; benchmark table + pilot results published in the README.

---

**Interview/viva through-line:** "We don't pretend to guarantee; we model facts, versioned rules, and uncertainty explicitly, and we measure silent-error rate." The weakest honest spots to state before an interviewer finds them: manual policy curation at scale, serial association, unseen-format coverage, and unproven claim-success impact.

---

# Round 2 — Architecture, evidence, timing & honesty (20 questions; Q4 missing, Q11–Q12 folded into trailing Q10)

**Housekeeping notes from the answer:** Q4 is missing from the list; **Q11–Q12 appear to be the trailing question inside Q10** ("how many processed correctly / needed manual intervention / silently wrong") — answered as its own section. Most important: **nothing is implemented yet** (project directory empty at the time of this round), so where asked "can you demonstrate X," the truthful answer is "not yet — here is the executable acceptance test that will demonstrate it and the deliverable it gates."

---

### Q1. What evidence proves your selected policy is the correct contractual policy?

Proof in the strict legal sense isn't something software can produce — the contract is between buyer and seller. What COVER can produce is a **weighted evidence hierarchy** with provenance:

1. **Transaction-specific terms** (strongest): order confirmation email, invoice terms, checkout terms the user saw/accepted (captured via saved screenshot/extension or attached by user). Stored as immutable evidence with origin and timestamp.
2. **Product/category-specific policy page in force at purchase** — archived snapshot: raw HTML + normalized text + SHA-256 + URL + retrieval timestamp + HTTP metadata, committed to Git (signed, auditable).
3. **Seller/channel terms** (marketplace seller policies, refurbished terms).
4. **General help page** (weakest page-level evidence).
5. **Statutory overlay**: consumer law rights that merchant terms cannot waive (e.g., India CPA 2019 / E-Commerce Rules 2020 display requirements; EU Sale of Goods Directive). The system records jurisdiction and flags where a clause may be unenforceable — it surfaces, it doesn't practice law.

Every rule maps to a **quoted evidence span** in a snapshot ("7 days" → the exact sentence + page + snapshot hash), and every deadline carries an `evidence_strength` label: `TRANSACTION_CAPTURED` / `POLICY_SNAPSHOT_AT_PURCHASE` / `CURRENT_POLICY_INTERPRETED` / `USER_CONFIRMED` / `UNRESOLVED`. Dispute bundle = snapshot + quote + invoice + order email. Honest limit: if nothing captured what was shown at checkout, the system says so rather than claiming proof.

### Q2. How do you handle retroactive policy corrections? Suppose your system pins an incorrect policy version to a purchase. Two weeks later, you discover that the original policy snapshot was incomplete or incorrectly interpreted. How do you correct the deadline without destroying the original audit history or misleading the user about their previous reminders?

- **Nothing is overwritten or deleted.** Deadlines are immutable `deadline_version` rows; corrections append a new version that `supersedes` the old one with `reason`, `evidence`, `discovered_by`, `approved_by`. The model is **bitemporal**: *valid time* (what the policy actually said, when) vs *transaction time* (what the system believed, when). Both are queryable forever.
- **Correction workflow:** dry-run recompute → diff report (old → new date per affected purchase, counts, which reminders already fired) → human approval → apply → notify. Never silent.
- **Reminder integrity:** sent reminders stay in the log attached to the old version, shown as "sent 12 Dec based on v2 (superseded 26 Dec)." New reminders are keyed to the new `deadline_version`, so they don't collide or duplicate. If the corrected deadline moved *earlier* and is near/imminent → immediate high-priority alert ("previous date was wrong; your real deadline is X; may still be claimable — contact merchant"). If it moved *later* → "you have more time than we told you." If a deadline was already missed based on the wrong date, mark it `POTENTIALLY_MISSED_DUE_TO_CORRECTION` and surface recovery steps.
- **Scope guard:** only purchases pinned to the erroneous version are recomputed; unaffected purchases untouched. Correction rate and causes are tracked metrics; batch corrections require approval and are covered by tests asserting old versions remain queryable byte-identical.

### Q3. How do you resolve overlapping entitlements? Suppose a laptop has: one-year manufacturer warranty, two-year extended warranty, one-year accidental damage protection, six-month seller warranty. How does the system determine which entitlement should be activated for a particular failure, especially when coverage periods overlap but exclusions differ?

The system never collapses them to one date and never globally "picks one." Each is an **Entitlement** with: provider, coverage scope, exclusions, term definition (`start_anchor`: purchase date vs end of base warranty; `concurrent_with`), deductible, claim channel, required registration, evidence document. Terms come from plan documents; if we don't have them, we don't infer — we ask/flag.

At claim time, a short **incident intake** (what failed and how: drop/liquid/spontaneous/wear) produces an **eligibility matrix**:

| Incident | Manufacturer | Extended | ADP | Seller (6 mo) |
|---|---|---|---|---|
| Spontaneous board failure, month 8 | ✅ eligible (defect) | check start-anchor | ❌ excludes defects | expired |
| Cracked screen from drop, month 5 | ❌ accidental excluded | depends | ✅ eligible | n/a |
| Same defect, month 3 | ✅ | ✅ if concurrent | ❌ | ✅ (if defect) |

Each cell cites the clause. Then a **recommended claim order** based on explicit rules: cover the incident with the entitlement whose scope matches best; prefer defect coverage for defects (don't consume an accidental-damage allowance on a manufacturing defect); prefer zero-deductible; check the soonest-expiring first; surface registration/serial requirements. The claim packet records which entitlement was invoked and why, and the outcome feeds back. Key uncertainty (e.g., whether extended starts after base warranty or concurrently) is stored per plan from the plan's text — never assumed universally.

### Q5. How will you prevent confidence scores from creating false trust? A parser might report 95% confidence in an incorrect product match. How will you calibrate confidence scores against actual errors, and what evidence establishes that 95% means anything meaningful?

A raw model/parser confidence (especially an LLM's self-reported one) is **not used as truth**. It's replaced by empirically calibrated confidence:

- **Calibration set + reliability diagram:** bin predictions by score, measure observed accuracy per bin, apply isotonic/Platt calibration. A displayed "95%" is only shown if history says "in this band, accuracy was X% on n=N." No calibration data for that merchant/field → show `uncalibrated`, not a number.
- **Conformal risk control for auto-accept:** threshold on a nonconformity score calibrated on holdout to bound the error rate **among auto-accepted items** at a chosen α (e.g., ≤0.5%). Requires exchangeability — so calibrate per merchant/category group, and fall back to conservative thresholds when group samples are small.
- **Independent corroboration for product match:** exact GTIN/SKU/model match > model-number match > fuzzy name. Disagreement between signals = automatic review, regardless of score. A 95% name match to a different category is flagged and confirmed.
- **UI honesty:** qualitative states first (`matched by SKU`, `matched by name — confirm`, `unknown`), provenance snippet always visible, numeric accuracy only where calibrated. Confidence never single-handedly triggers an authoritative deadline; actions have separate thresholds.
- **Monitoring:** live correction rate per confidence bin detects drift; periodic recalibration; reliability diagram published in the eval report. If 95% turns out wrong, that's a calibration failure detected through the correction-rate monitor and fixed via threshold — not something the UI hides.

### Q6. What is your benchmark for the complete pipeline? What are your actual target thresholds? For example, would you accept 95% product extraction accuracy, 90% delivery-date extraction accuracy, 85% automatic policy resolution? At what point does the application become unsafe to rely on?

Targets are set **per stage** and measured only on a consented holdout, with confidence intervals (Wilson lower bound; minimum n per cell):

| Stage | Auto-accept target | Coverage target | Silent-error gate |
|---|---|---|---|
| Product line-item match | precision ≥ 99% (95% LB ≥ 98.5%) | ≥ 90% on supported merchants | harmful silent ≤ 0.2% |
| Price / order ID / invoice no. | ≥ 99.5% | ≥ 95% | ≈ 0 |
| Purchase date | ≥ 99.5% | ≥ 98% | ≈ 0 |
| Delivery date | ≥ 99% when auto-extracted | ≥ 90% of docs that contain it | harmful silent ≤ 0.2% |
| Policy rule selection | ≥ 98% | ≥ 80% supported merchants/categories | harmful silent ≤ 0.2% |
| Deadline arithmetic | 100% by unit/property tests | — | 0 |
| Reminder delivery | no loss ever | — | duplicates only in documented crash window |

Definitions that matter: **harmful silent error** = deadline later than reality (user could miss) with no warning. Wrong-in-the-safe-direction (earlier) is a quality issue, tracked separately. "Correct or correctly flagged for review" should be ≥ 99.5–99.8% of all items; review is acceptable, silent wrong is not.

**Unsafe to rely (degradation triggers):** if a merchant/category segment's calibrated harmful-silent-error upper bound exceeds **1%**, or auto-accept precision LB drops below **98%**, or its policy is stale/unsupported → auto-accept is **disabled for that segment** and the app switches it to mandatory user confirmation ("verify on merchant page") rather than shipping risky deadlines. End-to-end launch gate: pilot audit of ≥ 200 purchases with zero harmful silent errors > 0.5%, otherwise review-only mode. These are starting targets to be revised by pilot data — not claims of achieved performance.

### Q7. Your policy monitoring depends on fetching merchant websites daily. What happens when a website changes its HTML structure without changing its actual policy? How will you distinguish a genuine policy modification from a website redesign?

Never diff raw HTML. Pipeline: fetch/render (headless where JS is needed) → boilerplate stripping (readability) → canonicalize → **extract the semantic policy model** (structured rules + clause text + quote spans) → compare models.

- Redesign, same text: rule model identical → **no policy change event**; instead a low-severity `LAYOUT_CHANGED_CONTENT_SAME` signal so maintainers know selectors may need updating. Snapshots still archived.
- Real change: material diff in structured fields or clause text (days, exclusions, categories, effective dates) with quoted evidence → `PolicyChangeEvent` for human review. Minor wording/formatting diffs flagged as editorial, not automatic.
- Extraction failure after redesign (no anchor spans, confidence collapse) → **never** emit a change event; mark the rule `VERIFY_REQUIRED`/stale and alert. Old pinned rules and existing deadlines untouched.
- Tested with **golden fixtures**: a redesigned-HTML-same-content page asserting zero change events, and a content-change fixture asserting one event.

### Q8. How will you handle a policy that changes multiple times during a single purchase's return period? Which version applies if the merchant publishes a new policy, temporarily reverses it and then publishes another version?

- Policy versions are immutable with `effective_from`/`effective_to` intervals. Multiple changes, a reversal, and another change simply form a timeline: v1 → v2 → v3 (reversal of v2) → v4.
- The purchase stays **pinned** to the version in force at the contract reference point (order date or delivery date — recorded per merchant in the policy pack based on the policy's own wording). Later changes during the return window do not churn the deadline; the UI shows the timeline so the user sees the flux and the pin rationale.
- A back-dated or late-discovered version only affects a purchase if its effective interval actually covers that purchase's pin timestamp — and then it's handled as a **correction** (Q2): dry-run diff, approval, notice, preserved history.
- If a merchant's own terms say the current policy governs existing orders, the system still doesn't silently move the deadline: notice + conservative earlier reminder + "verify" link.

### Q9. Your application has local-first and hosted modes. How will you prevent inconsistent deadlines when users switch between them or synchronize multiple devices?

Design principle: **deadlines are never synced as state — they are recomputed deterministically from synced inputs.**

- Synced objects are append-only events/facts: documents, extracted fields, delivery events, user overrides, pinned policy version IDs. Each has UUIDv7 + device ID + logical clock; concurrent conflicting overrides are both retained and surfaced ("changed on two devices — choose"), with deterministic tie-break and full audit. Never destructive merge.
- Policy packs ship as **signed, versioned bundles**; purchase records embed/reference their pinned version so an offline device can still recompute the identical deadline. Missing newer bundle → "policy update required" rather than computing with stale rules.
- Determinism is a testable property: same event log + same policy bundle ⇒ identical deadlines (property test replaying shuffled/interleaved event orders).
- Reminders: **single designated sender** via lease/lock in hosted mode; local instance suppresses sends when hosted sender is active; shared idempotency key `(deadline_version, type, channel)` in the synced outbox prevents cross-device duplicates.
- Local→hosted switch is a **one-time export/import with a sequence cutoff**, not dual-write. Schema version checked on import/sync with migrations.

### Q10. How will you protect the application against malicious or manipulated invoice documents? Invoices are external inputs. What prevents a specially crafted PDF from exploiting the extraction pipeline or causing unsafe processing?

Treat every uploaded document as untrusted input:

- **Sandboxing:** size/type/page caps; parsing and OCR in an isolated subprocess/container with no network, read-only FS, CPU/memory/time limits (rlimits/seccomp); no JavaScript execution, embedded files, macros, or XFA handling; reject encrypted/odd PDFs; keep parsers patched; fuzz the parser with malformed-PDF corpora; randomize/temp paths, no shell interpolation.
- **Prompt injection (if LLM used):** extracted text is **data, never instructions**; deterministic parsers first; LLM runs with no tools/network, strict JSON schema, output validated and cross-checked against deterministic fields and arithmetic (line totals vs invoice total); any instruction-like content is ignored and logged. Schema whitelisting means injected text can't change control flow.
- **Semantic forgery:** a realistic fake invoice can't be detected by format alone. Mitigations: verify email authenticity headers (SPF/DKIM/DMARC), cross-check order ID against merchant confirmation emails, flag anomalies (mismatched totals, duplicate IDs, implausible dates), require user confirmation for deadlines derived from unverified or suspicious documents, and never "attest" document authenticity — the claim packet ships the original file unchanged with provenance metadata and marks it `USER_UPLOADED_UNVERIFIED`.
- **Impact limits:** the app never makes payments or sends claims automatically; worst case of a forged invoice is bad reminders, contained by confirmation and audit.

### Q11–Q12 (trailing question inside Q10). How many were processed correctly, how many required manual intervention, and how many produced incorrect results without warnings?

Truthful answer at the time: **0 — nothing is implemented and no corpus has been evaluated**; any number would be invented. The evaluation report schema that must be produced before any "accuracy" claim:

```
Evaluation run: corpus hash, policy pack version, date
Per merchant × per field:
  auto-accepted correct | auto-accepted WRONG (silent) | flagged→review
  (review outcome: resolved correct / rejected) | abstained
  n, precision, Wilson LB, coverage, correction rate, calibration bins
End-to-end purchases:
  deadlines correct-auto | correctly flagged | harmful silent wrong
Reminders: sent | lost | duplicated (by crash stage)
```

This report is generated by the harness, committed with each release, and published in the README; pilot counts (processed, manual, silent) go in the same table. Current state remains 0 until Phase 2 (`P2-05`, `P2-10`) and pilot (`P3-08`) populate it.

### Q13. Can you demonstrate a real policy change being detected, reviewed, versioned and applied to a new purchase without modifying existing purchase records?

Not demonstrable at the time of asking; the executable acceptance test (CI integration test + README demo) will be:

1. Seed policy pack v1 (merchant X: category Y, 7-day return) and purchase P1 pinned v1 → deadline D1.
2. Fixture "changed page" (10 days, with effective date) + "redesigned page, same text" control.
3. `cover policy sync` → emits `PolicyChangeEvent` with quoted diff; no event for the redesign fixture.
4. Review step (`cover policy approve <event>` or admin UI) → creates PolicyVersion v2 + Git commit + snapshot hash.
5. New purchase P2 (order date in v2 effective range) → resolves v2 → D2 ≠ D1.
6. Assert P1's deadline rows, pinned version, and audit trail are byte-identical to before (`test_policy_upgrade_does_not_mutate_existing`); `cover audit P1` shows unchanged provenance. Demo output = before/after CLI transcript + SQLite diff.

This is MVP scope, not a stretch goal (delivered by P1-08/P1-10, extended by P2-08).

### Q14. Can you demonstrate your system recovering from a crash at different stages of reminder processing, without losing reminders or generating unintended duplicates?

Executable fault-injection suite using a fake SMTP/API sink that records sends:

- Stages: (a) due, before claim; (b) after atomic claim (`pending→sending` with lease), before send; (c) after send, before commit to `sent`; (d) after `sent` commit; (e) mid-batch.
- Kill the worker (`SIGKILL`/`os._exit`) at each stage, restart, run catch-up sweep. Assert matrix: **lost reminders = 0** at every stage; **duplicates = 0** for (a), (b), (d), (e); stage (c) is the documented unavoidable at-least-once window on plain SMTP — handled by deterministic `Message-ID`, provider idempotency keys where the channel supports them, and duplicate-flagging if it occurs. Test asserts exactly that contract (`duplicates ≤ 1 and labelled` only for stage c).
- Randomized fault injection (property-based, random kill points over 1,000 runs) in CI. Demo = the generated matrix table printed by the suite.

### Q15. Can you show a complete warranty claim workflow using an actual product's documentation, including identifying the applicable entitlement and producing the required evidence packet?

Acceptance demo (after MVP): use a real product's documents (own or consented anonymised: invoice PDF, warranty card, extended-plan T&C, serial/box photo) for a laptop with overlapping entitlements. Walkthrough: ingestion → line items → entitlements with parsed terms/exclusions → incident intake ("hinge cracked after drop" vs "won't power on") → eligibility matrix with clause quotes → chosen entitlement + rationale → **evidence packet PDF**: original invoice (unchanged), warranty/plan excerpts with page + quote, serial/box photo, incident description/photos checklist, draft claim email with order ID/serial/timeline/ask, portal-step checklist → log outcome. Refusal branch records reason and drafts appeal. Repo contains the anonymised fixture set + golden test asserting the expected entitlement choice for each incident scenario. Until that exists, it's a plan, not a claim (P3-04, P3-05).

### Q16. How will you deliver all these components within your actual development timeline without sacrificing testing and reliability?

Honest re-scoping: the earlier "4 weeks" covered a narrow happy-path MVP; the full list of properties discussed here is 2–3 months of solo product work. So the plan ships a **tested kernel first** and timeboxes everything else:

| Phase | Deliverable | Cut/Deferred | Tests gate |
|---|---|---|---|
| Wk 1 | Domain kernel: facts, line items, policy pack schema + versions, rules engine w/ precedence/provenance, deadline versions, overrides/audit, bitemporal corrections | Email, OCR, UI | Invariant/property tests, 100% arithmetic |
| Wk 2–3 | Ingestion (mbox/folder PDFs) for 2–3 merchants + generic; review queue; CLI + minimal web; eval harness with holdout | Gmail API, OCR, LLM fallback, >3 merchants | Eval report meets Q6 gates or segment disabled |
| Wk 4 | Reminder outbox + catch-up + fault-injection suite; ICS; claim packet v1 | WhatsApp, hosted | Q14 matrix passes |
| Wk 5–6 | Policy monitor: fetch, semantic diff, review CLI/UI, Git versioning + Q13 & Q7 demo tests; correction flow; pilot with 3–5 users + metric instrumentation | Multi-device sync, Postgres hosted mode, serial lookups, plan T&C parsing beyond structured | All acceptance demos green; 20% buffer |

Anything not in a phase is explicitly "proposed" in `STATUS.md`. Definition of done = code + tests + eval evidence, not code alone. (The concrete task-level version lives in `ROADMAP.md` / `TODO.md`.)

### Q17. What is the smallest version of COVER that independently demonstrates its claimed technical contribution?

"COVER Kernel" — ~1–2 weeks, no email, no OCR, no LLM, no hosted mode:

- CLI + SQLite: `purchase add` (JSON/CSV or one fixture invoice), `deadline show`, `override`, `audit`.
- Policy pack YAML: 2 merchants × 2–3 categories with versions, effective dates, dimensions, precedence/conflict rules, citation spans.
- Rules engine: dimension resolution, precedence, pinning, abstain/`NEEDS_CONFIRMATION`, conservative fallback, bitemporal correction flow (dry-run → approve → notice), immutable deadline versions + audit log.
- Policy sync against local HTML fixtures: semantic diff → change event → review/approve → new version; old purchases untouched.
- One test script demonstrating: seller/category/promo dimension selection, conflict precedence, pinning across policy upgrade, correction transparency, abstain on missing facts, override audit.

That exercises every claimed mechanism; everything else (email, UI, OCR, claim PDF) is distribution and convenience. (Delivered by Phase 1 in `ROADMAP.md`.)

### Q18. Which features are already implemented, which are prototypes, and which exist only as architectural proposals?

- **Implemented: none** (at the time of asking). Repo was empty; everything was design.
- **Planned first milestone (build to "prototype→tested"):** kernel, policy versions/sync/review, deadline engine, provenance/override/audit, correction flow, reminder outbox + fault tests, 2–3 merchant parsers, eval harness, claim packet v1, CLI + minimal UI.
- **Architectural proposals only:** OCR, LLM fallback, Gmail API, WhatsApp, multi-device sync, hosted/Postgres mode, manufacturer serial lookups, unstructured plan-T&C parsing, community policy packs, fraud hardening beyond basic sandboxing.
- A `STATUS.md` (feature → implemented/prototype/proposed → test link → evidence) must be maintained so the README can never overstate. (Note: Phase 0 docs were the only completed work; see `COMPLETED.md`.)

### Q19. If you remove OCR, LLM extraction, multiple email integrations and hosted deployment, does the project still demonstrate meaningful technical innovation?

Yes. Those are commodity ingestion/convenience features; removing them actually improves the security story (no prompt-injection surface, no mailbox integration risk). The claimed contribution lives entirely in the kernel: versioned policy-as-data with multi-dimensional resolution and conflict precedence, purchase pinning + bitemporal corrections, abstain-instead-of-guess deadline computation, line-item entitlement reasoning, provenance/audit, and an idempotent reminder outbox. None of that needs OCR, an LLM, email APIs, or cloud hosting — it's demonstrable from CLI fixtures. The differentiator vs Gmail/Calendar/Sheets was never extraction; it was the decision-and-audit layer.

### Q20. What is the biggest technical risk that your current architecture has not solved, and what is your fallback if that approach fails?

**Policy acquisition and interpretation at scale.** Merchant policy text is heterogeneous, dynamic, JS/login-walled, category- and seller-specific, and often ambiguous; semantic change detection can fail or misinterpret. This is a data-ops + NLP problem that no amount of architecture eliminates — it's also where the product either earns trust or loses it.

Layered fallbacks, in order:
1. Narrow, explicit coverage (few merchants/categories) with human-reviewed rules + citation spans; stale rules automatically flagged.
2. When automated extraction/interpretation fails → `UNRESOLVED`/`VERIFY_REQUIRED`; user pastes policy text/screenshot or confirms; system computes and audits from that user-confirmed input (still delivers deadline math, timeline, reminders, packet).
3. If maintenance cost still can't be sustained → degrade gracefully to a **user-confirmed policy picker with automatic computation/reminders/audit/claim assembly** — still genuinely useful and honest, and it removes the unverifiable part.

Secondary risk, same treatment: unseen invoice formats → review queue rather than silent errors; if extraction proves unreliable, manual entry becomes the primary path and extraction is an optional accelerator.

---

**Through-line across both rounds:** the defensible portfolio claim is **"a provenance-and-audit engine that abstains instead of guessing, with measurable silent-error rates"** — not "AI reads your receipts." Every planned demonstration in Round 2 maps to a concrete task in `ROADMAP.md` (see the claim → deliverable map there).

