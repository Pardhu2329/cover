# COVER — what YOU need to do (complete step-by-step checklist)

**Repo:** https://github.com/Pardhu2329/cover · **Updated:** 2026-12-31 · **Version:** `v0.1.0` reference implementation
This file lists everything that **only you (the human)** can do right now, with exact steps and commands. Everything else that AI can do without your accounts/data has been completed (34 verified rules / 27 tags / 12 verified merchants; schema v6 seller/fulfilment dimension; real verified policy watchlist + scheduled workflow; secret redaction + scan; 211 tests). See `STATUS.md`, `docs/TODO.md`, `docs/DEPLOYMENT.md` for the full gap list.

Run commands in **cmd.exe** (or copy into PowerShell; replace `C:\path\...` with your own folder). **Never paste real OTPs, passwords, card numbers, API keys or full bank statements into chat, git or docs.**

---

## 1. GitHub secret alert — close the loop (2 minutes)
The reported key was **Croma's own Google Maps API key** embedded in Croma's public page HTML (not a key in your Google Cloud account). We already redacted it from the working tree, rewrote all git history so no commit contains it, force-pushed `main` + tag `v0.1.0`, and added automatic redaction + a secret-scan test (`tests/test_no_secrets.py`) so it cannot be re-committed.
- [ ] Open GitHub → repo **Security** → **Secret scanning alerts** → find the `Google API Key` alert for the old Croma snapshot → **Dismiss / Resolve** as a third-party/public key (or "used in tests" if that's the only option; explain in comment "Croma public Maps JS key, redacted; history rewritten").
- [ ] Optional (immediate full purge of GitHub's cached old commit): GitHub Support → "Remove cached view of sensitive data" for `Pardhu2329/cover` old commit `c80ae45f` (do **not** include the key itself). GitHub keeps unreachable objects accessible by exact SHA for a while.
- [ ] If you ever added a **personal** Google Cloud API key to this repo/project, rotate it in Google Cloud Console → APIs & Services → Credentials (none was found in this repo).
- [ ] Verify clean: `python -m pytest tests/test_no_secrets.py -q` (2 passed).

- **Multi-device sync (P4-06):** append-only content-addressed fact bundles:
  ```bat
  cover --db device_a.db sync export --out sync_a.json --owner device-a
  cover --db device_b.db sync import --in sync_a.json --owner device-b --as-of 2026-12-31
  ```
  Import is idempotent, recomputes deadlines deterministically, preserves deadline history, propagates overrides; a `<db>.sync.lock` lease prevents concurrent senders (TTL takeover). File-bundle transport only (no cloud relay); both devices need the same policy pack. Sync bundles/event logs are gitignored.

- **Optional LLM fallback (P4-02/P4-08):** configure an OpenAI-compatible endpoint via env `COVER_LLM_API_URL`, `COVER_LLM_MODEL`, optional `COVER_LLM_API_KEY`; run `cover --db telugu_beta.db ingest order.pdf --llm-fallback` or `cover entitlement add-from-doc --line-item ID --file plan.pdf --llm-fallback`. It only fills missing fields, validates JSON/arithmetic/clause quotes, caps confidence at 0.55 and creates a human review; plan drafts still need `cover entitlement confirm`. Default (without flag/config) makes no LLM calls.

- **Optional OCR (P4-01):** install an OCR engine: `pip install ".[ocr]"` + install Tesseract-OCR (Windows build) **or** `pip install ".[ocr-paddle]"`; then `cover --db telugu_beta.db ingest receipt.png`. Options: `set COVER_OCR_ENGINE=tesseract` or `paddleocr`. OCR output is untrusted: COVER parses it, archives the image, and always flags `ocr_extraction_used` for human review; without an engine you get a clear error (no invented text).

## 2. Run the Telugu community beta (P3-14 / P3-06 / P3-08) - you are the operator
This is the highest-value remaining work: real users + real feedback.

**A. Prepare COVER (5 min)**
```bat
cd /d P:\projects\cover
python -m pip install -e ".[dev]"
python -m pytest -q
cover --db telugu_beta.db init --pack fixtures/policy_pack/verified_public.yaml
cover --db telugu_beta.db merchants
cover --db telugu_beta.db tags
cover app --db telugu_beta.db --port 8765
```
A standalone **COVER app window** opens (Edge/Chrome `--app`, no tabs/address bar) backed by a loopback-only server; on Windows you can also double-click `COVER.cmd` for the default `cover.db` app. Leave it running. **Do not expose port 8765 to the internet** (local UI has no auth; keep it on your machine). Browser-tab mode remains `cover --db telugu_beta.db web --host 127.0.0.1 --port 8765` if you prefer it.

**B. Invite 5–8 people (Day 0–1)** (no group required — share the beta page and invite directly one-to-one with friends)
- Open `docs\beta\index.html` in Chrome → you can share the file, or enable GitHub Pages: repo **Settings → Pages → Deploy from a branch → main / `/docs`** → page becomes `https://pardhu2329.github.io/cover/beta/` (only public marketing copy; no personal data).
- Share individually with friends (WhatsApp/Telegram DM/SMS) and copy-paste the invite from `docs/BETA_TELUGU_LAUNCH.md` §3 (or a short one: "Send your Amazon/Flipkart/BigBasket/Blinkit/Myntra/Nykaa/Croma/Pai/Reliance Digital/Bajaj/DMart Ready/Vijay Sales order invoice or screenshot + the product-page return line; we'll track your return/warranty deadline and remind you. Reply JOIN."). A WhatsApp/Telegram group is optional — one-to-one sharing works for a 5–8 person beta.
- Pick a mix: Amazon/Flipkart phone or earbuds, BigBasket appliance/electronics, Blinkit grocery, Myntra fashion, Pai/Reliance/Bajaj/Croma electronics, DMart grocery, Vijay Sales.

**C. Onboard each user (~3 min; 1–2 orders each)**
1. Get consent (message: "I agree COVER stores my invoice details locally for deadline reminders; I can ask to delete them anytime. No OTPs/passwords/card numbers.").
2. Ask for:
   - invoice PDF / email / clear screenshot (black out name/address/phone if they want),
   - **product-page screenshot showing the return policy line** (e.g. "7 days replacement only", Myntra "Easy 7 days returns and exchanges", Croma "7 Days Brand Replacement", Flipkart "No returns"),
   - product name, category (optional), price, order date, delivery date, invoice date (DMart Ready).
3. Create `order.json` (example):
   ```json
   {
     "merchant": "amazon_in",
     "order_ref": "404-1234567-1234567",
     "ordered_at": "2026-12-20",
     "delivered_at": "2026-12-22",
     "items": [
       {"name": "Sony WH-1000XM5 Headphones", "category": "audio_headphones", "seller_type": "marketplace", "price": 24990, "product_policy_tag": "amazon_replacement_7"}
     ]
   }
   ```
   For DMart Ready add `"invoice_date": "2026-12-21"` inside the order (or top level). Optional `"fulfilment": "amazon_fulfilled"` / `"seller_fulfilled"` / `"flipkart_fulfilled"` (Amazon/Flipkart replacement eligibility). Valid tags: `cover tags --merchant amazon_in|flipkart|bigbasket|blinkit|myntra|croma`; merchant-wide rules need no tag (Pai International, Reliance Digital, Bajaj Electronics, DMart Ready, Vijay Sales, Croma damaged, Nykaa return 15d). For Croma, if the product page says "7 Days Brand Replacement", set `--tag croma_brand_replacement_7`; otherwise the 48h damaged rule applies flagged `NEEDS_CONFIRMATION`. For Amazon non-returnable items set `--tag amazon_non_returnable` (shows NON_RETURNABLE, no due date/reminder). For Flipkart products whose page says "No returns" set `--tag flipkart_no_returns` (shows NON_RETURNABLE; replacement/damaged remedies are not asserted).
   ```bat
   cover --db telugu_beta.db purchase add --json order.json --as-of 2026-12-31
   cover --db telugu_beta.db deadline list
   cover --db telugu_beta.db product set-policy-tag --line-item LINE_ITEM_ID --tag amazon_replacement_7 --as-of 2026-12-31
   cover --db telugu_beta.db product set-fulfilment --line-item LINE_ITEM_ID --fulfilment seller_fulfilled --as-of 2026-12-31
   cover --db telugu_beta.db reminder schedule
   cover --db telugu_beta.db reminder ics --out user_name.ics
   ```
   Review queue check: `cover --db telugu_beta.db reviews` (uncovered merchant → `no_policy`; go to `/merchants` or `cover request-website "<App>"` → user gets wait page `/requests/<id>`, turns green + pop-up when a verified policy is added).
4. Send the `.ics` file to the user's phone (calendar alarms), and/or send the reminder text (`cover reminder list` shows what will be sent; `cover --db telugu_beta.db reminder run --sink outbox.jsonl` writes messages). Confirm message wording before forwarding on WhatsApp.
5. Log each user in `docs/PILOT_TRACKER.md` (create a simple table: user alias, merchant(s), orders tracked, deadline date, would-have-missed? confirmed save ₹, corrections, uncovered app requested, confusion notes).

**D. Mid-point & end (Day 5–7, Day 12–14)**
- Day 5–7: collect corrections/confusion; run the bilingual feedback form in `docs/BETA_TELUGU_LAUNCH.md` §5; note requested apps.
- Day 12–14: compute metrics (confirmed saves vs self-reported would-have-missed — keep separate; missed deadlines; review-queue rate; corrections; NPS) and write **`docs/PILOT_REPORT.md`**. Update gates/roadmap with real numbers.
- **Privacy:** for deletion, if you used a dedicated DB per tester just delete their `.db` + `documents/` (or keep `telugu_beta.db` private; backup copies to a safe folder; never commit any `*.db` or `documents/` — `.gitignore` already ignores them).

## 3. Collect a real holdout corpus (P2-11) — unlocks real accuracy claims
Ask beta users for **explicit consent** to keep anonymised invoices for accuracy evaluation (separate opt-in from beta; right to withdraw/delete; do not include third-party personal data). Target: even 20–50 gives directional numbers; auto-accept gates need ≥300/field segment and ≥200 for policy resolution.
- Anonymise: black out name, address, phone, email, last-4 card, GSTIN, tracking links, QR codes; keep merchant, dates, amounts, item names, SKUs, order/invoice IDs (pseudonymise IDs consistently).
- Layout: create `C:\Users\PARDHU\holdout\docs\` + `manifest.json` (see `docs/BETA_PLAN.md` §Holdout corpus kit for fields: `file`, `expected.outcome` (`auto`/`flagged`), `merchant`, `order_id`, `ordered_at`, `delivered_at`, `total_cents`, `line_items[...]`, optional `deadlines`).
- Run: `cover eval --corpus C:\Users\PARDHU\holdout --out reports\holdout --as-of 2026-12-31`; commit report; never tune parsers on the holdout. P2-14 calibration becomes usable only when gates pass (0 silent errors, ≥99% observed accuracy, n≥300).

## 4. Turn on the scheduled policy watcher (P2-12) — no secrets needed
We added `fixtures/policy_pack/watchlist.verified.yaml` (22 citations across Amazon.in, Flipkart, BigBasket, Blinkit, Bajaj Electronics, Vijay Sales) + citation-mode monitor + updated `.github/workflows/policy-watch.yml` (durable cache/artifact).
- [ ] On GitHub open **Actions** tab; if prompted, click **"I understand my workflows, go ahead and enable them"**.
- [ ] Open workflow **"Policy watch (verified public sources)"** → **Run workflow** (main branch). Wait ~1–3 min; check the run log: all 22 should be `no_change` (or a `citation_missing` event if a merchant page changed wording — that creates a pending review item; investigate manually; never auto-apply).
- [ ] Artifact **policy-watch-state** holds the DB + snapshots (30 days). If the run fails because GitHub Actions are disabled/billing, run locally:
  ```bat
  cover --db policy-watch.db init --pack fixtures/policy_pack/verified_public.yaml
  cover --db policy-watch.db policy watch --watchlist fixtures/policy_pack/watchlist.verified.yaml
  cover --db policy-watch.db policy events --pending
  ```
  Schedule it with Windows Task Scheduler (daily) if not using GitHub Actions.
- Rendered/JS pages (Pai International, Reliance Digital, DMart Ready, Croma, Myntra product pages, Flipkart product-page descriptors like "No returns") are not watched by this static workflow; refresh them with `python scripts/capture_policy_dom.py ...` before TTL expiry (next due **2027-01-29/30**).

## 5. Docker build smoke — DONE (verified 2026-12-31) · PyPI optional

Docker image `cover:v0.1.0` is built and **verified working** (running container `intelligent_shaw`, logs: `COVER web UI on http://0.0.0.0:8765 (db: /data/cover.db)`, `http://127.0.0.1:8765/` returns HTTP 200, `cover tags --merchant amazon_in` and `cover policy validate` pass inside the container). Reference commands:

```bat
cd /d P:\projects\cover
docker build -t cover:v0.1.0 .
docker run --rm cover:v0.1.0 --help
docker volume create cover-data
docker run --rm -v cover-data:/data cover:v0.1.0 init --pack fixtures/policy_pack/verified_public.yaml
docker run --rm -v cover-data:/data cover:v0.1.0 tags --merchant amazon_in
docker run --rm -v cover-data:/data -v "%CD%\fixtures:/app/fixtures:ro" -p 127.0.0.1:8765:8765 cover:v0.1.0 web --host 0.0.0.0 --port 8765 --allow-insecure-bind
```

Note: `--allow-insecure-bind` is required for non-loopback local binding (the local UI has no auth); keep the host publish on `127.0.0.1` only and never expose it publicly.

- [x] Docker image build + web/CLI smoke verified (keep `127.0.0.1` binding; the container serves on `0.0.0.0` internally only).
- [ ] Optional PyPI: `python -m build`, `twine check dist/*`, `twine upload dist/*` (needs PyPI token; never commit token).

## 6. Live notification / intake channel smoke tests (P3-12 / P4-03 / P4-04)
**ALL THREE LIVE-VERIFIED 2026-12-31**: Telegram reminder delivered; SMTP send ledger shows T-3 (attempts=1) and T-1 (attempts=2, succeeded on retry) as `sent` via Gmail STARTTLS/App Password; IMAP authenticated and fetched 5 messages (matched 58) — all 5 were non-invoice emails and correctly flagged `needs_review`. Remaining optional: invoice-specific IMAP search, bounce handling, Gmail API OAuth live consent (`cover gmail-auth`, code exists, needs Google Cloud credentials), forwarding-address ingestion, WhatsApp live send (adapter exists, needs Meta credentials) and WhatsApp receipt-intake bot. Use test accounts; never commit tokens/passwords.

**Telegram (verified)**
1. In Telegram, message **@BotFather** → `/newbot` → follow prompts → copy the bot token.
2. Message your new bot (e.g. "hi") from your Telegram account, then open `https://api.telegram.org/botYOUR_TOKEN/getUpdates` (replace `YOUR_TOKEN` with your token) → copy `result[0].message.chat.id`. If `result` is `[]`, you have not messaged the bot yet or need `/start`.
3. In cmd (current window only; not saved), use a DB **with pending reminders** (an empty `telugu_beta.db` gives `claims=0`):
   ```bat
   set COVER_TELEGRAM_TOKEN=your-bot-token
   set COVER_TELEGRAM_CHAT_ID=your-chat-id
   set TESTDB=C:\Users\PARDHU\AppData\Local\Temp\opencode\telegram_test.db
   cover --db %TESTDB% init --pack fixtures\policy_pack\verified_public.yaml
   cover --db %TESTDB% purchase add --json examples\verified_purchase.json --as-of 2027-01-10
   cover --db %TESTDB% reminder schedule --now 2027-01-10T10:00:00
   cover --db %TESTDB% reminder list --state pending
   cover --db %TESTDB% reminder run --now 2027-01-11T10:00:00 --telegram-token-env COVER_TELEGRAM_TOKEN --telegram-chat-id %COVER_TELEGRAM_CHAT_ID%
   ```
   Verified: one T-3 message delivered to Telegram; check `cover --db %TESTDB% reminder list --state sent`; never commit the token.

**Email SMTP (verified 2026-12-31)**
- Gmail **App Password** (requires 2-Step Verification: Google Account → Security → App passwords), not your normal password. Use a DB with pending reminders (`%TESTDB%` above has T-1/DUE pending after the Telegram test; run with `--now 2027-01-13T10:00:00` to send T-1). If there are no pending reminders, output is `claims=0 sent=0 failed=0` — that does **not** mean SMTP worked.
- Verified run produced `sent` entries for T-3 (attempts=1) and T-1 (attempts=2, one retry before success); `attempts=2` on T-1's successful row means it recovered on retry. Check the Gmail inbox; if two T-1 mails arrived, that's the documented at-least-once duplicate window (crash after send before commit) / retry duplicate risk.
```bat
set COVER_SMTP_HOST=smtp.gmail.com
set COVER_SMTP_USER=your-gmail@gmail.com
set COVER_SMTP_PASSWORD=your-16-char-app-password
set COVER_SMTP_FROM=your-gmail@gmail.com
set COVER_SMTP_TO=your-gmail@gmail.com
cover --db %TESTDB% reminder run --now 2027-01-13T10:00:00 --smtp-host %COVER_SMTP_HOST% --smtp-port 587 --smtp-user %COVER_SMTP_USER% --smtp-password %COVER_SMTP_PASSWORD% --smtp-from %COVER_SMTP_FROM% --smtp-to %COVER_SMTP_TO%
```
Verify `claims=1 sent=1 failed=0`, email arrives, and `reminder list --state sent` shows sent.

**IMAP (live auth/fetch verified 2026-12-31)**
- Gmail **App Password** (2FA on; Gmail Settings → Forwarding and POP/IMAP → Enable IMAP). Verified: search matched 58, fetched 5, all 5 ordinary non-invoice emails flagged `needs_review` (honest abstention; not a bug). For invoice extraction testing search invoice mail (e.g. `--search "FROM amazon.in"` or `"SUBJECT invoice"`). Replace `your-gmail@gmail.com` with your real address — **do not use literal `you@gmail.com`**. `AUTHENTICATIONFAILED Invalid credentials` means wrong/missing App Password (normal Gmail password will fail) or wrong username. `COVER_IMAP_PASSWORD` must be set in the same cmd window. Use a separate test DB so smoke-test emails don't pollute beta data.
```bat
set COVER_IMAP_PASSWORD=your-16-char-app-password
cover --db C:\Users\PARDHU\AppData\Local\Temp\opencode\imap_test.db init --pack fixtures\policy_pack\verified_public.yaml
cover --db C:\Users\PARDHU\AppData\Local\Temp\opencode\imap_test.db ingest-imap --host imap.gmail.com --user your-gmail@gmail.com --search "SINCE 01-Dec-2026" --limit 5 --as-of 2026-12-31
```
**Gmail API OAuth (optional; code complete, live consent needs your Google Cloud client):**
1. Google Cloud Console → new project → enable **Gmail API** → OAuth consent screen (Testing, add your email as test user) → **Credentials → Create OAuth client ID → Desktop app**.
2. Set env in cmd (never commit secrets):
   ```bat
   set COVER_GMAIL_CLIENT_ID=your-client-id.apps.googleusercontent.com
   set COVER_GMAIL_CLIENT_SECRET=your-client-secret
   cover gmail-auth
   cover --db telugu_beta.db ingest-gmail --query "from:amazon.in" --limit 5 --as-of 2026-12-31
   ```
   Browser opens Google consent (read-only `gmail.readonly`); token saves to gitignored `gmail_token.json` (override `--token-file`/`COVER_GMAIL_TOKEN_FILE`). Never commit the token. Forwarding-address ingestion is not built.

Check review queue/deadlines; ensure no duplicate docs. Never paste tokens/passwords in chat; unset after: `set COVER_IMAP_PASSWORD=` / `set COVER_SMTP_PASSWORD=` / `set COVER_TELEGRAM_TOKEN=` / `set COVER_GMAIL_CLIENT_SECRET=`.

## 7. Decisions needed before hosted self-serve launch (Phase 4 / M2)
**Earlier decision 2026-12-31: you chose Option A** for production rollout (operator-assisted local beta until pilot results are in). Later the same day you explicitly asked to complete Phase 4, so **all P4-01..P4-11 code items were implemented and tested on 2026-12-31**.
Public self-serve **production deployment** (domain/TLS operations, shared Postgres scale adapter, automated backups/restore test, DPDP export/delete UI, monitoring, support) is **not built**; hosted mode code exists (`cover web --hosted` with auth/sessions/per-user isolated SQLite/TLS), and full production operations remain Stage 3 / per `docs/DEPLOYMENT.md`. When you're ready to go hosted, pick an option:
- **Option A (cheapest, recommended first):** continue operator-assisted local beta until pilot results are in; no hosting account needed.
- **Option B (private self-host, hosted mode implemented):** for single-user local use on your PC run `cover app` (or double-click `COVER.cmd`); for multi-user accounts run COVER on your PC/VPS with auth per-user accounts and isolated DBs:
  ```bat
  cover --db unused.db web --hosted --host 127.0.0.1 --port 8765 --auth-db cover_auth.db --users-dir cover_users
  ```
  Open `http://127.0.0.1:8765` → create account → per-user DB auto-initialized with 34 verified rules under `<users-dir>/<user-id>/cover.db` (+ private `documents/` and `policy_submissions/`). Put behind TLS reverse proxy (`--secure-cookies`) or pass `--tls-cert cert.pem --tls-key key.pem`; disable signup with `--no-registration` and create users via `cover auth create-user --email you@example.com --password ...`. Delete an account and its data (not other users/backups) with `cover auth delete-user you@example.com --users-dir cover_users --delete-db`. Shared Postgres is not built (per-user SQLite storage); back up auth DB + users dir. Never expose local non-hosted mode (non-loopback bind is refused unless `--allow-insecure-bind` for isolated container use). Hosted security controls/limits are in `docs/SECURITY.md` and `docs/EXPLAINER.md`.
- **Option C (public hosted):** hosted code exists (auth/sessions/per-user SQLite/TLS + security hardening 2026-12-31, see `docs/SECURITY.md`); production still needs you to provide a hosting provider/domain + accounts (e.g. Render/Railway/Fly.io/Hetzner/VPS + storage/backups + optionally managed Postgres for scale) and operator hardening (TLS/reverse proxy, encrypted backups/restore test, DPDP export/delete UI, monitoring, edge rate limits/WAF, RBAC/MFA/password reset, workers, independent security review) before public signup. Rough sequence: decide hosting/budget → create accounts/domain → set secrets in provider dashboard (never git) → AI deploys/hardens per `docs/DEPLOYMENT.md` §3 Mode C and §7 → staging smoke tests → pilot users → public.
- **WhatsApp notification channel (P4-04):** adapter implemented — requires Meta Business account + WhatsApp Business Cloud API phone number/access token approval for live send; tell the AI if you want to configure live credentials. Receipt-intake bot not built.
- **OCR for paper bills (P4-01)** and **LLM fallback (P4-02/08)** adapters are implemented and opt-in; live use requires installing an OCR engine extra (`pip install ".[ocr]"`/`"[ocr-paddle]"` + Tesseract) or configuring your own OpenAI-compatible endpoint/key (`COVER_LLM_API_URL`/`COVER_LLM_MODEL`), plus privacy review. Defaults remain deterministic/no-LLM/no-engine.

## 8. Optional: help finish remaining Tier-2 policies (needs human browser)
**Browser capture extension (P4-10):** load `extension/` unpacked in Chrome (`chrome://extensions` → Developer mode → Load unpacked), open a public product/policy page, click the icon → **Capture page as JSON** to download URL/title/visible text/candidate policy lines locally. Send that JSON/content to the AI — do not commit raw captures; AI re-captures with `scripts/capture_policy_dom.py` for redacted evidence.

Some sites block scripted/headless capture (AJIO, Meesho, Tira, parts of Tata Cliq/JioMart/Zepto/quick-commerce). If you can open them normally:
1. In Chrome open the official policy page (e.g. AJIO Customer Care, Meesho Return Policy, Tira/Purplle Return Policy, Tata CLiQ Returns Policy, JioMart policy, Zepto/Swiggy Instamart/Flipkart Minutes help pages, brand stores like Apple India/Samsung India).
2. `Ctrl+S` → **Webpage, Complete** (or HTML only) → save to `P:\projects\cover\verification\snapshots\<name>.html` (or send it to the AI session).
3. Also open one or two **product pages** for each category and save screenshots/DOM if they show return wording (e.g. "7 days return", "Non-returnable"). Tell the AI the URL + exact visible wording.
4. AI will redact keys, update manifest, write the rule with verbatim citation + tests, or document it as pending if no explicit policy/anchor exists. Do not bypass logins/captchas.
- Also useful: **JioMart product-page return label** (policy rendered snapshot already archived; needs product-page tag/anchor mapping) and quick-commerce product pages (Zepto / Swiggy Instamart / Flipkart Minutes) or Tata Cliq product pages if you can open them normally. (Nykaa is now encoded via a clean rendered capture; raw browser-saved pages you placed in `verification/snapshots/` were moved to temp quarantine because they contained embedded third-party keys — don't commit raw Save-Complete files; let the AI re-capture with `scripts/capture_policy_dom.py` and redaction instead.)

## 9. Calendar reminders (put these on your phone)
- **2027-01-01** — OpenCode Go monthly allowance resets. (Phase 4 code was already implemented 2026-12-31; no action needed unless you decide to configure live hosted/OCR/WhatsApp/LLM/Gmail credentials with the AI.)
- **Before 2027-01-29** — oldest verified snapshots expire (verified_on 2026-12-30/31 + 30 days; new rules expire 2027-01-30). Re-run `python scripts/fetch_policy_evidence.py` + re-capture rendered pages (`scripts/capture_policy_dom.py`) and add new policy versions (never edit old ones); docs/AI_HANDOVER §7.6.
- **Beta Day 5–7 / Day 12–14** — feedback check-in / pilot report.

## 10. One-command sanity check (before trusting any release)
```bat
cd /d P:\projects\cover
python -m pytest -q
cover policy validate fixtures/policy_pack/verified_public.yaml
cover demo all --out C:\Users\PARDHU\AppData\Local\Temp\opencode\cover_demo_check
```
Expected: **211 passed**; `OK: 34 versions across 34 policies (0 warning(s))`; all 5 demos pass.
