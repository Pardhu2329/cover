# COVER Telugu Community Beta — launch kit

**Version:** `v0.1.0` reference implementation (205 tests, verified public pack: **34 rules = 27 product-page tags** — Amazon.in 6 incl. explicit non-returnable, Flipkart 9 incl. explicit no-returns, BigBasket 2, Blinkit 4, Myntra 5 observed descriptors incl. 30-day, Croma 1 product-page 7-day brand replacement — **+ 7 merchant-wide rules** for Pai International, Reliance Digital, Bajaj Electronics, DMart Ready, Vijay Sales, Croma damaged 48h, Nykaa 15-day return/exchange; 22 snapshots; seller/fulfilment schema v6; Tier-2 directory + waitlist pages + pop-up; 12 verified / 15 pending apps) · **Date:** 2026-12-31
**Companion docs:** `docs/MARKET_TELUGU.md` (what Telugu shoppers buy + platform coverage), `docs/POLICY_VERIFICATION.md` (verified tags + citations), `docs/BETA_PLAN.md` (pilot metrics + holdout kit).

---

## 1. What COVER is (for the invite)

**English:** COVER is a local-first shopping-entitlement reminder. Send us your order invoice/screenshot → we record the **return / replacement / complaint / warranty deadline** with the merchant's actual policy citation → you get a reminder before the window closes (and a ready claim evidence packet if a product fails). No guesses: if a merchant or product-page tag isn't verified, COVER says so instead of inventing a deadline.

**తెలుగు:** COVER అనేది మీ ఆన్‌లైన్ షాపింగ్‌లో **రిటర్న్ / రీప్లేస్‌మెంట్ / కంప్లైంట్ / వారంటీ గడువులు**ను గుర్తు చేసే లోకల్ టూల్. మీరు ఆర్డర్ ఇన్‌వాయిస్ లేదా స్క్రీన్‌షాట్ పంపితే, మేర్చెంట్ పాలసీ ప్రకారం గడువును నమోదు చేసి, గడువు ముగిసేలోపు మీకు గుర్తు చేస్తాము. ఏ మెర్చెంట్‌కు పాలసీ నిర్ధారణ కాలేదో అక్కడ గడువును ఊహించము — స్పష్టంగా చెప్తాము.

**What we will NEVER ask for:** bank OTPs, UPI PINs, card numbers/CVV, passwords, or full bank statements. Black out your name/address/phone if you like — merchant, dates, product and amounts are enough.

---

## 2. Beta scope (honest)

| Working today for beta | Not yet available (do not promise) |
|---|---|
| Verified product-page tags for **Amazon.in (6 incl. explicit non-returnable), Flipkart (9 incl. explicit no-returns), BigBasket (2), Blinkit (4), Myntra (5 observed descriptors: 7/14/30-day returns+exchanges and 7/14-day exchange-only), Croma (1 product-page 7-day brand replacement)** = 27 tags + merchant-wide rules: **Pai International** (4-day damaged/DOA), **Reliance Digital** (5-day damage/defect/DOA return), **Bajaj Electronics** (7-day defective/damaged/DOA/wrong replacement), **DMart Ready** (7 days from invoice date, refund only), **Vijay Sales** (explicit non-returnable), **Croma** (48-hour damaged-product replacement request), **Nykaa** (15-day return/exchange for Indian orders; caveats) = 34 rules | Remaining Tier-2 policies/descriptors: other Myntra descriptors, Ajio, Meesho, JioMart (rendered policy captured; anchor/category mapping pending), Zepto, Swiggy Instamart, Flipkart Minutes, Tata Cliq product-page vocabulary, brand stores (all 23 Tier-2 apps seeded in `/merchants` — pending apps show orange/red and have request → wait page → added pop-up; **12 verified / 15 pending** with verified pack) |
| Invoice/receipt ingestion: PDFs, `.eml`/`.mbox`, IMAP, manual entry; plan/warranty document drafts; catalogue normalization | Paper-bill OCR, WhatsApp receipt intake, automatic tag capture from product-page screenshots |
| Rule-traced deadlines, review queue, manual override, reminders (`cover reminder ics`, Telegram/SMTP adapters, JSONL outbox) | Hosted public signup/login, live WhatsApp reminders, automatic SMTP/Telegram send without operator setup |
| Local web UI + CLI (incl. `/merchants` directory, request wait page `/requests/<id>` with orange/red waiting component, green added state + added-merchant pop-up), 162 automated tests, 5 scripted demos | Telugu UI labels (guides are bilingual; UI is English), official mobile app |

