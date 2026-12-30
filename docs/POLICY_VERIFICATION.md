# Live policy verification review (P2-13) — evidence & findings

**Review date:** 2026-12-30 (UTC) · **Reviewer:** COVER maintainer (AI-assisted fetch + human review required)
**Status:** *evidence captured; verified public pack now covers **Amazon.in (5 tags), Flipkart (8), BigBasket (2), Blinkit (4) = 19 product-page tags + 5 merchant-wide rules (Pai International damaged/DOA, Reliance Digital damage/defect/DOA return, Bajaj Electronics defective/damaged/DOA/wrong replacement, DMart Ready 7-day refund from invoice date, Vijay Sales explicit non-returnable) = 24 rules across 9 merchants** (`fixtures/policy_pack/verified_public.yaml`, migration v3 `product_policy_tag`, schema v5 `orders.invoice_date`; refreshed live fetch + headless-Chrome rendered captures 2026-12-30).* The merchant directory (schema v4) lists **4 Tier-1 verified + 5 verified Tier-2 chains (Pai International, Reliance Digital, Bajaj Electronics, DMart Ready, Vijay Sales) = 9 verified / 18 pending**; pending apps (Myntra, Ajio, Meesho, Nykaa, Croma, JioMart…) have request → wait page → added pop-up flow. Myntra/Tata Cliq are product-page driven; many other platforms block scripted fetch / are JS-rendered (see probed list and captured-but-not-encoded pages below). The synthetic demo pack (`fixtures/policy_pack/core.yaml`) is unchanged and remains **demo-only**.

## How this was collected

`python scripts/fetch_policy_evidence.py` fetched the public help pages below with a normal browser User-Agent, archived the **gzip of the raw response bytes**, extracted the visible text, and recorded HTTP status / byte count / SHA-256 in `verification/snapshots/manifest.json`. Snapshots are review evidence only; refetch them and diff before relying on them.

| Snapshot | Merchant | URL | HTTP | Bytes | SHA-256 (prefix) | Text lines with policy keywords |
|---|---|---|---:|---:|---|---:|
| `amazon_in_returns_policy_202111910` | amazon_in | https://www.amazon.in/gp/help/customer/display.html?nodeId=202111910 | 200 | 353,386 | `d8c4b88811fb011a…` | 136 |
| `amazon_in_replacement_policy_202111750` | amazon_in | https://www.amazon.in/gp/help/customer/display.html?nodeId=202111750 | 200 | 325,825 | `2f7be4ce9e3c2e23…` | 43 |
| `flipkart_returns_policy` | flipkart | https://www.flipkart.com/pages/returnpolicy | 200 | 270,689 | `e67a13630c36c372…` | 80 |
| `myntra_faqs` | myntra | https://www.myntra.com/faqs | 200 | 433,497 | `11cb5454ec5020a5…` | **0 visible — FAQ Q/A JSON embedded in scripts** |
| `bigbasket_faq` | bigbasket | https://www.bigbasket.com/faq/ | 200 | 2,381,335 | `226f88f175068309…` | 19 |
| `blinkit_faq` | blinkit | https://www.blinkit.com/faq | 200 | 100,517 | `dda2fb6b02357477…` | 13 |
| `jiomart_return_policy` | jiomart | https://www.jiomart.com/return-policy | 200 | 749,772 | `28b6400e5c976218…` | 4 (headings only — client-rendered) |
| `paiinternational_return_policy_rendered` | paiinternational | https://www.paiinternational.in/return-policy | browser DOM (headless Chrome) | 136,587 | `361359ec96226473…` | 38 |
| `bajaj_electronics_policy` | bajajelectronics | https://www.bajajelectronics.com/privacy-policy | 200 | 109,441 | `5943a50bf8962c1a…` | 72 (Refund, Return & Replacement sections live under `/privacy-policy`) |
| `reliancedigital_cancellation_return_rendered` | reliancedigital | https://www.reliancedigital.in/c/cancellation-and-return-policy | browser DOM (headless Chrome) | 148,925 | `ae78d700d07b6b72…` | 38 |
| `vijaysales_faqs` | vijaysales | https://www.vijaysales.com/faqs | 200 | 637,977 | `2f407fd762de5d88…` | 143 |
| `dmart_ready_refund_policy_rendered` | dmart_ready | https://www.dmart.in/service/terms?selected=refund_policy | browser DOM (headless Chrome) | 294,754 | `54b243dd4ecd1050…` | 16 |

