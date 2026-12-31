"""P2-13/13a: product_policy_tag dimension + verified public policy pack (Amazon.in / Flipkart)."""
from __future__ import annotations

import json

import pytest
from click.testing import CliRunner

from cover.cli import cli
from cover.deadlines import compute_deadlines_for_order
from cover.orders import add_purchase_from_dict, set_policy_tag
from cover.policies import (
    STATUS_RESOLVED,
    STATUS_UNRESOLVED,
    import_policy_pack,
    resolve_policy,
    validate_policy_pack,
)
from cover.store import Store

from conftest import FIXTURES

VERIFIED = FIXTURES / "policy_pack" / "verified_public.yaml"


@pytest.fixture
def vstore():
    s = Store(":memory:")
    rows = import_policy_pack(s, str(VERIFIED))
    assert len(rows) == 34
    yield s
    s.close()


def add_order(store, *, tag=None, merchant="amazon_in", ordered="2027-01-05", delivered="2027-01-07", ref="VP-1", name="Sony WH-1000XM5 Wireless Headphones", category="audio_headphones"):
    item = {"name": name, "category": category, "seller_type": "marketplace", "price": 24990, "sku": "B09XS7JWHH"}
    if tag:
        item["product_policy_tag"] = tag
    out = add_purchase_from_dict(store, {"merchant": merchant, "order_ref": ref, "ordered_at": ordered, "delivered_at": delivered, "items": [item]})
    return out["order"], out["line_items"][0]


def test_verified_pack_validates_cleanly():
    r = validate_policy_pack(str(VERIFIED))
    assert r["ok"] is True and r["policies"] == 34 and r["versions"] == 34
    assert r["errors"] == [] and r["warnings"] == []
    # imported policy versions carry archived snapshot hashes; 27 are product-page tagged
    # rules (including 5 Myntra descriptor tags, Amazon non-returnable, Flipkart no
    # returns, Croma brand replacement) and 6 are merchant-wide rules (Pai International,
    # Reliance Digital, Bajaj Electronics, DMart Ready, Vijay Sales, Croma damaged) with tag '*'.
    s = Store(":memory:")
    rows = import_policy_pack(s, str(VERIFIED))
    assert len(rows) == 34
    tagged = [r for r in rows if r["product_policy_tag"] != "*"]
    generic = [r for r in rows if r["product_policy_tag"] == "*"]
    assert len(tagged) == 27 and len(generic) == 7
    myntra_tags = {r["product_policy_tag"]: (r["return_days"], r["return_type"]) for r in tagged if r["merchant"] == "myntra"}
    assert myntra_tags == {
        "myntra_return_7": (7, "refund"),
        "myntra_exchange_7": (7, "replacement_only"),
        "myntra_return_14": (14, "refund"),
        "myntra_exchange_14": (14, "replacement_only"),
        "myntra_return_30": (30, "refund"),
    }
    amazon_nr = [r for r in tagged if r["product_policy_tag"] == "amazon_non_returnable"][0]
    assert amazon_nr["return_type"] == "none" and amazon_nr["return_days"] is None
    croma_tag = [r for r in tagged if r["product_policy_tag"] == "croma_brand_replacement_7"][0]
    assert croma_tag["return_days"] == 7 and croma_tag["return_type"] == "replacement_only"
    flipkart_nr = [r for r in tagged if r["product_policy_tag"] == "flipkart_no_returns"][0]
    assert flipkart_nr["return_type"] == "none" and flipkart_nr["return_days"] is None
    assert {r["merchant"] for r in generic} == {
        "paiinternational",
        "reliancedigital",
        "bajajelectronics",
        "dmart_ready",
        "vijaysales",
        "croma",
        "nykaa",
    }
    assert all(r["precedence"] == 95 for r in generic)
    croma_generic = [r for r in generic if r["merchant"] == "croma"][0]
    assert croma_generic["return_days"] == 2 and croma_generic["return_type"] == "replacement_only" and croma_generic["start_anchor"] == "delivery_date"
    vijay = [r for r in rows if r["merchant"] == "vijaysales"][0]
    assert vijay["return_type"] == "none" and vijay["return_days"] is None
    dmart = [r for r in rows if r["merchant"] == "dmart_ready"][0]
    assert dmart["start_anchor"] == "invoice_date" and dmart["return_days"] == 7
    assert all(r["snapshot_sha256"] for r in rows)
    # no warranty durations are asserted by these return-policy pages
    assert all(r["warranty_months"] is None for r in rows)
    s.close()