**Beta mode:** **operator-assisted concierge beta** (recommended for the Telugu community) — users send receipts/screenshots on WhatsApp/Telegram; the operator runs COVER locally, sets product-page tags from the user's product-page screenshot, and sends reminders. Tech-savvy testers can also self-host (`pip install -e .` + `cover web`).

---

## 3. WhatsApp / Telegram invite message (copy-paste)

**తెలుగు:**

> నమస్కారం! 🙏
> మీరు ఆన్‌లైన్‌లో కొన్న వస్తువుల రిటర్న్ / రీప్లేస్‌మెంట్ / వారంటీ గడువులు మిస్ అవుతున్నాయా?
> **COVER బీటా** ట్రై చేయండి — మీ ఇన్‌వాయిస్/ఆర్డర్ స్క్రీన్‌షాట్ పంపండి. మేము మీ రిటర్న్/వారంటీ డెడ్‌లైన్‌లను నమోదు చేసి, గడువు ముందు గుర్తు చేస్తాము. అవసరమైతే క్లెయిమ్ ఎవిడెన్స్ ప్యాకెట్ కూడా సిద్ధం చేస్తాము.
> ✅ Amazon, Flipkart, BigBasket, Blinkit, Myntra (7/14/30-day returns/exchanges; 7/14-day exchange-only), Croma (7-day brand replacement / 48h damaged) + Pai International, Reliance Digital, Bajaj Electronics, DMart Ready, Vijay Sales ఆర్డర్‌లకు ప్రస్తుతం పనిచేస్తుంది.
> 🟠 మీకు కావాల్సిన యాప్/వెబ్‌సైట్ లేకపోతే request చేయండి — అది జోడించబడే వరకు wait page నారింజ/ఎరుపు రంగులో ఉంటుంది, జోడించాక pop-up తో తెలియజేస్తాము.
> 🔒 మీ OTP / పాస్‌వర్డ్ / కార్డ్ నంబర్లు ఎప్పుడూ అడగము. పేరు/అడ్రస్ తీసేయవచ్చు.
> బీటాలో చేరాలంటే "JOIN" అని రిప్లై ఇవ్వండి.

**English:**

> Hi! Trying **COVER beta** — send us your online order invoice/screenshot and we'll track the return/replacement/warranty deadline and remind you before it closes (plus a ready claim packet if something fails).
> ✅ Works now for Amazon.in (incl. explicit non-returnable), Flipkart (incl. product-page "No returns"), BigBasket, Blinkit product-page return tags + Myntra product-page descriptors (7/14/30-day returns/exchanges, 7/14-day exchange-only) + Croma (7-day brand replacement tag / 48h damaged merchant-wide) + Pai International, Reliance Digital, Bajaj Electronics, DMart Ready (invoice-date refund window) and Vijay Sales (explicit non-returnable).
> 🟠 Missing app/website? Request it in the app — its wait page stays orange/red until coverage is added, then a pop-up tells you.
> 🔒 We never ask for OTPs/passwords/card numbers. You can black out name/address.
> Reply "JOIN" to join the 2-week beta.

---

## 4. User onboarding steps (operator-side, ~3 minutes per user)

1. **Consent:** user agrees to share invoice(s) for deadline tracking; explain local-first storage, deletion on request, no OTPs. Never request bank credentials.
2. **Collect:** invoice PDF/photo/email + **product-page screenshot showing the return/replacement policy** (the slip/line e.g. "7 days replacement only" / "10 days returnable"). Ask for the product page tag — it's the authoritative policy per Amazon/Flipkart.
3. **Create verified DB (one-time):**
   ```bat
   cover --db telugu_beta.db init --pack fixtures/policy_pack/verified_public.yaml
   ```
