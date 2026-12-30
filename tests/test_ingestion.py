"""Ingestion tests: clustering/dedupe, sandboxing, abstention, PDF pipeline."""
from __future__ import annotations

import io
import json
from email.message import EmailMessage

import pymupdf
import pytest

from cover.ingestion.pipeline import ingest_directory, ingest_eml_bytes, ingest_email_file, ingest_file, ingest_pdf_bytes
from cover.ingestion.sandbox import UnsafeDocumentError, extract_pdf_bytes, extract_pdf_file, validate_pdf_bytes

from conftest import AS_OF, FIXTURES

EMAILS = FIXTURES / "emails"
EVAL_DOCS = FIXTURES / "eval_corpus" / "docs"


def eml_bytes(sender, subject, body, attachments=()):
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = "me@example.com"
    msg["Subject"] = subject
    msg.set_content(body)
    for filename, data in attachments:
        msg.add_attachment(data, maintype="application", subtype="pdf", filename=filename)
    return msg.as_bytes()


def test_invoice_date_is_extracted_and_persisted_on_order(store):
    from cover.ingestion.parsers import extract_invoice

    body = (
        "Order ID: 404-1234567-1234567\n"
        "Order Date: 2026-12-12\n"
        "Invoice Date: 2026-12-13\n"
        "1. USB-C Cable (SKU: UC-1) Qty: 1 Price: 499\n"
        "Order Total: 499\n"
        "Delivered on 2026-12-14\n"
    )
    ex = extract_invoice(body, from_addr="order-update@amazon.in", subject="Invoice for your Amazon.in order #404-1234567-1234567")
    assert str(ex["invoice_date"])[:10] == "2026-12-13"
    assert "invoice_date" in ex["evidence"] and ex["confidences"]["invoice_date"] >= 0.9
    data = eml_bytes("Amazon.in <order-update@amazon.in>", "Invoice for your Amazon.in order #404-1234567-1234567", body)
    r = ingest_eml_bytes(store, data, filename="inv_date.eml", as_of=AS_OF)
    order = store.get_order(r["order_id"])
    assert order["ordered_at"] == "2026-12-12" and order["invoice_date"] == "2026-12-13"
    # A later document with a different invoice date is flagged for review, never silently overwritten.
    body2 = body.replace("Invoice Date: 2026-12-13", "Invoice Date: 2026-12-14")
    data2 = eml_bytes("Amazon.in <order-update@amazon.in>", "Invoice for your Amazon.in order #404-1234567-1234567", body2)
    r2 = ingest_eml_bytes(store, data2, filename="inv_date2.eml", as_of=AS_OF)
    assert "invoice_date_conflict" in r2["issues"]
    assert store.get_order(r["order_id"])["invoice_date"] == "2026-12-13"
    assert any(rv["reason"] == "invoice_date_conflict" for rv in store.open_reviews("extraction"))


