"""P2-17: product catalogue normalization, independent signals, remembered corrections."""
from __future__ import annotations

from email.message import EmailMessage

import pytest

from cover.catalog import (
    add_catalog_entry,
    correct_line_item_category,
    import_catalog,
    list_catalog,
    list_corrections,
    normalize_product,
)
from cover.deadlines import compute_deadlines_for_order
from cover.ingestion.pipeline import ingest_eml_bytes

from conftest import AS_OF, FIXTURES

CATALOG = FIXTURES / "catalog" / "products.yaml"


def eml_bytes(sender, subject, body):
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = "me@example.com"
    msg["Subject"] = subject
    msg.set_content(body)
    return msg.as_bytes()


def load_catalog(store):
    rows = import_catalog(store, str(CATALOG))
    assert len(rows) == 5
    return rows


def test_catalog_import_idempotent_and_validation(store):
    rows = load_catalog(store)
    assert store.scalar("SELECT COUNT(*) FROM catalog_entries") == 5
    assert import_catalog(store, str(CATALOG)) == []  # idempotent
    names = {r["name"] for r in list_catalog(store)}
    assert "Sony WH-1000XM5 Wireless Headphones" in names
    # duplicate SKU or duplicate exact name returns the existing entry
    existing = add_catalog_entry(store, "Different name", "audio_headphones", sku="b09xs7jwhh")
    assert existing["name"] == "Sony WH-1000XM5 Wireless Headphones"
    assert add_catalog_entry(store, "sony wh-1000xm5 wireless headphones", "audio_headphones")["category"] == "audio_headphones"
    assert store.scalar("SELECT COUNT(*) FROM catalog_entries") == 5
    with pytest.raises(ValueError):
        add_catalog_entry(store, "", "laptops")
    with pytest.raises(ValueError):
        add_catalog_entry(store, "Thing", "")
    added = add_catalog_entry(store, "Kindle Paperwhite 12", "e_readers", sku="KNDL-PW12", model="Paperwhite 12", aliases=["Kindle PW12"])
    assert added["id"].startswith("cat_") and added["brand"] is None


def test_normalize_strong_signals_sku_gtin_model(store):
    load_catalog(store)
    r = normalize_product("SONY wh-1000xm5 bluetooth headset", sku="b09xs7jwhh", merchant="amazon_in", store=store)
    assert r["category"] == "audio_headphones" and r["match_method"] == "sku_exact"
    assert r["product_name"] == "Sony WH-1000XM5 Wireless Headphones"
    assert r["match_confidence"] == 0.99 and r["needs_review"] is False and r["review_reasons"] == []
    assert r["signals"]["catalog"]["signal"] == "sku_exact"

    r2 = normalize_product("Sony noise cancelling headset", gtin="4548736134760", store=store)
    assert r2["match_method"] == "gtin_exact" and r2["category"] == "audio_headphones" and r2["match_confidence"] == 0.99

    r3 = normalize_product("Sony WH-1000XM5 midnight blue", store=store)
    assert r3["match_method"] == "model_exact" and r3["category"] == "audio_headphones"
    assert r3["product_name"] == "Sony WH-1000XM5 Wireless Headphones" and r3["model"] == "WH-1000XM5"
    assert r3["match_confidence"] == 0.97 and r3["needs_review"] is False


def test_normalize_fuzzy_requires_independent_signal_agreement(store):
    load_catalog(store)
    # strong fuzzy match, keyword classifier agrees (smartphone → mobile_phones) → accepted
    r = normalize_product("OnePlus Smartphone 13 5G", store=store)
    assert r["match_method"] == "name_fuzzy" and r["needs_review"] is False
    assert r["category"] == "mobile_phones" and r["product_name"] == "OnePlus 13 5G Smartphone"
    assert 0.78 <= r["match_confidence"] <= 0.95
    assert r["signals"]["catalog"]["score"] >= 0.78
    assert r["signals"]["keyword"]["category"] == "mobile_phones"

    # fuzzy match where the keyword classifier says "laptop" but catalogue says audio → flagged, not silently picked
    add_catalog_entry(store, "Zeta Travel Speaker Mini", "audio_headphones", sku="ZETA-SPK", aliases=["Zeta Travel Speaker"])
    d = normalize_product("Zeta Travel Laptop Speaker Mini", sku="ZETA-SPK-NEW", store=store)
    # sku doesn't match; model matches nothing; fuzzy + keyword disagreement
    assert d["match_method"] == "signal_disagreement"
    assert d["category"] == "audio_headphones" and d["needs_review"] is True
    assert d["review_reasons"] == ["product_signal_disagreement"]
    assert d["match_confidence"] == 0.5
    assert d["signals"]["disagreement"]["keyword_category"] == "laptops"
    assert d["signals"]["disagreement"]["catalog_category"] == "audio_headphones"