Files: `verification/snapshots/<slug>.html.gz` (raw static fetch) or `<slug>_rendered.html` (browser-rendered DOM: Pai International, Reliance Digital, DMart Ready), `<slug>.txt` (visible text), `manifest.json` (hashes/metadata). `scripts/fetch_policy_evidence.py` includes `SOURCES` (static fetch; Bajaj Electronics `/privacy-policy` and Vijay Sales `/faqs` added) and `RENDERED` (browser-rendered DOM: Pai International, Reliance Digital, DMart Ready) so all entries appear in `manifest.json`; browser-rendered captures are re-captured manually with headless Chrome/Playwright when pages change.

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

### BigBasket — product-page returnable flag + explicit appliance/electronics 7-day rules

- *"You can return products marked as returnable on the product details page. The page also mentions the return window and any conditions that apply."* — FAQ (Return & Exchange policy).
- *"Products cannot be returned, if they are marked as non-returnable on the product details page"* — FAQ.
- *"Appliances can be returned within 7 days of delivery. However, products that require demo and installation are eligible for return only if they are unboxed and validated by the brand/authorised service provider."* — FAQ (Open box delivery / appliance return).
- *"Once the OTP is submitted at delivery, the product cannot be returned unless the issue is reported within 7 days and meets return eligibility."* — FAQ (Are all electronic products returnable?).
- Encoded tags: `bigbasket_appliance_7d`, `bigbasket_electronics_7d` (7 days, refund). Generic grocery returnability stays product-page driven (not encoded as a fixed window).

### Blinkit — complaint/raise-issue windows by category (not change-of-mind returns)

- FAQ (Cancellation and return → "What If I want to return something?"): *"The timeline to raise a complaint depends on the category in which the product falls into: Consumable Perishables – meats, seafood, frozen food and FnV, dairy category including milk, eggs and bread, etc. (72 hours); Consumable Non-perishables – groceries, etc. (72 hours); General Merchandise – Electronics, home furnishings, fashion, etc. (24 hours); Freebie missing issue (72 hours); Entire wrong order and MDND (24 hours); boAt products (24 hours); book products (24 hours); and Other issues – insect, fungus or foreign material, expired products, etc. (no restriction)."*
- Encoded tags (treated as complaint-window deadlines with citations): `blinkit_consumable_3d`, `blinkit_general_1d`, `blinkit_freebie_missing_3d`, `blinkit_wrong_order_1d`. Blinkit also refunds full order/partial amounts on cancellation/return per FAQ — not a substitute for the complaint window.

### Pai International (Telugu-states electronics chain) — merchant-wide damaged/DOA window, no change-of-mind returns

Scripted requests fetch returned a JS shell, so the page was captured with **headless Chrome (Playwright)** after JS rendering (`verification/snapshots/paiinternational_return_policy_rendered.html`; archived in the verified pack as `fixtures/policy_snapshots/verified/paiinternational_return_policy.html`). Verbatim quotes from the rendered DOM:

- *"Customers may cancel their order within 24 hours of placing it. Once the order is dispatched, cancellation will no longer be possible."* — Order Cancellation Policy (not a post-delivery return window; not encoded).
- *"We accept returns only under the following conditions: The product is Damaged at the Time of Delivery. The product is Dead on Arrival (DOA). Returns for any other reason (e.g., change of mind, preference, etc.) are not applicable."* — Return Policy.
- *"Customers must initiate a return within 4 days of delivery. Return requests must be made before the demo or installation is completed by the brand's service team. Once demo/installation is done and acknowledged by the customer, returns will not be accepted unless there is a manufacturing defect."* — Return Window.
- Eligibility: original packaging incl. accessories/manuals/warranty cards, clear unboxing video showing damage, request via Customer Support. Approved returns: replacement (subject to stock) or brand-authorised repair/refund (7 bank working days if applicable). Warranty/repairs: most brands take service requests through their own support channels; Pai assists if direct support fails. Non-returnable products list "shared as per management updates"; free gifts/promotional items are non-returnable (gift value may be deducted).
- Encoded rule: **`paiinternational:general_damaged_doa_4d`** — merchant-wide (`product_policy_tag: '*'`), `precedence: 95`, `return_days: 4`, `return_type: replacement_only`, `start_anchor: delivery_date`, snapshot hash computed at import, TTL 30d. **It is not a change-of-mind return right** and asserts no warranty duration — it is a 4-day damaged/DOA complaint/return window that closes early once demo/installation is completed.
- A verified merchant-wide rule counts as coverage (precedence 95, no tag needed): requesting Pai International on `/merchants` flips its wait page from orange/red `WAITING` to green `ADDED` + pop-up when `verified_public.yaml` is imported.

