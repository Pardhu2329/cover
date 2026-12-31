"""Ingestion pipeline: email (eml) / invoice PDF → clustered Order + facts + deadlines.

Guarantees:
  * the same transaction appearing in confirmation / delivery / invoice emails
    clusters into one Order (keyed on merchant + order id; invoice attachment is a
    document under the order, never a new purchase);
  * documents and delivery events are deduplicated (sha256, natural keys);
  * unknown/unsafe inputs produce flagged review items, never silent guesses.
"""
from __future__ import annotations

import hashlib
import os
import re
from datetime import date
from email import policy as email_policy
from email.parser import BytesParser
from email.utils import parseaddr
from typing import Any

from bs4 import BeautifulSoup

from ..catalog import normalize_product
from ..deadlines import add_delivery_event, compute_deadlines_for_order
from ..entitlements import add_entitlement
from ..orders import _update_order, add_line_item, get_or_create_order
from ..store import Store
from ..util import fmt_date, loads, new_id, sha256_bytes, truncate, utcnow
from .parsers import extract_invoice
from .ocr import OCRUnavailableError, detect_image_ext, extract_image_bytes
from ..llm_fallback import apply_invoice_llm_fallback
from .sandbox import UnsafeDocumentError, extract_pdf_bytes

MAX_EML_BYTES = 10 * 1024 * 1024
MAX_ATTACHMENTS = 10


def _today(as_of: Any = None) -> str:
    return fmt_date(as_of) if as_of else date.today().isoformat()


def _html_to_text(html: str) -> str:
    soup = BeautifulSoup(html or "", "html.parser")
    for tag in soup(["script", "style", "head"]):
        tag.decompose()
    return soup.get_text("\n")


def parse_eml_bytes(data: bytes) -> dict[str, Any]:
    """Parse RFC822 bytes → headers, text body, attachment list."""
    msg = BytesParser(policy=email_policy.default).parsebytes(data)
    _display, from_addr = parseaddr(str(msg.get("From", "")))
    subject = str(msg.get("Subject", ""))
    body_parts: list[str] = []
    attachments: list[dict[str, Any]] = []
    for part in msg.walk():
        if part.is_multipart():
            continue
        filename = part.get_filename()
        payload = part.get_payload(decode=True)
        if payload is None:
            try:
                payload = str(part.get_content()).encode("utf-8", "replace")
            except Exception:  # noqa: BLE001
                payload = b""
        ctype = part.get_content_type()
        if filename:
            if len(attachments) < MAX_ATTACHMENTS:
                attachments.append({"filename": filename, "content_type": ctype, "data": payload})
            continue
        if ctype == "text/plain":
            charset = part.get_content_charset() or "utf-8"
            body_parts.append(payload.decode(charset, errors="replace"))
        elif ctype == "text/html":
            charset = part.get_content_charset() or "utf-8"
            body_parts.append(_html_to_text(payload.decode(charset, errors="replace")))
    return {
        "from_addr": from_addr,
        "subject": subject,
        "message_id": str(msg.get("Message-ID", "")) or None,
        "date_header": str(msg.get("Date", "")) or None,
        "body_text": "\n".join(p for p in body_parts if p.strip()),
        "attachments": attachments,
    }


def _add_document(
    store: Store,
    *,
    sha256: str,
    filename: str | None,
    kind: str,
    source: str,
    order_id: str | None,
    size_bytes: int | None = None,
    stored_path: str | None = None,
) -> tuple[str | None, bool]:
    """Insert a document row if this hash is new. Returns (doc_id, was_added)."""
    existing = store.one("SELECT id, order_id FROM documents WHERE sha256=?", (sha256,))
    if existing:
        if order_id and not existing.get("order_id"):
            store.execute("UPDATE documents SET order_id=? WHERE id=?", (order_id, existing["id"]))
        return existing["id"], False
    did = new_id("doc")
    store.execute(
        "INSERT INTO documents(id, order_id, sha256, filename, kind, source, stored_path, size_bytes, received_at) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (did, order_id, sha256, filename, kind, source, stored_path, size_bytes, utcnow()),
    )
    return did, True