4. **Add order:** either ingest email/PDF (`cover ingest ...`) or create a purchase JSON (merchant, order ref, order date, delivery date, line item name/category/price/SKU) and set the product-page tag:
   ```bat
   cover --db telugu_beta.db tags --merchant amazon_in     # see valid tags + citations
   cover --db telugu_beta.db purchase add --json order.json --as-of YYYY-MM-DD
   cover --db telugu_beta.db product set-policy-tag --line-item LINE_ITEM_ID --tag amazon_replacement_7
   cover --db telugu_beta.db deadline list
   ```
   Purchase JSON `items[]` accepts `"product_policy_tag"` directly (see `examples/verified_purchase.json`).
5. **Unclear policy / missing app:** if the product page shows a tag not in `cover tags` (e.g., non-returnable, service-centre replacement variant, an unobserved Myntra descriptor, Ajio/other merchant), **leave it unresolved** — it appears in `cover reviews` (`no_policy`) and the review card links to a prefilled request form. Request the website on `/merchants` (or `cover request-website "Myntra"`): the user gets a dedicated wait page `/requests/<id>` whose component stays **orange/red** until verified coverage is imported, then turns green and raises a pop-up (dashboard + every page). Tell the user it isn't covered yet; optionally record a **manual user-confirmed deadline** (`cover deadline override --line-item ID --kind RETURN --due YYYY-MM-DD --reason "confirmed from product page"`).
6. **Reminders:** generate `.ics` (`cover reminder ics --out user_deadlines.ics`) to send to the user's phone calendar, or schedule + run the outbox; the reminder text includes the policy citation and verification note. Confirm the message before forwarding on WhatsApp.
7. **Feedback:** after 1–2 weeks, log missed/prevented deadlines, manual corrections and confusion points in the pilot sheet (`docs/BETA_PLAN.md`).

### Telugu tag cheat-sheet (what the product page usually says → tag)

