"""Claim packet + refusal/appeal workflow tests (Q15, Q28, Q29 honesty framing)."""
from __future__ import annotations

import json
import os

import pymupdf
import pytest

from cover.claims import create_claim, list_claims, record_claim_outcome
from cover.entitlements import add_entitlement
from cover.ingestion.pipeline import ingest_pdf_bytes
from cover.util import sha256_file

from conftest import FIXTURES

PURCHASE_DATE = "2026-06-01"
FIXTURES_PACK = FIXTURES / "policy_pack" / "core.yaml"


def _make_pdf(path, lines):
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    y = 64
    for ln in lines:
        page.insert_text((46, y), ln, fontsize=10, fontname="helv")
        y += 16
    doc.save(str(path))
    doc.close()


def make_laptop_with_entitlements(store, tmp_path):
    invoice_path = tmp_path / "laptop_invoice.pdf"
    _make_pdf(
        invoice_path,
        [
            "TAX INVOICE",
            "Amazon.in",
            "Order ID: 390-5555555-5555555",
            "Invoice No: IN-2026-CLM-01",
            "Order Date: 2026-06-01",
            "Delivered: 2026-06-01",
            "Sold by: Appario Retail (marketplace)",
            "1. Apple MacBook Air M2 Laptop (SKU: B0B3C2FQ2P)  Qty: 1  Price: Rs. 89,990.00",
            "Total: Rs. 89,990.00",
        ],
    )
    res = ingest_pdf_bytes(store, invoice_path.read_bytes(), filename="laptop_invoice.pdf", stored_path=str(invoice_path), as_of="2026-06-05")
    assert res["status"] == "ok", res
    li = store.get_line_item(res["line_items_created"][0])
    assert li["category"] == "laptops" and li["unit_price_cents"] == 8999000

    warranty_card = tmp_path / "apple_warranty_card.pdf"
    _make_pdf(
        warranty_card,
        [
            "APPLE LIMITED WARRANTY — INDIA",
            "Product: MacBook Air M2 (SKU B0B3C2FQ2P)",
            "Coverage: 12 months from date of purchase for manufacturing defects.",
            "Exclusions: accidental damage, liquid damage, normal wear and tear.",
            "Claims: Apple Support / Authorized Service Provider with proof of purchase.",
        ],
    )
    add_entitlement(store, li["id"], "manufacturer", "Apple", 12, clause="Apple Limited Warranty: 12 months from purchase for manufacturing defects; excludes accidental/liquid damage.", document_path=str(warranty_card))
    add_entitlement(store, li["id"], "extended", "CarePlus", 24, clause="CarePlus extended warranty: covers manufacturing defects for 24 months.")
    add_entitlement(store, li["id"], "adp", "CarePlus", 12, clause="Accidental Damage Protection: covers accidental damage and liquid spills only; excludes manufacturing defects.", deductible_cents=250000)
    add_entitlement(store, li["id"], "seller", "Marketplace Seller", 6, clause="Seller warranty: 6 months from purchase for defects.")
    return res["order_id"], li, invoice_path, warranty_card