def test_normalize_keyword_fallback_and_unknown(store):
    load_catalog(store)
    # keyword classifier alone (no catalogue entry close enough)
    r = normalize_product("Portable Bluetooth Speaker 20W", store=store)
    assert r["match_method"] == "category_keyword" and r["category"] == "audio_headphones"
    assert r["needs_review"] is False and r["match_confidence"] == 0.9
    # unknown → abstain (flag), never guessed
    u = normalize_product("Mystery Widget Blorp", sku="NOPE-1", store=store)
    assert u["category"] is None and u["match_method"] == "unknown"
    assert u["needs_review"] is True and u["review_reasons"] == ["category_unknown"] and u["match_confidence"] == 0.0
    # without a store the same keyword/abstain behaviour holds
    r2 = normalize_product("Bluetooth Earbuds Pro", store=None)
    assert r2["category"] == "audio_headphones" and r2["match_method"] == "category_keyword"
    assert normalize_product("Mystery Widget Blorp", store=None)["needs_review"] is True


def test_pipeline_uses_catalog_for_sku_match_and_flags_disagreement(store):
    load_catalog(store)
    add_catalog_entry(store, "Zeta Travel Speaker Mini", "audio_headphones", sku="ZETA-SPK", aliases=["Zeta Travel Speaker"])
    data = eml_bytes(
        "Amazon.in <order-update@amazon.in>",
        "Order confirmed: 470-1111111-2222222",
        "Order ID: 470-1111111-2222222\nOrder Date: 2026-12-12\nSold by: Appario Retail (marketplace)\n\n"
        "1. APPLE M2 MACHINE 13 (SKU: B0B3C2FQ2P)  Qty: 1  Price: Rs. 89,990.00\n"
        "Total: Rs. 89,990.00\nDelivered on 2026-12-14\n",
    )
    r = ingest_eml_bytes(store, data, filename="sku_match.eml", as_of=AS_OF)
    assert r["status"] == "ok" and r["issues"] == []
    li = store.get_line_item(r["line_items_created"][0])
    assert li["category"] == "laptops" and li["match_method"] == "sku_exact" and li["match_confidence"] == 0.99
    assert li["product_name"] == "Apple MacBook Air M2 Laptop" and li["model"] == "MacBook Air M2"
    assert li["needs_review"] == 0
    ret = [d for d in store.current_deadlines(line_item_id=li["id"]) if d["kind"] == "RETURN"][0]
    assert ret["policy_version_id"] == "amazon_in:laptops@v1" and ret["due_date"] == "2026-12-21"

    # signal disagreement reaches the review queue with both signals in the payload
    data2 = eml_bytes(
        "Amazon.in <order-update@amazon.in>",
        "Order confirmed: 471-1111111-2222222",
        "Order ID: 471-1111111-2222222\nOrder Date: 2026-12-12\nSold by: Appario Retail (marketplace)\n\n"
        "1. Zeta Travel Laptop Speaker Mini (SKU: ZETA-OTHER)  Qty: 1  Price: Rs. 4,999.00\n"
        "Total: Rs. 4,999.00\nDelivered on 2026-12-14\n",
    )
    r2 = ingest_eml_bytes(store, data2, filename="disagree.eml", as_of=AS_OF)
    assert r2["status"] == "needs_review"
    li2 = store.get_line_item(r2["line_items_created"][0])
    assert li2["category"] == "audio_headphones" and li2["needs_review"] == 1 and li2["match_method"] == "signal_disagreement"
    reviews = [x for x in store.open_reviews("extraction") if x["reason"] == "product_signal_disagreement"]
    assert len(reviews) == 1 and reviews[0]["entity_id"] == li2["id"]
    assert "laptops" in reviews[0]["payload"] and "audio_headphones" in reviews[0]["payload"]


