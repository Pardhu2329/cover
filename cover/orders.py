"""Order + line-item creation helpers (shared by CLI, ingestion and demos)."""
from __future__ import annotations

from typing import Any

from .store import Store
from .util import canonical_json, fmt_date, new_id, utcnow


def get_or_create_order(
    store: Store,
    merchant: str,
    order_ref: str | None,
    ordered_at: Any = None,
    currency: str = "INR",
    total_cents: int | None = None,
    invoice_no: str | None = None,
    invoice_date: Any = None,
    actor: str = "user",
) -> tuple[dict[str, Any], bool]:
    """Return (order, created). Orders are clustered on (merchant, order_ref)."""
    merchant = (merchant or "").strip().lower()
    if not merchant:
        raise ValueError("merchant is required")
    ref = (order_ref or "").strip() or None
    invoice = (invoice_no or "").strip() or None
    if ref:
        existing = store.get_order_by_ref(merchant, ref)
        if existing:
            # Fill missing facts from later documents without overwriting known ones.
            updates: dict[str, Any] = {}
            if existing.get("ordered_at") is None and ordered_at:
                updates["ordered_at"] = fmt_date(ordered_at)
            if existing.get("total_cents") is None and total_cents is not None:
                updates["total_cents"] = int(total_cents)
            if existing.get("invoice_no") is None and invoice:
                updates["invoice_no"] = invoice
            if existing.get("invoice_date") is None and invoice_date:
                updates["invoice_date"] = fmt_date(invoice_date)
            if updates:
                _update_order(store, existing["id"], updates, actor)
                existing = store.get_order(existing["id"]) or existing
            return existing, False
    oid = new_id("ord")
    store.execute(
        "INSERT INTO orders(id, merchant, order_ref, invoice_no, currency, ordered_at, invoice_date, total_cents, status, created_at) "
        "VALUES (?,?,?,?,?,?,?,?, 'active', ?)",
        (
            oid,
            merchant,
            ref,
            invoice,
            currency or "INR",
            fmt_date(ordered_at) if ordered_at else None,
            fmt_date(invoice_date) if invoice_date else None,
            int(total_cents) if total_cents is not None else None,
            utcnow(),
        ),
    )
    store.audit(
        actor,
        "order.created",
        "order",
        oid,
        {
            "merchant": merchant,
            "order_ref": ref,
            "ordered_at": fmt_date(ordered_at) if ordered_at else None,
            "invoice_date": fmt_date(invoice_date) if invoice_date else None,
        },
    )
    order = store.get_order(oid)
    assert order is not None
    return order, True


def _update_order(store: Store, order_id: str, updates: dict[str, Any], actor: str) -> None:
    allowed = {"ordered_at", "total_cents", "currency", "order_ref", "invoice_no", "invoice_date"}
    sets, params = [], []
    for key, value in updates.items():
        if key not in allowed:
            raise ValueError(f"cannot update order field: {key}")
        sets.append(f"{key}=?")
        params.append(value)
    if not sets:
        return
    params.append(order_id)
    store.execute(f"UPDATE orders SET {', '.join(sets)} WHERE id=?", params)
    store.audit(actor, "order.updated", "order", order_id, updates)