def test_amazon_product_policy_tags_resolve_deterministically(vstore):
    order, li = add_order(vstore, tag="amazon_replacement_7")
    res = compute_deadlines_for_order(vstore, order["id"], as_of="2027-01-10")
    assert len(res["deadlines"]) == 1  # return-only verified rule: no invented warranty deadline
    ret = res["deadlines"][0]
    assert ret["kind"] == "RETURN" and ret["due_date"] == "2027-01-14" and ret["status"] == "RESOLVED"
    assert ret["policy_version_id"] == "amazon_in:tag_amazon_replacement_7@v1"  # 2027-01-07 + 7 days
    trace = json.loads(ret["rule_trace"])
    assert trace["facts"]["product_policy_tag"] == "amazon_replacement_7"
    assert "7/ 10 days" in trace["citation"]
    assert trace["snapshot_sha256"] and trace["source_url"].startswith("https://www.amazon.in/")

    order2, _ = add_order(vstore, tag="amazon_returnable_30", ref="VP-2")
    compute_deadlines_for_order(vstore, order2["id"], as_of="2027-01-10")
    d2 = vstore.current_deadlines(order_id=order2["id"])[0]
    assert d2["due_date"] == "2027-02-06" and d2["policy_version_id"] == "amazon_in:tag_amazon_returnable_30@v1"
    trace2 = json.loads(d2["rule_trace"])
    assert trace2["facts"]["product_policy_tag"] == "amazon_returnable_30"
    assert "10/ 30 days" in trace2["citation"]


def test_missing_product_policy_tag_abstains(vstore):
    order, li = add_order(vstore, tag=None, ref="VP-NOTAG")
    res = compute_deadlines_for_order(vstore, order["id"], as_of="2027-01-10")
    assert res["deadlines"] == [] and any(i["reason"] == "no_policy" for i in res["issues"])
    reviews = [r for r in vstore.open_reviews("deadline") if r["reason"] == "no_policy" and r["entity_id"] == li["id"]]
    assert len(reviews) == 1
    facts = {
        "merchant": "amazon_in",
        "category": "audio_headphones",
        "seller_type": "marketplace",
        "channel": "online",
        "region": "IN",
        "promo_tag": None,
        "product_policy_tag": None,
        "pin_date": "2027-01-05",
    }
    r = resolve_policy(vstore, facts, as_of="2027-01-10")
    assert r["status"] == STATUS_UNRESOLVED and r["reason"] == "no_policy"
    # an unrelated/unknown tag also has no matching policy (no guessing nearest tag)
    r2 = resolve_policy(vstore, {**facts, "product_policy_tag": "amazon_returnable_15"}, as_of="2027-01-10")
    assert r2["status"] == STATUS_UNRESOLVED


def test_flipkart_product_policy_tags(vstore):
    order, _ = add_order(vstore, merchant="flipkart", tag="flipkart_replacement_7", ref="VP-FK1")
    compute_deadlines_for_order(vstore, order["id"], as_of="2027-01-10")
    d = vstore.current_deadlines(order_id=order["id"])[0]
    assert d["due_date"] == "2027-01-14" and d["policy_version_id"] == "flipkart:tag_flipkart_replacement_7@v1"
    order2, _ = add_order(vstore, merchant="flipkart", tag="flipkart_refund_2", ref="VP-FK2")
    compute_deadlines_for_order(vstore, order2["id"], as_of="2027-01-10")
    d2 = vstore.current_deadlines(order_id=order2["id"])[0]
    assert d2["due_date"] == "2027-01-09" and "tag_flipkart_refund_2" in d2["policy_version_id"]
    assert "2 Days Refund Only" in json.loads(d2["rule_trace"])["citation"]
    order3, _ = add_order(vstore, merchant="flipkart", tag="flipkart_service_centre_7", ref="VP-FK3")
    compute_deadlines_for_order(vstore, order3["id"], as_of="2027-01-10")
    d3 = vstore.current_deadlines(order_id=order3["id"])[0]
    assert "Service Center Replacement/Repair only" in json.loads(d3["rule_trace"])["citation"]