def test_remembered_correction_is_applied_recomputes_deadlines_and_is_merchant_scoped(store):
    data = eml_bytes(
        "Amazon.in <order-update@amazon.in>",
        "Order confirmed: 472-1111111-2222222",
        "Order ID: 472-1111111-2222222\nOrder Date: 2026-12-12\nSold by: Appario Retail (marketplace)\n\n"
        "1. Mystery Gadget Deluxe (SKU: MYS-1)  Qty: 1  Price: Rs. 50,000.00\n"
        "Total: Rs. 50,000.00\nDelivered on 2026-12-14\n",
    )
    r = ingest_eml_bytes(store, data, filename="mystery.eml", as_of=AS_OF)
    assert r["status"] == "needs_review"
    li = store.get_line_item(r["line_items_created"][0])
    assert li["category"] is None and li["needs_review"] == 1
    old = {d["kind"]: d for d in store.current_deadlines(line_item_id=li["id"])}
    assert old["RETURN"]["status"] == "NEEDS_CONFIRMATION" and old["RETURN"]["due_date"] == "2026-12-24"
    assert any(x["reason"] == "category_unknown" for x in store.open_reviews("extraction"))

    res = correct_line_item_category(store, li["id"], "laptops", product_name="Mystery Laptop", model="MYS-LT-1", as_of=AS_OF, actor="tester")
    updated = res["line_item"]
    assert updated["category"] == "laptops" and updated["product_name"] == "Mystery Laptop" and updated["model"] == "MYS-LT-1"
    assert updated["match_method"] == "user_correction" and updated["match_confidence"] == 1.0 and updated["needs_review"] == 0
    corr = res["correction"]
    assert corr["merchant"] == "amazon_in" and corr["sku"] == "MYS-1" and corr["category"] == "laptops"
    # review item for the line item was resolved
    assert not [x for x in store.open_reviews("extraction") if x["entity_id"] == li["id"] and x["reason"] == "category_unknown"]

    # old deadline rows remain immutable; new laptop-rule versions supersede them
    assert store.get_deadline(old["RETURN"]["id"])["due_date"] == "2026-12-24"
    assert store.get_deadline(old["RETURN"]["id"])["status"] == "NEEDS_CONFIRMATION"
    new = {d["kind"]: d for d in store.current_deadlines(line_item_id=li["id"])}
    assert new["RETURN"]["due_date"] == "2026-12-21" and new["RETURN"]["status"] == "RESOLVED"
    assert new["RETURN"]["policy_version_id"] == "amazon_in:laptops@v1"
    assert new["RETURN"]["supersedes_id"] == old["RETURN"]["id"] and new["RETURN"]["version_seq"] == 2
    assert new["WARRANTY"]["due_date"] == "2027-12-14" and new["WARRANTY"]["status"] == "RESOLVED"
    assert new["WARRANTY"]["supersedes_id"] == old["WARRANTY"]["id"]
    actions = [a["action"] for a in store.audit_list(entity_id=li["id"])]
    assert "product.corrected" in actions and "deadline.recomputed" in actions
    assert "product.correction.remembered" in [a["action"] for a in store.audit_list(limit=100)]
    assert len(list_corrections(store)) == 1

    # a later order with the same raw product + SKU (even a different raw casing) uses the remembered correction
    data2 = eml_bytes(
        "Amazon.in <order-update@amazon.in>",
        "Order confirmed: 473-1111111-2222222",
        "Order ID: 473-1111111-2222222\nOrder Date: 2026-12-18\nSold by: Appario Retail (marketplace)\n\n"
        "1. mystery gadget deluxe (SKU: MYS-1)  Qty: 1  Price: Rs. 50,000.00\n"
        "Total: Rs. 50,000.00\nDelivered on 2026-12-20\n",
    )
    r2 = ingest_eml_bytes(store, data2, filename="mystery2.eml", as_of=AS_OF)
    assert r2["status"] == "ok", (r2["issues"], r2["review_item_ids"])
    li2 = store.get_line_item(r2["line_items_created"][0])
    assert li2["category"] == "laptops" and li2["product_name"] == "Mystery Laptop"
    assert li2["match_method"] == "remembered_correction" and li2["match_confidence"] == 1.0 and li2["needs_review"] == 0
    ret2 = [d for d in store.current_deadlines(line_item_id=li2["id"]) if d["kind"] == "RETURN"][0]
    assert ret2["due_date"] == "2026-12-27" and ret2["policy_version_id"] == "amazon_in:laptops@v1"
    assert not [x for x in store.open_reviews("extraction") if x["entity_id"] == li2["id"]]

    # correction is scoped to the merchant: another merchant does not inherit it
    direct = normalize_product("Mystery Gadget Deluxe", sku="MYS-1", merchant="flipkart", store=store)
    assert direct["match_method"] != "remembered_correction" and direct["needs_review"] is True
    same = normalize_product("Mystery Gadget Deluxe", sku="MYS-1", merchant="amazon_in", store=store)
    assert same["match_method"] == "remembered_correction" and same["category"] == "laptops"


def test_correction_rejects_unknown_line_item_and_empty_category(store):
    with pytest.raises(ValueError):
        correct_line_item_category(store, "li_missing", "laptops")
    data = eml_bytes(
        "Amazon.in <order-update@amazon.in>",
        "Order confirmed: 474-1111111-2222222",
        "Order ID: 474-1111111-2222222\nOrder Date: 2026-12-12\nSold by: Appario Retail (marketplace)\n\n1. Mystery Gadget Deluxe (SKU: MYS-2)  Qty: 1  Price: Rs. 100.00\nTotal: Rs. 100.00\nDelivered on 2026-12-14\n",
    )
    r = ingest_eml_bytes(store, data, filename="mystery3.eml", as_of=AS_OF)
    with pytest.raises(ValueError):
        correct_line_item_category(store, r["line_items_created"][0], "   ")
