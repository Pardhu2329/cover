"""Deterministic, evidence-producing extraction for receipts, invoices and emails.

No ML here by design: regex/label parsers for supported merchants + a generic
fallback. Every extracted field carries a raw confidence and the text snippet it
came from; anything missing stays missing and becomes a review item upstream
(never guessed). Confidence calibration is evaluated separately by the harness.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any

from ..util import truncate

SUPPORTED_MERCHANTS = ("amazon_in", "flipkart", "myntra")

_MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9, "oct": 10,
    "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}

_DATE_TOKEN = (
    r"(\d{4}-\d{2}-\d{2}"
    r"|\d{1,2}[/-]\d{1,2}[/-]\d{4}"
    r"|\d{1,2}\s+[A-Za-z]{3,9},?\s+\d{4}"
    r"|[A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4})"
)

_AMAZON_ORDER_RE = re.compile(r"\b(\d{3}-\d{7}-\d{7})\b")
_FLIPKART_ORDER_RE = re.compile(r"\b(OD\d{10,20})\b", re.I)
_ORDER_LABEL_RE = re.compile(
    r"(?:Order\s*(?:ID|No\.?|Number)|Order\s*#)\s*[:#]?\s*([A-Z0-9][A-Z0-9\-]{5,})", re.I
)
_INVOICE_NO_RE = re.compile(
    r"(?:Invoice\s*(?:No\.?|Number|#)|Tax\s*Invoice\s*No\.?)\s*[:#]?\s*([A-Z0-9][A-Z0-9\-/]{3,})", re.I
)
_ORDER_DATE_RE = re.compile(
    r"(?:Order\s*Date|Ordered\s*(?:on|date)?|Placed\s*on|Date\s*of\s*Order)\s*[:\-]?\s*" + _DATE_TOKEN, re.I
)
_INVOICE_DATE_RE = re.compile(
    r"(?:Invoice\s*Date|Date\s*of\s*Invoice|Tax\s*Invoice\s*Date)\s*[:\-]?\s*" + _DATE_TOKEN, re.I
)
_DELIVERY_DATE_RE = re.compile(
    r"(?:Delivered(?:\s*(?:on|date))?|Delivery\s*(?:date|on))\s*[:\-]?\s*" + _DATE_TOKEN, re.I
)
_TOTAL_RE = re.compile(
    r"\b(?:Grand\s*Total|Order\s*Total|Total\s*Amount|Amount\s*Paid|Total)\b\s*[:]?\s*(?:₹|Rs\.?|INR)?\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)",
    re.I,
)
_SELLER_RE = re.compile(r"Sold\s*by\s*[:\-]?\s*([^\n|]{2,80})", re.I)
_FULFILMENT_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("amazon_fulfilled", re.compile(r"\bFulfilled\s+by\s+Amazon(?:\.in)?\b", re.I)),
    ("seller_fulfilled", re.compile(r"\bSeller\s+Fulfilled\b", re.I)),
    ("flipkart_fulfilled", re.compile(r"\b(?:Fulfilled\s+by\s+Flipkart|Flipkart\s+Assured|F-?Assured)\b", re.I)),
]

_ITEM_RE_SKU = re.compile(
    r"^\s*(?:\d+\s*[\.\)]\s*)?(?P<name>.+?)\s*"
    r"(?:\(\s*SKU\s*[:=]\s*(?P<sku>[A-Za-z0-9][A-Za-z0-9\-_]{2,})\s*\)|"
    r"\|\s*SKU\s*[:=]\s*(?P<sku2>[A-Za-z0-9][A-Za-z0-9\-_]{2,}))"
    r"\s+(?:Qty|QTY|Quantity)\s*[:=]?\s*(?P<qty>\d+)\s+"
    r"(?:Price|PRICE|Unit\s*Price)\s*[:=]?\s*(?:₹|Rs\.?|INR)?\s*(?P<price>[0-9][0-9,]*(?:\.[0-9]{1,2})?)",
    re.I,
)
_ITEM_RE_NO_SKU = re.compile(
    r"^\s*(?:\d+\s*[\.\)]\s*)(?P<name>.+?)\s+"
    r"(?:Qty|QTY|Quantity)\s*[:=]?\s*(?P<qty>\d+)\s+"
    r"(?:Price|PRICE|Unit\s*Price)\s*[:=]?\s*(?:₹|Rs\.?|INR)?\s*(?P<price>[0-9][0-9,]*(?:\.[0-9]{1,2})?)",
    re.I,
)

_CATEGORY_RULES: list[tuple[str, re.Pattern[str], float]] = [
    ("laptops", re.compile(r"\b(laptop|notebook|macbook|thinkpad|ideapad|inspiron|pavilion|zenbook|vivobook)\b", re.I), 0.92),
    ("audio_headphones", re.compile(r"\b(headphones?|earphones?|earbuds?|headset|airpods?|speaker|soundbar)\b", re.I), 0.9),
    ("mobile_phones", re.compile(r"\b(smartphone|mobile|iphone|galaxy|pixel|redmi|oneplus)\b", re.I), 0.9),
]

_SKIP_EVIDENCE_PREFIXES = ("subtotal", "tax", "shipping", "discount", "invoice", "order", "delivered", "item")

# If adjustments like tax/discount/shipping appear, line-item sum need not equal the
# grand total. "Tax invoice" as a document title is deliberately NOT an adjustment.
_ADJUSTMENT_RE = re.compile(
    r"(?:\b(?:gst|cgst|sgst|igst|vat)\b|\btax\s*(?:amount|[:=])|\bdiscount\b|\bcoupon\b|"
    r"\bshipping\s*(?:charge|fee|[:=])|\bdelivery\s*charge\b|\bhandling\s*fee\b|"
    r"\bconvenience\s*fee\b|\bround(?:ing)?\s*off\b)",
    re.I,
)


# Plan / warranty products are not physical products: they are entitlements.
_PLAN_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("adp", re.compile(r"\b(accidental\s+damage(?:\s+protection)?|adp|damage\s+protection(?:\s+plan)?|liquid\s+damage\s+protection)\b", re.I)),
    ("seller", re.compile(r"\b(seller\s+warranty|seller\s+protection)\b", re.I)),
    ("extended", re.compile(r"\b(extended\s+warranty|warranty\s+extension|extended\s+(?:care|protection)|care\s*pack|carepack)\b", re.I)),
    ("paid_plan", re.compile(r"\b(protection\s+plan|care\s*\+|care\s+plus|service\s+plan|total\s+protection|premium\s+care)\b", re.I)),
]
_TERM_YEARS_RE = re.compile(r"(\d+)\s*-?\s*(?:years?|yrs?|yr|y)\b", re.I)
_TERM_MONTHS_RE = re.compile(r"(\d+)\s*-?\s*(?:months?|mos?|mo)\b", re.I)


def detect_plan_item(name: str) -> dict[str, Any] | None:
    """Detect warranty / protection-plan invoice lines and extract kind + term.

    Returns None for ordinary products. A plan line with no parseable term returns
    term_months=None so the pipeline can flag it for review instead of inventing one.
    """
    text = name or ""
    for kind, pattern in _PLAN_PATTERNS:
        if pattern.search(text):
            term_months: int | None = None
            ym = _TERM_YEARS_RE.search(text)
            mm = _TERM_MONTHS_RE.search(text)
            candidates = []
            if ym:
                candidates.append((ym.start(), int(ym.group(1)) * 12))
            if mm:
                candidates.append((mm.start(), int(mm.group(1))))
            if candidates:
                candidates.sort()
                term_months = candidates[0][1]
            low = text.lower()
            provider = None
            if "applecare" in low or "apple care" in low:
                provider = "Apple"
            elif "samsung care" in low:
                provider = "Samsung"
            elif "careplus" in low or "care plus" in low:
                provider = "CarePlus"
            elif kind == "seller":
                provider = "Marketplace Seller"
            return {
                "kind": kind,
                "term_months": term_months,
                "provider": provider,
                "confidence": 0.85 if term_months else 0.7,
                "needs_review": term_months is None,
                "matched_keyword": pattern.search(text).group(0),
            }
    return None


def _plan_specificity_ok(plan: dict[str, Any]) -> bool:
    return bool(plan.get("term_months"))


def parse_flexible_date(token: str | None) -> str | None:
    """Parse common invoice date formats → ISO date string (or None)."""
    if not token:
        return None
    t = token.strip().replace(",", " ")
    t = " ".join(t.split())
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", t):
            return date.fromisoformat(t).isoformat()
        m = re.fullmatch(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", t)
        if m:
            d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
            return date(y, mo, d).isoformat()  # Indian day-first
        m = re.fullmatch(r"(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})", t)
        if m and m.group(2).lower() in _MONTHS:
            return date(int(m.group(3)), _MONTHS[m.group(2).lower()], int(m.group(1))).isoformat()
        m = re.fullmatch(r"([A-Za-z]+)\s+(\d{1,2})\s+(\d{4})", t)
        if m and m.group(1).lower() in _MONTHS:
            return date(int(m.group(3)), _MONTHS[m.group(1).lower()], int(m.group(2))).isoformat()
    except ValueError:
        return None
    return None


def parse_money_to_cents(value: str | None) -> int | None:
    if not value:
        return None
    cleaned = value.replace(",", "").strip()
    try:
        return int(round(float(cleaned) * 100))
    except ValueError:
        return None


def classify_category(name: str) -> tuple[str | None, float, str | None]:
    """Product-name → coarse category via explicit keyword rules."""
    for category, pattern, conf in _CATEGORY_RULES:
        m = pattern.search(name or "")
        if m:
            return category, conf, m.group(0)
    return None, 0.0, None


def detect_merchant(from_addr: str, subject: str, text: str) -> tuple[str, float, str]:
    """Return (merchant_code, confidence, method). Unknown stays unknown (flagged)."""
    addr = (from_addr or "").lower()
    hay = f"{subject or ''} {text or ''}".lower()
    domain_rules = [
        ("amazon_in", ("amazon.in", "amazon.")),
        ("flipkart", ("flipkart.com", "flipkart")),
        ("myntra", ("myntra.com", "myntra")),
    ]
    for merchant, needles in domain_rules:
        if any(n in addr for n in needles):
            return merchant, 0.99, "sender_domain"
    text_rules = [
        ("amazon_in", ("amazon.in", "amazon india")),
        ("flipkart", ("flipkart",)),
        ("myntra", ("myntra",)),
    ]
    for merchant, needles in text_rules:
        if any(n in hay for n in needles):
            return merchant, 0.8, "text_mention"
    return "unknown", 0.0, "none"


def classify_email(subject: str, body: str, attachment_names: list[str] | None = None) -> str:
    s = (subject or "").lower()
    b = (body or "").lower()
    names = " ".join(attachment_names or []).lower()
    if "invoice" in s or "invoice" in names or "tax invoice" in b:
        return "invoice"
    if "order confirmed" in s or "order placed" in s or "has been confirmed" in s or "thank you for your order" in b:
        return "order_confirmation"
    if "shipped" in s or "dispatched" in s:
        return "shipping"
    if "delivered" in s or "has been delivered" in b or "was delivered" in b or "delivered on" in b:
        return "delivery"
    return "other"


def _evidence_for(text: str, start: int, end: int) -> str:
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    if line_end == -1:
        line_end = len(text)
    return truncate(text[line_start:line_end], 180)


def _find_evidence_line(text: str, needle: str) -> str | None:
    low = (needle or "").lower()
    for line in (text or "").splitlines():
        if low and low in line.lower():
            return truncate(line, 180)
    return None


def extract_line_items(text: str) -> list[dict[str, Any]]:
    """Extract item rows matching the invoice table patterns (supported layouts)."""
    items: list[dict[str, Any]] = []
    seen: set[tuple] = set()
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if not line or len(line) > 300:
            continue
        m = _ITEM_RE_SKU.match(line)
        sku = None
        if m:
            sku = (m.group("sku") or m.group("sku2") or "").upper() or None
        else:
            m = _ITEM_RE_NO_SKU.match(line)
            if not m:
                continue
            low = line.lower()
            if any(low.startswith(p) for p in _SKIP_EVIDENCE_PREFIXES):
                continue
        name = " ".join((m.group("name") or "").strip(" -–—|").split())
        if not name or len(name) < 2:
            continue
        qty = int(m.group("qty"))
        cents = parse_money_to_cents(m.group("price"))
        if qty <= 0 or cents is None:
            continue
        key = (name.lower(), sku, qty, cents)
        if key in seen:
            continue
        seen.add(key)
        category, cat_conf, keyword = classify_category(name)
        issues = [] if category else ["category_unknown"]
        items.append(
            {
                "raw_name": name,
                "product_name": name,
                "sku": sku,
                "gtin": None,
                "model": None,
                "quantity": qty,
                "unit_price_cents": cents,
                "category": category,
                "category_confidence": cat_conf,
                "category_keyword": keyword,
                "match_method": "category_keyword" if category else "unknown",
                "match_confidence": cat_conf,
                "confidence": 0.95,
                "needs_review": bool(issues),
                "review_reasons": issues,
                "evidence": truncate(line, 180),
            }
        )
    return items


def extract_invoice(
    text: str,
    from_addr: str = "",
    subject: str = "",
    attachment_names: list[str] | None = None,
) -> dict[str, Any]:
    """Extract structured facts from combined email/invoice text."""
    text = text or ""
    merchant, merchant_conf, merchant_method = detect_merchant(from_addr, subject, text)
    evidenced: dict[str, Any] = {}
    confidences: dict[str, float] = {"merchant": merchant_conf}
    issues: list[str] = []

    order_id = None
    for rx in (_AMAZON_ORDER_RE, _FLIPKART_ORDER_RE, _ORDER_LABEL_RE):
        m = rx.search(text)
        if m:
            order_id = m.group(1).upper()
            evidenced["order_id"] = _evidence_for(text, m.start(), m.end())
            confidences["order_id"] = 0.99
            break
    if not order_id:
        issues.append("missing_order_id")

    m = _INVOICE_NO_RE.search(text)
    invoice_no = m.group(1).upper() if m else None
    if m:
        evidenced["invoice_no"] = _evidence_for(text, m.start(), m.end())
        confidences["invoice_no"] = 0.98

    m = _ORDER_DATE_RE.search(text)
    ordered_at = parse_flexible_date(m.group(1)) if m else None
    if ordered_at:
        evidenced["ordered_at"] = _evidence_for(text, m.start(), m.end())
        confidences["ordered_at"] = 0.97
    else:
        issues.append("missing_order_date")

    m = _INVOICE_DATE_RE.search(text)
    invoice_date = parse_flexible_date(m.group(1)) if m else None
    if invoice_date:
        evidenced["invoice_date"] = _evidence_for(text, m.start(), m.end())
        confidences["invoice_date"] = 0.95

    m = _DELIVERY_DATE_RE.search(text)
    delivered_at = parse_flexible_date(m.group(1)) if m else None
    if delivered_at:
        evidenced["delivered_at"] = _evidence_for(text, m.start(), m.end())
        confidences["delivered_at"] = 0.96

    total_cents = None
    for tm in _TOTAL_RE.finditer(text):
        cents = parse_money_to_cents(tm.group(1))
        if cents is not None:
            total_cents = cents
            evidenced["total_cents"] = _evidence_for(text, tm.start(), tm.end())
            confidences["total_cents"] = 0.95
            break

    seller_type = None
    sm = _SELLER_RE.search(text)
    if sm:
        seller_text = sm.group(1).strip()
        low = seller_text.lower()
        if "marketplace" in low:
            seller_type = "marketplace"
        elif "retail" in low:
            seller_type = "retail"
        else:
            seller_type = "marketplace"
        evidenced["seller_type"] = truncate(sm.group(0), 180)
        confidences["seller_type"] = 0.8

    region = "IN" if merchant in SUPPORTED_MERCHANTS else None

    # Fulfilment channel (used by Amazon/Flipkart replacement-eligibility rules).
    # Only explicit labels count; conflicting labels are left unknown rather than guessed.
    fulfilment_matches: list[tuple[str, re.Match[str]]] = []
    for fval, frx in _FULFILMENT_PATTERNS:
        fm = frx.search(text)
        if fm:
            fulfilment_matches.append((fval, fm))
    fulfilment = None
    if len({fv for fv, _ in fulfilment_matches}) == 1:
        fv, fm = fulfilment_matches[0]
        fulfilment = fv
        evidenced["fulfilment"] = truncate(fm.group(0), 120)
        confidences["fulfilment"] = 0.85

    email_kind = classify_email(subject, text, attachment_names)
    raw_items = extract_line_items(text)
    # Arithmetic check uses ALL charged lines (products + plans) before splitting.
    if raw_items and total_cents is not None:
        items_sum = sum(int(i.get("unit_price_cents") or 0) * int(i.get("quantity") or 1) for i in raw_items)
        if items_sum != total_cents and not _ADJUSTMENT_RE.search(text):
            issues.append("total_mismatch")
            evidenced["totals_check"] = f"items sum {items_sum} cents != invoice total {total_cents} cents"
    line_items: list[dict[str, Any]] = []
    entitlements: list[dict[str, Any]] = []
    for item in raw_items:
        plan = detect_plan_item(item["raw_name"])
        if plan is not None:
            entitlements.append(
                {
                    **plan,
                    "raw_name": item["raw_name"],
                    "sku": item.get("sku"),
                    "price_cents": item.get("unit_price_cents"),
                    "quantity": item.get("quantity", 1),
                    "evidence": item.get("evidence"),
                }
            )
        else:
            line_items.append(item)
    if not line_items and email_kind in ("invoice", "order_confirmation") and not entitlements:
        issues.append("no_line_items_extracted")
    if merchant == "unknown":
        issues.append("unsupported_merchant")

    email_kind = classify_email(subject, text, attachment_names)
    return {
        "merchant": merchant,
        "merchant_method": merchant_method,
        "merchant_confidence": merchant_conf,
        "email_kind": email_kind,
        "order_id": order_id,
        "invoice_no": invoice_no,
        "ordered_at": ordered_at,
        "invoice_date": invoice_date,
        "delivered_at": delivered_at,
        "total_cents": total_cents,
        "currency": "INR" if merchant in SUPPORTED_MERCHANTS else None,
        "seller_type": seller_type,
        "fulfilment": fulfilment,
        "region": region,
        "line_items": line_items,
        "entitlements": entitlements,
        "confidences": confidences,
        "evidence": evidenced,
        "issues": issues,
    }