def test_bigbasket_and_blinkit_product_policy_tags(vstore):
    order, _ = add_order(vstore, merchant="bigbasket", tag="bigbasket_appliance_7d", ref="VP-BB1", name="LG 55 inch 4K Smart TV", category="appliances")
    compute_deadlines_for_order(vstore, order["id"], as_of="2027-01-10")
    d = vstore.current_deadlines(order_id=order["id"])[0]
    assert d["due_date"] == "2027-01-14" and d["policy_version_id"] == "bigbasket:tag_bigbasket_appliance_7d@v1"
    tr = json.loads(d["rule_trace"])
    assert "within 7 days of delivery" in tr["citation"] and tr["source_url"] == "https://www.bigbasket.com/faq/"

    order2, _ = add_order(vstore, merchant="blinkit", tag="blinkit_general_1d", ref="VP-BLK1", name="USB-C Cable", category="electronics_accessories")
    compute_deadlines_for_order(vstore, order2["id"], as_of="2027-01-10")
    d2 = vstore.current_deadlines(order_id=order2["id"])[0]
    assert d2["due_date"] == "2027-01-08" and d2["policy_version_id"] == "blinkit:tag_blinkit_general_1d@v1"
    assert "General Merchandise" in json.loads(d2["rule_trace"])["citation"]

    order3, _ = add_order(vstore, merchant="blinkit", tag="blinkit_consumable_3d", ref="VP-BLK2", name="Milk 1L", category="grocery")
    compute_deadlines_for_order(vstore, order3["id"], as_of="2027-01-10")
    d3 = vstore.current_deadlines(order_id=order3["id"])[0]
    assert d3["due_date"] == "2027-01-10" and "72 hours" in json.loads(d3["rule_trace"])["citation"]
    # Myntra / JioMart / unknown merchants remain uncovered in the verified pack → abstain (no guessing)
    order4, li4 = add_order(vstore, merchant="myntra", tag=None, ref="VP-MYN-NOTAG", name="Levis Men's Slim Fit Jeans", category="apparel")
    res4 = compute_deadlines_for_order(vstore, order4["id"], as_of="2027-01-10")
    assert res4["deadlines"] == [] and any(i["reason"] == "no_policy" for i in res4["issues"])
    assert any(r["reason"] == "no_policy" and r["entity_id"] == li4["id"] for r in vstore.open_reviews("deadline"))


def test_pai_international_merchant_wide_verified_rule(vstore):
    """Pai International (Telugu-states electronics chain): 4-day damaged/DOA return window, no tag needed."""
    order, li = add_order(
        vstore,
        merchant="paiinternational",
        tag=None,
        ref="VP-PAI1",
        name="Samsung 55 inch 4K Smart TV",
        category="television",
    )
    res = compute_deadlines_for_order(vstore, order["id"], as_of="2027-01-10")
    assert len(res["deadlines"]) == 1 and res["issues"] == []
    d = res["deadlines"][0]
    assert d["kind"] == "RETURN" and d["due_date"] == "2027-01-11"  # delivered Jan 7 + 4 days
    assert d["status"] == "RESOLVED"
    assert d["policy_version_id"] == "paiinternational:general_damaged_doa_4d@v1"
    trace = json.loads(d["rule_trace"])
    assert "within 4 days of delivery" in trace["citation"]
    assert "demo or installation" in trace["citation"]
    assert trace["source_url"] == "https://www.paiinternational.in/return-policy"
    assert trace["snapshot_sha256"] and trace["facts"]["product_policy_tag"] is None
    # Resolver matches the merchant-wide rule without any product_policy_tag fact.
    facts = {
        "merchant": "paiinternational",
        "category": "television",
        "seller_type": "marketplace",
        "channel": "online",
        "region": "IN",
        "promo_tag": None,
        "product_policy_tag": None,
        "pin_date": "2027-01-05",
    }
    r = resolve_policy(vstore, facts, as_of="2027-01-10")
    assert r["status"] == STATUS_RESOLVED and r["reason"] == "exact_match"
    assert r["version"]["id"] == "paiinternational:general_damaged_doa_4d@v1"
    # A product-page-driven merchant without a product_policy_tag still abstains (no tag guessing).
    r2 = resolve_policy(vstore, {**facts, "merchant": "myntra"}, as_of="2027-01-10")
    assert r2["status"] == STATUS_UNRESOLVED and r2["reason"] == "no_policy"


