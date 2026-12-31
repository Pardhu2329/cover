"""Merchant registry + policy waitlist requests + added-policy notifications.

* ``merchant_registry`` seeds Tier-1 (verified in ``verified_public.yaml``) and all
  Tier-2 platforms Telugu shoppers use (see ``docs/MARKET_TELUGU.md``). Users can also
  request any website/app that is not in the registry.
* A request creates a ``merchant_requests`` row in state ``waiting`` — the web UI shows
  it as an orange/red "waiting for policy" component with its own page ``/requests/<id>``.
* When a verified product-page-tagged policy version for that merchant is imported
  (``insert_policy_version`` calls :func:`sync_requests`), waiting requests flip to
  ``added``; the web UI then shows a pop-up notification until it is dismissed
  (``seen_at``) and the wait-page component turns green.
"""
from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

from .util import new_id, utcnow

# (slug, display name, category/type, website, note)
TIER1: list[tuple[str, str, str, str, str]] = [
    ("amazon_in", "Amazon.in", "Marketplace", "https://www.amazon.in", "Tier-1 · verified pack: 5 product-page tags"),
    ("flipkart", "Flipkart", "Marketplace", "https://www.flipkart.com", "Tier-1 · verified pack: 8 product-page tags"),
    ("bigbasket", "BigBasket", "Grocery & appliances", "https://www.bigbasket.com", "Tier-1 · verified pack: 2 tags (appliance 7d, electronics 7d)"),
    ("blinkit", "Blinkit", "Quick commerce", "https://www.blinkit.com", "Tier-1 · verified pack: 4 complaint-window tags"),
]

# Every Tier-2 platform surfaced in docs/MARKET_TELUGU.md (+ brand stores & IKEA).
TIER2: list[tuple[str, str, str, str, str]] = [
    ("myntra", "Myntra", "Fashion & lifestyle", "https://www.myntra.com", "Product-details page sets return/exchange period; FAQ JSON captured, tag rules pending"),
    ("ajio", "AJIO", "Fashion", "https://www.ajio.com", "Site blocks scripted fetch (403) — needs browser-rendered snapshot"),
    ("meesho", "Meesho", "Value marketplace", "https://www.meesho.com", "Site blocks scripted fetch (403) — needs browser-rendered snapshot"),
    ("nykaa", "Nykaa", "Beauty & personal care", "https://www.nykaa.com", "Site blocks scripted fetch (403) — needs browser-rendered snapshot"),
    ("tira", "Tira", "Beauty", "https://www.tira.com", "Policy page not probed yet"),
    ("purplle", "Purplle", "Beauty", "https://www.purplle.com", "Policy page not probed yet"),
    ("tatacliq", "Tata Cliq", "Lifestyle & electronics", "https://www.tatacliq.com", "Client-rendered FAQ — needs browser-rendered snapshot"),
    ("jiomart", "JioMart", "Grocery & marketplace", "https://www.jiomart.com", "Return policy is client-rendered (headings only in static HTML)"),
    ("zepto", "Zepto", "Quick commerce", "https://www.zeptonow.com", "JS challenge / empty response — needs browser-rendered snapshot"),
    ("swiggy_instamart", "Swiggy Instamart", "Quick commerce", "https://www.swiggy.com/instamart", "Policy page not probed yet"),
    ("flipkart_minutes", "Flipkart Minutes", "Quick commerce", "https://www.flipkart.com", "Policy page not probed yet"),
    ("croma", "Croma", "Electronics", "https://www.croma.com", "Site blocks scripted fetch (403) — needs browser-rendered snapshot"),
    ("reliancedigital", "Reliance Digital", "Electronics", "https://www.reliancedigital.in", "Site blocks scripted fetch (403) — needs browser-rendered snapshot"),
    ("vijaysales", "Vijay Sales", "Electronics", "https://www.vijaysales.com", "FAQ fetched (VS+ extended warranty); no single universal return window extracted"),
    ("bajajelectronics", "Bajaj Electronics", "Electronics (Telugu states)", "https://www.bajajelectronics.com", "Policy page URL not found (404) — needs URL discovery"),
    ("paiinternational", "Pai International", "Electronics (Telugu states)", "https://www.paiinternational.in", "Verified: 4-day return window for damaged/DOA items (before installation); no change-of-mind returns"),
    ("dmart_ready", "DMart Ready", "Grocery", "https://www.dmart.in", "Policy URL not found (404) — needs URL discovery"),
    ("snapdeal", "Snapdeal", "Value marketplace", "https://www.snapdeal.com", "Timeout/404 on probe — retry later"),
    ("decathlon", "Decathlon", "Sports goods", "https://www.decathlon.in", "Policy URL moved (404) — needs URL discovery"),
    ("ikea", "IKEA", "Furniture & home", "https://www.ikea.com/in/en/", "Policy page not probed yet"),
    ("apple_store", "Apple Store India", "Brand store", "https://www.apple.com/in/shop", "Brand-store policy not verified"),
    ("samsung_shop", "Samsung Shop", "Brand store", "https://www.samsung.com/in/", "Brand-store policy not verified"),
    ("brand_stores", "Brand stores (Xiaomi, OnePlus, boAt…)", "Brand stores", "https://www.mi.com/in/", "Brand-store policies not verified"),
]