### Reliance Digital — 5-day damaged/defective/DOA return/replacement window from delivery

Captured with **headless Chrome (Playwright)** at `https://www.reliancedigital.in/c/cancellation-and-return-policy` (`verification/snapshots/reliancedigital_cancellation_return_rendered.html`; archived in the verified pack as `fixtures/policy_snapshots/verified/reliancedigital_cancellation_return.html`). Verbatim quotes:

- *"You may initiate the request for replacement of the Product within 5 days from the time the Product(s) is delivered to you (“Replacement Period”) if:"* — Replacement or Exchange of Products.
- *"You may initiate the request for return of the Product within 5 (five) days from date of delivery (Return Period) if:"* — 5. Return.
- Eligible reasons: physical damage, missing part, different from what was ordered (must contact customer care **within 24 hours of delivery** for physical damage/missing/wrong, and products must not be activated), defective/not working, or dead on arrival (DOA) — *"Products like air conditioners, televisions, water purifiers, refrigerators, convection microwave or washing machine ... dead on arrival (DOA) within 5 (five) days of delivery"*. Installation must be by Reliance-assigned technicians; third-party installation disqualifies returns.
- *"You agree that we will not accept the return of any Product: (i) if you have placed the order for a wrong Product model, colour or incorrect Product, (ii) if the Product belongs to non-returnable Product category (mentioned below) (iii) if you fail to return/register a complaint in relation to a damaged, defective or inaccurate Product within the Return Period."* Non-returnable categories listed include screen guards/protectors, console/PC games labelled non-returnable, Jio Dive, Jio Bharat Phone, JioPhone batteries/chargers, Jio-fi battery. Change-of-mind cancellation is only allowed before "Out for Delivery".
- Refunds: processed after verification/assessment and only for eligible returns; no cash refunds; replacements are subject to stock; brands such as Apple, Samsung, MI, POCO, Xiaomi, Redmi, Oppo, VIVO, OnePlus, Tecno, Infinix, Lenovo, Acer, HP, Epson, Dell, Asus and Fossil direct customers to brand customer care.
- Encoded rule: **`reliancedigital:general_return_5d`** — merchant-wide (`product_policy_tag: '*'`), `precedence: 95`, `return_days: 5`, `return_type: replacement_only`, `start_anchor: delivery_date`, snapshot hash at import, TTL 30d. It is a damage/defect/DOA/wrong-item window, **not** a change-of-mind return right; refunds are conditional and no warranty duration is asserted.

### Bajaj Electronics — 7-day defective/damaged/DOA/wrong exchange/replacement from delivery

Policy sections live under `https://www.bajajelectronics.com/privacy-policy` (the footer "Privacy Policy" link hosts **Terms & Conditions, Refund / Return Policy, Replacement, Cancellation Policy, Gift card and FAQs**; the old `/return-policy` path 404s). Static HTML was archived (`verification/snapshots/bajaj_electronics_policy.html.gz`, 109,441 bytes, SHA-256 `5943a50bf8962c1a…`) and copied to the verified pack as `fixtures/policy_snapshots/verified/bajaj_electronics_policy.html`. Verbatim quote:

- *"In case the Product is found having certain defect(s) immediately after delivery of the same, User can request for exchange/ replacement of the Product any time after delivery of the Product but not later than seven (07) days from the date of delivery of the Product (which do not require any demo/installation) or seven (07)days from date of demo/installation (if manufacturing/working defect is discovered at the time of demo/installation for those Products which require demo/installation), by placing 'Exchange'/ 'Replacement Request' on the Website or by registering a call on Company’s 24 hours Bajaj Electronics Customer Care."*
- Heading: *"Exchange / Replacement for Home Delivery after Dispatch of Products (Only in case of defective, damage and dead on arrival or what you have got is different from what you have ordered)"*.
- Caveats stated on the page: returns/exchanges only via the website/24-hour customer care (not at Bajaj Electronics stores); defects after delivery/demo are serviced by the brand under manufacturer warranty; **COD orders once delivered can only be replaced (not returned/cancelled)**; refunds only if replacement is unavailable (cheque within 7 days for COD); the page also lists "Store Pick-up or Non-Replaceable Products" (desktops, laptops, peripherals, gaming hardware, cameras, mobile phones, accessories, large appliances, LCD/TVs, home theatre etc.) and special/promotional/personal-care/free-gift exclusions — the heading is ambiguous (store pick-up vs product category), so those exclusions are documented caveats and **not** encoded as eligibility overrides.
- Encoded rule: **`bajajelectronics:general_replacement_7d`** — merchant-wide (`product_policy_tag: '*'`), `precedence: 95`, `return_days: 7`, `return_type: replacement_only`, `start_anchor: delivery_date`, snapshot hash at import, TTL 30d. For demo/installation products the page offers seven days from demo/installation; the encoded delivery-date anchor is the earlier/conservative deadline. Not a change-of-mind right; no warranty duration asserted.

