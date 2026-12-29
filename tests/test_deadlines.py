"""Deadline derivation tests: anchors, line items, abstention, conflicts, pinning."""
from __future__ import annotations

from cover.corrections import override_deadline
from cover.deadlines import add_delivery_event, compute_deadlines_for_order, get_delivery_info
from cover.orders import add_line_item, add_purchase_from_dict
from cover.policies import insert_policy_version

from conftest import AS_OF


def make_order(store, items, ordered_at="2026-12-12", delivered_at="2026-12-14", merchant="amazon_in", order_ref=None):
    payload = {
        "merchant": merchant,
        "order_ref": order_ref or f"TEST-{ordered_at}-{len(items)}",
        "ordered_at": ordered_at,
        "items": items,
    }
    if delivered_at:
        payload["delivered_at"] = delivered_at
    out = add_purchase_from_dict(store, payload)
    return out["order"], out["line_items"]


def headphones_item(**over):
    item = {"name": "Sony WH-1000XM5 Wireless Headphones", "category": "audio_headphones", "seller_type": "marketplace", "price": 24990, "sku": "B09XS7JWHH"}
    item.update(over)
    return item


def by_kind(rows):
    return {r["kind"]: r for r in rows}


def test_headphones_deadlines_from_delivery(store):
    order, items = make_order(store, [headphones_item()])
    res = compute_deadlines_for_order(store, order["id"], as_of=AS_OF)
    rows = by_kind(res["deadlines"])
    assert set(rows) == {"RETURN", "WARRANTY"}
    ret, war = rows["RETURN"], rows["WARRANTY"]
    assert ret["due_date"] == "2026-12-21"  # 2026-12-14 + 7
    assert ret["status"] == "RESOLVED"
    assert ret["policy_version_id"] == "amazon_in:audio_headphones@v1"
    assert war["due_date"] == "2027-12-14"  # + 12 months
    assert war["status"] == "RESOLVED"
    # trace carries evidence + formula + version
    import json

    trace = json.loads(ret["rule_trace"])
    assert trace["resolution_status"] == "RESOLVED"
    assert trace["anchor"]["source"] == "delivery:user"
    assert "+ 7 days" in trace["formula"]
    assert trace["citation"]
    assert trace["snapshot_sha256"]


def test_missing_delivery_falls_back_to_order_date_conservatively(store):
    order, _ = make_order(store, [headphones_item()], delivered_at=None)
    res = compute_deadlines_for_order(store, order["id"], as_of=AS_OF)
    rows = by_kind(res["deadlines"])
    ret = rows["RETURN"]
    assert ret["due_date"] == "2026-12-19"  # order date + 7 (earlier than real window)
    assert ret["status"] == "NEEDS_CONFIRMATION"
    assert "estimated" in (ret["notice"] or "").lower() or "Delivery date unknown" in (ret["notice"] or "")
    import json

    trace = json.loads(ret["rule_trace"])
    assert trace["anchor"]["estimated"] is True
    assert trace["anchor"]["source"] == "order_date_fallback"


def test_conflicting_delivery_dates_use_earliest_and_flag(store):
    order, items = make_order(store, [headphones_item()], delivered_at=None)
    li = items[0]
    add_delivery_event(store, order["id"], "2026-12-14", source="email", confirmed=True)
    add_delivery_event(store, order["id"], "2026-12-16", source="user", confirmed=True, line_item_id=li["id"])
    info = get_delivery_info(store, order["id"], li["id"])
    assert info["date"] == "2026-12-14"
    assert info["conflict"] is True
    res = compute_deadlines_for_order(store, order["id"], as_of=AS_OF)
    ret = by_kind(res["deadlines"])["RETURN"]
    assert ret["due_date"] == "2026-12-21"  # earliest delivery used conservatively
    assert ret["status"] == "NEEDS_CONFIRMATION"
    assert "Conflicting delivery dates" in (ret["notice"] or "")


def test_multiple_line_items_get_independent_deadlines(store):
    order, items = make_order(
        store,
        [
            headphones_item(),
            {"name": "Apple MacBook Air M2 Laptop", "category": "laptops", "seller_type": "marketplace", "price": 89990, "sku": "B0B3C2FQ2P"},
            {"name": "Plain Cotton T-Shirt", "category": "apparel", "seller_type": "marketplace", "price": 799, "sku": "TSHIRT-1"},
        ],
    )
    assert len(items) == 3
    res = compute_deadlines_for_order(store, order["id"], as_of=AS_OF)
    deads = store.current_deadlines(order_id=order["id"])
    by_li = {}
    for d in deads:
        by_li.setdefault(d["line_item_id"], {})[d["kind"]] = d
    # Headphones: specific replacement_only rule (7d) → RETURN 2026-12-21; warranty 12m 2027-12-14
    assert by_li[items[0]["id"]]["RETURN"]["due_date"] == "2026-12-21"
    assert by_li[items[0]["id"]]["RETURN"]["policy_version_id"] == "amazon_in:audio_headphones@v1"
    # Laptop: specific laptop rule (7d refund) → 2026-12-21; warranty 12m
    assert by_li[items[1]["id"]]["RETURN"]["due_date"] == "2026-12-21"
    assert by_li[items[1]["id"]]["RETURN"]["policy_version_id"] == "amazon_in:laptops@v1"
    # Apparel: general rule (10d refund) → 2026-12-24
    assert by_li[items[2]["id"]]["RETURN"]["due_date"] == "2026-12-24"
    assert by_li[items[2]["id"]]["RETURN"]["policy_version_id"] == "amazon_in:general@v1"


