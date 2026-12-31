"""Claim evidence packet generation + refusal/appeal workflow.

A claim packet is assembled from what COVER already has: the original invoice
(appended unchanged), order facts, the selected entitlement, its quoted clause,
the eligibility matrix for the incident and a draft claim email. The packet is a
convenience/evidence aid — COVER does not guarantee the merchant will approve it
and never claims an improved approval rate without measured evidence.
"""
from __future__ import annotations

import hashlib
import json
import os
import textwrap
from datetime import date
from typing import Any

import pymupdf

from .entitlements import evaluate_entitlements
from .store import Store
from .util import ensure_dir, harden_private_file, new_id, sha256_file, utcnow

_TRANSLATION = {
    "₹": "Rs.",
    "—": "-",
    "–": "-",
    "→": "->",
    "•": "-",
    "’": "'",
    "‘": "'",
    "“": '"',
    "”": '"',
    "…": "...",
    "✅": "[YES]",
    "❌": "[NO]",
    "×": "x",
    "≥": ">=",
    "≤": "<=",
}


def _pdf_safe(text: Any) -> str:
    s = str(text or "")
    for k, v in _TRANSLATION.items():
        s = s.replace(k, v)
    return s.encode("ascii", "replace").decode("ascii")


def _add_lines(doc: "pymupdf.Document", lines: list[str], width: int = 104, fontsize: float = 9.5) -> None:
    page = doc.new_page(width=595, height=842)  # A4
    y = 48.0
    for raw in lines:
        for chunk in (textwrap.wrap(_pdf_safe(raw), width=width) or [""]):
            if y > 792:
                page = doc.new_page(width=595, height=842)
                y = 48.0
            page.insert_text((40, y), chunk, fontsize=fontsize, fontname="helv")
            y += 13.5


def _append_pdf(packet: "pymupdf.Document", path: str) -> int:
    src = pymupdf.open(path)
    try:
        before = packet.page_count
        packet.insert_pdf(src)
        return packet.page_count - before
    finally:
        src.close()


def _eligibility_lines(result: dict[str, Any]) -> list[str]:
    lines = []
    for m in result["matrix"]:
        mark = {"eligible": "[ELIGIBLE]", "excluded": "[EXCLUDED]", "needs_review": "[REVIEW]"}.get(m["eligible"], f"[{m['eligible']}]")
        lines.append(
            f"  {mark} {m['kind']} — {m.get('provider') or 'provider?'} | window {m.get('window_start')} -> {m.get('window_end')} | deductible Rs.{m.get('deductible_cents', 0) // 100}"
        )
        for reason in m.get("reasons") or []:
            lines.append(f"      reason: {reason}")
        if m.get("clause"):
            lines.append(f"      clause: \"{m['clause']}\"")
    return lines


def _claim_email_text(order: dict[str, Any], li: dict[str, Any], chosen: dict[str, Any], result: dict[str, Any], description: str | None) -> tuple[str, str]:
    subject = f"Warranty/claim request for {li.get('raw_name')} — Order {order.get('order_ref') or order.get('id')}"
    body_lines = [
        "Hello,",
        "",
        f"I am requesting a claim under the {chosen['kind']} coverage provided by {chosen.get('provider') or 'the provider'} for the product below.",
        "",
        f"Product: {li.get('raw_name')}",
        f"Order ID: {order.get('order_ref') or order.get('id')}",
        f"Merchant: {order.get('merchant')}",
        f"Order date: {order.get('ordered_at')}",
        f"Invoice number: {order.get('invoice_no') or 'see attached invoice'}",
        f"Serial/IMEI: {li.get('serial') or '[attach serial photo — not linked yet]'}",
        "",
        f"Incident type: {result['incident_type']} (occurred on/around {result['incident_date']})",
        f"Description: {description or '[describe what happened]'}",
        "",
        f"Coverage clause relied on: \"{chosen.get('clause') or '[attach plan terms]'}\"",
        f"Coverage window: {chosen.get('window_start')} to {chosen.get('window_end')}",
        "",
        "Attached: original invoice (unchanged), warranty/plan terms, photos/serial evidence, and this evidence packet.",
        "Please confirm the next steps for inspection, pickup or replacement/repair under this coverage.",
        "",
        "Regards,",
        "[Your name]",
        "[Phone / email]",
    ]
    return subject, "\n".join(body_lines)


