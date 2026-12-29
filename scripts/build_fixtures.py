"""Generate deterministic synthetic fixtures: policy snapshots, emails, invoice PDFs, eval corpus.

Everything here is authored test data (not real merchant documents). Run from
project root:  python scripts/build_fixtures.py
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import format_datetime

import pymupdf

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SNAP = os.path.join(ROOT, "fixtures", "policy_snapshots")
EMAILS = os.path.join(ROOT, "fixtures", "emails")
EVAL_DOCS = os.path.join(ROOT, "fixtures", "eval_corpus", "docs")
for d in (SNAP, EMAILS, EVAL_DOCS):
    os.makedirs(d, exist_ok=True)

IST = timezone(timedelta(hours=5, minutes=30))


# ---------------------------------------------------------------------------
# Policy snapshots
# ---------------------------------------------------------------------------
def snapshot_html(title: str, fields: list[tuple[str, str]], quote: str, *, redesign: bool = False) -> str:
    rule_lines = "\n".join(f'      <p class="rule">{label}: {value}</p>' for label, value in fields)
    if redesign:
        return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>{title}</title>
<style>.x{{color:#111}} nav{{display:block}}</style>
<script>window.__analytics = function(){{ return 1; }};</script></head>
<body class="v2 theme-refresh">
<header class="site-header"><a href="/">Amazon.in</a> <a href="/deals">Deals</a></header>
<nav class="top-nav"><ul><li>Home</li><li>Help</li><li>Returns</li></ul></nav>
<div class="page-wrapper"><div class="content-card"><main id="policy">
<section><h1>{title}</h1></section>
<article>
{rule_lines}
<blockquote>{quote}</blockquote>
<p class="fixture-note">Synthetic policy snapshot for COVER tests — not a real merchant page.</p>
</article>
</main></div></div>
<footer class="site-footer"><p>© 2026 demo merchant — synthetic fixture for COVER.</p></footer>
</body></html>"""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>{title}</title></head>
<body>
<header><h1>Demo Merchant Help</h1></header>
<nav><a href="/">Home</a> | <a href="/returns">Returns</a></nav>
<main>
<h1>{title}</h1>
{rule_lines}
<blockquote>{quote}</blockquote>
<p class="fixture-note">Synthetic policy snapshot for COVER tests — not a real merchant page.</p>
</main>
<footer><p>Synthetic fixture.</p></footer>
</body></html>"""


def build_snapshots() -> None:
    snaps = {
        "amazon_in_general_v1.html": snapshot_html(
            "Amazon.in Returns Policy — General",
            [
                ("Category", "*"),
                ("Return window", "10 days"),
                ("Return type", "refund"),
                ("Warranty", "12 months"),
                ("Start anchor", "delivery_date"),
                ("Effective from", "2025-01-01"),
            ],
            "Most items can be returned within 10 days of delivery for a refund.",
        ),
        "amazon_in_audio_headphones_v1.html": snapshot_html(
            "Amazon.in Returns Policy — Headphones",
            [
                ("Category", "audio_headphones"),
                ("Return window", "7 days"),
                ("Return type", "replacement_only"),
                ("Warranty", "12 months"),
                ("Start anchor", "delivery_date"),
                ("Effective from", "2025-01-01"),
            ],
            "Headphones are eligible for replacement only within 7 days of delivery.",
        ),
        "amazon_in_audio_headphones_v2.html": snapshot_html(
            "Amazon.in Returns Policy — Headphones",
            [
                ("Category", "audio_headphones"),
                ("Return window", "10 days"),
                ("Return type", "refund"),
                ("Replacement window", "10 days"),
                ("Warranty", "12 months"),
                ("Start anchor", "delivery_date"),
                ("Effective from", "2027-01-01"),
            ],
            "Headphones may be returned within 10 days of delivery for a refund or replacement.",
        ),
        "amazon_in_audio_headphones_v2_redesign.html": snapshot_html(
            "Amazon.in Returns Policy — Headphones",
            [
                ("Category", "audio_headphones"),
                ("Return window", "10 days"),
                ("Return type", "refund"),
                ("Replacement window", "10 days"),
                ("Warranty", "12 months"),
                ("Start anchor", "delivery_date"),
                ("Effective from", "2027-01-01"),
            ],
            "Headphones may be returned within 10 days of delivery for a refund or replacement.",
            redesign=True,
        ),
        "amazon_in_audio_headphones_v2_changed.html": snapshot_html(
            "Amazon.in Returns Policy — Headphones",
            [
                ("Category", "audio_headphones"),
                ("Return window", "14 days"),
                ("Return type", "refund"),
                ("Replacement window", "14 days"),
                ("Warranty", "12 months"),
                ("Start anchor", "delivery_date"),
                ("Effective from", "2027-06-01"),
            ],
            "Headphones may be returned within 14 days of delivery for a refund or replacement.",
        ),
        "amazon_in_laptops_v1.html": snapshot_html(
            "Amazon.in Returns Policy — Laptops",
            [
                ("Category", "laptops"),
                ("Return window", "7 days"),
                ("Return type", "refund"),
                ("Warranty", "12 months"),
                ("Start anchor", "delivery_date"),
                ("Effective from", "2025-01-01"),
            ],
            "Laptops may be returned within 7 days of delivery for a refund. Manufacturer warranty is 12 months from delivery.",
        ),
        "flipkart_general_v1.html": snapshot_html(
            "Flipkart Returns Policy — General",
            [
                ("Category", "*"),
                ("Return window", "7 days"),
                ("Return type", "replacement_only"),
                ("Warranty", "6 months"),
                ("Start anchor", "delivery_date"),
                ("Effective from", "2025-01-01"),
            ],
            "Most products are eligible for replacement within 7 days of delivery.",
        ),
        "flipkart_mobile_phones_v1.html": snapshot_html(
            "Flipkart Returns Policy — Mobiles",
            [
                ("Category", "mobile_phones"),
                ("Return window", "7 days"),
                ("Return type", "replacement_only"),
                ("Warranty", "12 months"),
                ("Start anchor", "delivery_date"),
                ("Effective from", "2025-01-01"),
            ],
            "Mobiles are eligible for replacement within 7 days of delivery. Manufacturer warranty is 12 months from delivery.",
        ),
        "myntra_general_v1.html": snapshot_html(
            "Myntra Returns Policy — General",
            [
                ("Category", "*"),
                ("Return window", "7 days"),
                ("Return type", "refund"),
                ("Start anchor", "delivery_date"),
                ("Effective from", "2025-01-01"),
            ],
            "Most fashion items can be returned within 7 days of delivery.",
        ),
        "garbage_page.html": "<!doctype html><html><head><title>404 Not Found</title></head><body><h1>Page not found</h1><p>Try searching again.</p></body></html>",
    }
    for name, html in snaps.items():
        with open(os.path.join(SNAP, name), "w", encoding="utf-8") as fh:
            fh.write(html)


# ---------------------------------------------------------------------------
# Emails and invoice PDFs
# ---------------------------------------------------------------------------
def make_pdf_bytes(lines: list[str]) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    y = 64
    for line in lines:
        page.insert_text((46, y), line, fontsize=10, fontname="helv")
        y += 16
    data = doc.tobytes()
    doc.close()
    return data


def write_eml(path: str, sender: str, subject: str, when: tuple[int, int, int, int, int], body: str, attachments: list[tuple[str, bytes]] | None = None) -> None:
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = "customer@example.com"
    msg["Subject"] = subject
    msg["Date"] = format_datetime(datetime(when[0], when[1], when[2], when[3], when[4], tzinfo=IST))
    msg.set_content(body)
    for filename, data in attachments or []:
        msg.add_attachment(data, maintype="application", subtype="pdf", filename=filename)
    with open(path, "wb") as fh:
        fh.write(msg.as_bytes())


def build_emails() -> None:
    # 1. Order confirmation (Amazon, headphones)
    write_eml(
        os.path.join(EMAILS, "amazon_order_confirmation.eml"),
        "Amazon.in <order-update@amazon.in>",
        "Your Amazon.in order #404-1234567-1234567 has been confirmed",
        (2026, 12, 12, 10, 15),
        """Hello,

