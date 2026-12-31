"""Fetch public merchant policy pages and archive evidence (gzipped raw HTML + text + manifest).

Run from project root:  python scripts/fetch_policy_evidence.py
Outputs under verification/snapshots/:
  <slug>.html.gz   raw bytes exactly as fetched (gzip)
  <slug>.txt       cleaned visible text for human review/diffing
  manifest.json    URL, status, title, bytes, sha256(raw), fetched_at, notes

This only collects evidence for human verification. It never edits the policy
pack or marks a rule as verified automatically.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone

import requests
from bs4 import BeautifulSoup

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "verification", "snapshots")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
from redaction import redact_text  # noqa: E402
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36",
    "Accept-Language": "en-IN,en;q=0.9",
}

SOURCES = [
    {
        "slug": "amazon_in_returns_policy_202111910",
        "url": "https://www.amazon.in/gp/help/customer/display.html?nodeId=202111910",
        "merchant": "amazon_in",
        "label": "Amazon.in Returns Policy",
    },
    {
        "slug": "amazon_in_replacement_policy_202111750",
        "url": "https://www.amazon.in/gp/help/customer/display.html?nodeId=202111750",
        "merchant": "amazon_in",
        "label": "Amazon.in Replacement Policy",
    },
    {
        "slug": "flipkart_returns_policy",
        "url": "https://www.flipkart.com/pages/returnpolicy",
        "merchant": "flipkart",
        "label": "Flipkart Returns Policy",
    },
    {
        "slug": "myntra_faqs",
        "url": "https://www.myntra.com/faqs",
        "merchant": "myntra",
        "label": "Myntra FAQs (FAQ JSON embedded in scripts)",
    },
    {
        "slug": "bigbasket_faq",
        "url": "https://www.bigbasket.com/faq/",
        "merchant": "bigbasket",
        "label": "BigBasket FAQs (Return & Refunds)",
    },
    {
        "slug": "blinkit_faq",
        "url": "https://www.blinkit.com/faq",
        "merchant": "blinkit",
        "label": "Blinkit FAQs (Cancellation and return)",
    },
    {
        "slug": "jiomart_return_policy",
        "url": "https://www.jiomart.com/return-policy",
        "merchant": "jiomart",
        "label": "JioMart Return & Refund Policy (client-rendered)",
    },
    {
        "slug": "bajaj_electronics_policy",
        "url": "https://www.bajajelectronics.com/privacy-policy",
        "merchant": "bajajelectronics",
        "label": "Bajaj Electronics policies page (Refund, Return & Replacement sections live under /privacy-policy)",
    },
    {
        "slug": "vijaysales_faqs",
        "url": "https://www.vijaysales.com/faqs",
        "merchant": "vijaysales",
        "label": "Vijay Sales FAQs (Returns and Refunds / Cancellation and Return)",
    },
]


# Browser-rendered captures (headless Chrome/Playwright) for JS-only policy pages.
# The HTML files are archived next to this script's output; the manifest hashes the
# rendered DOM exactly as saved. Refresh them by re-running the Playwright capture
# (see docs/POLICY_VERIFICATION.md) if the merchant page changes.
RENDERED = [
    {
        "slug": "paiinternational_return_policy_rendered",
        "url": "https://www.paiinternational.in/return-policy",
        "merchant": "paiinternational",
        "label": "Pai International Return Policy (browser-rendered DOM)",
        "file": "paiinternational_return_policy_rendered.html",
    },
    {
        "slug": "reliancedigital_cancellation_return_rendered",
        "url": "https://www.reliancedigital.in/c/cancellation-and-return-policy",
        "merchant": "reliancedigital",
        "label": "Reliance Digital Cancellation and Return Policy (browser-rendered DOM)",
        "file": "reliancedigital_cancellation_return_rendered.html",
    },
    {
        "slug": "dmart_ready_refund_policy_rendered",
        "url": "https://www.dmart.in/service/terms?selected=refund_policy",
        "merchant": "dmart_ready",
        "label": "DMart Ready Pricing, Delivery, Return and Refund Policy (browser-rendered DOM)",
        "file": "dmart_ready_refund_policy_rendered.html",
    },
    {
        "slug": "myntra_product_saree_return7_rendered",
        "url": "https://www.myntra.com/sarees/sangria/sangria-embellished-embroidered-sequinned-sarees-with-unstitched-blouse-piece/41637578/buy",
        "merchant": "myntra",
        "label": "Myntra product page — 7-day returns/exchanges descriptor (sample: Sangria saree)",
        "file": "myntra_product_saree_return7_rendered.html",
    },
    {
        "slug": "myntra_product_beauty_exchange14_rendered",
        "url": "https://www.myntra.com/lip-mask/laneige/laneige-korean-lip-sleeping-mask-ex-with-hyaluronic-acid--vitamin-c-8-g---berry/20174150/buy",
        "merchant": "myntra",
        "label": "Myntra product page — 14-day exchange-only descriptor (sample: Laneige lip mask)",
        "file": "myntra_product_beauty_exchange14_rendered.html",
    },
    {
        "slug": "myntra_product_bedsheet_return14_rendered",
        "url": "https://www.myntra.com/bedsheets/stoa+paris/stoa-paris-champagne-300-tc-ultrasatin-king-fitted-bedsheet-with-2-pillow-covers/24720276/buy",
        "merchant": "myntra",
        "label": "Myntra product page — 14-day returns/exchanges descriptor (sample: Stoa Paris bedsheet)",
        "file": "myntra_product_bedsheet_return14_rendered.html",
    },
    {
        "slug": "myntra_product_makeup_exchange7_rendered",
        "url": "https://www.myntra.com/lipstick/maybelline/maybelline-new-york-superstay-matte-ink-matte-liquid-lipstick-5ml---charmer/36086449/buy",
        "merchant": "myntra",
        "label": "Myntra product page — 7-day exchange-only descriptor (sample: Maybelline lipstick)",
        "file": "myntra_product_makeup_exchange7_rendered.html",
    },
    {
        "slug": "croma_cancellation_return_rendered",
        "url": "https://www.croma.com/cancellation-and-return",
        "merchant": "croma",
        "label": "Croma Cancellation & Return Policies (browser-rendered DOM)",
        "file": "croma_cancellation_return_rendered.html",
    },
    {
        "slug": "croma_product_realme_pad_replacement7_rendered",
        "url": "https://www.croma.com/realme-pad-wi-fi+4g-android-tablet-10-4-inch-4gb-ram-64gb-rom-grey-/p/244447",
        "merchant": "croma",
        "label": "Croma product page — 7 Days Brand Replacement descriptor (sample: realme Pad)",
        "file": "croma_product_realme_pad_replacement7_rendered.html",
    },
    {
        "slug": "myntra_product_watchstrap_return30_rendered",
        "url": "https://www.myntra.com/watch-straps/wamd/wamd-butterfly-watch-straps/48601904/buy",
        "merchant": "myntra",
        "label": "Myntra product page - 30-day returns/exchanges descriptor (sample: WAMD butterfly watch straps)",
        "file": "myntra_product_watchstrap_return30_rendered.html",
    },
    {
        "slug": "jiomart_cancellation_return_rendered",
        "url": "https://www.jiomart.com/page/cancellation-return-refund-policy",
        "merchant": "jiomart",
        "label": "JioMart Cancellation, Return & Refund Policy (browser-rendered DOM)",
        "file": "jiomart_cancellation_return_rendered.html",
    },
    {
        "slug": "flipkart_product_no_returns_rendered",
        "url": "https://www.flipkart.com/xyxx-men-underwear-uno-intellisoft-micro-modal-brief/p/itma9bf324f46239",
        "merchant": "flipkart",
        "label": "Flipkart product page - 'No returns' non-returnable descriptor (sample: XYXX men brief)",
        "file": "flipkart_product_no_returns_rendered.html",
    },
    {
        "slug": "jiomart_cancellation_return_rendered",
        "url": "https://www.jiomart.com/page/cancellation-return-refund-policy",
        "merchant": "jiomart",
        "label": "JioMart Cancellation, Return & Refund Policy (browser-rendered DOM)",
        "file": "jiomart_cancellation_return_rendered.html",
    },
]


def clean_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()
    lines = [" ".join(ln.split()) for ln in soup.get_text("\n").splitlines()]
    return "\n".join(ln for ln in lines if ln)


def main() -> None:
    os.makedirs(OUT, exist_ok=True)
    manifest_path = os.path.join(OUT, "manifest.json")
    manifest = {"note": "Public policy pages archived as review evidence only; not a verified policy pack.", "snapshots": []}
    for src in SOURCES:
        entry = {"slug": src["slug"], "url": src["url"], "merchant": src["merchant"], "label": src["label"]}
        try:
            resp = requests.get(src["url"], headers=HEADERS, timeout=25)
            raw = resp.content
            html = raw.decode(resp.encoding or "utf-8", errors="replace")
            html, redactions = redact_text(html)
            if redactions:
                raw = html.encode("utf-8", errors="replace")
            entry.update({"http_status": resp.status_code, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()})
            if redactions:
                entry["secrets_redacted"] = redactions
                entry["note"] = "Embedded page secrets were redacted before archiving (REDACTED_SECRET_* placeholders)."
            m = re.search(r"<title[^>]*>(.*?)</title>", html, re.S | re.I)
            entry["title"] = " ".join(m.group(1).split()) if m else None
            text = clean_text(html)
            keywords = ("return", "replacement", "refund", "exchange", "days", "warranty")
            low = text.lower()
            entries_with_kw = sum(1 for ln in text.splitlines() if any(k in ln.lower() for k in keywords) and 12 < len(ln) < 700)
            entry["text_lines"] = len(text.splitlines())
            entry["keyword_lines"] = entries_with_kw
            if entries_with_kw == 0 and src["slug"] == "myntra_faqs":
                existing_note = entry.get("note", "")
                entry["note"] = (
                    (existing_note + " " if existing_note else "")
                    + "Visible text is a JS shell, but FAQ question/answer JSON is embedded in script tags; see docs/POLICY_VERIFICATION.md quote."
                )
            elif entries_with_kw == 0:
                existing_note = entry.get("note", "")
                entry["note"] = (
                    (existing_note + " " if existing_note else "")
                    + "No policy text found in static HTML (likely JS-rendered). Needs browser-rendered capture / manual review."
                )
            with gzip.open(os.path.join(OUT, src["slug"] + ".html.gz"), "wb") as fh:
                fh.write(raw)
            with open(os.path.join(OUT, src["slug"] + ".txt"), "w", encoding="utf-8") as fh:
                fh.write(text + "\n")
            entry["raw_gz"] = f"verification/snapshots/{src['slug']}.html.gz"
            entry["text"] = f"verification/snapshots/{src['slug']}.txt"
        except Exception as exc:  # noqa: BLE001
            entry["error"] = f"{type(exc).__name__}: {exc}"
        manifest["snapshots"].append(entry)
        print(entry["slug"], entry.get("http_status"), entry.get("bytes"), "kw_lines=", entry.get("keyword_lines"), entry.get("note", ""))
    for src in RENDERED:
        entry = {"slug": src["slug"], "url": src["url"], "merchant": src["merchant"], "label": src["label"]}
        rendered_path = os.path.join(OUT, src["file"])
        try:
            if not os.path.exists(rendered_path):
                raise FileNotFoundError(rendered_path)
            raw = open(rendered_path, "rb").read()
            html = raw.decode("utf-8", errors="replace")
            html, redactions = redact_text(html)
            note = "Browser-rendered DOM (headless Chrome/Playwright); static requests fetch returns a JS shell. Evidence only."
            if redactions:
                raw = html.encode("utf-8", errors="replace")
                with open(rendered_path, "wb") as fh:
                    fh.write(raw)
                note += f" Embedded page secrets redacted before archiving: {redactions}."
            entry.update(
                {
                    "http_status": None,
                    "bytes": len(raw),
                    "sha256": hashlib.sha256(raw).hexdigest(),
                    "title": " ".join(BeautifulSoup(html, "html.parser").title.get_text().split())
                    if BeautifulSoup(html, "html.parser").title
                    else None,
                    "note": note,
                    "rendered_html": f"verification/snapshots/{src['file']}",
                }
            )
            if redactions:
                entry["secrets_redacted"] = redactions
            text = clean_text(html)
            keywords = ("return", "replacement", "refund", "exchange", "days", "warranty")
            entry["text_lines"] = len(text.splitlines())
            entry["keyword_lines"] = sum(
                1 for ln in text.splitlines() if any(k in ln.lower() for k in keywords) and 12 < len(ln) < 700
            )
            text_path = os.path.join(OUT, src["slug"] + ".txt")
            with open(text_path, "w", encoding="utf-8") as fh:
                fh.write(text + "\n")
            entry["text"] = f"verification/snapshots/{src['slug']}.txt"
        except Exception as exc:  # noqa: BLE001
            entry["error"] = f"{type(exc).__name__}: {exc}"
        manifest["snapshots"].append(entry)
        print(entry["slug"], entry.get("http_status"), entry.get("bytes"), "kw_lines=", entry.get("keyword_lines"), entry.get("note", ""))
    manifest["fetched_at"] = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    with open(manifest_path, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2)
    print("manifest:", manifest_path)


if __name__ == "__main__":
    main()
