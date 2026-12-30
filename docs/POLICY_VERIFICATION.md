# Live policy verification review (P2-13) — evidence & findings

**Review date:** 2026-12-30 (UTC) · **Reviewer:** COVER maintainer (AI-assisted fetch + human review required)
**Status:** *evidence captured; verified public pack for Amazon.in + Flipkart implemented 2026-12-30* (`fixtures/policy_pack/verified_public.yaml`, migration v3 `product_policy_tag`; Myntra pending rendered snapshot; seller/fulfilment caveat still documented-only). The synthetic demo pack (`fixtures/policy_pack/core.yaml`) is unchanged and remains **demo-only**.

## How this was collected

`python scripts/fetch_policy_evidence.py` fetched the public help pages below with a normal browser User-Agent, archived the **gzip of the raw response bytes**, extracted the visible text, and recorded HTTP status / byte count / SHA-256 in `verification/snapshots/manifest.json`. Snapshots are review evidence only; refetch them and diff before relying on them.

| Snapshot | Merchant | URL | HTTP | Bytes | SHA-256 (prefix) | Text lines with policy keywords |
|---|---|---|---:|---:|---|---:|
| `amazon_in_returns_policy_202111910` | amazon_in | https://www.amazon.in/gp/help/customer/display.html?nodeId=202111910 | 200 | 355,572 | `9ae36ac1f88bae0c…` | 136 |
| `amazon_in_replacement_policy_202111750` | amazon_in | https://www.amazon.in/gp/help/customer/display.html?nodeId=202111750 | 200 | 327,145 | `eb3609e3faa1c075…` | 43 |
| `flipkart_returns_policy` | flipkart | https://www.flipkart.com/pages/returnpolicy | 200 | 270,280 | see `manifest.json` | 80 |
| `myntra_faqs` | myntra | https://www.myntra.com/faqs | 200 | 433,497 | see `manifest.json` | **0 — JS-rendered shell** |

Files: `verification/snapshots/<slug>.html.gz` (raw), `<slug>.txt` (visible text), `manifest.json` (hashes/metadata).

## Findings (quoted from the archived snapshots)

### Amazon.in — return window is set on the product display page, not by a universal rule

- *"Customers should check the display page for Return / Replacement policy applicable to the specific product before purchase."* — Returns Policy (return policy types section).
- *"Products marked as \"non-returnable\" on the product detail page cannot be returned."* — Returns Policy.
- *"Most items purchased from sellers listed on Amazon.in are returnable within the return window, except those that are explicitly identified as not returnable."* — Returns Policy.
- Policy types the general page explicitly lists (each is a **product-page tag**, not one global rule):
  - `7/10 Days Service Centre Replacement` — brand provides repair/refund/replacement after inspection.
  - `7/10 Days Replacement by Brand` — brand technician inspection → repair or replacement.
  - `7/10 Days Replacement` — *"eligible for free replacement, within 7/ 10 days of delivery"* for damaged/defective/wrong items.
  - `10/30 Days Returnable` — *"eligible for free return or replacement, within 10/ 30 days of delivery"*.
  - `10 Day Free Returns & Exchange` — return within 10 days, exchange or full refund.
  - `Non-Returnable` — not eligible for returns; damaged/defective/wrong delivery gets refund or free replacement; the page also states a 5-day contact window for damaged/defective **non-returnable** products.
- Replacement constraints (Replacement Policy):
  - *"Fulfilled by Amazon items, Prime eligible items and few Seller Fulfilled items are eligible for free replacements."*
  - *"Items within return window and in stock (exact same item) with same seller are eligible for free replacement."*
  - *"If an eligible item is out of stock from the same seller, it cannot be replaced. Only a refund against the returned item will be issued."*
  - Seller-Fulfilled: a replacement can only be created if the **same seller** has the product; otherwise contact seller for refund.