def test_reliance_digital_and_bajaj_electronics_merchant_wide_rules(vstore):
    """Telugu-states electronics chains: 5-day Reliance Digital / 7-day Bajaj Electronics windows, no tag needed."""
    # Reliance Digital: delivered Jan 7 + 5 days = Jan 12.
    order, _ = add_order(vstore, merchant="reliancedigital", tag=None, ref="VP-RD1", name="LG 55 inch TV", category="television")
    res = compute_deadlines_for_order(vstore, order["id"], as_of="2027-01-10")
    assert len(res["deadlines"]) == 1 and res["issues"] == []
    d = res["deadlines"][0]
    assert d["kind"] == "RETURN" and d["due_date"] == "2027-01-12" and d["status"] == "RESOLVED"
    assert d["policy_version_id"] == "reliancedigital:general_return_5d@v1"
    tr = json.loads(d["rule_trace"])
    assert "within 5 (five) days from date of delivery" in tr["citation"]
    assert tr["source_url"] == "https://www.reliancedigital.in/c/cancellation-and-return-policy"
    assert tr["snapshot_sha256"] and tr["facts"]["product_policy_tag"] is None

    # Bajaj Electronics: delivered Jan 7 + 7 days = Jan 14.
    order2, _ = add_order(vstore, merchant="bajajelectronics", tag=None, ref="VP-BE1", name="Samsung 1.5 Ton Split AC", category="appliances")
    res2 = compute_deadlines_for_order(vstore, order2["id"], as_of="2027-01-10")
    assert len(res2["deadlines"]) == 1 and res2["issues"] == []
    d2 = res2["deadlines"][0]
    assert d2["kind"] == "RETURN" and d2["due_date"] == "2027-01-14" and d2["status"] == "RESOLVED"
    assert d2["policy_version_id"] == "bajajelectronics:general_replacement_7d@v1"
    tr2 = json.loads(d2["rule_trace"])
    assert "seven (07) days from the date of delivery" in tr2["citation"]
    assert tr2["source_url"] == "https://www.bajajelectronics.com/privacy-policy"
    assert tr2["snapshot_sha256"] and tr2["facts"]["product_policy_tag"] is None

    # Both resolve without a product_policy_tag fact (wildcard merchant-wide rules).
    facts = {
        "merchant": "reliancedigital",
        "category": "television",
        "seller_type": "marketplace",
        "channel": "online",
        "region": "IN",
        "promo_tag": None,
        "product_policy_tag": None,
        "pin_date": "2027-01-05",
    }
    assert resolve_policy(vstore, facts, as_of="2027-01-10")["status"] == STATUS_RESOLVED
    assert resolve_policy(vstore, {**facts, "merchant": "bajajelectronics"}, as_of="2027-01-10")["status"] == STATUS_RESOLVED


def test_croma_damaged_product_48h_replacement_rule(vstore):
    """Croma: explicit damaged-on-delivery clause — replacement request within 48h of order delivery."""
    order, _ = add_order(
        vstore,
        merchant="croma",
        tag=None,
        ref="VP-CROMA1",
        name="LG 55 inch 4K Smart TV",
        category="television",
    )
    res = compute_deadlines_for_order(vstore, order["id"], as_of="2027-01-10")
    assert len(res["deadlines"]) == 1 and res["issues"] == []
    d = res["deadlines"][0]
    # Untagged Croma items fall back conservatively to the 48h damaged rule but are
    # flagged NEEDS_CONFIRMATION because a more specific product-page tag rule exists.
    assert d["kind"] == "RETURN" and d["due_date"] == "2027-01-09" and d["status"] == "NEEDS_CONFIRMATION"  # Jan 7 + 2 days
    assert d["policy_version_id"] == "croma:general_damaged_replacement_2d@v1"
    tr = json.loads(d["rule_trace"])
    assert "within 48 hours of order delivery" in tr["citation"]
    assert tr["source_url"] == "https://www.croma.com/cancellation-and-return"
    assert tr["snapshot_sha256"] and tr["facts"]["product_policy_tag"] is None
    assert "product_policy_tag_unknown" in tr["uncertainties"]
    # The 7-day defective/wrong window is NOT encoded (page lacks a start event) — the rule
    # is explicitly the conservative damaged-product window; verify with Croma support.
    assert "7-day" not in tr["citation"] and "defective" not in tr["citation"]

    # With the product-page tag, the 7-day replacement rule wins over the 48h wildcard.
    order2, _ = add_order(
        vstore,
        merchant="croma",
        tag="croma_brand_replacement_7",
        ref="VP-CROMA2",
        name="realme Pad Wi-Fi + 4G Android Tablet",
        category="tablets",
    )
    res2 = compute_deadlines_for_order(vstore, order2["id"], as_of="2027-01-10")
    d2 = res2["deadlines"][0]
    assert d2["due_date"] == "2027-01-14" and d2["status"] == "RESOLVED"  # Jan 7 + 7 days
    assert d2["policy_version_id"] == "croma:tag_croma_brand_replacement_7@v1"
    tr2 = json.loads(d2["rule_trace"])
    assert tr2["citation"] == "7 Days Brand Replacement" and "realme-pad" in tr2["source_url"]
    assert tr2["facts"]["product_policy_tag"] == "croma_brand_replacement_7"