def add_line_item(
    store: Store,
    order_id: str,
    raw_name: str,
    product_name: str | None = None,
    category: str | None = None,
    seller_type: str | None = "marketplace",
    fulfilment: str | None = None,
    region: str | None = "IN",
    promo_tag: str | None = None,
    product_policy_tag: str | None = None,
    quantity: int = 1,
    unit_price_cents: int | None = None,
    currency: str | None = None,
    sku: str | None = None,
    gtin: str | None = None,
    model: str | None = None,
    serial: str | None = None,
    position: int | None = None,
    match_method: str = "manual",
    match_confidence: float | None = 1.0,
    needs_review: bool = False,
    review_reasons: list[str] | None = None,
    actor: str = "user",
) -> dict[str, Any]:
    if not store.get_order(order_id):
        raise ValueError(f"order not found: {order_id}")
    if not raw_name or not raw_name.strip():
        raise ValueError("raw_name is required")
    if position is None:
        position = int(store.scalar("SELECT COALESCE(MAX(position), -1) + 1 FROM line_items WHERE order_id=?", (order_id,)) or 0)
    lid = new_id("li")
    fulfil_val = (fulfilment or "").strip().lower().replace("-", "_").replace(" ", "_") or None
    if fulfil_val == "*":
        fulfil_val = None
    store.execute(
        "INSERT INTO line_items(id, order_id, position, raw_name, product_name, model, sku, gtin, category, category_raw, "
        "seller_type, fulfilment, promo_tag, product_policy_tag, region, quantity, unit_price_cents, currency, serial, match_method, match_confidence, "
        "needs_review, review_reasons, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            lid,
            order_id,
            int(position),
            raw_name.strip(),
            (product_name or raw_name).strip(),
            model,
            sku,
            gtin,
            category,
            category,
            seller_type,
            fulfil_val,
            promo_tag,
            (product_policy_tag or "").strip() or None,
            region,
            int(quantity or 1),
            int(unit_price_cents) if unit_price_cents is not None else None,
            currency,
            serial,
            match_method,
            match_confidence,
            1 if needs_review else 0,
            canonical_json(review_reasons or []),
            utcnow(),
        ),
    )
    store.audit(
        actor,
        "line_item.added",
        "line_item",
        lid,
        {
            "order_id": order_id,
            "raw_name": raw_name,
            "category": category,
            "seller_type": seller_type,
            "fulfilment": fulfil_val,
            "needs_review": bool(needs_review),
        },
    )
    row = store.get_line_item(lid)
    assert row is not None
    return row


def add_purchase_from_dict(store: Store, payload: dict[str, Any], actor: str = "cli") -> dict[str, Any]:
    """Create an order + line items from a simple dict (manual/JSON entry).

    payload:
      merchant, order_ref, ordered_at, invoice_date (optional), currency, total_cents,
      delivered_at (optional), fulfilment (optional), items: [{name, product_name?,
      category?, seller_type?, fulfilment?, region?, promo_tag?, quantity?, price
      (major units), sku?, gtin?, model?, serial?,...}]
    """
    order, _created = get_or_create_order(
        store,
        merchant=payload["merchant"],
        order_ref=payload.get("order_ref"),
        ordered_at=payload.get("ordered_at"),
        currency=payload.get("currency", "INR"),
        total_cents=payload.get("total_cents"),
        invoice_no=payload.get("invoice_no"),
        invoice_date=payload.get("invoice_date"),
        actor=actor,
    )
    from .deadlines import add_delivery_event

    if payload.get("delivered_at"):
        add_delivery_event(store, order["id"], payload["delivered_at"], source="user", confirmed=True, evidence="manual entry")
    items = payload.get("items") or []
    created = []
    for i, item in enumerate(items):
        existing = store.all("SELECT * FROM line_items WHERE order_id=?", (order["id"],))
        if any(e["raw_name"].strip().lower() == (item.get("name") or "").strip().lower() for e in existing):
            continue
        price = item.get("price")
        cents = item.get("unit_price_cents")
        if cents is None and price is not None:
            from .util import money_to_cents

            cents = money_to_cents(price)
        created.append(
            add_line_item(
                store,
                order["id"],
                raw_name=item.get("name") or item.get("raw_name") or "Unnamed item",
                product_name=item.get("product_name"),
                category=item.get("category"),
                seller_type=item.get("seller_type", "marketplace"),
                fulfilment=item.get("fulfilment", payload.get("fulfilment")),
                region=item.get("region", payload.get("region", "IN")),
                promo_tag=item.get("promo_tag", payload.get("promo_tag")),
                product_policy_tag=item.get("product_policy_tag", payload.get("product_policy_tag")),
                quantity=item.get("quantity", 1),
                unit_price_cents=cents,
                currency=item.get("currency", order.get("currency")),
                sku=item.get("sku"),
                gtin=item.get("gtin"),
                model=item.get("model"),
                serial=item.get("serial"),
                position=i,
                match_method=item.get("match_method", "manual"),
                match_confidence=item.get("match_confidence", 1.0),
                needs_review=item.get("needs_review", False),
                review_reasons=item.get("review_reasons"),
                actor=actor,
            )
        )
    return {"order": store.get_order(order["id"]), "line_items": store.line_items(order["id"])}


