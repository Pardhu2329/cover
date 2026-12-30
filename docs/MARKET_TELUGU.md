# Telugu states market brief — Telangana & Andhra Pradesh (for COVER beta)

**Prepared:** 2026-12-30 · **Purpose:** choose which products, apps and policy coverage matter most for a Telugu-community beta of COVER.
**Method:** desk research on public news/industry reports (links below), plus live policy-page checks recorded in `docs/POLICY_VERIFICATION.md`. Numbers are from the cited sources; treat them as directional, not a substitute for your own pilot survey.

---

## 1. What people buy most online (Telangana + Andhra Pradesh)

| Category | Evidence (Telugu-state specific) | COVER implication |
|---|---|---|
| **Smartphones** | Largest festive GMV contributor (38–40% of GMV, ~₹9,100–9,600 crore) across e-commerce; Telangana sees double-digit smartphone growth with premiumisation (>₹20,000 devices, premium home entertainment +45%, wearables mid-premium ₹4,000–7,000 +60%). | Highest-priority category: 7/10-day replacement vs service-centre replacement tags matter most. |
| **Consumer electronics & accessories** | Smart TVs, wearables, audio; Amazon Bazaar electronic accessories 4× YoY in Telangana/AP; mobile covers among top sellers. | Earbuds/speakers/smartwatches/mobile covers: Amazon/Flipkart tag rules + warranty entitlements. |
| **Fashion (women's & men's)** | Amazon Bazaar Telangana/AP: women's fashion 6× YoY, Home & Kitchen 8× YoY; top sellers include **sarees, kurtis, fashion jewellery**; festive: men's watches 12×, women's fashion 8× (kurtis/sarees), men's ethnic wear 2×; fashion GMV +22–25% YoY. | 10-day exchange / 10–30-day returnable tags; Myntra/Ajio/Meesho coverage is the biggest gap. |
| **Home & kitchen** | Amazon Bazaar Home & Kitchen 8× YoY; top sellers: home décor, utility kitchen items; home renovation among AP big-ticket plans (31%). | Mixers, cookware, storage, décor — tag + warranty reminders. |
| **Large appliances / white goods** | Andhra urban households: ~1 in 4 plan >₹20,000 festive spend; big-ticket focus: home renovation 31%, smartphones/electronics 27%, white goods & appliances. | ACs, refrigerators, washing machines, TVs: installation-linked returns + extended-warranty entitlements (Croma/Reliance Digital/Vijay Sales/Bajaj Electronics gap). |
| **Grocery & quick commerce** | Quick commerce (Blinkit/Zepto/Instamart/Flipkart Minutes) expanding beyond groceries into fashion/electronics/beauty; BigBasket/DMart Ready in Telugu cities. | Short complaint windows (24–72h) are easy to miss — COVER's reminder value is high; groceries mostly non-returnable except issues. |
| **Beauty & personal care** | Festive beauty demand growing; quick commerce widening into beauty. | Often non-returnable if opened; Nykaa/Purplle/Tira coverage gap. |

**Most-bought summary for beta testers:** smartphones → earbuds/smartwatches → sarees/kurtis/fashion jewellery → kitchen/home items → AC/fridge/TV (festive) → groceries/quick-commerce baskets.

## 2. What is bought least online (low online penetration)

| Category | Evidence | Why it matters for COVER |
|---|---|---|
| **Furniture** | NDTV Profit: furniture online penetration ~0.18%; large/infrequent purchases still offline (The Hindu BusinessLine). | Low deadline volume; item-level delivery/installation dates often manual. |
| **High-value jewellery** | FICCI: jewellery is a huge offline market polarising toward lighter karats/digital gold; NDTV Profit lists high-value durable categories with very low online shares. | Brand store policies + hallmark/return rules differ; not a beta priority. |
| **Medical equipment** | NDTV Profit: ~0.32% online penetration. | Niche; warranty/entitlement tracking can help but low frequency. |
| **Recreational/sports goods** | NDTV Profit: ~0.52% online penetration (though Decathlon has niche online presence). | Low priority for first beta. |
| **Fresh vegetables/produce** | NDTV Profit: "clothes go digital, vegetables don't" — fresh produce remains largely offline (quick-commerce is changing city pockets). | Groceries bought online are mostly staples/packaged/quick-commerce baskets with short complaint windows. |
| **Beauty & home/living (historically)** | Kearney: lower e-commerce penetration in beauty and home & living; quick commerce is now lifting these. | Growing, not least anymore — watch quick-commerce + Nykaa/Tira. |

**Takeaway:** beta messaging should lead with **smartphones, electronics/accessories, fashion (sarees/kurtis/jewellery), home & kitchen, appliances and quick-commerce groceries** — the categories where return/warranty reminders actually save money. Furniture/jewellery/medical are low-frequency online categories — leave them out of first-wave onboarding.

