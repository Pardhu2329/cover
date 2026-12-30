"""P4-08: heuristic warranty/protection-plan document parser + human confirmation."""
from __future__ import annotations

import os

import pymupdf
import pytest
from click.testing import CliRunner

from cover.cli import cli
from cover.entitlements import evaluate_entitlements, list_entitlements
from cover.orders import add_purchase_from_dict
from cover.plan_parser import (
    add_entitlement_from_document,
    confirm_entitlement,
    parse_plan_file,
    parse_plan_text,
)
from cover.store import Store

from conftest import AS_OF, FIXTURES

PACK = FIXTURES / "policy_pack" / "core.yaml"

EXTENDED_TEXT = """CarePlus Extended Warranty Terms
Provider: CarePlus
Term: 24 months
This plan covers manufacturing defects and mechanical failure of the covered laptop.
Exclusions: accidental damage, liquid damage, normal wear and tear.
Claims must be submitted with proof of purchase.
"""

ADP_TEXT = """Accidental Damage Protection Plan
Coverage period: 12 months
This plan covers accidental damage and liquid spills to your laptop.
Exclusions: theft, normal wear and tear.
Provider: CarePlus
"""


def make_plan_pdf(path, lines):
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    y = 64
    for ln in lines:
        page.insert_text((46, y), ln, fontsize=10, fontname="helv")
        y += 16
    doc.save(str(path))
    doc.close()


def make_laptop(store, ref="PLAN-1"):
    out = add_purchase_from_dict(
        store,
        {
            "merchant": "amazon_in",
            "order_ref": ref,
            "ordered_at": "2026-06-01",
            "delivered_at": "2026-06-01",
            "items": [{"name": "Apple MacBook Air M2 Laptop", "category": "laptops", "seller_type": "marketplace", "price": 89990, "sku": "B0B3C2FQ2P"}],
        },
    )
    return out["order"], out["line_items"][0]


def test_parse_extended_warranty_text():
    p = parse_plan_text(EXTENDED_TEXT)
    assert p["ok"] is True and p["needs_review"] is True
    assert p["kind"] == "extended" and p["term_months"] == 24
    assert p["provider"] == "CarePlus"
    assert p["scope"] == ["defect"] and p["scope_source"] == "document"
    assert set(p["exclusions"]) == {"accidental", "liquid", "wear"}
    assert "covers manufacturing defects" in p["clause"].lower()
    assert p["issues"] == [] and p["confidence"] >= 0.8


def test_parse_adp_text_and_word_term_plan():
    p = parse_plan_text(ADP_TEXT)
    assert p["ok"] is True and p["kind"] == "adp" and p["term_months"] == 12
    assert p["scope"] == ["accidental", "liquid"]
    assert set(p["exclusions"]) == {"theft", "wear"}
    assert p["provider"] == "CarePlus"

    wordy = parse_plan_text(
        "Total Protection Plan for your laptop.\nTerm: Two (2) year\nThis plan covers manufacturing defects and accidental damage.\nExclusions: theft.\n"
    )
    assert wordy["ok"] is True and wordy["kind"] == "paid_plan" and wordy["term_months"] == 24
    assert wordy["exclusions"] == ["theft"]
    assert set(wordy["scope"]) == {"defect", "accidental"}


def test_parse_missing_term_or_kind_is_not_guessed():
    p = parse_plan_text("This plan covers manufacturing defects for your laptop. Exclusions: none.")
    assert p["ok"] is False and p["term_months"] is None
    assert "plan_term_not_detected" in p["issues"]
    with pytest.raises(ValueError) as exc:
        # add_entitlement_from_document requires a store + line item; test parse-only via text path validation below
        parse_plan_file("does-not-exist.pdf")
    assert "not found" in str(exc.value)