### DMart Ready — 7-day refund-only window from the invoice date

Browser-rendered capture of `https://www.dmart.in/service/terms?selected=refund_policy` (rendered DOM 294,754 bytes, SHA-256 `54b243dd4ecd1050…`; `verification/snapshots/dmart_ready_refund_policy_rendered.html`; verified pack copy `fixtures/policy_snapshots/verified/dmart_ready_refund_policy.html`). Verbatim quotes from the rendered policy:

- *"Our RETURN POLICIES are made to simplify your shopping experience. We encourage you to check all the products when they are delivered. If you are unhappy with any product, please return it to our Delivery Agent at the time of delivery, and we will initiate your refund, no questions asked!"*
- *"Products purchased through our app or website can only be returned for a refund (no exchange) within 7 days from the date of the invoice, provided:"* — followed by: *"The product has not been used and has not been altered in any manner."*, *"The product is intact and in saleable condition."*, *"The product is accompanied by the original invoice of purchase."*
- Exclusions: *"The following types of products, once accepted by you, cannot be returned or refunded: Perishable food items such as butter, cheese, dahi, vegetables, and fruits. Seasonal and festive items such as decoration lights, gift packs, etc. Items purchased in bulk quantities. Personal utility items such as undergarments, handkerchiefs, socks, and cosmetics. Fresh non-food items such as flowers."*
- Pick-up Point orders return at the same Pick-up Point; Home Delivery returns by raising a Help ticket/call centre; products cannot be returned at regular DMart retail stores; *"Products covered under Manufacturer's warranty/guarantee cannot be returned to AEL, as the same is covered by the after-sale service offered by the manufacturer of the Product."*
- Encoded rule: **`dmart_ready:general_return_7d_invoice`** — merchant-wide (`product_policy_tag: '*'`), `precedence: 95`, `return_days: 7`, `return_type: refund`, `start_anchor: invoice_date`, snapshot hash at import, TTL 30d.
- **Invoice-date support (schema v5):** `orders.invoice_date` is stored from purchase JSON (`"invoice_date"`) or extracted from invoice documents (`Invoice Date`/`Date of Invoice` labels; pipeline fills missing values and flags `invoice_date_conflict` if a later document disagrees). `start_anchor: invoice_date` uses the stored date; **if invoice date is unknown it falls back to order date as an explicitly flagged estimate** (`NEEDS_CONFIRMATION`, review reason `invoice_date_missing_estimated`, conservative due date) — never silently assumed.

### Vijay Sales — explicit non-returnable after delivery (verified NON_RETURNABLE outcome)

Static capture of `https://www.vijaysales.com/faqs` (637,977 bytes, SHA-256 `2f407fd762de5d88…`, 143 keyword lines; `verification/snapshots/vijaysales_faqs.html.gz`; verified pack copy `fixtures/policy_snapshots/verified/vijaysales_faqs.html`). Verbatim quotes:

- *"As a policy, we request you to kindly check the product and the accessories while accepting the delivery. In case of any discrepancies, kindly bring it to our notice before accepting delivery by calling us on +91 8657773434 or email us on onlinesupport@vijaysales.com."*
- *"After acceptance of delivery of the product, Vijaysales.com will not entertain any returns or refund requests."*
- *"Refund will be done within 10-15 working days from the date of the request of the refund."* (refund-processing timeline, not a return window)
- The same FAQ states delivery is available in Mumbai/Thane/Palghar/Pune/Gujarat/Delhi-NCR and **Andhra Pradesh/Telangana city limits** (check pincode). VS+ Extended Warranty terms are separate (up to 4 additional years after manufacturer warranty expiry, subject to conditions) and are **not** encoded as a return/warranty default.
- **Explicit non-returnable support:** the rule **`vijaysales:general_non_returnable`** uses `return_type: none` with no `return_days`/`replacement_days`/`warranty_months` (`precedence: 95`, wildcard tag). Validation accepts this as an explicit non-returnable policy. Resolution creates a versioned deadline record with **kind `RETURN`, `due_date` NULL, status `NON_RETURNABLE`**, the citation/source/snapshot hash in its rule trace, no review item and **no reminders** (scheduler skips deadlines without a due date; ICS skips them too). Dashboard/detail/policy/wait pages render it distinctly ("No return window" / "Not returnable" / "No returns (non-returnable)") — not `no_policy`, not a 0-day deadline, not an invented date. A user can still append a manual override if the merchant later grants an exception.