- Other exceptions on the page: international customers are not eligible for returns (5-business-day refund contact rule); account history/returns misuse can affect eligibility; return processing fees may apply; product must be in original condition with box/tags/accessories.

### Flipkart — product-page policy prevails over the general category table

- *"All products listed under a particular category may not have the same returns policy. For all products, the returns/replacement policy provided on the product page shall prevail over the general returns policy."* — Returns Policy (Part 1 intro).
- *"For all products, the policy on the product page shall prevail."* — non-returnable categories note.
- The general table mixes many windows/actions across categories: 10 days Refund or Replacement (e.g., Home: Pet Supplies & Rest of Home), 7 days Replacement only, 7 days Service Center Replacement/Repair only, 2 Days Refund only, 7 days Refund only; some categories are No Returns; installation-dependent products are eligible only after installation by authorized personnel; only one replacement is typically provided.
- The static page renders the category table as DOM tables; a clean category→window→action transcription still needs table-aware extraction + review.

### Myntra — static page is a JS shell

- `/faqs` returned 200 with 433 KB but **zero** policy-keyword lines in visible static text (client-rendered app). No Myntra rule is verified here. Needs a browser-rendered snapshot (manual save or headless browser with JS) before any rule can be marked verified.

## What this means for COVER

1. **The synthetic demo pack is not real policy truth.** `core.yaml` assigns fixed rules such as "headphones: 7-day replacement-only" and "laptops: 7-day refund" — real Amazon/Flipkart pages explicitly defer windows/actions to the **product display page**. Keep `core.yaml` labelled synthetic/demo-only (it drives deterministic tests and the eval harness).
2. **A real verified pack needs a new dimension: `product_policy_tag`** (the return policy shown on the product page, e.g. `7_days_replacement`, `10_days_returnable`, `30_days_returnable`, `10_days_exchange`, `non_returnable`, `service_centre_replacement`). Resolution must prefer the product-page tag over category/general rules and abstain (`NEEDS_CONFIRMATION`) when the tag is unknown.
3. **Fulfilment/seller matters for replacement eligibility** (Amazon: Fulfilled-by-Amazon/Prime/same seller/exact same item; Flipkart: seller-provided scheme). Add a seller/fulfilment dimension or caveat to replacement deadlines.
4. **Non-returnable is not a 0-day deadline** — it is "no return window" plus a damaged/defective exception path where applicable (e.g., Amazon's 5-day contact window for damaged non-returnable items).
5. **Merchant-discretion exceptions cannot be precomputed** (returns-misuse account history, processing fees, international orders, installation preconditions) — surface as caveats on the rule/deadline, not guarantees.

## Verified pack build (implemented 2026-12-30 — P2-13a Part 1)

- **Schema migration v3:** `line_items.product_policy_tag` and `policy_versions.product_policy_tag` (default `*`) added; resolver matches the tag as a dimension with its own specificity slot above category/promo/seller; missing tag with tag-specific rules present → `NEEDS_CONFIRMATION` (`product_policy_tag_unknown`), no matching tag → `UNRESOLVED` (`no_policy`, review item, no deadline). Monitor approvals and corrections preserve the tag dimension; `policy validate` checks it.
- **`fixtures/policy_pack/verified_public.yaml`** (separate from the synthetic demo pack; `cover policy validate` → OK, 13 versions, 0 warnings; raw snapshots under `fixtures/policy_snapshots/verified/`):
  - Amazon.in (5 tags, return/replacement windows only — **no warranty durations asserted**): `amazon_replacement_7`, `amazon_replacement_10`, `amazon_returnable_10`, `amazon_returnable_30`, `amazon_exchange_10`.
  - Flipkart (8 tags): `flipkart_replacement_7`, `flipkart_replacement_10`, `flipkart_refund_replacement_10`, `flipkart_exchange_10`, `flipkart_refund_2`, `flipkart_refund_7`, `flipkart_refund_replacement_7`, `flipkart_service_centre_7`.
  - Each rule: `precedence: 95`, `effective_from: 2026-12-30`, `verified_on: 2026-12-30`, `ttl_days: 30`, verbatim citation from the snapshot, `start_anchor: delivery_date`, snapshot SHA-256 computed at import.
  - Non-returnable product-page tags are intentionally **not** encoded as deadlines (an explicit non-returnable/no-deadline state is still a schema follow-up).
- **Setting the tag:** `cover product set-policy-tag --line-item ID --tag amazon_replacement_7 [--as-of DATE]` or `"product_policy_tag"` in purchase JSON. Changing a tag appends recomputed deadline versions (`supersedes_id`, audits `line_item.policy_tag.set` + `deadline.recomputed`, pending reminders cancelled, old versions kept, `no_policy` review resolved).
- **Precedence proof:** with both packs loaded, a tagged line item resolves the verified tag rule (e.g. 30-day returnable) over the demo category rule; the demo pack alone still resolves when no tag is set (synthetic behaviour unchanged).
- **Tests:** `tests/test_verified_pack.py` (7 tests) — pack validation/import, Amazon + Flipkart tag resolution and dates, missing/unknown tag abstention, verified-over-demo precedence, re-tag superseding history + reminder cancellation, CLI workflow.

## Still pending for P2-13 (residual, documented in `docs/TODO.md`)

- **Myntra**: `/faqs` needs a browser-rendered snapshot before any rule can be verified (current static fetch has no policy text).
- **Seller/fulfilment dimension** for Amazon/Flipkart replacement eligibility (same seller + exact item in stock; Fulfilled-by-Amazon/Prime/Seller-Fulfilled) — currently documented caveat, not a rule dimension.
- **Explicit non-returnable state** and damaged/defective exception paths (e.g. Amazon's 5-day contact window for damaged non-returnable items).
- **Freshness:** TTL is 30 days; re-run `python scripts/fetch_policy_evidence.py`, diff SHA-256, and add new versions rather than editing existing ones.

## Purchases outside Amazon.in / Flipkart (or with an unknown product-page tag)

With the **verified-only** database (`cover --db verified.db init --pack fixtures/policy_pack/verified_public.yaml`):

- A purchase from any other merchant (Myntra, Croma, a local store, an unknown website) or a tagged merchant without a recognised `product_policy_tag` has **no matching policy version** → resolver returns `UNRESOLVED` (`no_policy`), **no deadline is created**, and a `no_policy` review item is opened for that line item (visible in `cover reviews`, `cover deadline list --all`, the web review queue, and the dashboard empty state). Nothing is guessed from a similar merchant or tag.
- The order, line items, invoice evidence, claims/entitlements still work. You can:
  1. **Set the product-page tag** if the merchant is covered but the tag was missing: `cover product set-policy-tag --line-item ID --tag <covered tag>` → deadlines are computed and the `no_policy` review is resolved.
  2. **Add a verified policy pack** for that merchant: archive a snapshot + citation in YAML (see `docs/POLICY_PACKS.md`), `cover policy validate`, `cover policy import <yaml>` (or `cover policy check` + review for new versions), then re-run `cover product set-policy-tag` / `cover deadline recompute <order-id>`.
  3. **Enter the deadline manually** with a reason: `cover deadline override --line-item ID --kind RETURN --due YYYY-MM-DD --reason "..."` → appends a `USER_CONFIRMED` version (audited; no policy citation claimed).
- **Do not mix the synthetic demo pack into a real DB if you want uncovered merchants to abstain.** `core.yaml` contains fake `myntra` / general `amazon_in`/`flipkart` fallback rules for tests and demos; if both packs are loaded, untagged purchases can fall back to those synthetic rules. Verified pack alone = strict abstention; demo DB = synthetic demos only.

## Honest limits

- Pages change; a snapshot is evidence of what the page said at fetch time, not a guarantee of the merchant's future decision. Checkout/product-page terms and statutory rights can override general help pages.
- This review is engineering evidence gathering, not legal advice.