def _persist_extraction(
    store: Store,
    extraction: dict[str, Any],
    *,
    email_kind: str,
    delivery_source: str,
    pending_documents: list[dict[str, Any]],
    email_document: dict[str, Any] | None,
    actor: str,
    as_of: Any,
    review_reasons_extra: list[str] | None = None,
) -> dict[str, Any]:
    """Persist extracted facts into Order/LineItems/Delivery/Documents/Deadlines."""
    review_ids: list[str] = []
    extra = list(review_reasons_extra or [])
    issues: list[str] = list(extraction.get("issues") or []) + extra
    summary: dict[str, Any] = {
        "status": "ok",
        "order_id": None,
        "merchant": extraction["merchant"],
        "email_kind": email_kind,
        "order_created": False,
        "matched_by": "order_ref",
        "line_items_created": [],
        "entitlements_created": [],
        "delivery_events_added": [],
        "documents_added": [],
        "deadlines_created": [],
        "issues": issues,
        "review_item_ids": review_ids,
        "extraction": extraction,
    }
    email_sha = None
    if email_document:
        did, added = _add_document(store, order_id=None, **email_document)
        if added and did:
            summary["documents_added"].append(did)
        email_sha = email_document.get("sha256")

    merchant = extraction["merchant"]
    order_id = extraction.get("order_id")
    order: dict[str, Any] | None = None
    created = False
    matched_by = "order_ref"
    if not order_id:
        # Identity resolution fallback: (merchant, invoice_no) when the order id was
        # not captured (docs/DESIGN_QA.md Round 1 Q17). Never guess beyond that.
        inv_no = extraction.get("invoice_no")
        if inv_no and merchant not in (None, "unknown"):
            order = store.one("SELECT * FROM orders WHERE merchant=? AND invoice_no=?", (merchant, inv_no))
            if order is not None:
                matched_by = "invoice_no"
        if order is None:
            rid = store.add_review(
                "extraction",
                "missing_order_id",
                "email",
                email_document.get("filename") if email_document else None,
                payload={"issues": issues, "filename": email_document.get("filename") if email_document else None, "invoice_no": extraction.get("invoice_no")},
            )
            review_ids.append(rid)
            summary["status"] = "needs_review"
            return summary
        order_id = order["id"]
        issues = [i for i in issues if i != "missing_order_id"]
        summary["issues"] = issues
    if order is None:
        order, created = get_or_create_order(
            store,
            merchant=merchant,
            order_ref=order_id,
            ordered_at=extraction.get("ordered_at"),
            currency=extraction.get("currency") or "INR",
            total_cents=extraction.get("total_cents"),
            invoice_no=extraction.get("invoice_no"),
            invoice_date=extraction.get("invoice_date"),
            actor=actor,
        )
    order_id = order["id"]
    summary["order_id"] = order_id
    summary["order_created"] = created
    summary["matched_by"] = matched_by
    if email_document:
        # Link the email document to the order now that it is known.
        store.execute(
            "UPDATE documents SET order_id=? WHERE sha256=? AND order_id IS NULL",
            (order_id, email_document.get("sha256")),
        )
    inv_no = extraction.get("invoice_no")
    if inv_no:
        dup = store.one("SELECT * FROM orders WHERE merchant=? AND invoice_no=? AND id<>?", (merchant, inv_no, order_id))
        if dup is not None:
            rid = store.add_review(
                "extraction",
                "invoice_no_conflict",
                "order",
                order_id,
                payload={"invoice_no": inv_no, "other_order_id": dup["id"], "other_order_ref": dup.get("order_ref")},
            )
            review_ids.append(rid)
            issues.append("invoice_no_conflict")

    # Date conflict: an existing order date disagrees with a later document.
    existing_date = order.get("ordered_at")
    new_date = extraction.get("ordered_at")
    if existing_date and new_date and existing_date != new_date:
        rid = store.add_review(
            "extraction",
            "order_date_conflict",
            "order",
            order_id,
            payload={"existing": existing_date, "new": new_date},
        )
        review_ids.append(rid)
        issues.append("order_date_conflict")
    elif not existing_date and new_date:
        _update_order(store, order_id, {"ordered_at": fmt_date(new_date)}, actor)
        order = store.get_order(order_id) or order

    # Invoice date: fill when missing (used by invoice-date anchored policies such as
    # DMart Ready); a conflicting invoice date from a later document is flagged.
    existing_inv_date = order.get("invoice_date")
    new_inv_date = extraction.get("invoice_date")
    if existing_inv_date and new_inv_date and existing_inv_date != new_inv_date:
        rid = store.add_review(
            "extraction",
            "invoice_date_conflict",
            "order",
            order_id,
            payload={"existing": existing_inv_date, "new": new_inv_date},
        )
        review_ids.append(rid)
        issues.append("invoice_date_conflict")
    elif not existing_inv_date and new_inv_date:
        _update_order(store, order_id, {"invoice_date": fmt_date(new_inv_date)}, actor)
        order = store.get_order(order_id) or order

    def _resolve_open(reason: str) -> None:
        for rev in store.all(
            "SELECT id FROM review_items WHERE state='open' AND kind='extraction' AND reason=? AND entity_id=?",
            (reason, order_id),
        ):
            store.resolve_review(rev["id"], "resolved by later document")

    # A delivery document parsed first may have flagged a missing order date; once
    # the order has a date (from this or an earlier document) that review is stale.
    if order.get("ordered_at"):
        issues = [i for i in issues if i != "missing_order_date"]
        _resolve_open("missing_order_date")

    # Documents that were parsed alongside this extraction.
    for doc in pending_documents:
        did, added = _add_document(store, order_id=order_id, **doc)
        if added and did:
            summary["documents_added"].append(did)

    # Delivery event (order-level). Never overwrite; skip exact repeats.
    delivered_at = extraction.get("delivered_at")
    if delivered_at:
        exists = store.one(
            "SELECT id FROM delivery_events WHERE order_id=? AND line_item_id IS NULL AND delivered_at=? AND source=?",
            (order_id, delivered_at, delivery_source),
        )
        if not exists:
            ev = add_delivery_event(
                store,
                order_id,
                delivered_at,
                source=delivery_source,
                evidence=(extraction.get("evidence") or {}).get("delivered_at"),
                confirmed=True,
                note=f"ingested from {email_kind}",
            )
            summary["delivery_events_added"].append(ev["id"])
    elif email_kind == "delivery" or delivery_source in ("email", "invoice"):
        # A delivery-ish document without a parseable delivery date is a fact gap,
        # not something to guess. Deadlines will fall back conservatively & flagged.
        pass

    # Line items (dedupe by SKU or normalized name inside the same order).
    existing_items = store.line_items(order_id)
    seller_type = extraction.get("seller_type")
    fulfilment = extraction.get("fulfilment")
    region = extraction.get("region")
    for idx, item in enumerate(extraction.get("line_items") or []):
        sku = item.get("sku")
        dup = None
        for ex in existing_items:
            if sku and ex.get("sku") and ex["sku"].upper() == sku.upper():
                dup = ex
                break
            if ex["raw_name"].strip().lower() == item["raw_name"].strip().lower():
                dup = ex
                break
        if dup is not None:
            continue
        norm = normalize_product(item["raw_name"], sku=sku, gtin=item.get("gtin"), merchant=merchant, store=store)
        li = add_line_item(
            store,
            order_id,
            raw_name=item["raw_name"],
            product_name=norm.get("product_name") or item.get("product_name") or item["raw_name"],
            category=norm.get("category"),
            seller_type=seller_type,
            fulfilment=fulfilment,
            region=region,
            quantity=item.get("quantity", 1),
            unit_price_cents=item.get("unit_price_cents"),
            currency=order.get("currency"),
            sku=sku,
            gtin=norm.get("gtin") or item.get("gtin"),
            model=norm.get("model") or item.get("model"),
            position=len(existing_items),
            match_method=norm.get("match_method") or item.get("match_method") or "unknown",
            match_confidence=norm.get("match_confidence"),
            needs_review=bool(norm.get("needs_review")),
            review_reasons=norm.get("review_reasons"),
            actor=actor,
        )
        existing_items.append(li)
        summary["line_items_created"].append(li["id"])
        for reason in norm.get("review_reasons") or []:
            payload = {"raw_name": item["raw_name"], "sku": sku, "filename": email_document.get("filename") if email_document else None}
            if reason == "product_signal_disagreement":
                payload["signals"] = norm.get("signals")
            rid = store.add_review("extraction", reason, "line_item", li["id"], payload=payload)
            review_ids.append(rid)

    # Plan / warranty lines from the invoice become Entitlements on the product
    # line item (P2-18) instead of bogus products with unknown category.
    plan_stopwords = {"year", "years", "month", "months", "warranty", "extended", "protection", "accidental", "damage", "plan", "seller", "care", "plus", "with", "for", "and", "the", "pack", "total", "premium", "service"}
    for plan in extraction.get("entitlements") or []:
        raw_plan = plan.get("raw_name") or ""
        clause = f"Auto-detected from invoice line: {raw_plan}"
        existing_ent = store.one(
            "SELECT e.id FROM entitlements e JOIN line_items li ON li.id=e.line_item_id WHERE li.order_id=? AND e.clause=?",
            (order_id, clause),
        )
        if existing_ent:
            continue
        term = plan.get("term_months")
        if not term:
            rid = store.add_review(
                "extraction",
                "entitlement_term_unknown",
                "order",
                order_id,
                payload={"raw_name": raw_plan, "sku": plan.get("sku"), "kind": plan.get("kind")},
            )
            review_ids.append(rid)
            issues.append("entitlement_term_unknown")
            continue
        products = store.line_items(order_id)
        if not products:
            rid = store.add_review("extraction", "entitlement_target_missing", "order", order_id, payload={"raw_name": raw_plan})
            review_ids.append(rid)
            issues.append("entitlement_target_missing")
            continue
        target = products[0]
        ambiguous = len(products) > 1
        if len(products) > 1:
            plan_words = set(re.findall(r"[a-z]{4,}", raw_plan.lower())) - plan_stopwords
            best_score, best_item = 0, products[0]
            for prod in products:
                prod_words = set(re.findall(r"[a-z]{4,}", (prod.get("raw_name") or "").lower()))
                score = len(plan_words & prod_words)
                if score > best_score:
                    best_score, best_item = score, prod
            if best_score > 0:
                target, ambiguous = best_item, False
        ent = add_entitlement(
            store,
            target["id"],
            plan["kind"],
            plan.get("provider"),
            int(term),
            start_anchor="purchase",
            clause=clause,
            source="invoice_line_item",
            needs_review=ambiguous,
            actor=actor,
        )
        summary["entitlements_created"].append(ent["id"])
        store.audit(
            actor,
            "entitlement.auto_detected",
            "entitlement",
            ent["id"],
            {"line_item_id": target["id"], "kind": plan["kind"], "term_months": term, "raw_name": raw_plan, "ambiguous_target": ambiguous},
        )
        if ambiguous:
            rid = store.add_review(
                "extraction",
                "entitlement_target_ambiguous",
                "entitlement",
                ent["id"],
                payload={"raw_name": raw_plan, "product_candidates": [p["raw_name"] for p in products], "attached_to": target["id"]},
            )
            review_ids.append(rid)
            issues.append("entitlement_target_ambiguous")

    if merchant == "unknown":
        rid = store.add_review("extraction", "unsupported_merchant", "order", order_id, payload={"order_ref": order_id})
        review_ids.append(rid)
    all_items = store.line_items(order_id)
    if "no_line_items_extracted" in issues:
        if all_items:
            # A later document supplied the items (e.g. invoice after a shipping
            # email); the earlier extraction gap is resolved, not an open issue.
            issues = [i for i in issues if i != "no_line_items_extracted"]
            _resolve_open("no_line_items_extracted")
        else:
            rid = store.add_review("extraction", "no_line_items_extracted", "order", order_id, payload={"email_kind": email_kind})
            review_ids.append(rid)
    if "total_mismatch" in issues:
        item_sum = sum(int(i.get("unit_price_cents") or 0) * int(i.get("quantity") or 1) for i in existing_items)
        rid = store.add_review(
            "extraction",
            "total_mismatch",
            "order",
            order_id,
            payload={
                "items_sum_cents": item_sum,
                "total_cents": extraction.get("total_cents"),
                "detail": (extraction.get("evidence") or {}).get("totals_check"),
            },
        )
        review_ids.append(rid)

    # Deadlines: only when we have a purchase date + at least one line item.
    order = store.get_order(order_id) or order
    if order.get("ordered_at") and store.line_items(order_id):
        # If deadlines were provisionally computed from an estimated anchor (no
        # delivery date yet) and a confirmed delivery event just arrived, append
        # fresh versions automatically. Deadlines anchored on a real delivery date
        # stay pinned (a conflicting later delivery event never moves them silently).
        auto_recompute = False
        estimated_ids: list[str] = []
        if summary["delivery_events_added"]:
            for cur in store.current_deadlines(order_id=order_id):
                trace = loads(cur.get("rule_trace"), {}) or {}
                if (trace.get("anchor") or {}).get("estimated"):
                    estimated_ids.append(cur["id"])
            auto_recompute = bool(estimated_ids)
        result = compute_deadlines_for_order(store, order_id, as_of=_today(as_of), recompute=auto_recompute, actor=actor)
        summary["deadlines_created"] = [r["id"] for r in result["created"]]
        if auto_recompute:
            for old_id in estimated_ids:
                for rev in store.all("SELECT id FROM review_items WHERE state='open' AND entity_id=?", (old_id,)):
                    store.resolve_review(rev["id"], "auto-recomputed after delivery date arrived")
                store.execute(
                    "UPDATE reminders SET state='cancelled', last_error=? WHERE deadline_version_id=? AND state='pending'",
                    ("superseded: delivery date arrived", old_id),
                )
            store.audit(
                actor,
                "deadline.auto_recomputed",
                "order",
                order_id,
                {"reason": "delivery_date_arrived", "superseded_estimated_deadline_ids": estimated_ids, "created_deadline_ids": summary["deadlines_created"]},
            )
        for issue in result["issues"]:
            issues.append(issue["reason"])
    elif not order.get("ordered_at") and "missing_order_date" in issues:
        rid = store.add_review("extraction", "missing_order_date", "order", order_id, payload={"email_kind": email_kind})
        review_ids.append(rid)

    summary["issues"] = issues
    changed = bool(
        summary["order_created"]
        or summary["line_items_created"]
        or summary["entitlements_created"]
        or summary["delivery_events_added"]
        or summary["documents_added"]
        or summary["deadlines_created"]
    )
    if not changed and not review_ids and not issues:
        summary["status"] = "no_changes"
    elif review_ids or any(i in ("missing_order_date", "unsupported_merchant", "order_date_conflict") for i in issues):
        summary["status"] = "needs_review" if review_ids else "ok"
    return summary