def test_three_emails_cluster_into_one_order_and_dedupe(store):
    # ingest in awkward order: delivery first (no date yet), then confirmation, then invoice PDF
    r1 = ingest_email_file(store, str(EMAILS / "amazon_delivery.eml"), as_of=AS_OF)
    assert r1["status"] == "needs_review" and "missing_order_date" in r1["issues"]
    r2 = ingest_email_file(store, str(EMAILS / "amazon_order_confirmation.eml"), as_of=AS_OF)
    assert r2["order_id"] == r1["order_id"]
    assert r2["order_created"] is False
    assert len(r2["line_items_created"]) == 1
    assert len(r2["deadlines_created"]) == 2
    r3 = ingest_email_file(store, str(EMAILS / "amazon_invoice.eml"), as_of=AS_OF)
    assert r3["order_id"] == r1["order_id"]
    # invoice attachment parsed; its item is deduped against the confirmation item
    assert r3["line_items_created"] == []
    assert len(r3["documents_added"]) == 2  # email + attached PDF
    assert any(i["kind"] == "invoice_pdf" for i in store.all("SELECT * FROM documents"))
    assert store.one("SELECT invoice_no FROM orders WHERE id=?", (r1["order_id"],))["invoice_no"] == "IN-2026-8891"
    # one order, one item, 3 current deadline rows? RETURN + WARRANTY only (2)
    assert store.scalar("SELECT COUNT(*) FROM orders") == 1
    assert store.scalar("SELECT COUNT(*) FROM line_items") == 1
    assert store.scalar("SELECT COUNT(*) FROM deadline_versions") == 2
    ret = [d for d in store.current_deadlines() if d["kind"] == "RETURN"][0]
    war = [d for d in store.current_deadlines() if d["kind"] == "WARRANTY"][0]
    assert ret["due_date"] == "2026-12-21" and ret["status"] == "RESOLVED"
    assert war["due_date"] == "2027-12-14"
    # the earlier missing-date review was resolved by the later document
    assert store.open_reviews() == []
    assert store.one("SELECT state FROM review_items WHERE reason='missing_order_date'")["state"] == "resolved"
    # delivery event set has both email and invoice sources, same date → no conflict
    assert store.scalar("SELECT COUNT(DISTINCT delivered_at) FROM delivery_events") == 1

    # First full directory pass picks up the two Flipkart orders.
    first_pass = ingest_directory(store, str(EMAILS), as_of=AS_OF)
    assert len([r for r in first_pass if "flipkart" in r.get("filename", "") and r["status"] == "ok"]) == 2
    assert store.scalar("SELECT COUNT(*) FROM orders") == 3

    # Re-ingesting the whole directory must be a no-op (documents by sha, items by SKU/name, orders by ref)
    counts_before = (
        store.scalar("SELECT COUNT(*) FROM orders"),
        store.scalar("SELECT COUNT(*) FROM line_items"),
        store.scalar("SELECT COUNT(*) FROM documents"),
        store.scalar("SELECT COUNT(*) FROM deadline_versions"),
        store.scalar("SELECT COUNT(*) FROM delivery_events"),
    )
    res2 = ingest_directory(store, str(EMAILS), as_of=AS_OF)
    assert all(r["status"] == "no_changes" for r in res2), [
        (r.get("filename"), r["status"], r.get("issues"), r.get("order_created"), r.get("line_items_created"), r.get("delivery_events_added"), r.get("documents_added"), r.get("deadlines_created"))
        for r in res2
    ]
    counts_after = (
        store.scalar("SELECT COUNT(*) FROM orders"),
        store.scalar("SELECT COUNT(*) FROM line_items"),
        store.scalar("SELECT COUNT(*) FROM documents"),
        store.scalar("SELECT COUNT(*) FROM deadline_versions"),
        store.scalar("SELECT COUNT(*) FROM delivery_events"),
    )
    assert counts_after == counts_before


def test_two_flipkart_orders_are_clustered_separately(store):
    res = ingest_directory(store, str(EMAILS), as_of=AS_OF)
    fk_orders = [o for o in store.all("SELECT * FROM orders WHERE merchant='flipkart'")]
    assert len(fk_orders) == 2
    refs = {o["order_ref"] for o in fk_orders}
    assert refs == {"OD123456789012345678", "OD555555555555555555"}
    fk_ids = {o["id"] for o in fk_orders}
    deadlines = {(d["line_item_id"], d["kind"]): d for d in store.current_deadlines() if d["order_id"] in fk_ids}
    dues = sorted(d["due_date"] for d in deadlines.values() if d["kind"] == "RETURN")
    assert dues == ["2026-12-29", "2026-12-31"]
    assert all(d["policy_version_id"] == "flipkart:mobile_phones@v1" for d in deadlines.values() if d["kind"] == "RETURN")


def test_unknown_product_flags_confirmation_but_computes_conservative_date(store):
    data = eml_bytes(
        "Amazon.in <order-update@amazon.in>",
        "Order confirmed: 411-1111111-1111111",
        "Order ID: 411-1111111-1111111\nOrder Date: 2026-12-12\nSold by: Appario Retail (marketplace)\n\n1. Mystery Box Deluxe (SKU: X1)  Qty: 1  Price: Rs. 1,000.00\nTotal: Rs. 1,000.00\nDelivered on 2026-12-14\n",
    )
    res = ingest_eml_bytes(store, data, filename="unknown_item.eml", as_of=AS_OF)
    assert res["status"] == "needs_review"
    li = store.get_line_item(res["line_items_created"][0])
    assert li["category"] is None and li["needs_review"] == 1
    assert any(r["reason"] == "category_unknown" and r["entity_id"] == li["id"] for r in store.open_reviews())
    # With an unknown category + existing specific rules, resolver abstains into confirmation
    ret = [d for d in store.current_deadlines() if d["kind"] == "RETURN"][0]
    assert ret["status"] == "NEEDS_CONFIRMATION"
    assert ret["due_date"] == "2026-12-24"  # conservative general rule (10 days) flagged
    assert any(r["reason"] == "partial_match_missing_facts" for r in store.open_reviews("deadline"))