def test_plan_pdf_to_draft_entitlement_requires_human_confirmation(store, tmp_path):
    order, li = make_laptop(store)
    plan_pdf = tmp_path / "careplus_extended_warranty.pdf"
    make_plan_pdf(plan_pdf, EXTENDED_TEXT.strip().splitlines())
    parsed = parse_plan_file(str(plan_pdf))
    assert parsed["ok"] is True and parsed["term_months"] == 24 and parsed["source_path"] == str(plan_pdf)

    res = add_entitlement_from_document(store, li["id"], source_path=str(plan_pdf), actor="tester")
    ent = res["entitlement"]
    assert ent["needs_review"] == 1 and ent["kind"] == "extended" and ent["term_months"] == 24
    assert ent["document_path"] == str(plan_pdf) and ent["source"] == "plan_document:careplus_extended_warranty.pdf"
    assert '"accidental"' in ent["exclusions"] and '"liquid"' in ent["exclusions"] and '"wear"' in ent["exclusions"]
    review = [r for r in store.open_reviews("entitlement") if r["entity_id"] == ent["id"]]
    assert len(review) == 1 and review[0]["reason"] == "entitlement_terms_unconfirmed"
    assert [a["action"] for a in store.audit_list(entity_id=ent["id"])] == ["entitlement.document_parsed"] or "entitlement.document_parsed" in [a["action"] for a in store.audit_list(entity_id=ent["id"])]

    # Before confirmation the draft entitlement must NOT be recommended.
    before = evaluate_entitlements(store, li["id"], "defect", incident_month=8)
    assert before["recommended"] == [] and before["matrix"][0]["eligible"] == "needs_review"
    assert any("human review" in r for r in before["matrix"][0]["reasons"])

    # Human confirms and corrects the parsed term (e.g. actually 12 months).
    conf = confirm_entitlement(store, ent["id"], term_months=12, provider="CarePlus Support", actor="tester")
    assert conf["entitlement"]["needs_review"] == 0 and conf["entitlement"]["term_months"] == 12
    assert conf["changes"]["term_months"] == [24, 12] and conf["changes"]["provider"] == ["CarePlus", "CarePlus Support"]
    assert not [r for r in store.open_reviews("entitlement") if r["entity_id"] == ent["id"]]
    assert "entitlement.confirmed" in [a["action"] for a in store.audit_list(entity_id=ent["id"])]

    after = evaluate_entitlements(store, li["id"], "defect", incident_month=8)
    assert after["recommended_kinds"] == ["extended"]
    m = after["matrix"][0]
    assert m["eligible"] == "eligible" and m["window_end"] == "2027-06-01"  # 12 months from 2026-06-01
    # exclusions parsed from the document still apply
    acc = evaluate_entitlements(store, li["id"], "accidental", incident_month=5)
    assert acc["recommended"] == [] and acc["matrix"][0]["eligible"] == "excluded"


def test_add_from_document_rejects_missing_term_without_creating_entitlement(store):
    order, li = make_laptop(store, ref="PLAN-2")
    with pytest.raises(ValueError) as exc:
        add_entitlement_from_document(store, li["id"], text="Extended Warranty for laptop. This plan covers manufacturing defects.")
    assert "term" in str(exc.value).lower()
    assert list_entitlements(store, li["id"]) == []
    assert store.open_reviews("entitlement") == []
    with pytest.raises(ValueError):
        add_entitlement_from_document(store, "li_missing", text=EXTENDED_TEXT)
    with pytest.raises(ValueError):
        add_entitlement_from_document(store, li["id"])


def test_cli_plan_document_workflow(tmp_path):
    db = tmp_path / "cli.db"
    runner = CliRunner()
    r = runner.invoke(cli, ["--db", str(db), "init", "--pack", str(PACK)], catch_exceptions=False)
    assert r.exit_code == 0
    payload = {
        "merchant": "amazon_in",
        "order_ref": "PLAN-CLI-1",
        "ordered_at": "2026-06-01",
        "delivered_at": "2026-06-01",
        "items": [{"name": "Apple MacBook Air M2 Laptop", "category": "laptops", "seller_type": "marketplace", "price": 89990, "sku": "B0B3C2FQ2P"}],
    }
    import json

    pf = tmp_path / "purchase.json"
    pf.write_text(json.dumps(payload), encoding="utf-8")
    r = runner.invoke(cli, ["--db", str(db), "purchase", "add", "--json", str(pf), "--as-of", AS_OF], catch_exceptions=False)
    assert r.exit_code == 0, r.output
    s = Store(str(db))
    line_item_id = s.scalar("SELECT id FROM line_items")
    s.close()
    plan_pdf = tmp_path / "plan.pdf"
    make_plan_pdf(plan_pdf, EXTENDED_TEXT.strip().splitlines())

    r = runner.invoke(cli, ["--db", str(db), "entitlement", "add-from-doc", "--line-item", line_item_id, "--file", str(plan_pdf)], catch_exceptions=False)
    assert r.exit_code == 0, r.output
    assert "draft entitlement ent_" in r.output and "needs_review=True" in r.output and "term=24m" in r.output
    assert "cover entitlement confirm" in r.output
    s = Store(str(db))
    ent_id = s.scalar("SELECT id FROM entitlements")
    s.close()

    r = runner.invoke(cli, ["--db", str(db), "entitlement", "check", "--line-item", line_item_id, "--incident", "defect", "--month", "8"], catch_exceptions=False)
    assert r.exit_code == 0, r.output
    assert "recommended claim order: NONE" in r.output and "needs_review" in r.output

    r = runner.invoke(cli, ["--db", str(db), "entitlement", "confirm", ent_id, "--term-months", "24"], catch_exceptions=False)
    assert r.exit_code == 0, r.output
    assert f"entitlement {ent_id} confirmed" in r.output and "needs_review=0" in r.output and "term=24m" in r.output

    r = runner.invoke(cli, ["--db", str(db), "entitlement", "check", "--line-item", line_item_id, "--incident", "defect", "--month", "8"], catch_exceptions=False)
    assert "recommended claim order: ['extended']" in r.output

    # unparseable document → clean CLI error, nothing created
    bad = tmp_path / "bad.txt"
    bad.write_text("This document has no useful warranty information at all, sorry.", encoding="utf-8")
    r = runner.invoke(cli, ["--db", str(db), "entitlement", "add-from-doc", "--line-item", line_item_id, "--file", str(bad)], catch_exceptions=False)
    assert r.exit_code != 0 and "could not determine" in r.output