def test_amazon_non_returnable_tag_resolves_non_returnable(vstore):
    from cover.reminders import schedule_reminders
    from cover.web import render_dashboard

    order, li = add_order(
        vstore,
        tag="amazon_non_returnable",
        ref="VP-AMZ-NR",
        name="Digital Gift Card / Non-returnable item",
        category="gift_card",
    )
    res = compute_deadlines_for_order(vstore, order["id"], as_of="2027-01-10")
    assert len(res["deadlines"]) == 1 and res["issues"] == []
    d = res["deadlines"][0]
    assert d["kind"] == "RETURN" and d["due_date"] is None and d["status"] == "NON_RETURNABLE"
    assert d["policy_version_id"] == "amazon_in:tag_amazon_non_returnable@v1"
    tr = json.loads(d["rule_trace"])
    assert "non-returnable" in tr["citation"] and "product detail page" in tr["citation"]
    assert not [r for r in vstore.open_reviews("deadline") if r["entity_id"] == li["id"]]
    rem = schedule_reminders(vstore, now="2027-01-10T00:00:00", include_past=True)
    assert not [r for r in rem if r["line_item_id"] == li["id"]]
    assert "NON_RETURNABLE" in render_dashboard(vstore, as_of="2027-01-10")


def test_flipkart_no_returns_tag_resolves_non_returnable(vstore):
    from cover.reminders import schedule_reminders

    order, li = add_order(
        vstore,
        merchant="flipkart",
        tag="flipkart_no_returns",
        ref="VP-FK-NR",
        name="XYXX Men Underwear Brief",
        category="apparel",
    )
    res = compute_deadlines_for_order(vstore, order["id"], as_of="2027-01-10")
    assert len(res["deadlines"]) == 1 and res["issues"] == []
    d = res["deadlines"][0]
    assert d["kind"] == "RETURN" and d["due_date"] is None and d["status"] == "NON_RETURNABLE"
    assert d["policy_version_id"] == "flipkart:tag_flipkart_no_returns@v1"
    tr = json.loads(d["rule_trace"])
    assert tr["citation"] == "No returns" and "xyxx" in tr["source_url"]
    assert not [r for r in vstore.open_reviews("deadline") if r["entity_id"] == li["id"]]
    rem = schedule_reminders(vstore, now="2027-01-10T00:00:00", include_past=True)
    assert not [r for r in rem if r["line_item_id"] == li["id"]]


def test_nykaa_merchant_wide_return_15d(vstore):
    order, _ = add_order(
        vstore,
        merchant="nykaa",
        tag=None,
        ref="VP-NYKAA-1",
        name="Nykaa Beauty Product",
        category="beauty",
    )
    res = compute_deadlines_for_order(vstore, order["id"], as_of="2027-01-10")
    assert len(res["deadlines"]) == 1 and res["issues"] == []
    d = res["deadlines"][0]
    assert d["due_date"] == "2027-01-22" and d["status"] == "RESOLVED"  # Jan 7 + 15 days
    assert d["policy_version_id"] == "nykaa:general_return_15d@v1"
    tr = json.loads(d["rule_trace"])
    assert "within 15 days of its delivery" in tr["citation"]
    assert tr["source_url"] == "https://www.nykaa.com/cancellation-policy"