| Product-page line (Amazon.in / Flipkart) | Tag |
|---|---|
| Amazon: "7 days Replacement only" / "7/10 Days Replacement" | `amazon_replacement_7` or `amazon_replacement_10` |
| Amazon: "10 days Returnable" / "10/30 Days Returnable" | `amazon_returnable_10` or `amazon_returnable_30` |
| Amazon: "10 Day Free Returns & Exchange" | `amazon_exchange_10` |
| Amazon: product detail page marked "Non-returnable" / "cannot be returned" | `amazon_non_returnable` (shows `NON_RETURNABLE`, no due date/reminder; damaged/defective exception paths not separately encoded — check with Amazon support) |
| Flipkart: "7 days Replacement only" | `flipkart_replacement_7` |
| Flipkart: "10 days Replacement only" (large appliances/furniture) | `flipkart_replacement_10` |
| Flipkart: "10 days Refund or Replacement" | `flipkart_refund_replacement_10` |
| Flipkart: "10 days Refund, Replacement or Exchange" (fashion/lifestyle) | `flipkart_exchange_10` |
| Flipkart: "2 Days Refund Only" (medicine/select grocery) | `flipkart_refund_2` |
| Flipkart: "7 days Refund only" (grocery) | `flipkart_refund_7` |
| Flipkart: "7 days Refund or replacement" (home) | `flipkart_refund_replacement_7` |
| Flipkart: "7 Days Service Center Replacement/Repair only" (Apple/Samsung etc. phones) | `flipkart_service_centre_7` |
| Flipkart product page shows **"No returns"** (observed on innerwear/sanitiser/grocery product pages) | `flipkart_no_returns` (shows `NON_RETURNABLE`, no due date/reminder; replacement/damaged-item remedies are not asserted by this tag — check with Flipkart support) |
| BigBasket appliance (7-day return, installation-linked) | `bigbasket_appliance_7d` |
| BigBasket electronics (OTP delivered, issue within 7 days) | `bigbasket_electronics_7d` |
| Blinkit consumables/groceries (raise complaint within 72h) | `blinkit_consumable_3d` |
| Blinkit general merchandise (24h complaint window) | `blinkit_general_1d` |
| Blinkit missing freebie (72h) | `blinkit_freebie_missing_3d` |
| Blinkit entire wrong order (24h) | `blinkit_wrong_order_1d` |
| Pai International: damaged-on-delivery / dead-on-arrival return within 4 days, before demo/installation (not change-of-mind) | **No tag needed** — verified merchant-wide rule `paiinternational:general_damaged_doa_4d` applies automatically |
| Reliance Digital: damaged / defective / DOA / missing / wrong item — return/replacement within 5 days from delivery (physical damage/missing report within 24h) | **No tag needed** — verified merchant-wide rule `reliancedigital:general_return_5d` applies automatically |
| Bajaj Electronics: defective / damaged / DOA / wrong item — exchange/replacement within 7 days from delivery (demo/installation products also have 7 days from demo/installation) | **No tag needed** — verified merchant-wide rule `bajajelectronics:general_replacement_7d` applies automatically (delivery-date anchor is conservative) |
| DMart Ready: unused/intact item with original invoice — refund only (no exchange) within 7 days **from the invoice date** (perishables/bulk/personal-utility/fresh-flower exclusions) | **No tag needed** — verified merchant-wide rule `dmart_ready:general_return_7d_invoice`; add `"invoice_date": "YYYY-MM-DD"` to the order JSON (if missing, COVER flags the deadline as estimated from order date — verify) |
| Myntra product page shows "Easy 7 days returns and exchanges" (sarees/kurtis/tshirts/flats/fashion jewellery/watches/sunglasses/backpacks/wallets observed) | `myntra_return_7` (7 days, refund; anchor delivery date per Myntra FAQ wording — product page itself doesn't state start event) |
| Myntra product page shows "Easy 7 days exchanges" + "This item is only exchangeable for the same or a different size, if available, and cannot be returned" (makeup observed) | `myntra_exchange_7` (7 days, exchange-only/replacement_only; anchor delivery date documented) |
| Myntra product page shows "Easy 14 days returns and exchanges" (innerwear, bedsheets, heels, sports shoes observed) | `myntra_return_14` (14 days, refund; anchor delivery date documented) |
| Myntra product page shows "Easy 14 days exchanges" + "This item is only exchangeable for the same or a different size, if available, and cannot be returned" (beauty/skincare observed) | `myntra_exchange_14` (14 days, exchange-only/replacement_only; anchor delivery date documented) |
| Myntra product page shows "Easy 30 days returns and exchanges" (watch straps observed) | `myntra_return_30` (30 days, refund; anchor delivery date documented) — any other Myntra product-page wording stays untagged → abstain |
| Croma product page shows "7 Days Brand Replacement" (e.g. realme Pad observed) | `croma_brand_replacement_7` (7 days, replacement-only; anchor delivery date documented as assumption) — if no tag/descriptor, Croma falls back to the 48h damaged rule flagged `NEEDS_CONFIRMATION` |
| Vijay Sales: after accepting delivery — **no returns or refunds** (discrepancies must be raised before accepting delivery) | **No tag needed** — verified merchant-wide rule `vijaysales:general_non_returnable`; appears as `NON_RETURNABLE` with no due date and no reminder |
| Nykaa: eligible beauty/personal-care products — return/exchange request **within 15 days of delivery** (Indian orders; later clause says "15 business days"; COVER encodes conservative 15 calendar days) | **No tag needed** — verified merchant-wide rule `nykaa:general_return_15d`; excludes customized products (lipsticks/compacts/mascaras), personal care appliances, used/altered, missing packaging/seals, free products, international orders and special promo rules |
| Croma: product delivered **damaged** — replacement request within **48 hours of order delivery** (2 days from delivery); the 7-day defective/wrong category table has no stated start event and is not encoded | **No tag needed** for the damaged-product rule — verified merchant-wide `croma:general_damaged_replacement_2d` (conservative damaged-product window; untagged items are flagged `NEEDS_CONFIRMATION`; verify with Croma support for defective/wrong cases). If product page says "7 Days Brand Replacement", set `croma_brand_replacement_7` instead |

> **Note:** BigBasket/Blinkit citations are complaint/return eligibility windows from their FAQs (e.g., OTP-at-delivery and installation conditions apply). Pai International, Reliance Digital and Bajaj Electronics are defect/damage/DOA/wrong-item windows — **not** change-of-mind return rights; refunds are conditional and non-returnable category exclusions apply; no warranty duration is asserted. DMart Ready is refund-only from the invoice date with exclusions. Vijay Sales is an explicit non-returnable policy (no deadline invented; check at delivery). Croma's merchant-wide encoded rule is the explicit damaged-on-delivery 48-hour replacement window; its product-page descriptor "7 Days Brand Replacement" is encoded as `croma_brand_replacement_7` (delivery-date anchor documented as an assumption) and outranks the 48h wildcard; the policy page's 7-day defective/wrong table lacks a stated start event and remains unencoded. Myntra tags come from observed live product-page descriptors (5 tags incl. 30-day); Myntra's FAQ says the product-details page period prevails and exceptions exist (non-returnable/high-value items) — only use these tags when the product page shows the matching wording; product pages do not state a start event, so delivery-date anchoring is documented as an assumption. Amazon explicit non-returnable products resolve to `NON_RETURNABLE` (no due date/reminder), not a guessed 0-day window; damaged/defective exception paths (e.g. Amazon's 5-day contact window for damaged non-returnable items) are documented caveats, not separate rules. Flipkart's observed product-page descriptor "No returns" is likewise encoded as `flipkart_no_returns` → `NON_RETURNABLE`, with replacement/damaged-item remedies documented only as caveats (not asserted). Nykaa's merchant-wide rule encodes 15 days from delivery for return/exchange from the headline clause; the page's later "15 business days" wording and category/promo exclusions are documented caveats (15 calendar days is the earlier conservative deadline; verify with Nykaa support for edge cases). Always show the user the citation in the app.