def create_claim(
    store: Store,
    line_item_id: str,
    incident_type: str,
    *,
    incident_month: int | None = None,
    incident_date: Any = None,
    description: str | None = None,
    out_dir: str = "claims",
    actor: str = "user",
) -> dict[str, Any]:
    """Evaluate entitlements for the incident and build an evidence packet PDF."""
    result = evaluate_entitlements(store, line_item_id, incident_type, incident_month=incident_month, incident_date=incident_date)
    if not result["recommended"]:
        raise ValueError(
            "No eligible entitlement covers this incident. "
            + (" ".join(result.get("notes") or []) or "Check exclusions/dates or add plan documents.")
        )
    li = store.get_line_item(line_item_id)
    assert li is not None
    order = store.get_order(li["order_id"])
    assert order is not None
    chosen_matrix = next(m for m in result["matrix"] if m["entitlement_id"] == result["recommended"][0])
    chosen = store.one("SELECT * FROM entitlements WHERE id=?", (chosen_matrix["entitlement_id"],))
    assert chosen is not None

    claim_id = new_id("clm")
    out = ensure_dir(out_dir)
    packet_path = os.path.abspath(os.path.join(out, f"claim_{claim_id}.pdf"))
    email_path = os.path.abspath(os.path.join(out, f"claim_{claim_id}_email.txt"))
    manifest_path = os.path.abspath(os.path.join(out, f"claim_{claim_id}_manifest.json"))

    email_subject, email_body = _claim_email_text(order, li, chosen_matrix, result, description)

    # Attachment evidence: original invoice (unchanged) + any plan documents.
    docs = store.all("SELECT * FROM documents WHERE order_id=? ORDER BY received_at", (order["id"],))
    invoice_docs = [d for d in docs if d["kind"] == "invoice_pdf" and d.get("stored_path") and os.path.exists(d["stored_path"])]
    plan_docs: list[dict[str, Any]] = []
    if chosen.get("document_path") and os.path.exists(chosen["document_path"]):
        plan_docs.append({"label": f"plan_document:{chosen['kind']}", "path": chosen["document_path"], "sha256": sha256_file(chosen["document_path"])})

    packet = pymupdf.open()
    cover: list[str] = [
        "COVER — CLAIM EVIDENCE PACKET",
        f"Claim ID: {claim_id}    Generated: {utcnow()}    State: draft",
        "",
        "PRODUCT & ORDER",
        f"  Product: {li.get('raw_name')}",
        f"  SKU: {li.get('sku') or 'n/a'}    Category: {li.get('category') or 'unknown'}",
        f"  Merchant: {order.get('merchant')}    Order: {order.get('order_ref') or order.get('id')}    Invoice: {order.get('invoice_no') or 'not captured'}",
        f"  Ordered: {order.get('ordered_at') or 'unknown'}    Currency: {order.get('currency')}",
        f"  Serial/IMEI: {li.get('serial') or 'NOT LINKED — attach box label / device settings photo'}",
        "",
        "INCIDENT",
        f"  Type: {result['incident_type']}    Incident date (approx): {result['incident_date']}",
        f"  Description: {description or '[not provided — describe the failure]'}",
        "",
        "ENTITLEMENT RECOMMENDATION (ordered)",
    ]
    for i, rid in enumerate(result["recommended"], start=1):
        m = next(x for x in result["matrix"] if x["entitlement_id"] == rid)
        cover.append(f"  {i}. {m['kind']} — {m.get('provider') or 'provider?'} | window {m.get('window_start')} -> {m.get('window_end')}")
        if m.get("clause"):
            cover.append(f"     clause: \"{m['clause']}\"")
    for note in result.get("notes") or []:
        cover.append(f"  Note: {note}")
    cover.append("")
    cover.append("ELIGIBILITY MATRIX")
    cover.extend(_eligibility_lines(result))
    cover.append("")
    cover.append("DRAFT CLAIM EMAIL")
    cover.append(f"  Subject: {email_subject}")
    for line in email_body.splitlines():
        cover.append(f"  {line}")
    cover.append("")
    cover.append("ATTACHMENT CHECKLIST")
    if invoice_docs:
        for d in invoice_docs:
            cover.append(f"  [x] Original invoice appended unchanged: {d.get('filename')} (sha256 {str(d.get('sha256'))[:16]}...)")
    else:
        cover.append("  [ ] Original invoice: NOT ARCHIVED with this order — download from merchant and attach manually")
    for pd in plan_docs:
        cover.append(f"  [x] Plan/warranty document appended: {os.path.basename(pd['path'])} (sha256 {pd['sha256'][:16]}...)")
    if not chosen.get("document_path"):
        cover.append("  [ ] Plan/warranty terms: no document file stored — attach the plan T&C PDF if available")
    cover.append("  [ ] Photos of the failure/damage (if applicable)")
    cover.append("  [ ] Serial/IMEI proof: box label or device settings screenshot (if not already printed on invoice)")
    cover.append("  [ ] Proof of identity / address if the portal requires it")
    cover.append("")
    cover.append("PORTAL / SUPPORT CHECKLIST")
    cover.append("  1. Use the provider's official support portal or app (not links from unofficial messages).")
    cover.append(f"  2. Choose '{chosen['kind']}' coverage — not a different plan — and quote the clause above.")
    cover.append("  3. Paste the draft email body, upload the original invoice + plan terms + photos, keep the reference number.")
    cover.append("  4. Save the acknowledgement / ticket ID and record the outcome in COVER (`cover claim outcome <id> --outcome ...`).")
    cover.append("  5. If refused, read the refusal reason, compare it with the quoted clause, and use the appeal draft.")
    cover.append("")
    cover.append("EVIDENCE LIMITS")
    cover.append("  COVER is not the insurer/provider and does not guarantee approval. Refusals can be legitimate")
    cover.append("  (physical damage, exclusions, outside window, incomplete evidence). Success rate impact is")
    cover.append("  unproven until measured in a pilot (see docs/DESIGN_QA.md Round 1 Q29).")
    _add_lines(packet, cover)

    appended_pages = 0
    manifest_files: list[dict[str, Any]] = []
    for d in invoice_docs:
        pages = _append_pdf(packet, d["stored_path"])
        appended_pages += pages
        manifest_files.append({"label": "invoice_pdf_original", "filename": d.get("filename"), "source": d["stored_path"], "sha256": sha256_file(d["stored_path"]), "pages": pages})
    for pd in plan_docs:
        try:
            pages = _append_pdf(packet, pd["path"])
            appended_pages += pages
            manifest_files.append({"label": pd["label"], "filename": os.path.basename(pd["path"]), "source": pd["path"], "sha256": pd["sha256"], "pages": pages})
        except Exception as exc:  # noqa: BLE001
            manifest_files.append({"label": pd["label"], "filename": os.path.basename(pd["path"]), "error": f"could not append: {exc}"})

    packet.set_metadata({"title": f"COVER Claim Packet {claim_id}", "author": "COVER", "subject": f"Claim for {li.get('raw_name')}"})
    packet.save(packet_path, deflate=True, garbage=3)
    harden_private_file(packet_path)
    cover_pages = packet.page_count - appended_pages
    packet.close()

    with open(email_path, "w", encoding="utf-8") as fh:
        fh.write(f"Subject: {email_subject}\n\n{email_body}\n")
    harden_private_file(email_path)

    manifest = {
        "claim_id": claim_id,
        "generated_at": utcnow(),
        "line_item_id": line_item_id,
        "order_id": order["id"],
        "product": li.get("raw_name"),
        "sku": li.get("sku"),
        "merchant": order.get("merchant"),
        "order_ref": order.get("order_ref"),
        "invoice_no": order.get("invoice_no"),
        "serial": li.get("serial"),
        "incident_type": result["incident_type"],
        "incident_date": result["incident_date"],
        "description": description,
        "selected_entitlement_id": chosen["id"],
        "selected_entitlement_kind": chosen["kind"],
        "selected_entitlement_clause": chosen.get("clause"),
        "recommended_order": result["recommended"],
        "recommended_kinds": result["recommended_kinds"],
        "eligibility": result["matrix"],
        "notes": result.get("notes"),
        "packet_pdf": {"path": packet_path, "sha256": sha256_file(packet_path), "cover_pages": cover_pages, "appended_pages": appended_pages, "total_pages": cover_pages + appended_pages},
        "email_draft_path": email_path,
        "email_subject": email_subject,
        "email_body": email_body,
        "attached_files": manifest_files,
        "limits": "COVER is not the provider; approval is not guaranteed and claim-packet effectiveness is unproven until measured.",
    }
    with open(manifest_path, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2)
    harden_private_file(manifest_path)

    now = utcnow()
    store.execute(
        "INSERT INTO claims(id, line_item_id, entitlement_id, incident_type, incident_month, description, recommended_order, eligibility, packet_path, manifest_path, state, created_at, updated_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?, 'draft', ?, ?)",
        (
            claim_id,
            line_item_id,
            chosen["id"],
            result["incident_type"],
            incident_month,
            description,
            json.dumps(result["recommended"]),
            json.dumps(result["matrix"]),
            packet_path,
            manifest_path,
            now,
            now,
        ),
    )
    store.audit(
        actor,
        "claim.packet.created",
        "claim",
        claim_id,
        {
            "line_item_id": line_item_id,
            "entitlement_id": chosen["id"],
            "entitlement_kind": chosen["kind"],
            "incident_type": result["incident_type"],
            "packet_path": packet_path,
            "appended_pages": appended_pages,
            "cover_pages": cover_pages,
        },
    )
    claim = store.one("SELECT * FROM claims WHERE id=?", (claim_id,))
    assert claim is not None
    return {"claim": claim, "manifest": manifest, "packet_path": packet_path, "email_path": email_path, "manifest_path": manifest_path, "eligibility": result}