ALIASES: dict[str, str] = {
    "amazon": "amazon_in",
    "amazon.in": "amazon_in",
    "amazon india": "amazon_in",
    "big basket": "bigbasket",
    "reliance": "reliancedigital",
    "reliance digital": "reliancedigital",
    "tata cliq": "tatacliq",
    "dmart": "dmart_ready",
    "dmart ready": "dmart_ready",
    "instamart": "swiggy_instamart",
    "swiggy instamart": "swiggy_instamart",
    "flipkart minutes": "flipkart_minutes",
    "pai": "paiinternational",
    "pai international": "paiinternational",
    "bajaj": "bajajelectronics",
    "bajaj electronics": "bajajelectronics",
    "apple": "apple_store",
    "samsung": "samsung_shop",
}


def slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", (name or "").strip().lower()).strip("_")
    return s or "merchant"


def clean_name(name: str | None) -> str:
    """Collapse whitespace and cap length for display."""
    return " ".join((name or "").split())[:120]


def clean_website(website: str | None) -> str | None:
    """Normalise a user-entered website; only safe http(s) URLs survive."""
    raw = " ".join(str(website or "").split())
    if not raw:
        return None
    if raw.lower().startswith(("http://", "https://")):
        candidate = raw[:300]
    elif raw.startswith("//"):
        candidate = "https:" + raw[:300]
    elif re.match(r"^[a-z][a-z0-9+.-]*:", raw, re.I):
        # e.g. javascript:, data:, file:, ftp: — drop rather than render a dangerous link
        return None
    else:
        candidate = "https://" + raw[:300]
    try:
        parsed = urlsplit(candidate)
    except ValueError:
        return None
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return None
    if any(ord(ch) < 32 or ch in "\"'<>\\" for ch in candidate):
        return None
    return candidate


def ensure_registry(store: Any) -> None:
    """Seed Tier-1 + Tier-2 merchants (idempotent, single read + only missing inserts)."""
    try:
        existing = {r["slug"] for r in store.all("SELECT slug FROM merchant_registry")}
    except Exception:  # noqa: BLE001 - table may not exist during very early migration
        existing = set()
    now = utcnow()
    for order, (slug, name, cat, site, note) in enumerate(TIER1, start=1):
        if slug in existing:
            continue
        store.execute(
            "INSERT OR IGNORE INTO merchant_registry(slug, name, tier, category, website, note, sort_order, created_at) VALUES (?,?,?,?,?,?,?,?)",
            (slug, name, 1, cat, site, note, order, now),
        )
    for order, (slug, name, cat, site, note) in enumerate(TIER2, start=100):
        if slug in existing:
            continue
        store.execute(
            "INSERT OR IGNORE INTO merchant_registry(slug, name, tier, category, website, note, sort_order, created_at) VALUES (?,?,?,?,?,?,?,?)",
            (slug, name, 2, cat, site, note, order, now),
        )


