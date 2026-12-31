"""Schema v6 seller/fulfilment dimension: resolution, uncertainty, parser, CLI."""
from __future__ import annotations

import json

import pytest
from click.testing import CliRunner

from cover.cli import cli
from cover.deadlines import compute_deadlines_for_order
from cover.ingestion.parsers import extract_invoice
from cover.orders import add_purchase_from_dict, set_fulfilment
from cover.policies import (
    STATUS_NEEDS_CONFIRMATION,
    STATUS_RESOLVED,
    STATUS_UNRESOLVED,
    import_policy_pack,
    insert_policy_version,
    resolve_policy,
)
from cover.store import Store

from conftest import FIXTURES


def _rule(store, key, *, fulfilment="*", days=10, precedence=50, merchant="shopx"):
    return insert_policy_version(
        store,
        {
            "policy_key": key,
            "version": 1,
            "merchant": merchant,
            "fulfilment": fulfilment,
            "precedence": precedence,
            "return_days": days,
            "return_type": "refund",
            "start_anchor": "delivery_date",
            "effective_from": "2027-01-01",
            "source_url": "https://example.test/policy",
            "citation": "Test clause for fulfilment dimension resolution.",
            "verified_on": "2027-01-01",
            "ttl_days": 365,
        },
    )


def _facts(fulfilment="seller_fulfilled"):
    return {
        "merchant": "shopx",
        "category": "home",
        "seller_type": "marketplace",
        "fulfilment": fulfilment,
        "channel": "online",
        "region": "IN",
        "promo_tag": None,
        "product_policy_tag": None,
        "pin_date": "2027-01-05",
    }


def test_schema_v6_and_fulfilment_resolution():
    s = Store(":memory:")
    assert s.schema_version() == 6
    cols = {r["name"] for r in s.all("PRAGMA table_info(line_items)")}
    assert "fulfilment" in cols
    pcols = {r["name"] for r in s.all("PRAGMA table_info(policy_versions)")}
    assert "fulfilment" in pcols
    _rule(s, "shopx:general", fulfilment="*", days=10, precedence=50)
    _rule(s, "shopx:seller_fulfilled", fulfilment="seller_fulfilled", days=5, precedence=80)

    # Exact fulfilment rule outranks the wildcard.
    r = resolve_policy(s, _facts("seller_fulfilled"), as_of="2027-01-10")
    assert r["status"] == STATUS_RESOLVED and r["version"]["id"] == "shopx:seller_fulfilled@v1"
    assert r["trace"]["top_specificity"]["fulfilment_exact"] == 1
    # Different known fulfilment → wildcard rule applies with no uncertainty.
    r2 = resolve_policy(s, _facts("amazon_fulfilled"), as_of="2027-01-10")
    assert r2["status"] == STATUS_RESOLVED and r2["version"]["id"] == "shopx:general@v1"
    # Missing fulfilment fact + more specific rule exists → conservative general rule but flagged.
    r3 = resolve_policy(s, _facts(None), as_of="2027-01-10")
    assert r3["status"] == STATUS_NEEDS_CONFIRMATION and r3["version"]["id"] == "shopx:general@v1"
    assert "fulfilment_unknown" in r3["uncertainties"]
    # Unknown merchant still abstains.
    r4 = resolve_policy(s, {**_facts(), "merchant": "nope"}, as_of="2027-01-10")
    assert r4["status"] == STATUS_UNRESOLVED and r4["reason"] == "no_policy"
    s.close()


def test_purchase_json_and_set_fulfilment_recompute():
    s = Store(":memory:")
    _rule(s, "shopx:general", fulfilment="*", days=10, precedence=50)
    _rule(s, "shopx:seller_fulfilled", fulfilment="seller_fulfilled", days=5, precedence=80)
    out = add_purchase_from_dict(
        s,
        {
            "merchant": "shopx",
            "order_ref": "FUL-1",
            "ordered_at": "2027-01-05",
            "delivered_at": "2027-01-07",
            "items": [{"name": "Widget", "category": "home", "seller_type": "marketplace", "price": 100, "fulfilment": "seller_fulfilled"}],
        },
    )
    li = out["line_items"][0]
    assert li["fulfilment"] == "seller_fulfilled"
    # Purchase JSON normalises free-form labels ("Amazon Fulfilled") like set_fulfilment.
    out_norm = add_purchase_from_dict(
        s,
        {
            "merchant": "shopx",
            "order_ref": "FUL-2",
            "ordered_at": "2027-01-05",
            "delivered_at": "2027-01-07",
            "items": [{"name": "Widget 2", "category": "home", "seller_type": "marketplace", "price": 100, "fulfilment": "Amazon Fulfilled"}],
        },
    )
    assert out_norm["line_items"][0]["fulfilment"] == "amazon_fulfilled"
    res = compute_deadlines_for_order(s, out["order"]["id"], as_of="2027-01-10")
    assert res["deadlines"][0]["due_date"] == "2027-01-12"  # Jan 7 + 5 days
    assert res["deadlines"][0]["policy_version_id"] == "shopx:seller_fulfilled@v1"
    old_id = res["deadlines"][0]["id"]

    # Changing the fulfilment fact appends new versions and keeps history.
    res2 = set_fulfilment(s, li["id"], "Amazon Fulfilled", as_of="2027-01-10", actor="tester")
    assert res2["line_item"]["fulfilment"] == "amazon_fulfilled"
    cur = s.current_deadlines(line_item_id=li["id"])[0]
    assert cur["due_date"] == "2027-01-17"  # Jan 7 + 10 days
    assert cur["policy_version_id"] == "shopx:general@v1"
    assert cur["supersedes_id"] == old_id and cur["version_seq"] == 2
    assert s.get_deadline(old_id)["due_date"] == "2027-01-12"
    actions = [a["action"] for a in s.audit_list(entity_id=li["id"])]
    assert "line_item.fulfilment.set" in actions and "deadline.recomputed" in actions
    with pytest.raises(ValueError):
        set_fulfilment(s, "li_missing", "seller_fulfilled")
    with pytest.raises(ValueError):
        set_fulfilment(s, li["id"], "   ")
    s.close()