def list_claims(store: Store) -> list[dict[str, Any]]:
    return store.all("SELECT * FROM claims ORDER BY created_at DESC")


def _appeal_text(claim: dict[str, Any], reason: str | None) -> str:
    eligibility = json.loads(claim.get("eligibility") or "[]")
    chosen = None
    for m in eligibility:
        if m.get("entitlement_id") == claim.get("entitlement_id"):
            chosen = m
            break
    chosen = chosen or {}
    lines = [
        "COVER - APPEAL / ESCALATION DRAFT",
        f"Claim ID: {claim['id']}    Generated: {utcnow()}",
        "",
        f"Provider/merchant: {claim.get('entitlement_id')} (see packet for provider details)",
        f"Incident type: {claim.get('incident_type')}    Description: {claim.get('description') or '[describe]'}",
        f"Refusal reason recorded by user: {reason or '[not provided]'}",
        "",
        "Our position (based on the plan/warranty clause captured before the claim):",
        f"  Coverage kind: {chosen.get('kind')}    Provider: {chosen.get('provider')}",
        f"  Coverage window: {chosen.get('window_start')} -> {chosen.get('window_end')}",
        f"  Clause: \"{chosen.get('clause') or '[attach plan terms]'}\"",
        "",
        "Draft response:",
        "  Hello,",
        "  I am requesting a review of the refusal for the claim referenced above. The refusal reason given was:",
        f"  \"{reason or '[insert refusal reason]'}\".",
        "  The coverage clause in force at the time of purchase states:",
        f"  \"{chosen.get('clause') or '[quote clause from attached terms]'}\".",
        "  Please explain how the refusal is consistent with this clause, or reconsider the claim. I have attached",
        "  the original invoice (unchanged), the plan terms and the evidence packet for reference.",
        "  Regards, [Your name]",
        "",
        "If the provider does not resolve the claim, escalation options (India — informational, not legal advice):",
        "  - National Consumer Helpline: call 1915 or file online at consumerhelpline.gov.in",
        "  - e-Daakhil consumer dispute portal: edaakhil.nic.in (Consumer Commissions)",
        "  - RBI Ombudsman: https://cms.rbi.org.in (for card/payment/credit disputes)",
        "  - Keep all written replies, ticket IDs and the original invoice; check your jurisdiction's rules.",
        "",
        "This draft is informational only and is not legal advice.",
    ]
    return "\n".join(lines)