def test_missing_order_id_creates_review_and_no_order(store):
    data = eml_bytes(
        "Amazon.in <shipment-tracking@amazon.in>",
        "Your package was delivered",
        "Your package was delivered on 2026-12-28. Thank you for shopping with Amazon.in.\n",
    )
    res = ingest_eml_bytes(store, data, filename="no_id.eml", as_of=AS_OF)
    assert res["status"] == "needs_review"
    assert res["order_id"] is None
    assert store.scalar("SELECT COUNT(*) FROM orders") == 0
    assert any(r["reason"] == "missing_order_id" for r in store.open_reviews("extraction"))


def test_unknown_merchant_flagged_no_deadlines(store):
    res = ingest_file(store, str(EVAL_DOCS / "h06_unknown_merchant.eml"), as_of=AS_OF)
    assert res["merchant"] == "unknown"
    assert res["order_id"] is not None
    assert res["status"] == "needs_review"
    reasons = {r["reason"] for r in store.open_reviews()}
    assert "unsupported_merchant" in reasons
    assert store.current_deadlines() == []
    assert any(r["reason"] == "no_policy" for r in store.open_reviews("deadline"))


def test_unsupported_item_table_layout_is_flagged_not_guessed(store):
    res = ingest_file(store, str(EVAL_DOCS / "h07_amazon_shifted_layout.eml"), as_of=AS_OF)
    assert res["status"] == "needs_review"
    assert store.scalar("SELECT COUNT(*) FROM line_items") == 0
    assert store.current_deadlines() == []
    assert any(r["reason"] == "no_line_items_extracted" for r in store.open_reviews("extraction"))


def test_pdf_standalone_ingestion(store):
    doc = pymupdf.open()
    page = doc.new_page()
    lines = [
        "TAX INVOICE",
        "Flipkart",
        "Order ID: OD111111111111111111",
        "Invoice No: FK-INV-00042",
        "Order Date: 2026-12-10",
        "Delivered: 2026-12-12",
        "Sold by: SuperComNet (marketplace)",
        "1. OnePlus 13 5G Smartphone (SKU: FLP-OP13-BLK)  Qty: 1  Price: Rs. 64,999.00",
        "Total: Rs. 64,999.00",
    ]
    y = 60
    for ln in lines:
        page.insert_text((40, y), ln, fontsize=9)
        y += 16
    pdf_bytes = doc.tobytes()
    doc.close()
    res = ingest_pdf_bytes(store, pdf_bytes, filename="standalone_invoice.pdf", as_of=AS_OF)
    assert res["status"] == "ok"
    assert res["order_created"] and len(res["line_items_created"]) == 1
    assert len(res["deadlines_created"]) == 2
    ret = [d for d in store.current_deadlines() if d["kind"] == "RETURN"][0]
    assert ret["due_date"] == "2026-12-19"  # 7 days after delivery
    # duplicate PDF bytes are skipped
    again = ingest_pdf_bytes(store, pdf_bytes, filename="copy.pdf", as_of=AS_OF)
    assert again["status"] == "no_changes" and again.get("duplicate_document") is True
    assert store.scalar("SELECT COUNT(*) FROM orders") == 1


def test_unsafe_pdf_marker_rejected():
    bad = b"%PDF-1.4\n1 0 obj << /OpenAction 2 0 R /JavaScript (app.alert(1)) >> endobj\n%%EOF"
    with pytest.raises(UnsafeDocumentError) as exc:
        validate_pdf_bytes(bad)
    assert "OpenAction" in str(exc.value) or "JavaScript" in str(exc.value)
    with pytest.raises(UnsafeDocumentError):
        extract_pdf_bytes(bad)
    with pytest.raises(UnsafeDocumentError):
        validate_pdf_bytes(b"not a pdf at all")
    with pytest.raises(UnsafeDocumentError):
        validate_pdf_bytes(b"%PDF-1.4" + b"0" * 100, max_bytes=50)
    with pytest.raises(UnsafeDocumentError):
        extract_pdf_bytes(b"%PDF-1.4\nthis is not a real pdf body")