Thank you for your order. Order ID: 404-1234567-1234567
Order Date: 2026-12-12
Sold by: Appario Retail (marketplace)

1. Sony WH-1000XM5 Wireless Headphones (SKU: B09XS7JWHH)  Qty: 1  Price: Rs. 24,990.00
Total: Rs. 24,990.00

We will email you when your item ships.
""",
    )
    # 2. Delivery confirmation
    write_eml(
        os.path.join(EMAILS, "amazon_delivery.eml"),
        "Amazon.in <shipment-tracking@amazon.in>",
        "Delivered: Your Amazon.in order #404-1234567-1234567",
        (2026, 12, 14, 17, 40),
        """Hello,

Your package was delivered on 2026-12-14.
Order ID: 404-1234567-1234567

Thank you for shopping with Amazon.in.
""",
    )
    # 3. Invoice email with PDF attachment
    invoice_pdf = make_pdf_bytes(
        [
            "TAX INVOICE",
            "Amazon.in",
            "Order ID: 404-1234567-1234567",
            "Invoice No: IN-2026-8891",
            "Order Date: 2026-12-12",
            "Delivered: 2026-12-14",
            "Sold by: Appario Retail (marketplace)",
            "1. Sony WH-1000XM5 Wireless Headphones (SKU: B09XS7JWHH)  Qty: 1  Price: Rs. 24,990.00",
            "Total: Rs. 24,990.00",
        ]
    )
    write_eml(
        os.path.join(EMAILS, "amazon_invoice.eml"),
        "Amazon.in <order-update@amazon.in>",
        "Invoice for your Amazon.in order #404-1234567-1234567",
        (2026, 12, 15, 9, 0),
        "Hello,\n\nPlease find your tax invoice attached for Order ID: 404-1234567-1234567.\n",
        [("invoice_404-1234567-1234567.pdf", invoice_pdf)],
    )
    # 4. Flipkart single-email order with phone + delivery date
    write_eml(
        os.path.join(EMAILS, "flipkart_order.eml"),
        "Flipkart <noreply@flipkart.com>",
        "Order confirmed: OD123456789012345678",
        (2026, 12, 20, 11, 5),
        """Order ID: OD123456789012345678