### Myntra — product-details-page driven (FAQ JSON embedded in page scripts)

- Static visible text is a JS shell (0 keyword lines), but the FAQ question/answer JSON is embedded in `<script>` tags. Quote from the snapshot: *"You can return products purchased from Myntra within the specified return/exchange period (check product details page for the same), except for our non-returnable products and high-value products which can only be returned for limited number of days."* And: *"Non- returnable products/categories cannot be exchanged."*
- No universal Myntra window is stated in the FAQ → no deadline rule is encoded yet. Needs product-page tag capture (window per product page) before rules can be verified.

### Other platforms probed 2026-12-30 (not verified)

| Platform | Probe result | Status |
|---|---|---|
| Ajio, Meesho, Nykaa, Croma, Reliance Digital | HTTP 403 Access Denied for scripted fetch | Needs browser-rendered session/manual capture |
| Tata Cliq, Zepto | JS shell / 202 empty response | Needs browser rendering |
| JioMart | `/return-policy` 200 but only headings in static HTML (client-rendered) | Needs rendered capture |
| Vijay Sales | `/faqs` 200, 194 keyword lines; VS+ extended-warranty details present, no single universal return window extracted; `/return-policy` 404 | Needs table/FAQ deep-read + product-page tag plan |
| Pai International | scripted fetch JS-only; **headless-Chrome rendered capture verified** (`/return-policy`, 38 keyword lines) | ✅ Verified merchant-wide rule (`paiinternational:general_damaged_doa_4d`) |
| Reliance Digital | `/return-policy` shell/403; **headless-Chrome rendered capture of `/c/cancellation-and-return-policy` verified** (38 keyword lines) | ✅ Verified merchant-wide rule (`reliancedigital:general_return_5d`) |
| Bajaj Electronics | `/return-policy` 404; footer Privacy Policy page hosts **Refund/Return/Replacement sections** (static HTML verified, 72 keyword lines) | ✅ Verified merchant-wide rule (`bajajelectronics:general_replacement_7d`) |
| Croma | `/cancellation-and-return` captured: 7-day replacement table; start anchor not explicitly stated | ⏳ Not encoded (anchor missing) |
| Tata Cliq | Terms pages captured: product page prevails; electronics 7 days from delivery (non-installable); Home & Furniture 7 days for damage/defect/wrong/missing | ⏳ Product-page tag vocabulary needed |
| JioMart | `/page/cancellation-return-refund-policy` captured: Annexure category matrix (7/10-day returns; electronics 5-day defect/DOA, 24h damage; non-returnable lists) | ⏳ Needs category/tag mapping |
| DMart Ready | browser-rendered `/service/terms?selected=refund_policy` verified (16 keyword lines): 7 days **from invoice date**, refund only, unused/intact + invoice, exclusions | ✅ Verified merchant-wide rule (`dmart_ready:general_return_7d_invoice`) + invoice-date anchor (schema v5) |
| Purplle | `/pr/cancellation-and-returns` captured: damaged must be reported **the day you receive it**; incorrect items replaced; other reasons case-by-case | ⏳ No fixed day window to encode |
| Vijay Sales | `/faqs` static verified (143 keyword lines): **no post-delivery returns/refunds** (check at delivery); AP/Telangana delivery cities; VS+ extended warranty separate | ✅ Verified merchant-wide explicit non-returnable rule (`vijaysales:general_non_returnable` → `NON_RETURNABLE`) |
| Myntra | FAQ JSON embedded; product details page sets period; headless-Chrome `/return-policy` is a search page (not policy text) | Product-page window tag vocabulary needed |
| Decathlon, IKEA | extra/policy URLs 404 / moved | Needs URL discovery (low beta priority) |
| Snapdeal | 404 / timeout | Retry later |
| Brand stores (Apple, Samsung, Xiaomi, OnePlus, boAt…) | Not probed | Entitlements/claims manual for now |

**Headless-Chrome re-probe (2026-12-30)** of the remaining Tier-2 pages: AJIO `/customer-care` → 404; Nykaa → 503; Meesho → 403; Tira SSL error; Tata Cliq `/faq/returns` → error page but footer terms links yielded the Returns/Electronics/Home & Furniture policies; JioMart `/return-policy` → footer link to full policy; Croma `/cancellation-and-return` and Reliance Digital `/c/cancellation-and-return-policy` resolved; DMart footer resolved the refund policy URL; Bajaj Electronics footer Privacy Policy page contains the Refund/Return/Replacement sections. Myntra `/return-policy` → search results page. Pages whose policy lacks a stated anchor, is product-page driven, is a category matrix, or has no fixed window stay pending in the merchant registry with request → wait page → pop-up flow; no rules were invented.