def test_unsafe_pdf_attachment_is_rejected_and_reviewed(store):
    bad_pdf = b"%PDF-1.4\n1 0 obj << /EmbeddedFile (payload) /JavaScript (evil) >> endobj\n%%EOF"
    data = eml_bytes(
        "Amazon.in <order-update@amazon.in>",
        "Invoice for your Amazon.in order #404-1234567-1234567",
        "Order ID: 404-1234567-1234567\nPlease see attached invoice.\n",
        attachments=[("evil_invoice.pdf", bad_pdf)],
    )
    res = ingest_eml_bytes(store, data, filename="evil.eml", as_of=AS_OF)
    reasons = {r["reason"] for r in store.open_reviews()}
    assert "unsafe_document" in reasons
    assert "unsafe_document" in res["issues"]
    # The attachment was never parsed or stored as a document.
    assert store.scalar("SELECT COUNT(*) FROM documents WHERE kind='invoice_pdf'") == 0


def test_corrupt_pdf_file_raises(tmp_path):
    p = tmp_path / "corrupt.pdf"
    p.write_bytes(b"%PDF-1.7\nrandom garbage that is not a real pdf")
    with pytest.raises(UnsafeDocumentError):
        extract_pdf_file(str(p))


def test_later_delivery_email_auto_resolves_estimated_deadline_and_keeps_history(store):
    # Typical real-world order: confirmation (with items, no delivery date) arrives first.
    data1 = eml_bytes(
        "Amazon.in <order-update@amazon.in>",
        "Your Amazon.in order #450-1111111-1111111 has been confirmed",
        "Order ID: 450-1111111-1111111\nOrder Date: 2026-12-12\nSold by: Appario Retail (marketplace)\n\n1. Sony WH-1000XM5 Wireless Headphones (SKU: B09XS7JWHH)  Qty: 1  Price: Rs. 24,990.00\nTotal: Rs. 24,990.00\n",
    )
    r1 = ingest_eml_bytes(store, data1, filename="confirm_first.eml", as_of=AS_OF)
    assert r1["status"] == "ok"
    first = [d for d in store.current_deadlines(order_id=r1["order_id"]) if d["kind"] == "RETURN"][0]
    assert first["due_date"] == "2026-12-19" and first["status"] == "NEEDS_CONFIRMATION"  # estimated from order date
    assert first["id"] in r1["deadlines_created"]
    assert any(r["reason"] == "delivery_missing_estimated" for r in store.open_reviews("deadline"))

    # Delivery email arrives two days later → provisional estimated versions are superseded
    data2 = eml_bytes(
        "Amazon.in <shipment-tracking@amazon.in>",
        "Delivered: Your Amazon.in order #450-1111111-1111111",
        "Order ID: 450-1111111-1111111\nYour package was delivered on 2026-12-14\n",
    )
    r2 = ingest_eml_bytes(store, data2, filename="delivered_later.eml", as_of=AS_OF)
    current = {d["kind"]: d for d in store.current_deadlines(order_id=r1["order_id"])}
    assert current["RETURN"]["due_date"] == "2026-12-21" and current["RETURN"]["status"] == "RESOLVED"
    assert current["WARRANTY"]["due_date"] == "2027-12-14" and current["WARRANTY"]["status"] == "RESOLVED"
    assert current["RETURN"]["version_seq"] == 2 and current["RETURN"]["supersedes_id"] == first["id"]
    # old provisional rows are preserved intact
    old = store.get_deadline(first["id"])
    assert old["due_date"] == "2026-12-19" and old["status"] == "NEEDS_CONFIRMATION"
    # the provisional review item and its pending reminders are resolved/cancelled, and the recompute is audited
    assert not [r for r in store.open_reviews("deadline") if r["entity_id"] == first["id"]]
    actions = [a["action"] for a in store.audit_list(entity_id=r1["order_id"])]
    assert "deadline.auto_recomputed" in actions
    assert len(r2["deadlines_created"]) == 2

    # A later CONFLICTING delivery email must NOT auto-move resolved deadlines (pinned; verified in other test)
    data3 = eml_bytes(
        "Amazon.in <shipment-tracking@amazon.in>",
        "Delivered: Your Amazon.in order #450-1111111-1111111 (update)",
        "Order ID: 450-1111111-1111111\nYour package was delivered on 2026-12-16\n",
    )
    ingest_eml_bytes(store, data3, filename="conflict_later.eml", as_of=AS_OF)
    still = [d for d in store.current_deadlines(order_id=r1["order_id"]) if d["kind"] == "RETURN"][0]
    assert still["id"] == current["RETURN"]["id"] and still["due_date"] == "2026-12-21"


