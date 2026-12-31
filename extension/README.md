# COVER policy-capture browser extension (P4-10)

A tiny Manifest V3 Chrome/Edge extension that captures the active product/policy page **locally** as JSON — no network calls, no account access.

## Install (unpacked, developer mode)

1. Open `chrome://extensions` (or `edge://extensions`).
2. Enable **Developer mode**.
3. Click **Load unpacked** and select this `extension/` folder.
4. Pin **COVER policy capture** to the toolbar.

## Capture a page

1. Open a public product or policy page (e.g. a Flipkart/Myntra/JioMart/Tata CLIQ product page showing return policy lines).
2. Click the extension icon → **Capture page as JSON**.
3. A file `cover_capture_<host>_<timestamp>.json` downloads locally with:
   - `url`, `title`, `captured_at`, `user_agent`
   - `selection` (if text selected)
   - `policy_lines` (candidate return/refund/exchange/replacement/warranty lines)
   - `visible_text` (up to 300k chars)

## Turn a capture into verified COVER evidence

Do **not** commit raw captures. Give the JSON to the AI/operator to:
- re-capture the page with `scripts/capture_policy_dom.py` (redacts embedded keys, saves a sanitized snapshot, verifies a verbatim citation, updates manifest/fixture),
- add a verified rule only if the page states an explicit window + start anchor (otherwise document as pending),
- never copy raw HTML with embedded third-party keys into git.

## Permissions

`activeTab` (only when you click Capture), `scripting` (extract visible text from that tab), `downloads` (save the local JSON file). No host permissions, no storage, no network requests.

Tests: `tests/test_extension.py` validates the manifest/files and capture script shape.
