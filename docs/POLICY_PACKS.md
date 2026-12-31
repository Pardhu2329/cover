# Contributing policy packs & snapshots

COVER treats merchant policies as **versioned, cited evidence**, not as code assumptions. The bundled pack `fixtures/policy_pack/core.yaml` is **synthetic demo data** — do not import it as real policy truth. This guide describes how to contribute a verified pack.

## What one policy version must contain

```yaml
pack_version: 1
policies:
  - key: merchant:category             # unique policy group, e.g. amazon_in:audio_headphones
    merchant: amazon_in
    category: audio_headphones         # "*" for a general fallback rule
    seller_type: marketplace           # or "*"
    fulfilment: "*"                    # optional fulfilment scope, e.g. amazon_fulfilled / seller_fulfilled (schema v6)
    precedence: 80                     # product-specific 80 > general 20
    versions:
      - version: 2                     # never reuse a version number for a key
        effective_from: "2027-01-01"   # valid time (YYYY-MM-DD)
        effective_to: null             # optional end of validity
        return_days: 10
        return_type: refund            # refund | replacement_only | none
        replacement_days: 10           # optional, only when different from return_days
        warranty_months: 12
        start_anchor: delivery_date    # delivery_date | order_date | invoice_date
        source_url: "https://…"        # merchant help page you actually read
        citation: "Verbatim clause text from the page that states the rule."
        snapshot_path: ../policy_snapshots/merchant_category_v2.html
        verified_on: "2026-12-01"      # date you checked the live page
        ttl_days: 90                   # after verified_on + ttl_days the rule is STALE → abstain
```

## Non-negotiable rules

1. **Snapshots are required.** Save the page HTML (or an extract containing the cited clause) next to the pack. `snapshot_path` must resolve relative to the YAML file. Prefer committing the snapshot and letting the importer compute `snapshot_sha256`; if you declare a hash it must match.
2. **Quote the clause.** `citation` must be a verbatim sentence from the snapshot that justifies the numbers. One-line summaries are weak evidence.
3. **Never edit an existing version.** Versions are immutable. Add a new `version` with a new `effective_from` (or for a *retroactive correction* of a mis-read snapshot use `cover policy correct <version-id> --reason … --apply` so audit/notices are preserved).
4. **Do not bypass access controls.** Only public pages reachable without login/captcha; respect robots/ToS. If a page is inaccessible, mark the rule stale/unresolved rather than guessing.
5. **Dimensions matter.** Category/product, seller type, fulfilment, region, promo, channel and product-page tag all change return windows; a general rule is only a fallback (`precedence: 20`).
6. **Freshness.** Re-verify pages before `verified_on + ttl_days`. Stale versions abstain into `UNRESOLVED` / review instead of producing deadlines.

## Community submission / review portal (P4-09)

Submit a validated pack for human review:

```bash
cover policy validate my_pack.yaml
cover policy submit my_pack.yaml --submitted-by "Your Name" --note "source + caveats"
cover policy submissions --state pending_review
# human reviewer only (never auto-approved):
cover --db verified.db policy review-submission SUBMISSION_ID --approve --import-to-db --reviewer "Reviewer" --note "checked"
# or reject:
cover policy review-submission SUBMISSION_ID --reject --reviewer "Reviewer" --note "missing source"
```

- Submissions are stored under `policy_submissions/` (gitignored): the validated YAML is copied with its referenced snapshots into an isolated submission folder, with metadata `state=pending_review`. Copying rewrites snapshot paths inside the stored copy so validation/import remain self-contained.
- Invalid packs (missing snapshot/hash mismatch/duplicate/etc.) are rejected immediately with validator errors.
- Web UI `/contribute` lists pending submissions and lets a local operator approve & import (audited) or reject; nothing is auto-approved. It is a local review workflow (no hosted accounts/CMS).

## Workflow

```bash
# 1. Archive the page snapshot and copy the exact clause
# 2. Add the new version (or new policy group) to a YAML pack
cover policy validate fixtures/policy_pack/core.yaml
# 3. Import into a scratch DB and spot-check resolution
cover --db scratch.db init --pack fixtures/policy_pack/core.yaml
cover --db scratch.db purchase add --json sample_purchase.json --as-of 2026-12-30
cover --db scratch.db deadline list
# 4. Open a PR containing the YAML + snapshot; reviewers re-check citation/hash
```

For continuous checks, add entries to a watchlist pointing at the live page URLs and run `cover policy watch --watchlist <yaml>` on a schedule; detected material changes become pending review events (never auto-applied). The real verified watchlist (`fixtures/policy_pack/watchlist.verified.yaml`) uses `mode: citation` + `version_ids` for static cite-backed pages: the monitor checks that each verbatim citation still appears in the normalized full visible page text — present → `no_change` (audited), missing → pending `citation_missing` event for human review (deduped, never auto-applied); fetch failures become review items. `.github/workflows/policy-watch.yml` runs it daily with durable cached DB/snapshots/artifacts. Rendered/JS/product pages still need periodic rendered capture (`scripts/capture_policy_dom.py`).

## Verified pack conventions (schema v3–v6)