---

## 5. Feedback form (Google Form / WhatsApp poll — bilingual)

1. మీరు ఏ యాప్/వెబ్‌సైట్ నుండి ఎక్కువగా కొంటారు? (Amazon / Flipkart / Myntra / Ajio / Meesho / BigBasket / Blinkit / Croma / Reliance Digital / Vijay Sales / Bajaj Electronics / ఇతర) — *Which app/website do you buy from most?*
2. COVER గుర్తుచేసిన డెడ్‌లైన్ మీకు ఉపయోగపడిందా? (అవును / కాదు / కొంతవరకు) — *Was a COVER reminder useful?*
3. ఏ డెడ్‌లైన్ మిస్ అయ్యేది (ఉంటే) మరియు ఎంత డబ్బు ఆదా అయింది? — *Which deadline would you have missed and how much money was saved?*
4. ఏ సమాచారం మాన్యువల్‌గా సరిచేయాల్సి వచ్చింది? (ప్రొడక్ట్ పేరు / కేటగిరీ / డెలివరీ తేదీ / పాలసీ ట్యాగ్ / ఇతర) — *What did we have to correct manually?*
5. మీకు కావాల్సిన ఇతర మెర్చెంట్‌లు ఏమిటి? — *Which other merchants should COVER support?*
6. తెలుగులో యాప్ UI కావాలా? (అవును / కాదు) — *Do you want the app UI in Telugu?*
7. మీరు ఈ యాప్‌ను స్నేహితులకు సూచిస్తారా? (0–10) — *Would you recommend it? (0–10)*
8. ఏమి మెరుగుపరచాలి? — *What should we improve?*

Track per user: confirmed saves (₹) vs "would have missed" self-report (kept separate), false alarms/confusing flags, manual corrections, missed deadlines, and whether they want to continue after beta.

---

## 6. Two-week launch plan for the Telugu community