def test_mbox_archive_ingestion_clusters_and_dedupes(store, tmp_path):
    import mailbox
    from email import message_from_bytes

    from cover.ingestion.pipeline import ingest_mbox

    mbox_path = tmp_path / "takeout.mbox"
    mb = mailbox.mbox(str(mbox_path))
    for name in ("amazon_order_confirmation.eml", "amazon_delivery.eml", "amazon_invoice.eml"):
        mb.add(message_from_bytes((EMAILS / name).read_bytes(), policy=__import__("email").policy.default))
    mb.flush()
    mb.close()

    results = ingest_mbox(store, str(mbox_path), as_of=AS_OF)
    assert len(results) == 3
    assert all(r.get("order_id") for r in results)
    assert len({r["order_id"] for r in results}) == 1  # three messages → one clustered order
    assert store.scalar("SELECT COUNT(*) FROM orders") == 1
    assert store.scalar("SELECT COUNT(*) FROM line_items") == 1
    deadlines = store.current_deadlines()
    assert len(deadlines) == 2
    ret = [d for d in deadlines if d["kind"] == "RETURN"][0]
    assert ret["due_date"] == "2026-12-21" and ret["status"] == "RESOLVED"

    # Re-importing the mailbox is a no-op for orders/items/deadlines/documents.
    before = (
        store.scalar("SELECT COUNT(*) FROM orders"),
        store.scalar("SELECT COUNT(*) FROM line_items"),
        store.scalar("SELECT COUNT(*) FROM documents"),
        store.scalar("SELECT COUNT(*) FROM deadline_versions"),
    )
    ingest_mbox(store, str(mbox_path), as_of=AS_OF)
    after = (
        store.scalar("SELECT COUNT(*) FROM orders"),
        store.scalar("SELECT COUNT(*) FROM line_items"),
        store.scalar("SELECT COUNT(*) FROM documents"),
        store.scalar("SELECT COUNT(*) FROM deadline_versions"),
    )
    assert after == before


def test_invoice_plan_lines_become_entitlements_not_products(store):
    from cover.entitlements import evaluate_entitlements, list_entitlements

    data = eml_bytes(
        "Amazon.in <order-update@amazon.in>",
        "Order confirmed: 460-1111111-2222222",
        "Order ID: 460-1111111-2222222\nOrder Date: 2026-12-01\nSold by: Appario Retail (marketplace)\n\n"
        "1. Apple MacBook Air M2 Laptop (SKU: B0B3C2FQ2P)  Qty: 1  Price: Rs. 89,990.00\n"
        "2. 1 Year Extended Warranty for Laptop (SKU: EXT-1YR)  Qty: 1  Price: Rs. 2,999.00\n"
        "3. 2 Years Accidental Damage Protection (SKU: ADP-2YR)  Qty: 1  Price: Rs. 4,999.00\n"
        "Total: Rs. 97,988.00\nDelivered on 2026-12-02\n",
    )
    r = ingest_eml_bytes(store, data, filename="laptop_with_plans.eml", as_of=AS_OF)
    assert r["status"] == "ok", (r["status"], r["issues"], r["review_item_ids"])
    assert r["issues"] == []
    # only the laptop is a physical product line item
    assert len(r["line_items_created"]) == 1
    li = store.get_line_item(r["line_items_created"][0])
    assert li["category"] == "laptops" and li["raw_name"].startswith("Apple MacBook Air")
    assert store.scalar("SELECT COUNT(*) FROM line_items") == 1
    # the two plan lines were attached to the laptop as entitlements
    assert len(r["entitlements_created"]) == 2
    ents = {e["kind"]: e for e in list_entitlements(store, li["id"])}
    assert set(ents) == {"extended", "adp"}
    assert ents["extended"]["term_months"] == 12 and ents["adp"]["term_months"] == 24
    assert ents["extended"]["needs_review"] == 0 and ents["adp"]["needs_review"] == 0
    assert ents["extended"]["source"] == "invoice_line_item"
    assert "1 Year Extended Warranty" in ents["extended"]["clause"]
    assert "2 Years Accidental Damage Protection" in ents["adp"]["clause"]

    # the auto-detected entitlements feed the existing eligibility matrix
    defect = evaluate_entitlements(store, li["id"], "defect", incident_month=8)
    assert defect["recommended_kinds"] == ["extended"]
    matrix = {m["kind"]: m for m in defect["matrix"]}
    assert matrix["extended"]["eligible"] == "eligible" and matrix["adp"]["eligible"] == "excluded"
    accidental = evaluate_entitlements(store, li["id"], "accidental", incident_month=5)
    assert accidental["recommended_kinds"] == ["adp"]

    # re-ingest is a no-op; entitlements are not duplicated
    r2 = ingest_eml_bytes(store, data, filename="laptop_with_plans.eml", as_of=AS_OF)
    assert r2["status"] == "no_changes"
    assert store.scalar("SELECT COUNT(*) FROM entitlements") == 2