def test_email_attachment_invoice_is_archived_and_appended_to_packet(tmp_path):
    """With a file-backed DB, email-ingested PDF invoices are archived byte-for-byte and appended to claim packets."""
    from email.message import EmailMessage

    from cover.claims import create_claim
    from cover.ingestion.pipeline import ingest_eml_bytes
    from cover.policies import import_policy_pack
    from cover.store import Store

    db_path = tmp_path / "cov.db"
    s = Store(str(db_path))
    import_policy_pack(s, str(FIXTURES_PACK))
    invoice_path = tmp_path / "src_invoice.pdf"
    _make_pdf(
        invoice_path,
        [
            "TAX INVOICE",
            "Amazon.in",
            "Order ID: 395-1231231-1231231",
            "Invoice No: IN-ATTACH-1",
            "Order Date: 2026-06-01",
            "Delivered: 2026-06-01",
            "Sold by: Appario Retail (marketplace)",
            "1. Apple MacBook Air M2 Laptop (SKU: B0B3C2FQ2P)  Qty: 1  Price: Rs. 89,990.00",
            "Total: Rs. 89,990.00",
        ],
    )
    msg = EmailMessage()
    msg["From"] = "Amazon.in <order-update@amazon.in>"
    msg["To"] = "me@example.com"
    msg["Subject"] = "Invoice for your Amazon.in order #395-1231231-1231231"
    msg.set_content("Tax invoice attached for Order ID: 395-1231231-1231231\n")
    msg.add_attachment(invoice_path.read_bytes(), maintype="application", subtype="pdf", filename="invoice_395.pdf")
    res = ingest_eml_bytes(s, msg.as_bytes(), filename="invoice_mail.eml", as_of="2026-06-05")
    assert res["status"] == "ok", res
    li_id = res["line_items_created"][0]
    doc = s.one("SELECT * FROM documents WHERE order_id=? AND kind='invoice_pdf'", (res["order_id"],))
    assert doc and doc["stored_path"] and os.path.exists(doc["stored_path"])
    assert doc["stored_path"].startswith(str(tmp_path / "documents"))
    assert sha256_file(doc["stored_path"]) == doc["sha256"] == sha256_file(invoice_path)

    add_entitlement(s, li_id, "manufacturer", "Apple", 12, clause="Apple Limited Warranty: 12 months for manufacturing defects.")
    claim = create_claim(s, li_id, "defect", incident_month=8, description="Motherboard failure", out_dir=str(tmp_path / "claims"))
    attached = {a["label"]: a for a in claim["manifest"]["attached_files"]}
    assert "invoice_pdf_original" in attached
    assert attached["invoice_pdf_original"]["sha256"] == sha256_file(invoice_path)
    assert attached["invoice_pdf_original"]["pages"] == 1
    assert claim["manifest"]["packet_pdf"]["appended_pages"] == 1
    s.close()


def test_defect_month8_claim_packet_contains_evidence_and_original_invoice(store, tmp_path):
    order_id, li, invoice_path, warranty_card = make_laptop_with_entitlements(store, tmp_path)
    out_dir = tmp_path / "claims"
    result = create_claim(
        store,
        li["id"],
        "defect",
        incident_month=8,
        description="Laptop does not power on; authorized service centre confirms motherboard defect.",
        out_dir=str(out_dir),
    )
    claim = result["claim"]
    manifest = result["manifest"]
    assert claim["state"] == "draft"
    assert manifest["selected_entitlement_kind"] == "manufacturer"
    assert manifest["recommended_kinds"] == ["manufacturer", "extended"]
    assert manifest["incident_date"] == "2027-02-01"
    packet_path = result["packet_path"]
    assert os.path.exists(packet_path) and os.path.exists(result["manifest_path"]) and os.path.exists(result["email_path"])
    assert manifest["packet_pdf"]["sha256"] == sha256_file(packet_path)

    # The original invoice and warranty card are appended unchanged (byte-level hashes recorded)
    attached = {a["label"]: a for a in manifest["attached_files"]}
    assert attached["invoice_pdf_original"]["sha256"] == sha256_file(invoice_path)
    assert attached["invoice_pdf_original"]["pages"] == 1
    assert attached["plan_document:manufacturer"]["sha256"] == sha256_file(warranty_card)
    assert manifest["packet_pdf"]["appended_pages"] == 2
    assert manifest["packet_pdf"]["cover_pages"] >= 1
    assert manifest["packet_pdf"]["total_pages"] == manifest["packet_pdf"]["cover_pages"] + 2

    doc = pymupdf.open(packet_path)
    try:
        assert doc.page_count == manifest["packet_pdf"]["total_pages"]
        text = "\n".join(doc.load_page(i).get_text("text") for i in range(doc.page_count))
        cover_text = "\n".join(doc.load_page(i).get_text("text") for i in range(manifest["packet_pdf"]["cover_pages"]))
        last_text = doc.load_page(doc.page_count - 1).get_text("text")
    finally:
        doc.close()
    assert "COVER - CLAIM EVIDENCE PACKET" in cover_text
    assert "Apple MacBook Air M2 Laptop" in cover_text
    assert "Apple Limited Warranty" in cover_text
    assert "ELIGIBILITY MATRIX" in cover_text
    assert "[EXCLUDED] adp" in cover_text
    assert "[ELIGIBLE] manufacturer" in cover_text
    assert "DRAFT CLAIM EMAIL" in cover_text
    assert "ATTACHMENT CHECKLIST" in cover_text
    assert "Original invoice appended unchanged" in cover_text
    assert "not the insurer/provider and does not guarantee approval" in cover_text.replace("\n", " ")
    # Appended original invoice text appears in the packet (unchanged pages)
    assert "TAX INVOICE" in text and "390-5555555-5555555" in text
    assert "APPLE LIMITED WARRANTY" in last_text

    # Draft email saved separately
    email = open(result["email_path"], encoding="utf-8").read()
    assert email.startswith("Subject: Warranty/claim request for Apple MacBook Air M2 Laptop")
    assert "Order ID: 390-5555555-5555555" in email
    assert "[attach serial photo" in email  # serial not linked → honest placeholder

    # Stored in DB + audit
    rows = list_claims(store)
    assert len(rows) == 1 and rows[0]["id"] == claim["id"]
    actions = [a["action"] for a in store.audit_list(entity_id=claim["id"])]
    assert "claim.packet.created" in actions