Order Date: 2026-12-20
Sold by: SuperComNet (marketplace)

1. Samsung Galaxy S24 5G (SKU: FLP-S24-BLK)  Qty: 1  Price: Rs. 69,999.00
Total: Rs. 69,999.00

Delivered on 2026-12-22
""",
    )
    # 5. Flipkart invoice PDF email for a second order
    fk_pdf = make_pdf_bytes(
        [
            "TAX INVOICE",
            "Flipkart",
            "Order ID: OD555555555555555555",
            "Invoice No: FK-INV-88221",
            "Order Date: 2026-12-22",
            "Delivered: 2026-12-24",
            "Sold by: RetailNet (marketplace)",
            "1. Samsung Galaxy S24 5G (SKU: FLP-S24-BLK)  Qty: 1  Price: Rs. 69,999.00",
            "Total: Rs. 69,999.00",
        ]
    )
    write_eml(
        os.path.join(EMAILS, "flipkart_invoice.eml"),
        "Flipkart <noreply@flipkart.com>",
        "Invoice for order OD555555555555555555",
        (2026, 12, 25, 8, 30),
        "Tax invoice attached for Order ID: OD555555555555555555\n",
        [("invoice_OD555555555555555555.pdf", fk_pdf)],
    )


def build_eval_corpus() -> None:
    docs = EVAL_DOCS
    manifest: dict = {"description": "Synthetic holdout corpus for COVER evaluation harness (not real merchant data).", "as_of": "2026-12-30", "documents": []}

    def add(filename: str, expected: dict):
        manifest["documents"].append({"file": filename, "expected": expected})

    # h01 — Amazon laptop confirmation with delivery date inside
    write_eml(
        os.path.join(docs, "h01_amazon_laptop.eml"),
        "Amazon.in <order-update@amazon.in>",
        "Your Amazon.in order #405-1111111-1111111 has been confirmed",
        (2026, 12, 5, 9, 10),
        """Hello,

Thank you for your order.
Order ID: 405-1111111-1111111
Order Date: 2026-12-05
Sold by: Appario Retail (marketplace)

1. Apple MacBook Air M2 Laptop (SKU: B0B3C2FQ2P)  Qty: 1  Price: Rs. 89,990.00
Total: Rs. 89,990.00

