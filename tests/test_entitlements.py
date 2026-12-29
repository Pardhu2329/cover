"""Overlapping entitlement eligibility tests (DESIGN_QA Round 2 Q3)."""
from __future__ import annotations

import pytest

from cover.entitlements import add_entitlement, evaluate_entitlements, list_entitlements
from cover.orders import add_purchase_from_dict

PURCHASE_DATE = "2026-06-01"


def laptop_order(store):
    out = add_purchase_from_dict(
        store,
        {
            "merchant": "amazon_in",
            "order_ref": "LAPTOP-CLAIM-1",
            "ordered_at": PURCHASE_DATE,
            "delivered_at": PURCHASE_DATE,
            "items": [{"name": "Apple MacBook Air M2 Laptop", "category": "laptops", "seller_type": "marketplace", "price": 89990, "sku": "B0B3C2FQ2P"}],
        },
    )
    return out["order"], out["line_items"][0]


def add_laptop_entitlements(store, li, extended_scope=None, extended_anchor="purchase"):
    add_entitlement(store, li["id"], "manufacturer", "Apple", 12, clause="Apple Limited Warranty: 12 months from purchase for manufacturing defects.", deductible_cents=0)
    add_entitlement(
        store,
        li["id"],
        "extended",
        "CarePlus",
        24,
        start_anchor=extended_anchor,
        incident_scope=extended_scope or ["defect"],
        clause="CarePlus extended warranty: covers manufacturing defects for 24 months.",
        deductible_cents=0,
    )
    add_entitlement(store, li["id"], "adp", "CarePlus", 12, clause="Accidental Damage Protection: covers accidental damage and liquid spills only; excludes manufacturing defects.", deductible_cents=250000)
    add_entitlement(store, li["id"], "seller", "Marketplace Seller", 6, clause="Seller warranty: 6 months from purchase for defects.")


def test_laptop_overlapping_entitlements_defect_month_8(store):
    order, li = laptop_order(store)
    add_laptop_entitlements(store, li)
    res = evaluate_entitlements(store, li["id"], "defect", incident_month=8)
    matrix = {m["kind"]: m for m in res["matrix"]}
    # month 8: manufacturer (12m) + extended (24m) eligible; seller expired at 6m; ADP excludes defects.
    assert matrix["manufacturer"]["eligible"] == "eligible"
    assert matrix["extended"]["eligible"] == "eligible"
    assert matrix["seller"]["eligible"] == "excluded"
    assert "expired" in " ".join(matrix["seller"]["reasons"])
    assert matrix["adp"]["eligible"] == "excluded"
    assert "outside coverage scope" in " ".join(matrix["adp"]["reasons"])
    # Claim order: manufacturer first, extended second; ADP never recommended for a defect.
    assert res["recommended_kinds"] == ["manufacturer", "extended"]
    assert "ADP" in " ".join(res["notes"])
    assert res["incident_date"] == "2027-02-01"


def test_laptop_overlapping_entitlements_accidental_month_5(store):
    order, li = laptop_order(store)
    add_laptop_entitlements(store, li)
    res = evaluate_entitlements(store, li["id"], "accidental", incident_month=5)
    matrix = {m["kind"]: m for m in res["matrix"]}
    assert matrix["adp"]["eligible"] == "eligible"
    assert matrix["manufacturer"]["eligible"] == "excluded"
    assert matrix["extended"]["eligible"] == "excluded"
    assert matrix["seller"]["eligible"] == "excluded"
    assert res["recommended_kinds"] == ["adp"]
    # clause references travel with the matrix
    assert "Accidental Damage Protection" in matrix["adp"]["clause"]


def test_liquid_spill_is_adp_but_wear_is_not(store):
    order, li = laptop_order(store)
    add_laptop_entitlements(store, li)
    liquid = evaluate_entitlements(store, li["id"], "liquid", incident_month=3)
    assert liquid["recommended_kinds"] == ["adp"]
    wear = evaluate_entitlements(store, li["id"], "wear", incident_month=3)
    assert wear["recommended"] == []
    assert any("No entitlement covers" in n for n in wear["notes"])


def test_defect_month_13_falls_to_extended_only(store):
    order, li = laptop_order(store)
    add_laptop_entitlements(store, li)
    res = evaluate_entitlements(store, li["id"], "defect", incident_month=13)
    matrix = {m["kind"]: m for m in res["matrix"]}
    assert matrix["manufacturer"]["eligible"] == "excluded"  # 12-month term ended
    assert matrix["extended"]["eligible"] == "eligible"
    assert res["recommended_kinds"] == ["extended"]


def test_after_base_warranty_start_anchor(store):
    order, li = laptop_order(store)
    add_laptop_entitlements(store, li, extended_anchor="after_base")
    # extended window is 2027-06-01 → 2029-06-01; month 8 is not started yet
    m8 = {m["kind"]: m for m in evaluate_entitlements(store, li["id"], "defect", incident_month=8)["matrix"]}
    assert m8["extended"]["eligible"] == "excluded"
    assert "starts 2027-06-01" in " ".join(m8["extended"]["reasons"])
    # month 18 is inside the after-base extended window
    m18 = {m["kind"]: m for m in evaluate_entitlements(store, li["id"], "defect", incident_month=18)["matrix"]}
    assert m18["extended"]["eligible"] == "eligible"
    assert m18["extended"]["window_start"] == "2027-06-01"
    assert evaluate_entitlements(store, li["id"], "defect", incident_month=18)["recommended_kinds"] == ["extended"]


def test_needs_review_entitlement_not_recommended(store):
    order, li = laptop_order(store)
    add_entitlement(store, li["id"], "paid_plan", "Mystery Plan", 24, needs_review=True, clause="Terms unparsed")
    res = evaluate_entitlements(store, li["id"], "defect", incident_month=2)
    m = res["matrix"][0]
    assert m["eligible"] == "needs_review"
    assert res["recommended"] == []


def test_no_entitlements_note(store):
    order, li = laptop_order(store)
    res = evaluate_entitlements(store, li["id"], "defect", incident_month=1)
    assert res["matrix"] == [] and res["recommended"] == []
    assert any("No entitlements recorded" in n for n in res["notes"])


def test_entitlement_validation(store):
    order, li = laptop_order(store)
    with pytest.raises(ValueError):
        add_entitlement(store, li["id"], "bogus", "X", 12)
    with pytest.raises(ValueError):
        add_entitlement(store, li["id"], "manufacturer", "X", 0)
    with pytest.raises(ValueError):
        add_entitlement(store, li["id"], "manufacturer", "X", 12, incident_scope=["explosion"])
    with pytest.raises(ValueError):
        evaluate_entitlements(store, li["id"], "defect")  # no incident date/month
    assert len(list_entitlements(store, li["id"])) == 0