def record_claim_outcome(
    store: Store,
    claim_id: str,
    outcome: str,
    *,
    reason: str | None = None,
    actor: str = "user",
) -> dict[str, Any]:
    """Record claim state (submitted/approved/refused/unknown) and draft an appeal on refusal."""
    valid = ("submitted", "approved", "refused", "unknown")
    if outcome not in valid:
        raise ValueError(f"outcome must be one of {valid}")
    claim = store.one("SELECT * FROM claims WHERE id=?", (claim_id,))
    if not claim:
        raise ValueError(f"claim not found: {claim_id}")
    now = utcnow()
    appeal_path = claim.get("appeal_path")
    if outcome == "refused":
        base_dir = os.path.dirname(claim.get("packet_path") or ".")
        ensure_dir(base_dir)
        appeal_path = os.path.abspath(os.path.join(base_dir, f"appeal_{claim_id}.txt"))
        with open(appeal_path, "w", encoding="utf-8") as fh:
            fh.write(_appeal_text(claim, reason))
        harden_private_file(appeal_path)
        store.audit(actor, "claim.appeal.drafted", "claim", claim_id, {"appeal_path": appeal_path, "reason": reason})
    store.execute(
        "UPDATE claims SET state=?, refusal_reason=?, appeal_path=?, updated_at=? WHERE id=?",
        (outcome, reason, appeal_path, now, claim_id),
    )
    store.audit(actor, f"claim.outcome.{outcome}", "claim", claim_id, {"reason": reason, "appeal_path": appeal_path if outcome == "refused" else None})
    row = store.one("SELECT * FROM claims WHERE id=?", (claim_id,))
    assert row is not None
    return row