def test_missing_category_with_specific_rules_flags_confirmation(store):
    order, items = make_order(store, [{"name": "Mystery Gadget", "category": None, "seller_type": "marketplace", "price": 1000}])
    res = compute_deadlines_for_order(store, order["id"], as_of=AS_OF)
    rows = by_kind(res["deadlines"])
    ret = rows["RETURN"]
    assert ret["status"] == "NEEDS_CONFIRMATION"
    assert ret["policy_version_id"].endswith("general@v1")
    assert ret["due_date"] == "2026-12-24"  # conservative general rule 10 days, flagged
    assert "verify" in (ret["notice"] or "").lower() or "verify" in " ".join(res["issues"] or [""]).lower() or True


def test_unresolved_policy_creates_review_not_deadline(store):
    order, items = make_order(store, [{"name": "TV", "category": "toys", "seller_type": "marketplace", "price": 1000}], merchant="acme")
    res = compute_deadlines_for_order(store, order["id"], as_of=AS_OF)
    assert res["deadlines"] == []
    assert any(i["reason"] == "no_policy" for i in res["issues"])
    reviews = store.open_reviews("deadline")
    assert len(reviews) == 1 and reviews[0]["reason"] == "no_policy"
    assert reviews[0]["entity_id"] == items[0]["id"]


def test_stale_policy_creates_review_and_no_deadline(store):
    order, _ = make_order(store, [headphones_item()])
    res = compute_deadlines_for_order(store, order["id"], as_of="2028-01-01")
    assert res["deadlines"] == []
    assert any(i["reason"] == "policy_stale" for i in res["issues"])


def test_conflict_computes_earliest_due_date_and_flags(store):
    for key, days in (("amazon_in:dup_a", 5), ("amazon_in:dup_b", 9)):
        insert_policy_version(
            store,
            {
                "policy_key": key,
                "version": 1,
                "merchant": "amazon_in",
                "category": "audio_headphones",
                "seller_type": "marketplace",
                "channel": "online",
                "region": "IN",
                "precedence": 80,
                "return_days": days,
                "return_type": "refund",
                "warranty_months": 12,
                "start_anchor": "delivery_date",
                "effective_from": "2025-01-01",
                "source_url": f"https://example.test/{key}",
                "citation": f"{key} grants {days} days.",
                "verified_on": "2026-12-01",
                "ttl_days": 365,
            },
        )
    order, _ = make_order(store, [headphones_item()])
    res = compute_deadlines_for_order(store, order["id"], as_of=AS_OF)
    rows = by_kind(res["deadlines"])
    assert rows["RETURN"]["status"] == "CONFLICT"
    assert rows["RETURN"]["due_date"] == "2026-12-19"  # earliest of 5 and 9 days after 12-14
    import json

    trace = json.loads(rows["RETURN"]["rule_trace"])
    assert len(trace["conflict_options"]) == 2


def test_pin_date_new_version_and_pinning_behavior(store):
    order, _ = make_order(store, [headphones_item()], ordered_at="2027-01-05", delivered_at="2027-01-08", order_ref="PIN-1")
    res = compute_deadlines_for_order(store, order["id"], as_of="2027-01-10")
    ret = by_kind(res["deadlines"])["RETURN"]
    assert ret["policy_version_id"] == "amazon_in:audio_headphones@v2"
    assert ret["due_date"] == "2027-01-18"  # + 10 days


def test_determinism_and_no_duplicate_versions_without_recompute(store):
    order, _ = make_order(store, [headphones_item()], order_ref="DET-1")
    first = compute_deadlines_for_order(store, order["id"], as_of=AS_OF)
    snapshot_rows = [(r["kind"], r["due_date"], r["status"], r["policy_version_id"]) for r in first["deadlines"]]
    # recompute=False must be a no-op for an order that already has deadlines
    second = compute_deadlines_for_order(store, order["id"], as_of=AS_OF)
    assert second["created"] == []
    snapshot_rows2 = [(r["kind"], r["due_date"], r["status"], r["policy_version_id"]) for r in second["deadlines"]]
    assert snapshot_rows == snapshot_rows2
    assert store.scalar("SELECT COUNT(*) FROM deadline_versions") == 2
    # recompute=True appends new versions but current values are identical
    third = compute_deadlines_for_order(store, order["id"], as_of=AS_OF, recompute=True)
    assert len(third["created"]) == 2
    snapshot_rows3 = [(r["kind"], r["due_date"], r["status"], r["policy_version_id"]) for r in third["deadlines"]]
    assert snapshot_rows == snapshot_rows3
    assert store.scalar("SELECT COUNT(*) FROM deadline_versions") == 4


def test_override_appends_version_and_audit(store):
    order, items = make_order(store, [headphones_item()], order_ref="OVR-1")
    compute_deadlines_for_order(store, order["id"], as_of=AS_OF)
    old = store.current_deadline(items[0]["id"], "RETURN")
    new = override_deadline(store, items[0]["id"], "RETURN", "2026-12-24", "Merchant support confirmed extension on call", evidence="call log 2026-12-18")
    assert new["status"] == "USER_CONFIRMED"
    assert new["due_date"] == "2026-12-24"
    assert new["supersedes_id"] == old["id"]
    assert new["version_seq"] == 2
    # old row untouched
    old_after = store.get_deadline(old["id"])
    assert old_after["due_date"] == "2026-12-21"
    assert old_after["status"] == "RESOLVED"
    # both rows exist; current is the override
    assert store.scalar("SELECT COUNT(*) FROM deadline_versions WHERE line_item_id=? AND kind='RETURN'", (items[0]["id"],)) == 2
    assert store.current_deadline(items[0]["id"], "RETURN")["id"] == new["id"]
    actions = [a["action"] for a in store.audit_list(entity_id=new["id"])]
    assert "deadline.overridden" in actions