def _record_llm_fallback(store: Store, extraction: dict[str, Any], summary: dict[str, Any], actor: str) -> None:
    if not extraction.get("llm_fallback_used") and not extraction.get("llm_fallback_error"):
        return
    used = bool(extraction.get("llm_fallback_used"))
    reason = "llm_fallback_used" if used else "llm_fallback_failed"
    payload = {
        "llm_fallback": extraction.get("llm_fallback"),
        "error": extraction.get("llm_fallback_error"),
        "filename": summary.get("filename"),
    }
    rid = store.add_review("extraction", reason, "order", summary.get("order_id"), payload=payload)
    summary["review_item_ids"].append(rid)
    summary["issues"] = list(summary.get("issues") or [])
    if reason not in summary["issues"]:
        summary["issues"].append(reason)
    if summary.get("status") == "ok":
        summary["status"] = "needs_review"
    store.audit(actor, f"ingestion.{reason}", "order", summary.get("order_id"), payload)


def ingest_eml_bytes(
    store: Store,
    data: bytes,
    *,
    filename: str = "email.eml",
    stored_path: str | None = None,
    actor: str = "ingest",
    as_of: Any = None,
    llm_fallback: bool = False,
) -> dict[str, Any]:
    if len(data) > MAX_EML_BYTES:
        raise ValueError(f"email too large: {len(data)} bytes")
    parsed = parse_eml_bytes(data)
    attachments = parsed["attachments"]
    pdf_attachments = [a for a in attachments if a["filename"].lower().endswith(".pdf") or a["content_type"] == "application/pdf"]

    segments: list[str] = []
    if parsed["body_text"].strip():
        segments.append(parsed["body_text"])
    pending_documents: list[dict[str, Any]] = []
    extra_issues: list[str] = []
    review_ids: list[str] = []
    for att in pdf_attachments:
        sha = sha256_bytes(att["data"])
        already = store.one("SELECT id FROM documents WHERE sha256=?", (sha,))
        if already:
            continue  # attachment bytes already ingested; dedupe
        try:
            extracted = extract_pdf_bytes(att["data"], filename=att["filename"])
        except UnsafeDocumentError as exc:
            rid = store.add_review(
                "document",
                "unsafe_document",
                "email",
                att["filename"],
                payload={"error": str(exc), "size": len(att["data"])},
            )
            review_ids.append(rid)
            extra_issues.append("unsafe_document")
            store.audit(actor, "ingestion.document.rejected", "document", att["filename"], {"error": str(exc)})
            continue
        segments.append("\n".join(extracted["pages"]))
        archived_path = store.archive_document(att["data"], sha, ".pdf")
        pending_documents.append(
            {
                "sha256": sha,
                "filename": att["filename"],
                "kind": "invoice_pdf",
                "source": "email_attachment",
                "size_bytes": len(att["data"]),
                "stored_path": archived_path,
            }
        )

    combined_text = "\n".join(s for s in segments if s and s.strip())
    extraction = extract_invoice(
        combined_text,
        from_addr=parsed["from_addr"],
        subject=parsed["subject"],
        attachment_names=[a["filename"] for a in attachments],
    )
    # A PDF attachment named/subject with invoice should classify as invoice even
    # if the body text alone would look like a confirmation.
    if any("invoice" in a["filename"].lower() for a in pdf_attachments):
        extraction["email_kind"] = "invoice"
    if extra_issues:
        extraction["issues"] = list(extraction.get("issues") or []) + extra_issues
    if llm_fallback:
        extraction = apply_invoice_llm_fallback(combined_text, extraction)
    email_kind = extraction["email_kind"]
    delivery_source = "invoice" if email_kind == "invoice" else "email"

    email_sha = sha256_bytes(data)
    email_doc = {
        "sha256": email_sha,
        "filename": filename,
        "kind": "email",
        "source": "eml",
        "size_bytes": len(data),
        "stored_path": stored_path or store.archive_document(data, email_sha, ".eml"),
    }
    summary = _persist_extraction(
        store,
        extraction,
        email_kind=email_kind,
        delivery_source=delivery_source,
        pending_documents=pending_documents,
        email_document=email_doc,
        actor=actor,
        as_of=as_of,
        review_reasons_extra=[],
    )
    for rid in review_ids:
        summary["review_item_ids"].append(rid)
    if review_ids:
        summary["status"] = "needs_review"
    summary["filename"] = filename
    _record_llm_fallback(store, extraction, summary, actor)
    return summary