def test_accidental_month5_selects_adp(store, tmp_path):
    order_id, li, _, _ = make_laptop_with_entitlements(store, tmp_path)
    result = create_claim(store, li["id"], "accidental", incident_month=5, description="Screen cracked after accidental drop.", out_dir=str(tmp_path / "claims2"))
    manifest = result["manifest"]
    assert manifest["selected_entitlement_kind"] == "adp"
    assert manifest["recommended_kinds"] == ["adp"]
    doc = pymupdf.open(result["packet_path"])
    try:
        text = "\n".join(doc.load_page(i).get_text("text") for i in range(doc.page_count))
    finally:
        doc.close()
    assert "Accidental Damage Protection" in text
    assert "[ELIGIBLE] adp" in text
    # ADP is selected even though manufacturer/extended exist concurrently
    assert "[EXCLUDED] manufacturer" in text


def test_no_eligible_entitlement_raises(store, tmp_path):
    order_id, li, _, _ = make_laptop_with_entitlements(store, tmp_path)
    with pytest.raises(ValueError) as exc:
        create_claim(store, li["id"], "theft", incident_month=2, out_dir=str(tmp_path / "claims3"))
    assert "No eligible entitlement" in str(exc.value)
    assert list_claims(store) == []


def test_refusal_creates_appeal_draft_and_records_outcome(store, tmp_path):
    order_id, li, _, _ = make_laptop_with_entitlements(store, tmp_path)
    result = create_claim(store, li["id"], "defect", incident_month=8, description="Motherboard defect.", out_dir=str(tmp_path / "claims4"))
    claim_id = result["claim"]["id"]

    row = record_claim_outcome(store, claim_id, "submitted")
    assert row["state"] == "submitted" and row["appeal_path"] is None

    row = record_claim_outcome(store, claim_id, "refused", reason="Claim denied: customer damage suspected.")
    assert row["state"] == "refused"
    assert row["refusal_reason"] == "Claim denied: customer damage suspected."
    appeal_path = row["appeal_path"]
    assert appeal_path and os.path.exists(appeal_path)
    appeal = open(appeal_path, encoding="utf-8").read()
    assert "COVER - APPEAL / ESCALATION DRAFT" in appeal
    assert "Claim denied: customer damage suspected." in appeal
    assert "Apple Limited Warranty" in appeal
    assert "National Consumer Helpline" in appeal and "e-Daakhil" in appeal and "RBI Ombudsman" in appeal
    assert "not legal advice" in appeal
    actions = [a["action"] for a in store.audit_list(entity_id=claim_id)]
    assert "claim.outcome.submitted" in actions
    assert "claim.outcome.refused" in actions and "claim.appeal.drafted" in actions

    row = record_claim_outcome(store, claim_id, "approved")
    assert row["state"] == "approved"
    assert row["appeal_path"] == appeal_path  # history retained

    with pytest.raises(ValueError):
        record_claim_outcome(store, claim_id, "bogus")
    with pytest.raises(ValueError):
        record_claim_outcome(store, "clm_missing", "approved")