def test_plan_line_with_unknown_term_is_flagged_not_invented(store):
    data = eml_bytes(
        "Amazon.in <order-update@amazon.in>",
        "Order confirmed: 461-1111111-2222222",
        "Order ID: 461-1111111-2222222\nOrder Date: 2026-12-01\nSold by: Appario Retail (marketplace)\n\n"
        "1. Apple MacBook Air M2 Laptop (SKU: B0B3C2FQ2P)  Qty: 1  Price: Rs. 89,990.00\n"
        "2. Extended Warranty for Laptop (SKU: EXT-X)  Qty: 1  Price: Rs. 1,999.00\n"
        "Total: Rs. 91,989.00\nDelivered on 2026-12-02\n",
    )
    r = ingest_eml_bytes(store, data, filename="plan_no_term.eml", as_of=AS_OF)
    assert r["status"] == "needs_review"
    assert "entitlement_term_unknown" in r["issues"]
    assert store.scalar("SELECT COUNT(*) FROM entitlements") == 0  # no invented 12-month term
    assert store.scalar("SELECT COUNT(*) FROM line_items") == 1
    review = [x for x in store.open_reviews("extraction") if x["reason"] == "entitlement_term_unknown"]
    assert len(review) == 1 and "Extended Warranty for Laptop" in review[0]["payload"]


def test_plan_line_on_multi_product_invoice_uses_name_match_or_flags(store):
    # plan mentions "Laptop" → attaches to the laptop, not the first (headphones) item
    data = eml_bytes(
        "Amazon.in <order-update@amazon.in>",
        "Order confirmed: 462-1111111-2222222",
        "Order ID: 462-1111111-2222222\nOrder Date: 2026-12-01\nSold by: Appario Retail (marketplace)\n\n"
        "1. Sony WH-1000XM5 Wireless Headphones (SKU: B09XS7JWHH)  Qty: 1  Price: Rs. 24,990.00\n"
        "2. Apple MacBook Air M2 Laptop (SKU: B0B3C2FQ2P)  Qty: 1  Price: Rs. 89,990.00\n"
        "3. 2 Year Extended Warranty for Laptop (SKU: EXT-2YR)  Qty: 1  Price: Rs. 3,999.00\n"
        "Total: Rs. 1,18,979.00\nDelivered on 2026-12-02\n",
    )
    r = ingest_eml_bytes(store, data, filename="multi_with_plan.eml", as_of=AS_OF)
    assert r["status"] == "ok", (r["issues"], r["review_item_ids"])
    assert len(r["entitlements_created"]) == 1
    ent = store.one("SELECT * FROM entitlements WHERE id=?", (r["entitlements_created"][0],))
    laptop = [li for li in store.line_items(r["order_id"]) if li["category"] == "laptops"][0]
    assert ent["line_item_id"] == laptop["id"] and ent["term_months"] == 24 and ent["needs_review"] == 0

    # a plan with no product keyword on a multi-product invoice attaches provisionally and asks for review
    data2 = eml_bytes(
        "Amazon.in <order-update@amazon.in>",
        "Order confirmed: 463-1111111-2222222",
        "Order ID: 463-1111111-2222222\nOrder Date: 2026-12-01\nSold by: Appario Retail (marketplace)\n\n"
        "1. Sony WH-1000XM5 Wireless Headphones (SKU: B09XS7JWHH)  Qty: 1  Price: Rs. 24,990.00\n"
        "2. Apple MacBook Air M2 Laptop (SKU: B0B3C2FQ2P)  Qty: 1  Price: Rs. 89,990.00\n"
        "3. 1 Year Protection Plan (SKU: PROT-1YR)  Qty: 1  Price: Rs. 2,999.00\n"
        "Total: Rs. 1,17,979.00\nDelivered on 2026-12-02\n",
    )
    r2 = ingest_eml_bytes(store, data2, filename="multi_ambiguous_plan.eml", as_of=AS_OF)
    assert r2["status"] == "needs_review"
    assert "entitlement_target_ambiguous" in r2["issues"]
    ent2 = store.one("SELECT * FROM entitlements WHERE id=?", (r2["entitlements_created"][0],))
    assert ent2["kind"] == "paid_plan" and ent2["term_months"] == 12 and ent2["needs_review"] == 1