def test_dmart_ready_invoice_date_anchor_and_vijaysales_non_returnable(vstore):
    from cover.reminders import schedule_reminders
    from cover.web import render_dashboard, render_deadline, render_policies

    # DMart Ready: delivered Jan 7, invoice Jan 6 + 7 days = Jan 13.
    out = add_purchase_from_dict(
        vstore,
        {
            "merchant": "dmart_ready",
            "order_ref": "VP-DM1",
            "ordered_at": "2027-01-05",
            "invoice_date": "2027-01-06",
            "delivered_at": "2027-01-07",
            "items": [{"name": "Mixer Grinder", "category": "appliances", "seller_type": "marketplace", "price": 2500}],
        },
    )
    res = compute_deadlines_for_order(vstore, out["order"]["id"], as_of="2027-01-10")
    assert len(res["deadlines"]) == 1 and res["issues"] == []
    d = res["deadlines"][0]
    assert d["kind"] == "RETURN" and d["due_date"] == "2027-01-13" and d["status"] == "RESOLVED"
    assert d["policy_version_id"] == "dmart_ready:general_return_7d_invoice@v1"
    tr = json.loads(d["rule_trace"])
    assert "within 7 days from the date of the invoice" in tr["citation"]
    assert tr["anchor"]["source"] == "invoice_date" and tr["snapshot_sha256"]

    # Without an invoice date, the invoice-date anchor falls back to order date conservatively (flagged).
    out2 = add_purchase_from_dict(
        vstore,
        {
            "merchant": "dmart_ready",
            "order_ref": "VP-DM2",
            "ordered_at": "2027-01-05",
            "delivered_at": "2027-01-07",
            "items": [{"name": "Storage Box", "category": "home", "seller_type": "marketplace", "price": 500}],
        },
    )
    res2 = compute_deadlines_for_order(vstore, out2["order"]["id"], as_of="2027-01-10")
    d2 = res2["deadlines"][0]
    assert d2["due_date"] == "2027-01-12" and d2["status"] == "NEEDS_CONFIRMATION"
    assert "Invoice date unknown" in json.loads(d2["rule_trace"])["anchor"]["notes"][0]
    assert "invoice_date_missing_estimated" in [r["reason"] for r in vstore.open_reviews("deadline")]

    # Vijay Sales: explicit non-returnable -> versioned outcome, no due date, no reminders, no review.
    out3 = add_purchase_from_dict(
        vstore,
        {
            "merchant": "vijaysales",
            "order_ref": "VP-VS1",
            "ordered_at": "2027-01-05",
            "delivered_at": "2027-01-07",
            "items": [{"name": "LG 55 inch TV", "category": "television", "seller_type": "marketplace", "price": 50000}],
        },
    )
    res3 = compute_deadlines_for_order(vstore, out3["order"]["id"], as_of="2027-01-10")
    assert len(res3["deadlines"]) == 1 and res3["issues"] == []
    d3 = res3["deadlines"][0]
    li3 = out3["line_items"][0]
    assert d3["kind"] == "RETURN" and d3["due_date"] is None and d3["status"] == "NON_RETURNABLE"
    assert d3["policy_version_id"] == "vijaysales:general_non_returnable@v1"
    tr3 = json.loads(d3["rule_trace"])
    assert "will not entertain any returns or refund requests" in tr3["citation"]
    assert tr3["source_url"] == "https://www.vijaysales.com/faqs" and tr3["snapshot_sha256"]
    assert not [r for r in vstore.open_reviews("deadline") if r["entity_id"] == li3["id"]]
    # No reminder is ever scheduled for a deadline with no due date.
    rem = schedule_reminders(vstore, now="2027-01-10T00:00:00", include_past=True)
    assert not [r for r in rem if r["line_item_id"] == li3["id"]]

    # UI renders the explicit non-returnable outcome distinctly from unresolved/no_policy.
    dash = render_dashboard(vstore, as_of="2027-01-10")
    assert "NON_RETURNABLE" in dash and "No return window" in dash
    detail = render_deadline(vstore, d3["id"], as_of="2027-01-10")
    assert "Not returnable" in detail and "Policy note:" in detail and "unresolved" not in detail
    pol = render_policies(vstore, as_of="2027-01-10")
    assert "No returns (non-returnable)" in pol


def test_myntra_product_page_descriptor_tags(vstore):
    """Myntra product-page descriptors: 7-day returns/exchanges and 14-day exchange-only."""
    order, _ = add_order(
        vstore,
        merchant="myntra",
        tag="myntra_return_7",
        ref="VP-MYN-R7",
        name="Sangria Embellished Saree",
        category="apparel",
    )
    res = compute_deadlines_for_order(vstore, order["id"], as_of="2027-01-10")
    assert len(res["deadlines"]) == 1 and res["issues"] == []
    d = res["deadlines"][0]
    assert d["kind"] == "RETURN" and d["due_date"] == "2027-01-14" and d["status"] == "RESOLVED"
    assert d["policy_version_id"] == "myntra:tag_myntra_return_7@v1"
    tr = json.loads(d["rule_trace"])
    assert tr["citation"] == "Easy 7 days returns and exchanges"
    assert tr["facts"]["product_policy_tag"] == "myntra_return_7"
    assert tr["source_url"].startswith("https://www.myntra.com/sarees/") and tr["snapshot_sha256"]

    order2, _ = add_order(
        vstore,
        merchant="myntra",
        tag="myntra_exchange_14",
        ref="VP-MYN-E14",
        name="Laneige Lip Sleeping Mask",
        category="beauty",
    )
    res2 = compute_deadlines_for_order(vstore, order2["id"], as_of="2027-01-10")
    d2 = res2["deadlines"][0]
    assert d2["due_date"] == "2027-01-21" and d2["status"] == "RESOLVED"  # Jan 7 + 14 days
    assert d2["policy_version_id"] == "myntra:tag_myntra_exchange_14@v1"
    tr2 = json.loads(d2["rule_trace"])
    assert tr2["citation"] == "Easy 14 days exchanges" and "beauty" in tr2["facts"]["category"]

    # Newly observed descriptors: 14-day returns/exchanges (bedsheet) and 7-day exchange-only (makeup).
    order3, _ = add_order(vstore, merchant="myntra", tag="myntra_return_14", ref="VP-MYN-R14", name="Stoa Paris Bedsheet", category="home")
    res3 = compute_deadlines_for_order(vstore, order3["id"], as_of="2027-01-10")
    d3 = res3["deadlines"][0]
    assert d3["due_date"] == "2027-01-21" and d3["status"] == "RESOLVED"
    assert d3["policy_version_id"] == "myntra:tag_myntra_return_14@v1"
    tr3 = json.loads(d3["rule_trace"])
    assert tr3["citation"] == "Easy 14 days returns and exchanges" and "bedsheet" in tr3["source_url"]

    order4, _ = add_order(vstore, merchant="myntra", tag="myntra_exchange_7", ref="VP-MYN-E7", name="Maybelline Lipstick", category="beauty")
    res4 = compute_deadlines_for_order(vstore, order4["id"], as_of="2027-01-10")
    d4 = res4["deadlines"][0]
    assert d4["due_date"] == "2027-01-14" and d4["status"] == "RESOLVED"
    assert d4["policy_version_id"] == "myntra:tag_myntra_exchange_7@v1"
    tr4 = json.loads(d4["rule_trace"])
    assert tr4["citation"] == "Easy 7 days exchanges" and "lipstick" in tr4["source_url"]

    # Observed 30-day descriptor (watch straps).
    order5, _ = add_order(vstore, merchant="myntra", tag="myntra_return_30", ref="VP-MYN-R30", name="WAMD Butterfly Watch Straps", category="accessories")
    res5 = compute_deadlines_for_order(vstore, order5["id"], as_of="2027-01-10")
    d5 = res5["deadlines"][0]
    assert d5["due_date"] == "2027-02-06" and d5["status"] == "RESOLVED"  # Jan 7 + 30 days
    assert d5["policy_version_id"] == "myntra:tag_myntra_return_30@v1"
    tr5 = json.loads(d5["rule_trace"])
    assert tr5["citation"] == "Easy 30 days returns and exchanges" and "watch-straps" in tr5["source_url"]

    # Unverified Myntra descriptor (e.g. 15-day wording not observed) or missing tag still abstains.
    order6, _ = add_order(vstore, merchant="myntra", tag="myntra_return_15", ref="VP-MYN-UNK", name="Kurti", category="apparel")
    res6 = compute_deadlines_for_order(vstore, order6["id"], as_of="2027-01-10")
    assert res6["deadlines"] == [] and any(i["reason"] == "no_policy" for i in res6["issues"])