- **Product-page driven merchants** (Amazon.in, Flipkart, BigBasket, Blinkit in `verified_public.yaml`, plus Myntra's observed descriptors `myntra_return_7` / `myntra_exchange_7` / `myntra_return_14` / `myntra_exchange_14` / `myntra_return_30`, Croma's `croma_brand_replacement_7`, and Flipkart's explicit no-returns descriptor `flipkart_no_returns`): state on the product page prevails, so put `product_policy_tag: <tag>` on the policy group and require that tag on line items (`cover product set-policy-tag`). Without a tag, resolution abstains (`no_policy`) — except Croma, which also has a merchant-wide 48h wildcard rule, so untagged Croma items fall back flagged `NEEDS_CONFIRMATION` (`product_policy_tag_unknown`). For descriptor-style tags like Myntra/Croma, archive a representative rendered product-page snapshot and quote the visible descriptor verbatim; encode only descriptors actually observed — other wording stays untagged and abstains (document any implicit anchor assumption, e.g. delivery date, in the pack header and `docs/POLICY_VERIFICATION.md`).
- **Merchant-wide verified rules** (e.g. Pai International `paiinternational:general_damaged_doa_4d`, Reliance Digital `reliancedigital:general_return_5d`, Bajaj Electronics `bajajelectronics:general_replacement_7d`, DMart Ready `dmart_ready:general_return_7d_invoice`, Vijay Sales `vijaysales:general_non_returnable`, Croma `croma:general_damaged_replacement_2d`, Nykaa `nykaa:general_return_15d`): leave `product_policy_tag` unset (defaults to wildcard `*`) and use `precedence: 95`. No tag is required; the rule applies to every purchase from that merchant. State any condition (damaged/DOA/defect/wrong-item only, before installation, 24h reporting, demo/installation anchor caveat, exclusion lists, no change-of-mind) in the citation and docs.
- **Fulfilment dimension (schema v6):** set `fulfilment: amazon_fulfilled` / `seller_fulfilled` / `flipkart_fulfilled` (or `*`) on the policy group/version when a verbatim clause makes a fulfilment-specific distinction; line items can carry the same fact from purchase JSON, explicit parser labels (`Fulfilled by Amazon`, `Seller Fulfilled`, `Flipkart Assured`) or `cover product set-fulfilment`. Exact fulfilment outranks `*`; missing fact with a specific rule present falls back to the wildcard result flagged `NEEDS_CONFIRMATION` (`fulfilment_unknown`). No verified rule currently uses it. Conditions the schema cannot model (same seller id, exact item in stock) stay caveats.
- **Invoice-date anchor:** set `start_anchor: invoice_date` when the page says "from the date of the invoice" (e.g. DMart Ready). Add `"invoice_date": "YYYY-MM-DD"` to purchase JSON or let invoice-doc ingestion fill it (`Invoice Date` / `Date of Invoice` labels). If unknown, COVER falls back to order date as a flagged estimate (`NEEDS_CONFIRMATION`, `invoice_date_missing_estimated`) — never silently.
- **Explicit non-returnable rules:** set `return_type: none` with **no** `return_days`/`replacement_days`/`warranty_months` and quote the exact no-returns clause. This resolves to `NON_RETURNABLE` (due date NULL, no reminders, no review, no `no_policy`). Do not encode non-returnable as 0 days. Used by merchant-wide Vijay Sales (`vijaysales:general_non_returnable`), product-page tag Amazon (`amazon_non_returnable`, quote *"Products marked as \"non-returnable\" on the product detail page cannot be returned."*) and product-page tag Flipkart (`flipkart_no_returns`, observed descriptor *"No returns"*). Short explicit non-returnable descriptors (≥8 chars, e.g. "No returns") are accepted by `cover policy validate` without the short-citation warning; replacement/damaged exception paths remain documented caveats.
- **Verified marker:** verified-pack rules use `precedence: 95` and `verified_on` + `snapshot_path`; the synthetic demo pack uses precedence 20/80 with no tags. `cover/merchants.py` counts a merchant as verified only when a tagged rule **or** a precedence-95 merchant-wide rule exists — so importing the demo pack never marks pending merchants verified.
- **JS-only / blocked pages:** if scripted fetch returns a shell (e.g. Pai International, Reliance Digital, DMart Ready, Croma/JioMart policies), capture the browser-rendered DOM with headless Chrome/Playwright, archive the HTML, quote verbatim and add the rendered file to `scripts/fetch_policy_evidence.py`'s `RENDERED` list. Pages that return 403/captcha or no policy body (Ajio, Meesho, Nykaa, etc.) stay pending — do not bypass access controls or invent rules. Croma's explicit damaged-product 48-hour clause and product-page "7 Days Brand Replacement" descriptor are verified; its policy-page 7-day defective/wrong table stays pending because the page states no start event. JioMart's rendered policy snapshot is archived (2026-12-31) but not encoded (no clear return-window start anchor/category mapping yet).
- **Conditional clauses:** a clause that applies only to one situation (e.g. Croma's damaged-product 48-hour replacement request) may be encoded as a merchant-wide conservative rule only when its citation, scope caveat and pending wider windows are clearly documented; otherwise leave it pending.
- **Waitlist sync:** importing a verified rule (tagged or precedence-95 merchant-wide) automatically flips matching `merchant_requests` from `waiting` (orange/red wait page) to `added`, raising the web pop-up (`cover requests`, `/requests/<id>`).

## Automatic validation (`cover policy validate`)

Checks performed:

- YAML parses; `policies` is a non-empty list; each group has `key` + `merchant`; each version passes schema normalization (`normalize_policy_row`).
- No duplicate `(key, version)` inside the pack.
- `snapshot_path` exists and any declared `snapshot_sha256` matches the file.
- Warns on non-http(s) `source_url`, very short citations (except explicit non-returnable descriptors ≥8 chars), zero-length rules, missing `pack_version`.

## Boundaries

- The shipped demo pack (`amazon_in`, `flipkart`, `myntra`) is synthetic and unverified against live pages; real contributions need fresh snapshots and `verified_on` dates.
- Policy operations at scale (who re-verifies what and when) is a real cost — see `docs/DESIGN_QA.md` Round 1 Q7.