def test_invoice_no_fallback_matches_existing_order_and_links_doc(store, tmp_path):
    # 1) Invoice PDF creates the order (has order id + invoice no, no delivery date yet)
    doc = pymupdf.open()
    page = doc.new_page()
    lines = [
        "TAX INVOICE",
        "Amazon.in",
        "Order ID: 430-1234567-7654321",
        "Invoice No: IN-FALLBACK-77",
        "Order Date: 2026-12-10",
        "Sold by: Appario Retail (marketplace)",
        "1. Echo Dot (5th Gen) Smart Speaker (SKU: B09B8V1LZ3)  Qty: 1  Price: Rs. 4,499.00",
        "Total: Rs. 4,499.00",
    ]
    y = 60
    for ln in lines:
        page.insert_text((40, y), ln, fontsize=9)
        y += 16
    pdf_bytes = doc.tobytes()
    doc.close()
    r1 = ingest_pdf_bytes(store, pdf_bytes, filename="invoice_fb.pdf", as_of=AS_OF)
    assert r1["order_id"] and r1["matched_by"] == "order_ref"
    order_id = r1["order_id"]
    assert store.get_order(order_id)["invoice_no"] == "IN-FALLBACK-77"

    # 2) A delivery email with NO order id but the same invoice number matches by (merchant, invoice_no)
    data = eml_bytes(
        "Amazon.in <shipment-tracking@amazon.in>",
        "Delivered: your order",
        "Your package was delivered on 2026-12-15.\nInvoice No: IN-FALLBACK-77\n",
    )
    r2 = ingest_eml_bytes(store, data, filename="delivery_no_orderid.eml", as_of=AS_OF)
    assert "missing_order_id" not in (r2["issues"] or [])
    assert r2["order_id"] == order_id
    assert r2["matched_by"] == "invoice_no"
    assert store.scalar("SELECT COUNT(*) FROM orders") == 1
    assert store.scalar("SELECT COUNT(*) FROM delivery_events WHERE order_id=? AND delivered_at='2026-12-15'", (order_id,)) == 1
    # email document is linked to the order after resolution
    email_sha = store.scalar("SELECT sha256 FROM documents WHERE filename='delivery_no_orderid.eml'")
    assert store.one("SELECT order_id FROM documents WHERE sha256=?", (email_sha,))["order_id"] == order_id
    assert not [r for r in store.open_reviews() if r["reason"] == "missing_order_id"]

    # 3) A different order id reusing the same invoice number is flagged as a conflict
    data2 = eml_bytes(
        "Amazon.in <order-update@amazon.in>",
        "Invoice for your order #431-9999999-1111111",
        "Order ID: 431-9999999-1111111\nInvoice No: IN-FALLBACK-77\nOrder Date: 2026-12-11\n1. Echo Dot (5th Gen) Smart Speaker (SKU: B09B8V1LZ3)  Qty: 1  Price: Rs. 4,499.00\n",
    )
    r3 = ingest_eml_bytes(store, data2, filename="dup_invoice.eml", as_of=AS_OF)
    assert "invoice_no_conflict" in r3["issues"]
    assert any(r["reason"] == "invoice_no_conflict" for r in store.open_reviews("extraction"))