def ingest_email_file(store: Store, path: str, *, actor: str = "ingest", as_of: Any = None, llm_fallback: bool = False) -> dict[str, Any]:
    with open(path, "rb") as fh:
        data = fh.read(MAX_EML_BYTES + 1)
    return ingest_eml_bytes(store, data, filename=os.path.basename(path), stored_path=os.path.abspath(path), actor=actor, as_of=as_of, llm_fallback=llm_fallback)


def ingest_pdf_bytes(
    store: Store,
    data: bytes,
    *,
    filename: str = "invoice.pdf",
    stored_path: str | None = None,
    actor: str = "ingest",
    as_of: Any = None,
    llm_fallback: bool = False,
) -> dict[str, Any]:
    sha = sha256_bytes(data)
    existing = store.one("SELECT id, order_id FROM documents WHERE sha256=?", (sha,))
    if existing and existing.get("order_id"):
        return {
            "status": "no_changes",
            "order_id": existing["order_id"],
            "merchant": None,
            "email_kind": "invoice",
            "order_created": False,
            "line_items_created": [],
            "delivery_events_added": [],
            "documents_added": [],
            "deadlines_created": [],
            "issues": [],
            "review_item_ids": [],
            "extraction": None,
            "filename": filename,
            "duplicate_document": True,
        }
    extracted = extract_pdf_bytes(data, filename=filename)
    text = "\n".join(extracted["pages"])
    extraction = extract_invoice(text, from_addr="", subject="", attachment_names=[filename])
    if llm_fallback:
        extraction = apply_invoice_llm_fallback(text, extraction)
    if extraction["email_kind"] not in ("invoice", "order_confirmation"):
        extraction["email_kind"] = "invoice"
    email_kind = extraction["email_kind"]
    if stored_path is None:
        stored_path = store.archive_document(data, sha, ".pdf")
    doc = {
        "sha256": sha,
        "filename": filename,
        "kind": "invoice_pdf",
        "source": "pdf_upload",
        "size_bytes": len(data),
        "stored_path": stored_path,
    }
    summary = _persist_extraction(
        store,
        extraction,
        email_kind=email_kind,
        delivery_source="invoice",
        pending_documents=[doc],
        email_document=None,
        actor=actor,
        as_of=as_of,
    )
    summary["filename"] = filename
    _record_llm_fallback(store, extraction, summary, actor)
    return summary