Pending Tier-2 priority list in `docs/MARKET_TELUGU.md`: Myntra, Ajio, Meesho, Nykaa/Tira/Purplle, JioMart, Zepto/Swiggy Instamart/Flipkart Minutes, Croma, brand stores.

## What this means for COVER

1. **The synthetic demo pack is not real policy truth.** `core.yaml` assigns fixed rules such as "headphones: 7-day replacement-only" and "laptops: 7-day refund" — real Amazon/Flipkart pages explicitly defer windows/actions to the **product display page**. Keep `core.yaml` labelled synthetic/demo-only (it drives deterministic tests and the eval harness).
2. **A real verified pack needs a new dimension: `product_policy_tag`** (the return policy shown on the product page, e.g. `7_days_replacement`, `10_days_returnable`, `30_days_returnable`, `10_days_exchange`, `non_returnable`, `service_centre_replacement`). Resolution must prefer the product-page tag over category/general rules and abstain (`NEEDS_CONFIRMATION`) when the tag is unknown.
3. **Fulfilment/seller matters for replacement eligibility** (Amazon: Fulfilled-by-Amazon/Prime/same seller/exact same item; Flipkart: seller-provided scheme). Add a seller/fulfilment dimension or caveat to replacement deadlines.
4. **Non-returnable is not a 0-day deadline** — it is "no return window" plus a damaged/defective exception path where applicable (e.g., Amazon's 5-day contact window for damaged non-returnable items). *Implemented 2026-12-30:* `return_type: none` with no rule days is a valid explicit non-returnable policy → versioned `NON_RETURNABLE` record (due date NULL, no reminders, no review), not `no_policy`.
5. **Merchant-discretion exceptions cannot be precomputed** (returns-misuse account history, processing fees, international orders, installation preconditions) — surface as caveats on the rule/deadline, not guarantees.

## Verified pack build (implemented 2026-12-30 — P2-13a Part 1)

- **Schema migration v3:** `line_items.product_policy_tag` and `policy_versions.product_policy_tag` (default `*`) added; resolver matches the tag as a dimension with its own specificity slot above category/promo/seller; missing tag with tag-specific rules present → `NEEDS_CONFIRMATION` (`product_policy_tag_unknown`), no matching tag → `UNRESOLVED` (`no_policy`, review item, no deadline). Monitor approvals and corrections preserve the tag dimension; `policy validate` checks it.
- **`fixtures/policy_pack/verified_public.yaml`** (separate from the synthetic demo pack; `cover policy validate` → OK, **24 rules**, 0 warnings; raw snapshots under `fixtures/policy_snapshots/verified/`):
  - Amazon.in (5 tags, return/replacement windows only — **no warranty durations asserted**): `amazon_replacement_7`, `amazon_replacement_10`, `amazon_returnable_10`, `amazon_returnable_30`, `amazon_exchange_10`.
  - Flipkart (8 tags): `flipkart_replacement_7`, `flipkart_replacement_10`, `flipkart_refund_replacement_10`, `flipkart_exchange_10`, `flipkart_refund_2`, `flipkart_refund_7`, `flipkart_refund_replacement_7`, `flipkart_service_centre_7`.
  - BigBasket (2 tags): `bigbasket_appliance_7d`, `bigbasket_electronics_7d` (7 days, refund; installation/OTP conditions in citation).
  - Blinkit (4 complaint-window tags): `blinkit_consumable_3d` (3 days), `blinkit_general_1d` (1 day), `blinkit_freebie_missing_3d` (3 days), `blinkit_wrong_order_1d` (1 day).
  - Pai International (1 **merchant-wide** rule, no tag): `paiinternational:general_damaged_doa_4d` — 4 days from delivery, replacement_only, damaged-on-delivery/DOA only, before demo/installation; change-of-mind returns **not** applicable; no warranty duration asserted.
  - Reliance Digital (1 **merchant-wide** rule, no tag): `reliancedigital:general_return_5d` — 5 days from delivery, replacement_only (conditional refunds), damaged/defective/DOA/missing/wrong only; physical damage/missing report within 24h; non-returnable categories excluded; no warranty duration asserted.
  - Bajaj Electronics (1 **merchant-wide** rule, no tag): `bajajelectronics:general_replacement_7d` — 7 days from delivery, replacement_only, defective/damaged/DOA/wrong only; demo/installation products also 7 days from demo/installation (delivery anchor conservative); COD/store-pick-up/exclusion caveats documented; no warranty duration asserted.
  - DMart Ready (1 **merchant-wide** rule, no tag): `dmart_ready:general_return_7d_invoice` — 7 days from **invoice date** (`start_anchor: invoice_date`), refund only, unused/intact + original invoice, exclusions documented; no warranty duration asserted.
  - Vijay Sales (1 **merchant-wide explicit non-returnable** rule, no tag): `vijaysales:general_non_returnable` — `return_type: none`, no days; resolves to `NON_RETURNABLE` (due_date NULL, no reminder, no review); no warranty duration asserted.
  - Each rule: `precedence: 95`, `effective_from: 2026-12-30`, `verified_on: 2026-12-30`, `ttl_days: 30`, verbatim citation from the snapshot, `start_anchor` (`delivery_date` or `invoice_date`), snapshot SHA-256 computed at import.
  - Coverage semantics: a merchant is **verified** when it has a verified product-page tag rule **or** a precedence-95 merchant-wide rule (the demo pack uses precedence 20/80 and no tags, so it never marks a pending merchant verified). Loaded verified pack → **9 verified / 18 pending** in `cover merchants` and `/merchants`.
  - **Explicit non-returnable state & invoice-date anchor:** validation accepts `return_type: none` with no rule fields as an explicit non-returnable policy (`is_non_returnable`); deadlines create a versioned `RETURN` record with `due_date` NULL and status `NON_RETURNABLE` (no reminders/ICS; rendered "No return window"/"Not returnable"). Schema v5 adds `orders.invoice_date` (purchase JSON `invoice_date` or extracted `Invoice Date`/`Date of Invoice`; later conflicting invoices raise `invoice_date_conflict`); `start_anchor: invoice_date` falls back to order date as a flagged estimate (`NEEDS_CONFIRMATION`, `invoice_date_missing_estimated`) when missing.
  - Non-returnable product-page tags are intentionally **not** encoded as deadlines (an explicit non-returnable/no-deadline state is still a schema follow-up).
- **Setting the tag:** `cover product set-policy-tag --line-item ID --tag amazon_replacement_7 [--as-of DATE]` or `"product_policy_tag"` in purchase JSON. Changing a tag appends recomputed deadline versions (`supersedes_id`, audits `line_item.policy_tag.set` + `deadline.recomputed`, pending reminders cancelled, old versions kept, `no_policy` review resolved). `cover tags [--merchant M] [--json]` lists all 19 usable tags, rules and citations as a chooser for beta operators; `verified_merchant_rules(store, merchant)` exposes merchant-wide rules for the wait page.
- **Precedence proof:** with both packs loaded, a tagged line item resolves the verified tag rule (e.g. 30-day returnable) over the demo category rule; the demo pack alone still resolves when no tag is set (synthetic behaviour unchanged).
- **Tier-2 directory + waitlist requests (schema v4):** `cover/merchants.py` seeds 4 Tier-1 + 23 Tier-2 apps (including Pai International, Reliance Digital, Bajaj Electronics), supports requesting pending or unlisted websites, and flips requests to `added` when `insert_policy_version` imports a verified tag rule **or** a precedence-95 merchant-wide rule. `/merchants`, `/requests`, `/requests/<id>` show orange/red `WAITING FOR POLICY` → green `ADDED` (wait page auto-refreshes every 30s), and `#added-popup` notifies on every page until dismissed. `cover merchants`, `cover request-website`, `cover requests`, `cover requests-seen` expose the same flow in CLI.
- **Tests:** `tests/test_verified_pack.py` (11 tests) — pack validation/import, Amazon/Flipkart/BigBasket/Blinkit tag resolution, Pai/Reliance Digital/Bajaj Electronics merchant-wide rules without tag + Myntra abstention, DMart Ready invoice-date anchor (and missing-date flagged fallback) + Vijay Sales explicit non-returnable (no due date/reminder/review + UI rendering), missing/unknown tag abstention, verified-over-demo precedence, re-tag superseding history + reminder cancellation, CLI workflow; `tests/test_merchants.py` (7 tests) — registry seeds all Tier-2 apps, request waiting→added sync, custom website registration, orange/red→green wait page + pop-up, review link, CLI and HTTP flow; `tests/test_ingestion.py` — invoice-date extraction/persistence/conflict review test (150 tests total).

## Still pending for P2-13 (residual, documented in `docs/TODO.md`)

- **Myntra**: product-details-page driven per embedded FAQ JSON; needs per-product window tag capture + rules. **Remaining Tier-2 platforms** (Ajio, Meesho, Nykaa/Tira/Purplle, JioMart category matrix, Zepto, Instamart, Flipkart Minutes, Croma missing anchor, brand stores) need tag vocabularies / category mapping / explicit anchor evidence — see the captured-pages section above and `docs/MARKET_TELUGU.md`; they are seeded in the registry with request→wait-page→pop-up flow. Pai International's 24-hour cancellation window, non-returnable product list and free-gift deduction; Reliance Digital's 24h physical-damage report and non-returnable categories; Bajaj Electronics' COD/store-pick-up/demo-installation/exclusion caveats; DMart Ready's exclusions and store-return prohibition; Vijay Sales' pre-delivery discrepancy check are documented here but not separately encoded as deadlines. Non-returnable product-page tags for marketplaces (Amazon/Flipkart) are still not encoded.
- **Seller/fulfilment dimension** for Amazon/Flipkart replacement eligibility (same seller + exact item in stock; Fulfilled-by-Amazon/Prime/Seller-Fulfilled) — currently documented caveat, not a rule dimension.
- **Non-returnable product-page tags for marketplaces** (Amazon/Flipkart "Non-Returnable" tags) and damaged/defective exception paths (e.g. Amazon's 5-day contact window for damaged non-returnable items) — merchant-wide explicit non-returnable rules (Vijay Sales) and the `NON_RETURNABLE` outcome are implemented; marketplace tag-level encoding remains.
- **Freshness:** TTL is 30 days; re-run `python scripts/fetch_policy_evidence.py`, diff SHA-256, and add new versions rather than editing existing ones.

## Purchases outside verified coverage (or with an unknown product-page tag)

With the **verified-only** database (`cover --db verified.db init --pack fixtures/policy_pack/verified_public.yaml`), verified merchants are Amazon.in, Flipkart, BigBasket, Blinkit (product-page tags) and Pai International, Reliance Digital, Bajaj Electronics, DMart Ready, Vijay Sales (merchant-wide rules, including explicit non-returnable). Other apps are seeded as pending in the merchant directory.

- A purchase from any other merchant (Myntra, AJIO, Croma, a local store, an unknown website) or a tagged merchant without a recognised `product_policy_tag` has **no matching policy version** → resolver returns `UNRESOLVED` (`no_policy`), **no deadline is created**, and a `no_policy` review item is opened for that line item (visible in `cover reviews`, `cover deadline list --all`, the web review queue, and the dashboard empty state). Nothing is guessed from a similar merchant or tag.
- The order, line items, invoice evidence, claims/entitlements still work. You can:
  1. **Set the product-page tag** if the merchant is covered but the tag was missing: `cover product set-policy-tag --line-item ID --tag <covered tag>` → deadlines are computed and the `no_policy` review is resolved.
  2. **Request coverage for the missing website/app** — the `no_policy` review card links to `/merchants?name=<merchant>`, or run `cover request-website "Myntra" --website https://www.myntra.com`. You get a dedicated wait page `/requests/<id>` whose component stays **orange/red** (`WAITING FOR POLICY`) until verified coverage is imported, then turns **green** and raises a dismissible **pop-up** on every page (`cover requests`, `cover requests-seen`, web `/requests`). Unlisted websites are registered as pending; purchases stay `no_policy` while waiting.
  3. **Add a verified policy pack** for that merchant: archive a snapshot + citation in YAML (see `docs/POLICY_PACKS.md`), `cover policy validate`, `cover policy import <yaml>` (or `cover policy check` + review for new versions) — importing a verified tag rule or precedence-95 merchant-wide rule flips matching waitlist requests to `added` and triggers the pop-up. Then re-run `cover product set-policy-tag` / `cover deadline recompute <order-id>`.
  4. **Enter the deadline manually** with a reason: `cover deadline override --line-item ID --kind RETURN --due YYYY-MM-DD --reason "..."` → appends a `USER_CONFIRMED` version (audited; no policy citation claimed).
- **Do not mix the synthetic demo pack into a real DB if you want uncovered merchants to abstain.** `core.yaml` contains fake `myntra` / general `amazon_in`/`flipkart` fallback rules for tests and demos; if both packs are loaded, untagged purchases can fall back to those synthetic rules. Verified pack alone = strict abstention; demo DB = synthetic demos only.

## Honest limits

- Pages change; a snapshot is evidence of what the page said at fetch time, not a guarantee of the merchant's future decision. Checkout/product-page terms and statutory rights can override general help pages.
- This review is engineering evidence gathering, not legal advice.