def test_verified_tag_outranks_synthetic_demo_rules(store):
    """When both packs are loaded, a verified product-page tag rule (precedence 95) beats the demo category rule."""
    rows = import_policy_pack(store, str(VERIFIED))
    assert len(rows) == 34
    order, _ = add_order(store, tag="amazon_returnable_30", ref="VP-MIX")
    compute_deadlines_for_order(store, order["id"], as_of="2027-01-10")
    d = store.current_deadlines(order_id=order["id"])[0]
    assert d["policy_version_id"] == "amazon_in:tag_amazon_returnable_30@v1"
    assert d["due_date"] == "2027-02-06"  # 30 days, not the demo's 7 days
    # without a tag, the demo pack still resolves (explicitly synthetic) — verified pack alone abstains
    order2, _ = add_order(store, tag=None, ref="VP-MIX-NOTAG")
    compute_deadlines_for_order(store, order2["id"], as_of="2027-01-10")
    d2 = store.current_deadlines(order_id=order2["id"])[0]
    assert d2["policy_version_id"] == "amazon_in:audio_headphones@v2" and d2["due_date"] == "2027-01-17"


def test_set_policy_tag_creates_then_supersedes_deadlines(vstore):
    order, li = add_order(vstore, tag=None, ref="VP-SET")
    compute_deadlines_for_order(vstore, order["id"], as_of="2027-01-10")
    assert vstore.current_deadlines(order_id=order["id"]) == []
    res = set_policy_tag(vstore, li["id"], "amazon_exchange_10", as_of="2027-01-10", actor="tester")
    assert res["line_item"]["product_policy_tag"] == "amazon_exchange_10"
    cur = {d["kind"]: d for d in vstore.current_deadlines(line_item_id=li["id"])}
    assert cur["RETURN"]["due_date"] == "2027-01-17"  # Jan 7 + 10 days
    assert cur["RETURN"]["policy_version_id"] == "amazon_in:tag_amazon_exchange_10@v1"
    assert not [r for r in vstore.open_reviews("deadline") if r["entity_id"] == li["id"] and r["reason"] == "no_policy"]
    first_id = cur["RETURN"]["id"]
    vstore.execute(
        "INSERT INTO reminders(id, deadline_version_id, line_item_id, kind, reminder_type, channel, due_at, state, attempts, idempotency_key, created_at) "
        "VALUES ('rem_old', ?, ?, 'RETURN', 'T-3', 'email', '2027-01-14T09:00:00', 'pending', 0, 'k-old', '2027-01-10T00:00:00')",
        (first_id, li["id"]),
    )
    res2 = set_policy_tag(vstore, li["id"], "amazon_returnable_30", as_of="2027-01-10", actor="tester")
    cur2 = {d["kind"]: d for d in vstore.current_deadlines(line_item_id=li["id"])}
    assert cur2["RETURN"]["due_date"] == "2027-02-06" and cur2["RETURN"]["version_seq"] == 2
    assert cur2["RETURN"]["supersedes_id"] == first_id
    old = vstore.get_deadline(first_id)
    assert old["due_date"] == "2027-01-17" and old["policy_version_id"] == "amazon_in:tag_amazon_exchange_10@v1"
    assert vstore.one("SELECT state FROM reminders WHERE id='rem_old'")["state"] == "cancelled"
    actions = [a["action"] for a in vstore.audit_list(entity_id=li["id"])]
    assert "line_item.policy_tag.set" in actions and "deadline.recomputed" in actions
    with pytest.raises(ValueError):
        set_policy_tag(vstore, "li_missing", "amazon_replacement_7", as_of="2027-01-10")
    with pytest.raises(ValueError):
        set_policy_tag(vstore, li["id"], "   ", as_of="2027-01-10")