---

## 3. Apps & websites Telugu shoppers use — policy coverage status

| Platform | Type | Used for | Verified policy coverage today |
|---|---|---|---|
| **Amazon.in** | Marketplace | Everything (phones, electronics, fashion, home) | ✅ **Verified** — 5 product-page tags (`amazon_replacement_7/10`, `amazon_returnable_10/30`, `amazon_exchange_10`) |
| **Flipkart** | Marketplace | Phones, electronics, fashion, home | ✅ **Verified** — 8 product-page tags (replacement 7/10, refund/replacement 10, exchange 10, refund 2/7, refund+replacement 7, service-centre 7) |
| **BigBasket** | Grocery/appliances | Groceries, appliances, electronics | ✅ **Verified** — 2 tags (`bigbasket_appliance_7d`, `bigbasket_electronics_7d`) |
| **Blinkit** | Quick commerce | Groceries, general merchandise | ✅ **Verified** — 4 complaint-window tags (`blinkit_consumable_3d`, `blinkit_general_1d`, `blinkit_freebie_missing_3d`, `blinkit_wrong_order_1d`) |
| **Myntra** | Fashion | Sarees, kurtis, footwear, jewellery | ✅ **Verified product-page descriptors (partial)** — FAQ says the **product details page** sets the period; 2 observed live descriptors encoded: `myntra_return_7` ("Easy 7 days returns and exchanges"; sampled on sarees/kurtis/men tshirts/women flats/fashion jewellery) and `myntra_exchange_14` ("Easy 14 days exchanges" — exchange-only, cannot be returned; beauty sample). Product pages don't state a start event; delivery-date anchor documented. Other descriptors stay untagged → abstain |
| **Ajio** | Fashion | Apparel, footwear | ❌ Site blocked scripted fetch (403) — needs browser-rendered snapshot |
| **Meesho** | Value marketplace | Fashion, home, kitchen | ❌ 403 blocked — needs browser-rendered snapshot |
| **Nykaa / Tira / Purplle** | Beauty | Beauty & personal care | ⏳ Nykaa 503 / Tira SSL error; Purplle policy captured: damaged items reported **the day you receive them**, incorrect items replaced, other reasons case-by-case (no fixed day window); pending |
| **Tata Cliq** | Fashion/lifestyle | Apparel, electronics | ⏳ Terms pages captured: **product page prevails**; electronics non-installable 7 days from delivery; Home & Furniture 7-day damaged/defective/wrong/missing exceptions — needs product-page tag vocabulary; pending |
| **JioMart** | Grocery/marketplace | Groceries, home | ⏳ Official `/page/cancellation-return-refund-policy` captured: category annexure table (7/10 days, electronics 5 days DOA / 24h damage, non-returnable lists) — needs category/tag mapping; no guessed window |
| **Zepto** | Quick commerce | Groceries, general | ❌ JS challenge/empty response; `/return-policy` 404 |
| **Swiggy Instamart / Flipkart Minutes** | Quick commerce | Groceries, general | ❌ Not yet checked |
| **Croma** | Electronics | Phones, TVs, appliances | ⏳ Official `/cancellation-and-return` captured: 7-day replacement-only table for electronics/appliances (defective/damaged/wrong only, no buyer's remorse) — start anchor not explicitly stated, so not encoded yet |
| **Reliance Digital** | Electronics | Phones, TVs, appliances | ✅ **Verified (merchant-wide)** — 5-day return/replacement from delivery for damaged / defective / DOA / missing / wrong items (physical damage/missing report within 24h; activation & non-returnable exclusions; conditional refunds; not change-of-mind; no tag needed; no warranty duration asserted) |
| **Vijay Sales** | Electronics (AP/Telangana + west/central India delivery cities; online) | Appliances, electronics | ✅ **Verified (merchant-wide, explicit non-returnable)** — after accepting delivery there are **no returns/refunds**; discrepancies must be raised before accepting delivery; resolves as `NON_RETURNABLE` (no due date, no reminder, no invented window); no tag needed; no warranty duration asserted |
| **Bajaj Electronics** | Telugu-states electronics chain | Phones, appliances (Telangana/AP) | ✅ **Verified (merchant-wide)** — 7-day exchange/replacement from delivery for defective / damaged / DOA / wrong items (demo/installation products also 7 days from demo/installation; delivery anchor conservative; policy sections hosted under `/privacy-policy`; no tag needed; no warranty duration asserted) |
| **Pai International** | Telugu/Karnataka electronics chain | Mobiles, ACs, laptops | ✅ **Verified (merchant-wide)** — 4-day return window ONLY for damaged-on-delivery / dead-on-arrival items, initiated before brand demo/installation; change-of-mind returns not applicable; no product-page tag required; no warranty duration asserted |
| **DMart Ready** | Grocery | Daily essentials | ✅ **Verified (merchant-wide)** — **7 days from invoice date** (`start_anchor: invoice_date`, schema v5 `orders.invoice_date`), refund only (no exchange), unused/intact + original invoice; perishables/seasonal/bulk/personal-utility/fresh-flower exclusions; manufacturer-warranty products handled by brand; missing invoice date falls back to order date as a flagged estimate; no tag needed |
| **Snapdeal** | Value marketplace | Fashion, home | ❌ 404 / timeout — retry later |
| **Decathlon / IKEA** | Sports / furniture | Sports goods, home | ❌ Policy URL moved (404) — low beta priority |
| **Brand stores** (Apple, Samsung, Xiaomi, OnePlus, boAt…) | D2C | Phones, wearables | ❌ Not covered — entitlements can track brand warranty manually for now |

**Tag chooser inside the app:** `cover tags` (or `cover tags --merchant flipkart`) lists every verified product-page tag, its return rule and citation; `cover product set-policy-tag --line-item ID --tag TAG` applies it. Run inside a verified-only DB so uncovered merchants **abstain** into the review queue instead of guessing. Product-page tags include **Myntra** (`myntra_return_7`, `myntra_exchange_14`) in addition to Amazon.in/Flipkart/BigBasket/Blinkit; merchant-wide verified rules (**Pai International**, **Reliance Digital**, **Bajaj Electronics**, **DMart Ready**, **Vijay Sales**) need no tag and apply automatically; `cover merchants` shows **10 verified / 17 pending** with the verified pack loaded.

**Tier-2 coverage requests & wait pages (built):** all platforms above are seeded in the merchant registry (`cover merchants` / web `/merchants`). Verified merchants appear green; pending/unlisted websites appear orange/red as `POLICY PENDING` and can be requested by the user. Each request gets its own wait page `/requests/<id>` with an orange/red `WAITING FOR POLICY` component (auto-refreshes every 30s) that turns green when verified coverage is imported and raises a dismissible pop-up on every page. `no_policy` review items link to a prefilled request form. CLI: `cover request-website Myntra`, `cover requests`, `cover requests-seen`. With the verified pack loaded: **10 verified merchants, 17 pending** (Tier-1 + Pai International, Reliance Digital, Bajaj Electronics, DMart Ready, Vijay Sales and Myntra product-page descriptors verified).

---

## 4. What the Telugu beta needs to run at full power

1. **Verified coverage (done for Tier-1 + six Tier-2 merchants):** Amazon.in, Flipkart, BigBasket, Blinkit, **Myntra** → 21 product-page tags covering smartphones, electronics, fashion on marketplaces (sarees/kurtis/tshirts/flats/jewellery 7-day returns & exchanges; beauty 14-day exchange-only), appliances/electronics on BigBasket, and quick-commerce complaint windows; **Pai International** → merchant-wide 4-day damaged/DOA return window (before installation); **Reliance Digital** → merchant-wide 5-day damaged/defective/DOA/missing/wrong return/replacement window; **Bajaj Electronics** → merchant-wide 7-day defective/damaged/DOA/wrong exchange/replacement window; **DMart Ready** → merchant-wide 7 days from invoice date, refund only; **Vijay Sales** → explicit non-returnable (`NON_RETURNABLE`, no deadline); **26 rules total, 10 verified merchants / 17 pending apps**.
2. **Remaining Tier-2 platform policies (next, needs browser-rendered snapshots or manual capture):** other Myntra product-page descriptors not observed yet, Ajio, Meesho (value fashion/home), Nykaa (beauty), JioMart (category annexure matrix), Zepto/Swiggy Instamart/Flipkart Minutes (quick commerce), Croma (7-day table but missing anchor; hidden content gives 48h damage-report window), Tata Cliq (product page prevails; category pages captured), brand stores. Because some state "product page prevails", each needs a product-page tag vocabulary/category mapping + archived snapshots; until then users can request any of them on `/merchants` and wait on `/requests/<id>` (orange/red) for the added pop-up. **Tier-2 directory + waitlist pages + pop-up are built** (schema v4/v5, `cover merchants`, `cover request-website`, `/merchants`, `/requests`, `/requests/<id>`).
3. **Product-page tag capture for non-technical users:** today the user/operator picks a tag from the product page. For community scale we need a simple capture flow (checkout/product-page screenshot upload → operator/LLM tag suggestion → confirm) and a Telugu tag cheat-sheet (in `docs/BETA_TELUGU_LAUNCH.md`).
4. **Telugu onboarding & support:** bilingual guide + WhatsApp invite copy (created), future Telugu UI labels (web UI is English today).
5. **Community intake channel:** most Telugu users share receipts on WhatsApp, not email. Beta can run **operator-assisted** (users send invoice PDFs/photos/screenshots; operator ingests via `cover ingest` / manual entry); for self-serve we still need WhatsApp/Telegram receipt intake or OCR for paper bills (Phase 4).
6. **Notifications the community actually reads:** Telegram adapter + ICS export work today; a real bot token + email/WhatsApp channel and live SMTP verification are still needed for automatic reminders. Operator-assisted beta can send WhatsApp/Telegram reminders manually from COVER's generated message text.
7. **Hosted/shared access:** the local web UI has no auth. For a public beta you need hosted mode (auth, TLS, Postgres, DPDP-safe consent, deletion) or run operator-assisted local sessions — hosted mode remains Phase 4.
8. **Pilot measurement kit:** consent text, feedback form, confirmed-savings tracking, and a later consented real holdout corpus so `cover eval` gates can move off synthetic data (`docs/BETA_PLAN.md`).
9. **Trust/privacy for the community:** never ask for bank OTPs/passwords/card numbers; anonymise/black out personal details before sharing invoices; local-first storage; users can delete data anytime.

## Sources

- Telangana Today — [Amazon Bazaar sees rapid growth in Telangana, Andhra Pradesh](https://telanganatoday.com/amazon-bazaar-sees-rapid-growth-in-telangana-andhra-pradesh) (women's fashion 6×, home & kitchen 8×, electronic accessories 4×; top sellers sarees/kurtis/jewellery/kitchen/mobile covers).
- The Hindu — [Telangana records double-digit growth in smartphone sales; premiumisation ahead of AGIF 2025](https://thehindu.com/news/national/telangana/premium-tech-demand-surges-in-telangana-ahead-of-amazons-festive-sale-double-digit-growth-in-smartphone-sales/article70035161.ece) (premium phones, smart TVs +45%, wearables).
- Andhra Vani — [E-commerce platforms see massive gains in festive sales](https://andhravani.com/article/e-commerce-platforms-see-massive-gains-in-festive-sales-740146f0) (smartphones 38–40% GMV).
- Times of India (Vijayawada) — [1 in 4 Andhra urban households to spend over ₹20,000 this festive season](https://timesofindia.indiatimes.com/city/vijayawada/1-in-4-andhra-urban-households-to-spend-over-rs-20000-this-festive-season/articleshow/123751459.cms) (home renovation 31%, smartphones/electronics 27%, white goods).
- Telangana Today — [Festive sales: e-commerce platforms clock ₹24,000 crore in two days](https://telanganatoday.com/festive-sales-e-commerce-platforms-clock-rs-24000-crore-in-two-days) (fashion GMV +22–25% YoY).
- PNI News — [Telangana celebrates Amazon Great Indian Festival 2025](https://pninews.com/amp/telangana-celebrates-amazon-great-indian-festival-2025-with-stronger-demand-faster-deliveries-and-smarter-savings) (men's watches 12×, women's fashion 8×, men's ethnic 2×).
- NDTV Profit — [Online India, Offline Mandi: Shopping For Clothes Go Digital, Vegetables Don't](https://ndtvprofit.com/business/online-india-offline-mandi-shopping-for-clothes-go-digital-vegetables-dont-12263544) (furniture 0.18%, medical equipment 0.32%, recreational goods 0.52% online).
- The Hindu BusinessLine — [How India's online shopping habits have shifted](https://thehindubusinessline.com/opinion/how-indias-online-shopping-habits-have-shifted/article69820199.ece) (large/infrequent purchases remain offline).
- Kearney — [Value e-commerce: the next big leap in India's retail market](https://kearney.com/industry/consumer-retail/article/value-ecommerce-the-next-big-leap-in-india-retail-market) (low online penetration in beauty and home & living).
- FICCI — jewellery market report (high-value/offline polarisation).
- Platform landscape: IBEF [E-commerce industry in India](https://www.ibef.org/industry/ecommerce), USDA GAIN [India's E-commerce and Quick Commerce Market 2025](https://apps.fas.usda.gov/newgainapi/api/Report/DownloadReportByFileName?fileName=India%27s%20E-commerce%20and%20Quick%20Commerce%20Market_Mumbai_India_IN2025-0043), Bank of Scotland [E-commerce in India](https://bankofscotlandtrade.co.uk/en/market-potential/india/ecommerce).
- Regional electronics chains: Economic Times topic mention of Bajaj Electronics and Pai International across Andhra Pradesh/Telangana.