def resolve_slug(store: Any, name_or_slug: str) -> str:
    """Resolve a registry slug from a slug/name/alias, or derive a slug for a new merchant."""
    raw = (name_or_slug or "").strip()
    low = " ".join(raw.lower().split())
    if low in ALIASES:
        return ALIASES[low]
    row = store.one("SELECT slug FROM merchant_registry WHERE slug=? OR LOWER(name)=?", (slugify(raw), low))
    if row:
        return str(row["slug"])
    return slugify(raw)


def _verified_tag_count(store: Any, slug: str) -> int:
    n = store.scalar(
        "SELECT COUNT(DISTINCT product_policy_tag) FROM policy_versions "
        "WHERE merchant=? AND product_policy_tag IS NOT NULL AND product_policy_tag != '*'",
        (slug,),
    )
    return int(n or 0)


def _verified_rule_count(store: Any, slug: str) -> int:
    """Verified rules = product-page tag rules + verified merchant-wide rules (precedence >= 95)."""
    n = store.scalar(
        "SELECT COUNT(DISTINCT policy_key) FROM policy_versions "
        "WHERE merchant=? AND ((product_policy_tag IS NOT NULL AND product_policy_tag != '*') OR precedence >= 95)",
        (slug,),
    )
    return int(n or 0)


def has_verified_coverage(store: Any, slug: str) -> bool:
    """Verified coverage = verified product-page tag rule(s) OR verified merchant-wide rule(s).

    The synthetic demo pack (``core.yaml``) uses precedence 20/80 and no tags, so
    importing the demo pack (even with its synthetic Myntra rule) never marks a
    pending merchant as verified. Verified pack rules use precedence 95.
    """
    return _verified_rule_count(store, slug) > 0


def list_merchants(store: Any, *, tier: int | None = None, status: str | None = None) -> list[dict[str, Any]]:
    """Registry with computed policy status: verified | pending_policy, rule/tag counts and waitlist state.

    Uses aggregate queries (not per-merchant N+1 queries) so dashboard/merchants pages stay fast.
    """
    ensure_registry(store)
    sync_requests(store)
    rows = store.all("SELECT * FROM merchant_registry ORDER BY sort_order, name")
    tag_counts = {
        r["merchant"]: int(r["c"] or 0)
        for r in store.all(
            "SELECT merchant, COUNT(DISTINCT product_policy_tag) AS c FROM policy_versions "
            "WHERE product_policy_tag IS NOT NULL AND product_policy_tag != '*' GROUP BY merchant"
        )
    }
    rule_counts = {
        r["merchant"]: int(r["c"] or 0)
        for r in store.all(
            "SELECT merchant, COUNT(DISTINCT policy_key) AS c FROM policy_versions "
            "WHERE (product_policy_tag IS NOT NULL AND product_policy_tag != '*') OR precedence >= 95 GROUP BY merchant"
        )
    }
    waiting_counts: dict[str, int] = {}
    first_wait: dict[str, str] = {}
    for wr in store.all("SELECT id, merchant_slug FROM merchant_requests WHERE state='waiting' ORDER BY requested_at, id"):
        slug = wr["merchant_slug"]
        waiting_counts[slug] = waiting_counts.get(slug, 0) + 1
        first_wait.setdefault(slug, wr["id"])
    out: list[dict[str, Any]] = []
    for r in rows:
        slug = r["slug"]
        tag_count = tag_counts.get(slug, 0)
        rule_count = rule_counts.get(slug, 0)
        verified = rule_count > 0
        rec = {
            **r,
            "status": "verified" if verified else "pending_policy",
            "verified": verified,
            "tag_count": tag_count,
            "rule_count": rule_count,
            "waiting_requests": waiting_counts.get(slug, 0),
            "waiting_request_id": first_wait.get(slug),
        }
        if tier is not None and int(r["tier"]) != int(tier):
            continue
        if status == "verified" and not verified:
            continue
        if status == "pending" and verified:
            continue
        out.append(rec)
    return out