| When | Action | Output |
|---|---|---|
| **Day 0–1** | Final checks (`cover demo all`, `cover eval`, verified DB), create WhatsApp/Telegram group "COVER Telugu Beta", pin bilingual invite + privacy note + feedback form, pick 5–8 initial users (family/friends/college group/apartment group; mix of Amazon/Flipkart/BigBasket/Blinkit shoppers). | Beta group + consent + 5–8 users |
| **Day 2–4** | Onboard 1–2 orders per user (sarees/kurtis, phones, earbuds, kitchen appliances, grocery baskets). Set tags from product-page screenshots. Deliver `.ics` + WhatsApp reminder text. | 10–20 tracked items, first reminders |
| **Day 5-7** | Mid-point check: collect corrections, check review-queue items (uncovered merchants like AJIO/Meesho/JioMart and unobserved Myntra descriptors are expected), answer confusion, send first feedback poll. | Issue list + interim feedback |
| **Day 8-11** | Expand to 15–20 users if first wave is smooth; add one appliance/electronics purchase (Croma/Reliance Digital/Vijay Sales/Bajaj Electronics users → confirm Croma's 7-day defective/wrong anchor and product-page tag wording for Tier-2 policy work). | More users + Tier-2 evidence |
| **Day 12–14** | Collect final feedback form, compute pilot metrics (missed-deadline saves, confirmed ₹ saved, corrections, NPS), write `docs/PILOT_REPORT.md`; decide go/no-go for next phase. | Pilot report + roadmap update |

**Go/no-go signals for a public beta:** users open/track ≥ 3 orders each, at least 2 confirmed prevents, < 1 major confusion per user, clear demand for remaining Tier-2 merchants (Ajio/Nykaa/Meesho/JioMart/etc.) and more Myntra descriptors, and willingness to use a hosted version.

---

## 7. What is still needed before a public (self-serve) launch

1. **Remaining Tier-2 verified policies + tags** — additional Myntra product-page descriptors not observed yet, Ajio, Meesho, Tira/Purplle, JioMart (rendered policy snapshot captured; anchor/category matrix mapping), Zepto/Swiggy Instamart/Flipkart Minutes, Tata Cliq product-page vocabulary, brand stores (browser-rendered snapshots + product-page tag vocabularies/category mapping + citations; see `docs/MARKET_TELUGU.md` and `docs/POLICY_VERIFICATION.md`). The 27-app registry, request wait pages (orange/red→green) and added pop-up are already implemented; Pai International, Reliance Digital, Bajaj Electronics, DMart Ready, Vijay Sales, Croma (product tag + 48h damaged), Nykaa (15-day return/exchange) and Myntra (5 descriptors) are verified Tier-2 merchants (12 verified / 15 pending with the pack). Watchlist workflow needs enabling on GitHub/ops; TTL refresh due after 2027-01-29/30.
2. **Hosted mode** - auth/sessions/per-user isolated SQLite+documents+policy submissions/TLS + security hardening implemented (`cover web --hosted`, `cover auth` CLI, `docs/SECURITY.md`); remaining for public production: shared Postgres scale adapter (optional), DPDP consent/export/delete UI, automated backups/restore test, RBAC/MFA, edge rate limits/monitoring/independent security review. Local web UI remains no-auth on loopback by design.
3. **Frictionless intake** — WhatsApp receipt-intake bot and Gmail forwarding-address ingestion not built; OCR adapter (P4-01) and Gmail API OAuth/ingest (P4-03) code implemented but need engine/Google Cloud credentials; product-page capture extension (P4-10) implemented; tag suggestion UI with human confirmation still open.
4. **Live notification channels** — SMTP/Telegram/IMAP live-verified 2026-12-31; WhatsApp Cloud API sender adapter implemented + fake-tested but live send needs Meta Business/Cloud API credentials + approved template/24h window; automatic outbox worker still open.
5. **Telugu UI** — localise web UI labels and reminder text; current UI is English with bilingual docs.
6. **Real accuracy evidence** — consented holdout corpus (even 20–50 invoices) + pilot metrics; then `cover eval` gates can move from `insufficient_sample` to real precision/silent-error numbers.