def ingest_image_bytes(
    store: Store,
    data: bytes,
    *,
    filename: str = "receipt.png",
    stored_path: str | None = None,
    actor: str = "ingest",
    as_of: Any = None,
    ocr_engine: Any = None,
    use_llm: bool = False,
) -> dict[str, Any]:
    """OCR a receipt/screenshot image (sandboxed worker), then parse like an invoice.

    OCR output is untrusted extraction input: the pipeline always adds a human
    review item ``ocr_extraction_used`` (plus normal extraction/deadline reviews),
    and optional LLM fallback can fill remaining missing fields with review.
    """
    ext = detect_image_ext(data)
    sha = sha256_bytes(data)
    existing = store.one("SELECT id, order_id FROM documents WHERE sha256=?", (sha,))
    if existing and existing.get("order_id"):
        return {
            "status": "no_changes",
            "order_id": existing["order_id"],
            "merchant": None,
            "email_kind": "invoice",
            "order_created": False,
            "line_items_created": [],
            "delivery_events_added": [],
            "documents_added": [],
            "deadlines_created": [],
            "issues": [],
            "review_item_ids": [],
            "extraction": None,
            "filename": filename,
            "duplicate_document": True,
        }
    ocr = extract_image_bytes(data, filename=filename, engine=ocr_engine)
    text = ocr.get("text") or ""
    extraction = extract_invoice(text, from_addr="", subject="", attachment_names=[filename])
    if use_llm:
        extraction = apply_invoice_llm_fallback(text, extraction)
    if extraction["email_kind"] not in ("invoice", "order_confirmation"):
        extraction["email_kind"] = "invoice"
    email_kind = extraction["email_kind"]
    if stored_path is None:
        stored_path = store.archive_document(data, sha, ext)
    doc = {
        "sha256": sha,
        "filename": filename,
        "kind": "receipt_image",
        "source": "image_ocr",
        "size_bytes": len(data),
        "stored_path": stored_path,
    }
    summary = _persist_extraction(
        store,
        extraction,
        email_kind=email_kind,
        delivery_source="invoice",
        pending_documents=[doc],
        email_document=None,
        actor=actor,
        as_of=as_of,
    )
    summary["filename"] = filename
    review_payload = {
        "filename": filename,
        "engine": ocr.get("engine"),
        "confidence": ocr.get("confidence"),
        "text_length": len(text),
        "ocr_sandbox": ocr.get("sandbox"),
    }
    if not text.strip():
        rid = store.add_review("extraction", "ocr_no_text", "order", summary.get("order_id"), payload=review_payload)
        summary["review_item_ids"].append(rid)
        summary["issues"] = list(summary.get("issues") or []) + ["ocr_no_text"]
        if summary.get("status") == "ok":
            summary["status"] = "needs_review"
    rid = store.add_review("extraction", "ocr_extraction_used", "order", summary.get("order_id"), payload=review_payload)
    summary["review_item_ids"].append(rid)
    summary["issues"] = list(summary.get("issues") or []) + ["ocr_extraction_used"]
    if summary.get("status") == "ok":
        summary["status"] = "needs_review"
    store.audit(actor, "ingestion.ocr.used", "order", summary.get("order_id"), review_payload)
    _record_llm_fallback(store, extraction, summary, actor)
    return summary