Delivered on 2026-12-07
""",
    )
    add(
        "h01_amazon_laptop.eml",
        {
            "outcome": "auto",
            "merchant": "amazon_in",
            "order_id": "405-1111111-1111111",
            "ordered_at": "2026-12-05",
            "delivered_at": "2026-12-07",
            "total_cents": 8999000,
            "invoice_no": None,
            "line_items": [{"name_contains": "MacBook Air", "sku": "B0B3C2FQ2P", "category": "laptops", "qty": 1, "price_cents": 8999000}],
            "deadlines": {"RETURN": "2026-12-14", "WARRANTY": "2027-12-07"},
        },
    )

    # h02 — Amazon speaker invoice PDF attachment
    p = make_pdf_bytes(
        [
            "TAX INVOICE",
            "Amazon.in",
            "Order ID: 406-2222222-2222222",
            "Invoice No: IN-2026-9001",
            "Order Date: 2026-12-16",
            "Delivered: 2026-12-18",
            "Sold by: Cloudtail India (marketplace)",
            "1. Echo Dot (5th Gen) Smart Speaker (SKU: B09B8V1LZ3)  Qty: 1  Price: Rs. 4,499.00",
            "Total: Rs. 4,499.00",
        ]
    )
    write_eml(
        os.path.join(docs, "h02_amazon_speaker_invoice.eml"),
        "Amazon.in <order-update@amazon.in>",
        "Invoice for your Amazon.in order #406-2222222-2222222",
        (2026, 12, 19, 10, 0),
        "Tax invoice attached for Order ID: 406-2222222-2222222\n",
        [("h02_invoice.pdf", p)],
    )
    add(
        "h02_amazon_speaker_invoice.eml",
        {
            "outcome": "auto",
            "merchant": "amazon_in",
            "order_id": "406-2222222-2222222",
            "invoice_no": "IN-2026-9001",
            "ordered_at": "2026-12-16",
            "delivered_at": "2026-12-18",
            "total_cents": 449900,
            "line_items": [{"name_contains": "Echo Dot", "sku": "B09B8V1LZ3", "category": "audio_headphones", "qty": 1, "price_cents": 449900}],
            "deadlines": {"RETURN": "2026-12-25", "WARRANTY": "2027-12-18"},
        },
    )

    # h03 — Flipkart phone order
    write_eml(
        os.path.join(docs, "h03_flipkart_phone.eml"),
        "Flipkart <noreply@flipkart.com>",
        "Order confirmed: OD987654321098765432",
        (2026, 12, 20, 12, 0),
        """Order ID: OD987654321098765432
Order Date: 2026-12-20
Sold by: SuperComNet (marketplace)

1. OnePlus 13 5G Smartphone (SKU: FLP-OP13-BLK)  Qty: 1  Price: Rs. 64,999.00
Total: Rs. 64,999.00

Delivered on 2026-12-22
""",
    )
    add(
        "h03_flipkart_phone.eml",
        {
            "outcome": "auto",
            "merchant": "flipkart",
            "order_id": "OD987654321098765432",
            "ordered_at": "2026-12-20",
            "delivered_at": "2026-12-22",
            "total_cents": 6499900,
            "line_items": [{"name_contains": "OnePlus 13", "sku": "FLP-OP13-BLK", "category": "mobile_phones", "qty": 1, "price_cents": 6499900}],
            "deadlines": {"RETURN": "2026-12-29", "WARRANTY": "2027-12-22"},
        },
    )

    # h04 — Myntra fashion item (no category keyword → flagged; general policy applies)
    write_eml(
        os.path.join(docs, "h04_myntra_fashion.eml"),
        "Myntra <noreply@myntra.com>",
        "Order confirmed - 1234567890123",
        (2026, 12, 25, 14, 0),
        """Order ID: 1234567890123
Order Date: 2026-12-25
Sold by: Myntra Designs (retail)

1. Levis Men's Slim Fit Jeans (SKU: MYN-JNS-32)  Qty: 1  Price: Rs. 2,499.00
Total: Rs. 2,499.00