def set_policy_tag(
    store: Store,
    line_item_id: str,
    tag: str,
    *,
    as_of: Any = None,
    actor: str = "user",
) -> dict[str, Any]:
    """Set the product-page policy tag on a line item and recompute its deadlines.

    Real merchant pages (Amazon.in / Flipkart) make the product-display-page policy
    authoritative; this tag is a fact about the purchase, so changing it appends new
    deadline versions (old versions preserved, pending reminders superseded).
    """
    from datetime import date

    from .deadlines import recompute_line_item_deadlines

    li = store.get_line_item(line_item_id)
    if not li:
        raise ValueError(f"line item not found: {line_item_id}")
    tag = (tag or "").strip()
    if not tag:
        raise ValueError("product policy tag is required (e.g. amazon_replacement_7)")
    if len(tag) > 80:
        raise ValueError("policy tag too long (max 80 chars)")
    old = li.get("product_policy_tag")
    as_of_s = str(as_of)[:10] if as_of else date.today().isoformat()
    with store.tx():
        store.execute("UPDATE line_items SET product_policy_tag=? WHERE id=?", (tag, line_item_id))
        store.audit(
            actor,
            "line_item.policy_tag.set",
            "line_item",
            line_item_id,
            {"old": old, "new": tag, "raw_name": li["raw_name"], "sku": li.get("sku")},
        )
        for rev in store.all(
            "SELECT id FROM review_items WHERE state='open' AND kind='deadline' AND entity_id=? AND reason IN ('no_policy','product_policy_tag_unknown')",
            (line_item_id,),
        ):
            store.resolve_review(rev["id"], f"product policy tag set to {tag}")
    dl = recompute_line_item_deadlines(store, line_item_id, as_of=as_of_s, actor=actor)
    return {"line_item": store.get_line_item(line_item_id), "deadlines": dl}


def set_fulfilment(
    store: Store,
    line_item_id: str,
    fulfilment: str,
    *,
    as_of: Any = None,
    actor: str = "user",
) -> dict[str, Any]:
    """Set the fulfilment channel on a line item (e.g. ``amazon_fulfilled`` /
    ``seller_fulfilled`` / ``flipkart_fulfilled``) and recompute its deadlines.

    Some verified merchant policies (Amazon/Flipkart replacement eligibility) depend on
    who fulfils the order. Changing the fact appends fresh deadline versions with old
    history kept, pending reminders superseded, and audit recorded. ``*`` clears it.
    """
    from datetime import date

    from .deadlines import recompute_line_item_deadlines

    li = store.get_line_item(line_item_id)
    if not li:
        raise ValueError(f"line item not found: {line_item_id}")
    val = (fulfilment or "").strip().lower().replace("-", "_").replace(" ", "_")
    if val == "*":
        val = ""
    if not val or len(val) > 80:
        raise ValueError("fulfilment is required (e.g. amazon_fulfilled, seller_fulfilled); max 80 chars")
    old = li.get("fulfilment")
    as_of_s = str(as_of)[:10] if as_of else date.today().isoformat()
    with store.tx():
        store.execute("UPDATE line_items SET fulfilment=? WHERE id=?", (val, line_item_id))
        store.audit(
            actor,
            "line_item.fulfilment.set",
            "line_item",
            line_item_id,
            {"old": old, "new": val, "raw_name": li["raw_name"], "sku": li.get("sku")},
        )
        for rev in store.all(
            "SELECT id FROM review_items WHERE state='open' AND kind='deadline' AND entity_id=? AND reason IN ('partial_match_missing_facts','fulfilment_unknown')",
            (line_item_id,),
        ):
            store.resolve_review(rev["id"], f"fulfilment set to {val}")
    dl = recompute_line_item_deadlines(store, line_item_id, as_of=as_of_s, actor=actor)
    return {"line_item": store.get_line_item(line_item_id), "deadlines": dl}


def attach_serial(
    store: Store, line_item_id: str, serial: str, method: str = "manual", actor: str = "user"
) -> dict[str, Any]:
    """Attach/update a serial identifier on a line item (provenance: user action)."""
    li = store.get_line_item(line_item_id)
    if not li:
        raise ValueError(f"line item not found: {line_item_id}")
    serial = (serial or "").strip()
    if not serial:
        raise ValueError("serial is required")
    store.execute("UPDATE line_items SET serial=? WHERE id=?", (serial, line_item_id))
    store.audit(actor, "line_item.serial.attached", "line_item", line_item_id, {"serial": serial, "method": method})
    return store.get_line_item(line_item_id) or li