def ingest_image_file(store: Store, path: str, *, actor: str = "ingest", as_of: Any = None, ocr_engine: Any = None, use_llm: bool = False) -> dict[str, Any]:
    with open(path, "rb") as fh:
        data = fh.read(10 * 1024 * 1024 + 1)
    return ingest_image_bytes(store, data, filename=os.path.basename(path), stored_path=os.path.abspath(path), actor=actor, as_of=as_of, ocr_engine=ocr_engine, use_llm=use_llm)


def ingest_pdf_file(store: Store, path: str, *, actor: str = "ingest", as_of: Any = None, llm_fallback: bool = False) -> dict[str, Any]:
    with open(path, "rb") as fh:
        data = fh.read(6 * 1024 * 1024)
    return ingest_pdf_bytes(store, data, filename=os.path.basename(path), stored_path=os.path.abspath(path), actor=actor, as_of=as_of, llm_fallback=llm_fallback)


def ingest_file(store: Store, path: str, *, actor: str = "ingest", as_of: Any = None, llm_fallback: bool = False, ocr_engine: Any = None) -> dict[str, Any]:
    low = path.lower()
    if low.endswith(".eml"):
        return ingest_email_file(store, path, actor=actor, as_of=as_of, llm_fallback=llm_fallback)
    if low.endswith(".pdf"):
        return ingest_pdf_file(store, path, actor=actor, as_of=as_of, llm_fallback=llm_fallback)
    if low.endswith((".png", ".jpg", ".jpeg", ".webp")):
        return ingest_image_file(store, path, actor=actor, as_of=as_of, ocr_engine=ocr_engine, use_llm=llm_fallback)
    raise ValueError(f"unsupported file type (expected .eml, .pdf or image .png/.jpg/.jpeg/.webp): {path}")