def merchant_status(store: Any, name_or_slug: str) -> dict[str, Any]:
    ensure_registry(store)
    slug = resolve_slug(store, name_or_slug)
    reg = store.one("SELECT * FROM merchant_registry WHERE slug=?", (slug,))
    tag_count = _verified_tag_count(store, slug)
    rule_count = _verified_rule_count(store, slug)
    return {
        "slug": slug,
        "name": reg["name"] if reg else clean_name(name_or_slug) or slug,
        "in_registry": reg is not None,
        "tier": reg["tier"] if reg else None,
        "website": reg["website"] if reg else None,
        "verified": rule_count > 0,
        "status": "verified" if rule_count > 0 else "pending_policy",
        "tag_count": tag_count,
        "rule_count": rule_count,
    }


def request_merchant(
    store: Any,
    name_or_slug: str | None = None,
    *,
    display_name: str | None = None,
    website: str | None = None,
    note: str | None = None,
    actor: str = "user",
) -> dict[str, Any]:
    """Create (or reuse) a waitlist request for a merchant.

    Returns ``{"request": row|None, "already_verified": bool, "created": bool, "merchant": {...}}``.
    If the merchant already has verified tagged policy coverage, no waitlist row is created.
    Unknown websites are added to the registry as user-requested (pending) merchants.
    """
    ensure_registry(store)
    raw = clean_name(display_name or name_or_slug or "")
    if not raw:
        raise ValueError("merchant name is required")
    # If display_name is given without name_or_slug, resolve using display_name.
    slug = resolve_slug(store, name_or_slug or display_name or raw)
    reg = store.one("SELECT * FROM merchant_registry WHERE slug=?", (slug,))
    shown = reg["name"] if reg else raw
    site = clean_website(website) or (clean_website(reg.get("website")) if reg else None)
    if reg is None:
        # Persist a user-requested website in the registry so it is listed & deduped later.
        store.execute(
            "INSERT OR IGNORE INTO merchant_registry(slug, name, tier, category, website, note, sort_order, created_at) VALUES (?,?,?,?,?,?,?,?)",
            (slug, shown, 2, "User-requested", site, "Requested by a user — policy not verified yet", 500, utcnow()),
        )
    status = merchant_status(store, slug)
    if status["verified"]:
        return {"request": None, "already_verified": True, "created": False, "merchant": status}
    existing = store.one(
        "SELECT * FROM merchant_requests WHERE merchant_slug=? AND state='waiting' ORDER BY requested_at LIMIT 1",
        (slug,),
    )
    if existing:
        return {"request": existing, "already_verified": False, "created": False, "merchant": status}
    rid = new_id("req")
    now = utcnow()
    store.execute(
        "INSERT INTO merchant_requests(id, merchant_slug, display_name, website, note, state, requested_at) VALUES (?,?,?,?,?, 'waiting', ?)",
        (rid, slug, shown, site, clean_name(note) or None, now),
    )
    store.audit(
        actor,
        "merchant.request.created",
        "merchant_request",
        rid,
        {"merchant_slug": slug, "display_name": shown, "website": site},
    )
    row = store.one("SELECT * FROM merchant_requests WHERE id=?", (rid,))
    return {"request": row, "already_verified": False, "created": True, "merchant": status}


def sync_requests(store: Any) -> list[dict[str, Any]]:
    """Mark waiting requests as added once the merchant has verified tagged policy coverage."""
    rows = store.all("SELECT * FROM merchant_requests WHERE state='waiting'")
    newly: list[dict[str, Any]] = []
    for r in rows:
        if has_verified_coverage(store, r["merchant_slug"]):
            now = utcnow()
            store.execute(
                "UPDATE merchant_requests SET state='added', added_at=?, seen_at=NULL WHERE id=? AND state='waiting'",
                (now, r["id"]),
            )
            store.audit(
                "system",
                "merchant.request.added",
                "merchant_request",
                r["id"],
                {"merchant_slug": r["merchant_slug"], "display_name": r["display_name"]},
            )
            row = store.one("SELECT * FROM merchant_requests WHERE id=?", (r["id"],))
            if row:
                newly.append(row)
    return newly