def test_total_mismatch_flags_review_unless_adjustments_present(store):
    # items sum 1500 vs total 2000 with no tax/discount/shipping lines → flagged
    data = eml_bytes(
        "Amazon.in <order-update@amazon.in>",
        "Order confirmed: 440-1111111-2222222",
        "Order ID: 440-1111111-2222222\nOrder Date: 2026-12-12\nSold by: Appario Retail (marketplace)\n\n1. Echo Dot (5th Gen) Smart Speaker (SKU: B09B8V1LZ3)  Qty: 1  Price: Rs. 1,500.00\nTotal: Rs. 2,000.00\nDelivered on 2026-12-14\n",
    )
    r1 = ingest_eml_bytes(store, data, filename="mismatch.eml", as_of=AS_OF)
    assert r1["status"] == "needs_review"
    assert "total_mismatch" in r1["issues"]
    assert any(r["reason"] == "total_mismatch" and r["entity_id"] == r1["order_id"] for r in store.open_reviews("extraction"))
    # the order still got its item + deadlines from the other facts; mismatch is visible for review
    assert len(r1["line_items_created"]) == 1 and len(r1["deadlines_created"]) == 2

    # same numbers but GST line explains the difference → not flagged as mismatch
    data2 = eml_bytes(
        "Amazon.in <order-update@amazon.in>",
        "Order confirmed: 441-1111111-3333333",
        "Order ID: 441-1111111-3333333\nOrder Date: 2026-12-12\nSold by: Appario Retail (marketplace)\n\n1. Echo Dot (5th Gen) Smart Speaker (SKU: B09B8V1LZ3)  Qty: 1  Price: Rs. 1,500.00\nGST: Rs. 500.00\nTotal: Rs. 2,000.00\nDelivered on 2026-12-14\n",
    )
    r2 = ingest_eml_bytes(store, data2, filename="adjusted.eml", as_of=AS_OF)
    assert r2["status"] == "ok"
    assert "total_mismatch" not in r2["issues"]
    assert not [r for r in store.open_reviews("extraction") if r["reason"] == "total_mismatch" and r["entity_id"] == r2["order_id"]]


def test_delivery_conflict_from_emails_flags_deadline(store):
    # Confirmation declares delivery 2026-12-14; a later delivery email says 2026-12-16.
    base = eml_bytes(
        "Amazon.in <order-update@amazon.in>",
        "Order confirmed #420-0000000-0000000",
        "Order ID: 420-0000000-0000000\nOrder Date: 2026-12-12\nSold by: Appario Retail (marketplace)\n\n1. Sony WH-1000XM5 Wireless Headphones (SKU: B09XS7JWHH)  Qty: 1  Price: Rs. 24,990.00\nTotal: Rs. 24,990.00\nDelivered on 2026-12-14\n",
    )
    ingest_eml_bytes(store, base, filename="a.eml", as_of=AS_OF)
    ret = [d for d in store.current_deadlines() if d["kind"] == "RETURN"][0]
    assert ret["status"] == "RESOLVED" and ret["due_date"] == "2026-12-21"
    # conflicting later delivery event arrives → not silently applied to existing deadline (pinned)
    late = eml_bytes(
        "Amazon.in <shipment-tracking@amazon.in>",
        "Delivered: Your Amazon.in order #420-0000000-0000000",
        "Order ID: 420-0000000-0000000\nYour package was delivered on 2026-12-16\n",
    )
    ingest_eml_bytes(store, late, filename="b.eml", as_of=AS_OF)
    # Existing deadline stays pinned (not recomputed automatically)
    assert store.current_deadline(ret["line_item_id"], "RETURN")["id"] == ret["id"]
    # Delivery ledger now shows conflict; explicit recompute flags it
    from cover.deadlines import compute_deadlines_for_order, get_delivery_info

    info = get_delivery_info(store, ret["order_id"], ret["line_item_id"])
    assert info["conflict"] is True and info["dates_seen"] == ["2026-12-14", "2026-12-16"]
    res = compute_deadlines_for_order(store, ret["order_id"], as_of=AS_OF, recompute=True)
    new_ret = [d for d in res["deadlines"] if d["kind"] == "RETURN"][0]
    assert new_ret["status"] == "NEEDS_CONFIRMATION"
    assert new_ret["due_date"] == "2026-12-21"  # earliest delivery used conservatively
    assert "Conflicting delivery dates" in (new_ret["notice"] or "")