Delivered on 2026-12-27
""",
    )
    add(
        "h04_myntra_fashion.eml",
        {
            "outcome": "flagged",
            "expected_flags": ["category_unknown"],
            "merchant": "myntra",
            "order_id": "1234567890123",
            "ordered_at": "2026-12-25",
            "delivered_at": "2026-12-27",
            "total_cents": 249900,
            "line_items": [{"name_contains": "Jeans", "sku": "MYN-JNS-32", "category": None, "qty": 1, "price_cents": 249900}],
            "deadlines": {"RETURN": "2027-01-03"},
        },
    )

    # h05 — Amazon delivery email with NO order id → flagged missing_order_id
    write_eml(
        os.path.join(docs, "h05_amazon_missing_order_id.eml"),
        "Amazon.in <shipment-tracking@amazon.in>",
        "Your package was delivered",
        (2026, 12, 28, 16, 0),
        "Your package was delivered on 2026-12-28.\nThank you for shopping with Amazon.in.\n",
    )
    add(
        "h05_amazon_missing_order_id.eml",
        {
            "outcome": "flagged",
            "expected_flags": ["missing_order_id"],
            "merchant": "amazon_in",
            "delivered_at": "2026-12-28",
            "order_id": None,
        },
    )

    # h06 — Unknown merchant → flagged unsupported_merchant, no policy resolution
    write_eml(
        os.path.join(docs, "h06_unknown_merchant.eml"),
        "Croma <billing@croma.com>",
        "Invoice CR-2026-4455",
        (2026, 12, 13, 10, 0),
        """TAX INVOICE
Order ID: CR-2026-4455
Invoice No: CR-INV-9911
Order Date: 2026-12-10
Delivered: 2026-12-12

1. LG 55 inch 4K Smart TV (SKU: CR-LG55)  Qty: 1  Price: Rs. 54,990.00
Total: Rs. 54,990.00
""",
    )
    add(
        "h06_unknown_merchant.eml",
        {
            "outcome": "flagged",
            "expected_flags": ["unsupported_merchant", "category_unknown"],
            "merchant": "unknown",
            "order_id": "CR-2026-4455",
            "ordered_at": "2026-12-10",
            "delivered_at": "2026-12-12",
            "total_cents": 5499000,
            "line_items": [{"name_contains": "Smart TV", "sku": "CR-LG55", "category": None, "qty": 1, "price_cents": 5499000}],
        },
    )

    # h07 — Amazon order with an unsupported item-table layout → no items → flagged
    write_eml(
        os.path.join(docs, "h07_amazon_shifted_layout.eml"),
        "Amazon.in <order-update@amazon.in>",
        "Order confirmed #407-3333333-3333333",
        (2026, 12, 19, 18, 0),
        """Order ID: 407-3333333-3333333
Order Date: 2026-12-19

1. SKU: B0XYZ1234 | Boat Rockerz 255 Neckband | Qty 2 | Price Rs. 1,499.00
Total: Rs. 2,998.00

Delivered on 2026-12-21
""",
    )
    add(
        "h07_amazon_shifted_layout.eml",
        {
            "outcome": "flagged",
            "expected_flags": ["no_line_items_extracted"],
            "merchant": "amazon_in",
            "order_id": "407-3333333-3333333",
            "ordered_at": "2026-12-19",
            "delivered_at": "2026-12-21",
            "line_items": [],
        },
    )

    # h08 — Flipkart invoice PDF email
    p = make_pdf_bytes(
        [
            "TAX INVOICE",
            "Flipkart",
            "Order ID: OD555555555555555555",
            "Invoice No: FK-INV-88221",
            "Order Date: 2026-12-22",
            "Delivered: 2026-12-24",
            "Sold by: RetailNet (marketplace)",
            "1. Samsung Galaxy S24 5G (SKU: FLP-S24-BLK)  Qty: 1  Price: Rs. 69,999.00",
            "Total: Rs. 69,999.00",
        ]
    )
    write_eml(
        os.path.join(docs, "h08_flipkart_pdf_invoice.eml"),
        "Flipkart <noreply@flipkart.com>",
        "Invoice for order OD555555555555555555",
        (2026, 12, 25, 8, 30),
        "Tax invoice attached for Order ID: OD555555555555555555\n",
        [("h08_invoice.pdf", p)],
    )
    add(
        "h08_flipkart_pdf_invoice.eml",
        {
            "outcome": "auto",
            "merchant": "flipkart",
            "order_id": "OD555555555555555555",
            "invoice_no": "FK-INV-88221",
            "ordered_at": "2026-12-22",
            "delivered_at": "2026-12-24",
            "total_cents": 6999900,
            "line_items": [{"name_contains": "Samsung Galaxy S24", "sku": "FLP-S24-BLK", "category": "mobile_phones", "qty": 1, "price_cents": 6999900}],
            "deadlines": {"RETURN": "2026-12-31", "WARRANTY": "2027-12-24"},
        },
    )

    with open(os.path.join(ROOT, "fixtures", "eval_corpus", "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2)


if __name__ == "__main__":
    build_snapshots()
    build_emails()
    build_eval_corpus()
    print("fixtures built")