def list_requests(store: Any, state: str | None = None) -> list[dict[str, Any]]:
    sync_requests(store)
    sql = "SELECT * FROM merchant_requests"
    params: list[Any] = []
    if state:
        sql += " WHERE state=?"
        params.append(state)
    sql += " ORDER BY CASE state WHEN 'waiting' THEN 0 ELSE 1 END, requested_at DESC"
    rows = store.all(sql, params)
    for r in rows:
        reg = store.one(
            "SELECT name, category, tier, note AS registry_note, website AS registry_website FROM merchant_registry WHERE slug=?",
            (r["merchant_slug"],),
        )
        r["category"] = reg["category"] if reg else None
        r["tier"] = reg["tier"] if reg else None
        r["registered_name"] = reg["name"] if reg else None
        if not r.get("website") and reg:
            r["website"] = reg["registry_website"]
    return rows


def get_request(store: Any, request_id: str) -> dict[str, Any] | None:
    sync_requests(store)
    row = store.one("SELECT * FROM merchant_requests WHERE id=?", (request_id,))
    if not row:
        return None
    reg = store.one("SELECT * FROM merchant_registry WHERE slug=?", (row["merchant_slug"],))
    row["registered_name"] = reg["name"] if reg else None
    row["category"] = reg["category"] if reg else None
    row["registry_note"] = reg["note"] if reg else None
    row["registry_website"] = reg["website"] if reg else None
    if not row.get("website") and reg:
        row["website"] = reg["website"]
    return row


def unseen_added_requests(store: Any) -> list[dict[str, Any]]:
    """Added requests whose pop-up notification has not been dismissed yet."""
    sync_requests(store)
    rows = store.all(
        "SELECT r.*, m.name AS merchant_name, m.category AS category, m.website AS registry_website "
        "FROM merchant_requests r LEFT JOIN merchant_registry m ON m.slug = r.merchant_slug "
        "WHERE r.state='added' AND r.seen_at IS NULL ORDER BY r.added_at DESC"
    )
    for r in rows:
        if not r.get("website") and r.get("registry_website"):
            r["website"] = r["registry_website"]
    return rows


def mark_request_seen(store: Any, request_id: str, actor: str = "user") -> bool:
    row = store.one("SELECT id FROM merchant_requests WHERE id=? AND state='added' AND seen_at IS NULL", (request_id,))
    if not row:
        return False
    store.execute("UPDATE merchant_requests SET seen_at=? WHERE id=? AND seen_at IS NULL", (utcnow(), request_id))
    store.audit(actor, "merchant.request.notification_seen", "merchant_request", request_id, {})
    return True


def mark_all_requests_seen(store: Any, actor: str = "user") -> int:
    sync_requests(store)
    rows = store.all("SELECT id FROM merchant_requests WHERE state='added' AND seen_at IS NULL")
    if rows:
        store.execute("UPDATE merchant_requests SET seen_at=? WHERE state='added' AND seen_at IS NULL", (utcnow(),))
        for r in rows:
            store.audit(actor, "merchant.request.notification_seen", "merchant_request", r["id"], {})
    return len(rows)


def waiting_count(store: Any) -> int:
    sync_requests(store)
    return int(store.scalar("SELECT COUNT(*) FROM merchant_requests WHERE state='waiting'") or 0)


def coverage_summary(store: Any) -> dict[str, int]:
    """Counts for dashboard/nav: verified merchants, pending merchants, waiting requests, unseen added."""
    merchants = list_merchants(store)
    return {
        "verified_merchants": sum(1 for m in merchants if m["verified"]),
        "pending_merchants": sum(1 for m in merchants if not m["verified"]),
        "waiting_requests": int(store.scalar("SELECT COUNT(*) FROM merchant_requests WHERE state='waiting'") or 0),
        "unseen_added": int(
            store.scalar("SELECT COUNT(*) FROM merchant_requests WHERE state='added' AND seen_at IS NULL") or 0
        ),
    }