def test_parser_detects_fulfilment_and_flags_conflicts():
    base = (
        "Order ID: 404-1234567-1234567\n"
        "Order Date: 2027-01-05\n"
        "Delivered on 2027-01-07\n"
        "1. USB-C Cable (SKU: UC-1) Qty: 1 Price: 499\n"
        "Order Total: 499\n"
    )
    ex = extract_invoice("Fulfilled by Amazon\n" + base, from_addr="order-update@amazon.in", subject="Invoice for your Amazon.in order")
    assert ex["fulfilment"] == "amazon_fulfilled"
    assert "Fulfilled by Amazon" in ex["evidence"]["fulfilment"]
    ex2 = extract_invoice("Seller Fulfilled\n" + base, from_addr="order-update@amazon.in", subject="Invoice for your Amazon.in order")
    assert ex2["fulfilment"] == "seller_fulfilled"
    ex3 = extract_invoice("Fulfilled by Amazon\nSeller Fulfilled\n" + base, from_addr="order-update@amazon.in", subject="Invoice for your Amazon.in order")
    assert ex3["fulfilment"] is None  # conflicting labels → unknown, never guessed
    ex4 = extract_invoice(page_text := base, from_addr="order-update@amazon.in", subject="Invoice for your Amazon.in order")
    assert ex4["fulfilment"] is None and "fulfilment" not in ex4["evidence"]
    assert "Order ID" in page_text


def test_ingestion_stores_fulfilment_and_cli_sets_it(tmp_path):
    from email.message import EmailMessage

    from cover.ingestion.pipeline import ingest_eml_bytes

    body = (
        "Order ID: 404-1234567-1234567\n"
        "Order Date: 2027-01-05\n"
        "Delivered on 2027-01-07\n"
        "Fulfilled by Amazon\n"
        "1. USB-C Cable (SKU: UC-1) Qty: 1 Price: 499\n"
        "Order Total: 499\n"
    )
    msg = EmailMessage()
    msg["From"] = "Amazon.in <order-update@amazon.in>"
    msg["To"] = "me@example.com"
    msg["Subject"] = "Invoice for your Amazon.in order #404-1234567-1234567"
    msg.set_content(body)
    s = Store(":memory:")
    r = ingest_eml_bytes(s, msg.as_bytes(), filename="inv_ful.eml", as_of="2026-12-30")
    li = s.line_items(r["order_id"])[0]
    assert li["fulfilment"] == "amazon_fulfilled"
    s.close()

    # CLI: purchase add (fulfilment absent → wildcard) then set-fulfilment → specific rule.
    db = tmp_path / "ful.db"
    s = Store(str(db))
    _rule(s, "shopx:general", fulfilment="*", days=10, precedence=50)
    _rule(s, "shopx:seller_fulfilled", fulfilment="seller_fulfilled", days=5, precedence=80)
    s.close()
    payload = {
        "merchant": "shopx",
        "order_ref": "CLI-FUL-1",
        "ordered_at": "2027-01-05",
        "delivered_at": "2027-01-07",
        "items": [{"name": "Widget", "category": "home", "seller_type": "marketplace", "price": 100}],
    }
    pf = tmp_path / "p.json"
    pf.write_text(json.dumps(payload), encoding="utf-8")
    runner = CliRunner()
    r = runner.invoke(cli, ["--db", str(db), "purchase", "add", "--json", str(pf), "--as-of", "2027-01-10"], catch_exceptions=False)
    assert r.exit_code == 0 and "2027-01-17" in r.output
    s = Store(str(db))
    li_id = s.all("SELECT id FROM line_items")[0]["id"]
    s.close()
    r = runner.invoke(
        cli,
        ["--db", str(db), "product", "set-fulfilment", "--line-item", li_id, "--fulfilment", "seller_fulfilled", "--as-of", "2027-01-10"],
        catch_exceptions=False,
    )
    assert r.exit_code == 0, r.output
    assert "fulfilment: seller_fulfilled" in r.output and "2027-01-12" in r.output and "shopx:seller_fulfilled@v1" in r.output
    # Verified pack still imports cleanly alongside custom rules (schema v6 compatibility).
    s = Store(":memory:")
    assert len(import_policy_pack(s, str(FIXTURES / "policy_pack" / "verified_public.yaml"))) == 32
    s.close()