def test_verified_pack_cli_workflow(tmp_path):
    db = tmp_path / "verified.db"
    runner = CliRunner()
    r = runner.invoke(cli, ["--db", str(db), "init", "--pack", str(VERIFIED)], catch_exceptions=False)
    assert r.exit_code == 0 and "Imported 34 policy versions" in r.output
    payload = {
        "merchant": "amazon_in",
        "order_ref": "VP-CLI-1",
        "ordered_at": "2027-01-05",
        "delivered_at": "2027-01-07",
        "items": [
            {
                "name": "Sony WH-1000XM5 Wireless Headphones",
                "category": "audio_headphones",
                "seller_type": "marketplace",
                "price": 24990,
                "sku": "B09XS7JWHH",
                "product_policy_tag": "amazon_replacement_7",
            }
        ],
    }
    pf = tmp_path / "p1.json"
    pf.write_text(json.dumps(payload), encoding="utf-8")
    r = runner.invoke(cli, ["--db", str(db), "purchase", "add", "--json", str(pf), "--as-of", "2027-01-10"], catch_exceptions=False)
    assert r.exit_code == 0, r.output
    assert "2027-01-14" in r.output and "amazon_in:tag_amazon_replacement_7@v1" in r.output

    payload2 = {**payload, "order_ref": "VP-CLI-2", "items": [{k: v for k, v in payload["items"][0].items() if k != "product_policy_tag"}]}
    pf2 = tmp_path / "p2.json"
    pf2.write_text(json.dumps(payload2), encoding="utf-8")
    r = runner.invoke(cli, ["--db", str(db), "purchase", "add", "--json", str(pf2), "--as-of", "2027-01-10"], catch_exceptions=False)
    assert r.exit_code == 0 and "FLAGGED: no_policy" in r.output
    s = Store(str(db))
    li2 = s.scalar("SELECT id FROM line_items WHERE order_id=(SELECT id FROM orders WHERE order_ref='VP-CLI-2')")
    s.close()
    r = runner.invoke(
        cli,
        ["--db", str(db), "product", "set-policy-tag", "--line-item", li2, "--tag", "amazon_exchange_10", "--as-of", "2027-01-10"],
        catch_exceptions=False,
    )
    assert r.exit_code == 0, r.output
    assert "policy tag: amazon_exchange_10" in r.output and "2027-01-17" in r.output and "tag_amazon_exchange_10@v1" in r.output
    # tag chooser lists usable product-page tags from the loaded verified pack
    r = runner.invoke(cli, ["--db", str(db), "tags", "--merchant", "blinkit"], catch_exceptions=False)
    assert r.exit_code == 0 and "blinkit_general_1d" in r.output and "24 hours" in r.output
    r = runner.invoke(cli, ["--db", str(db), "tags", "--json"], catch_exceptions=False)
    assert r.exit_code == 0 and len(json.loads(r.output)) == 27
    r = runner.invoke(cli, ["--db", str(db), "tags", "--merchant", "myntra"], catch_exceptions=False)
    assert r.exit_code == 0
    for tag in ("myntra_return_7", "myntra_exchange_7", "myntra_return_14", "myntra_exchange_14", "myntra_return_30"):
        assert tag in r.output
    r = runner.invoke(cli, ["--db", str(db), "tags", "--merchant", "croma"], catch_exceptions=False)
    assert r.exit_code == 0 and "croma_brand_replacement_7" in r.output