def ingest_mbox(
    store: Store,
    path: str,
    *,
    actor: str = "ingest",
    as_of: Any = None,
    limit: int | None = None,
    llm_fallback: bool = False,
) -> list[dict[str, Any]]:
    """Ingest every message in an mbox archive (e.g. a Gmail Takeout mailbox export).

    Offline and credential-free: each message is treated exactly like an .eml file,
    so clustering, dedupe, attachments, review items and deadlines behave identically.
    """
    import mailbox

    if not os.path.exists(path):
        raise ValueError(f"mbox file not found: {path}")
    mbox = mailbox.mbox(path, create=False)
    results: list[dict[str, Any]] = []
    try:
        for idx, msg in enumerate(mbox):
            if limit is not None and idx >= limit:
                break
            label = f"{os.path.basename(path)}#{idx + 1}"
            try:
                res = ingest_eml_bytes(store, msg.as_bytes(), filename=label, actor=actor, as_of=as_of, llm_fallback=llm_fallback)
                results.append(res)
            except Exception as exc:  # noqa: BLE001 - one bad message must not abort the mailbox
                results.append({"status": "rejected", "filename": label, "error": str(exc), "issues": [str(exc)], "review_item_ids": []})
    finally:
        try:
            mbox.close()
        except Exception:  # noqa: BLE001
            pass
    return results


def ingest_directory(store: Store, directory: str, *, actor: str = "ingest", as_of: Any = None, llm_fallback: bool = False) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for name in sorted(os.listdir(directory)):
        path = os.path.join(directory, name)
        if not os.path.isfile(path):
            continue
        if name.lower().endswith((".eml", ".pdf", ".png", ".jpg", ".jpeg", ".webp")):
            try:
                results.append(ingest_file(store, path, actor=actor, as_of=as_of, llm_fallback=llm_fallback))
            except (UnsafeDocumentError, ValueError) as exc:
                results.append({"status": "rejected", "filename": name, "error": str(exc), "issues": [str(exc)], "review_item_ids": []})
    return results
