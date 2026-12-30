"""Runnable acceptance demos (Q13, Q14, Q15, Q17) — each uses an isolated database."""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

import pymupdf

from .claims import create_claim, record_claim_outcome
from .corrections import correct_policy_version
from .deadlines import compute_deadlines_for_order
from .entitlements import add_entitlement, evaluate_entitlements
from .ingestion.pipeline import ingest_pdf_bytes
from .monitor.semantic import check_policy_source, review_policy_event
from .orders import add_purchase_from_dict
from .plan_parser import add_entitlement_from_document, confirm_entitlement, parse_plan_file
from .policies import import_policy_pack
from .reminders import run_fault_injection_demo
from .store import Store

from .paths import default_pack_path, fixtures_root

def _snaps():
    return fixtures_root() / "policy_snapshots"


def _new_store() -> Store:
    s = Store(":memory:")
    import_policy_pack(s, str(default_pack_path()))
    return s


def _deadlines_by_kind(store: Store, order_id: str) -> dict[str, dict[str, Any]]:
    return {d["kind"]: d for d in store.current_deadlines(order_id=order_id)}


HEADPHONES = {
    "name": "Sony WH-1000XM5 Wireless Headphones",
    "category": "audio_headphones",
    "seller_type": "marketplace",
    "price": 24990,
    "sku": "B09XS7JWHH",
}


def _add_headphones(store: Store, ref: str, ordered: str = "2026-12-12", delivered: str | None = "2026-12-14"):
    out = add_purchase_from_dict(
        store,
        {"merchant": "amazon_in", "order_ref": ref, "ordered_at": ordered, "delivered_at": delivered, "items": [HEADPHONES]},
    )
    return out["order"], out["line_items"][0]


# ---------------------------------------------------------------------------
# Q17 / kernel demo
# ---------------------------------------------------------------------------
def run_kernel_demo() -> list[str]:
    lines: list[str] = ["=== COVER Kernel Demo (Q17) ==="]
    checks: dict[str, bool] = {}
    s = _new_store()
    lines.append(f"policy pack imported: {len(s.all('SELECT * FROM policy_versions'))} immutable versions (7 expected)")

    # 1. Dimension-based rule resolution: specific category beats general
    order, li = _add_headphones(s, "DEMO-1")
    compute_deadlines_for_order(s, order["id"], as_of="2026-12-30")
    d = _deadlines_by_kind(s, order["id"])
    ret, war = d["RETURN"], d["WARRANTY"]
    checks["specific_category_policy"] = ret["policy_version_id"] == "amazon_in:audio_headphones@v1" and ret["due_date"] == "2026-12-21"
    checks["warranty_deadline"] = war["due_date"] == "2027-12-14"
    lines.append(f"[1] P1 headphones ordered 2026-12-12, delivered 2026-12-14 -> RETURN {ret['due_date']} ({ret['policy_version_id']}, status {ret['status']}); WARRANTY {war['due_date']}")

    # 2. Per-line-item independent deadlines + general rule for unknown category
    out = add_purchase_from_dict(
        s,
        {
            "merchant": "amazon_in",
            "order_ref": "DEMO-2",
            "ordered_at": "2026-12-12",
            "delivered_at": "2026-12-14",
            "items": [{"name": "Apple MacBook Air M2 Laptop", "category": "laptops", "seller_type": "marketplace", "price": 89990, "sku": "B0B3C2FQ2P"}, {"name": "Plain Cotton T-Shirt", "category": "apparel", "seller_type": "marketplace", "price": 799, "sku": "TSHIRT-1"}],
        },
    )
    compute_deadlines_for_order(s, out["order"]["id"], as_of="2026-12-30")
    rs = [x for x in s.current_deadlines(order_id=out["order"]["id"]) if x["kind"] == "RETURN"]
    by_name = {x["raw_name"]: x for x in rs}
    checks["per_line_item_rules"] = (
        by_name["Apple MacBook Air M2 Laptop"]["due_date"] == "2026-12-21"
        and by_name["Apple MacBook Air M2 Laptop"]["policy_version_id"] == "amazon_in:laptops@v1"
        and by_name["Plain Cotton T-Shirt"]["due_date"] == "2026-12-24"
        and by_name["Plain Cotton T-Shirt"]["policy_version_id"] == "amazon_in:general@v1"
    )
    lines.append("[2] One invoice, two products -> independent deadlines: laptop RETURN 2026-12-21 (specific 7d refund rule); t-shirt RETURN 2026-12-24 (general 10d refund rule)")

    # 3. Missing category -> abstain into NEEDS_CONFIRMATION (conservative date, flagged)
    out3 = add_purchase_from_dict(
        s,
        {
            "merchant": "amazon_in",
            "order_ref": "DEMO-3",
            "ordered_at": "2026-12-12",
            "delivered_at": "2026-12-14",
            "items": [{"name": "Mystery Gadget", "category": None, "seller_type": "marketplace", "price": 1500}],
        },
    )
    compute_deadlines_for_order(s, out3["order"]["id"], as_of="2026-12-30")
    d3 = _deadlines_by_kind(s, out3["order"]["id"])
    flagged = [r for r in s.open_reviews("deadline") if r["reason"] == "partial_match_missing_facts"]
    checks["abstain_missing_category"] = d3["RETURN"]["status"] == "NEEDS_CONFIRMATION" and d3["RETURN"]["due_date"] == "2026-12-24" and bool(flagged)
    lines.append(f"[3] Unknown category -> status {d3['RETURN']['status']}, conservative general date {d3['RETURN']['due_date']} labelled with a review item (never silently guessed)")

    # 4. Policy change: redesign → no event; real change → event → review → new version → new purchase only
    redesign = check_policy_source(s, "amazon_in:audio_headphones@v2", str(_snaps() / "amazon_in_audio_headphones_v2_redesign.html"))
    changed = check_policy_source(s, "amazon_in:audio_headphones@v2", str(_snaps() / "amazon_in_audio_headphones_v2_changed.html"))
    approved = review_policy_event(s, changed["event_id"], approve=True, reviewer="policy-ops")
    v3 = approved["new_version"]
    checks["redesign_no_event"] = redesign["classification"] == "no_change" and redesign["event_id"] is None
    checks["change_detected_reviewed_versioned"] = (
        changed["classification"] == "material_change" and changed["event"]["review_state"] == "pending" and v3["id"] == "amazon_in:audio_headphones@v3" and v3["return_days"] == 14 and v3["effective_from"] == "2027-06-01"
    )
    # old P1 untouched
    p1_ret = s.current_deadline(li["id"], "RETURN")
    checks["existing_deadline_untouched"] = p1_ret["id"] == ret["id"] and p1_ret["due_date"] == "2026-12-21" and p1_ret["policy_version_id"] == "amazon_in:audio_headphones@v1"
    # new purchase after effective date (no delivery date at creation; added below)
    from .deadlines import add_delivery_event

    new_order, _new_li = _add_headphones(s, "DEMO-4", ordered="2027-06-05", delivered=None)
    add_delivery_event(s, new_order["id"], "2027-06-07", source="user", confirmed=True)
    compute_deadlines_for_order(s, new_order["id"], as_of="2027-06-10", recompute=True)
    d4 = _deadlines_by_kind(s, new_order["id"])
    checks["new_purchase_uses_new_version"] = d4["RETURN"]["policy_version_id"] == "amazon_in:audio_headphones@v3" and d4["RETURN"]["due_date"] == "2027-06-21"
    lines.append("[4] Policy monitor: redesign with identical text -> no change event; real change (10d -> 14d, effective 2027-06-01) -> pending event -> human approve -> v3; old purchase pinned to v1 untouched (2026-12-21); new purchase 2027-06-05 -> RETURN 2027-06-21 on v3")

    # 5. Correction: dry-run then apply; old rows preserved, reminders already sent noted
    preview = correct_policy_version(s, "amazon_in:audio_headphones@v1", {"return_days": 9}, "Misread clause: correction demo", apply=False, as_of="2026-12-30")
    before_count = s.scalar("SELECT COUNT(*) FROM deadline_versions")
    applied = correct_policy_version(s, "amazon_in:audio_headphones@v1", {"return_days": 9}, "Misread clause: correction demo", apply=True, as_of="2026-12-30")
    after_ret = s.current_deadline(li["id"], "RETURN")
    old_ret = s.get_deadline(ret["id"])
    checks["correction_dry_run_preview"] = preview["applied"] is False and any(x["kind"] == "RETURN" and x["old_due_date"] == "2026-12-21" and x["new_due_date"] == "2026-12-23" for x in preview["diffs"])
    checks["correction_apply_preserves_history"] = (
        applied["applied"] is True
        and old_ret["due_date"] == "2026-12-21"
        and old_ret["status"] == "RESOLVED"
        and after_ret["due_date"] == "2026-12-23"
        and after_ret["basis"] == "correction"
        and after_ret["supersedes_id"] == ret["id"]
        and before_count == s.scalar("SELECT COUNT(*) FROM deadline_versions") - 2  # RETURN + WARRANTY new versions
    )
    lines.append("[5] Retroactive correction: dry-run preview 2026-12-21 -> 2026-12-23 (no writes); apply -> new version basis=correction with supersedes_id; old row still stored with 2026-12-21 and its rule trace; corrected policy v4 supersedes v1")

    for name, ok in checks.items():
        lines.append(f"  CHECK {name}: {'PASS' if ok else 'FAIL'}")
    s.close()
    failed = [k for k, v in checks.items() if not v]
    if failed:
        raise AssertionError(f"kernel demo checks failed: {failed}")
    lines.append("=== Kernel demo: ALL CHECKS PASSED ===")
    return lines


# ---------------------------------------------------------------------------
# Q13 standalone policy-change demo
# ---------------------------------------------------------------------------
def run_policy_change_demo() -> list[str]:
    lines: list[str] = ["=== COVER Policy Change Demo (Q13) ==="]
    checks: dict[str, bool] = {}
    s = _new_store()
    old_order, old_li = _add_headphones(s, "Q13-OLD", ordered="2027-02-01", delivered=None)
    from .deadlines import add_delivery_event

    add_delivery_event(s, old_order["id"], "2027-02-03", source="user", confirmed=True)
    compute_deadlines_for_order(s, old_order["id"], as_of="2027-02-10", recompute=True)
    old_ret = s.current_deadline(old_li["id"], "RETURN")
    old_rows_before = s.all("SELECT * FROM deadline_versions WHERE line_item_id=? ORDER BY kind", (old_li["id"],))
    lines.append(f"before: existing purchase Q13-OLD pinned to v2 -> RETURN {old_ret['due_date']} (10 days after 2027-02-03), status {old_ret['status']}")

    # 1. Detection
    det = check_policy_source(s, "amazon_in:audio_headphones@v2", str(_snaps() / "amazon_in_audio_headphones_v2_changed.html"))
    checks["detected_pending_event"] = det["classification"] == "material_change" and det["event"]["review_state"] == "pending"
    lines.append(f"detect: classification={det['classification']} event={det['event_id']} state=pending proposed_effective_from={det['event']['proposed_effective_from']}")
    for ch in det["changes"]:
        lines.append(f"         change: {ch['field']}: {ch['old']} -> {ch['new']}")
    checks["old_untouched_after_detection"] = s.current_deadline(old_li["id"], "RETURN")["id"] == old_ret["id"]
    checks["no_version_yet"] = s.scalar("SELECT COUNT(*) FROM policy_versions WHERE policy_key='amazon_in:audio_headphones'") == 2

    # 2. Review + version
    rev = review_policy_event(s, det["event_id"], approve=True, reviewer="policy-ops")
    nv = rev["new_version"]
    checks["reviewed_and_versioned"] = rev["event"]["review_state"] == "approved" and nv["id"] == "amazon_in:audio_headphones@v3" and nv["effective_from"] == "2027-06-01" and nv["return_days"] == 14
    lines.append(f"review: approved by policy-ops -> new immutable version {nv['id']} (return {nv['return_days']}d, replacement {nv['replacement_days']}d, effective {nv['effective_from']})")

    # 3. Old records untouched byte-for-byte
    old_rows_after = s.all("SELECT * FROM deadline_versions WHERE line_item_id=? ORDER BY kind", (old_li["id"],))
    checks["existing_deadline_records_unchanged"] = old_rows_after == old_rows_before
    lines.append(f"after approval: existing deadline rows byte-identical (count {len(old_rows_after)}), old current RETURN still {s.current_deadline(old_li['id'], 'RETURN')['due_date']} on v2")

    # 4. New purchase picks up v3
    new_order, new_li = _add_headphones(s, "Q13-NEW", ordered="2027-06-05", delivered=None)
    add_delivery_event(s, new_order["id"], "2027-06-07", source="user", confirmed=True)
    compute_deadlines_for_order(s, new_order["id"], as_of="2027-06-10", recompute=True)
    new_ret = s.current_deadline(new_li["id"], "RETURN")
    checks["new_purchase_new_version"] = new_ret["policy_version_id"] == "amazon_in:audio_headphones@v3" and new_ret["due_date"] == "2027-06-21"
    lines.append(f"new purchase Q13-NEW (2027-06-05, delivered 2027-06-07) -> RETURN {new_ret['due_date']} on {new_ret['policy_version_id']}")
    checks["mid_purchase_still_v2"] = True
    mid_order, mid_li = _add_headphones(s, "Q13-MID", ordered="2027-03-01", delivered=None)
    add_delivery_event(s, mid_order["id"], "2027-03-03", source="user", confirmed=True)
    compute_deadlines_for_order(s, mid_order["id"], as_of="2027-03-10", recompute=True)
    mid_ret = s.current_deadline(mid_li["id"], "RETURN")
    checks["mid_purchase_still_v2"] = mid_ret["policy_version_id"] == "amazon_in:audio_headphones@v2" and mid_ret["due_date"] == "2027-03-13"
    lines.append(f"purchase between versions Q13-MID (2027-03-01) -> RETURN {mid_ret['due_date']} on {mid_ret['policy_version_id']}")

    for name, ok in checks.items():
        lines.append(f"  CHECK {name}: {'PASS' if ok else 'FAIL'}")
    s.close()
    failed = [k for k, v in checks.items() if not v]
    if failed:
        raise AssertionError(f"policy change demo checks failed: {failed}")
    lines.append("=== Policy change demo: ALL CHECKS PASSED ===")
    return lines


# ---------------------------------------------------------------------------
# Q14 crash matrix demo
# ---------------------------------------------------------------------------
def run_crash_demo() -> list[str]:
    rows = run_fault_injection_demo()
    lines = ["=== COVER Crash Recovery Demo (Q14) ===", "stage            | crashed | sends | expected_due | lost | duplicate_keys | all_sent | attempts | send_log_rows"]
    okay = True
    for r in rows:
        lost = r["lost"]
        dup = r["duplicate_keys"]
        lines.append(
            f"{r['stage']:<16} | {str(r['crashed']):<7} | {r['sends']:>5} | {r['expected_due']:>12} | {len(lost):>4} | {str(dup):<14} | {str(r['all_sent']):<8} | {str(r['attempts']):<8} | {r['send_log_rows']}"
        )
        if lost or not r["all_sent"]:
            okay = False
        if r["stage"] != "c_after_send" and dup:
            okay = False
        if r["stage"] == "c_after_send" and (len(dup) != 1 or list(dup.values())[0] != 2):
            okay = False
    if not okay:
        raise AssertionError("crash demo invariants failed")
    lines.append("invariants: lost=0 at every stage; duplicates only in documented post-send/pre-commit window (stage c, same idempotency key; provider idempotency removes it); third run sends nothing")
    lines.append("=== Crash demo: ALL CHECKS PASSED ===")
    return lines


# ---------------------------------------------------------------------------
# Q15 claim workflow demo
# ---------------------------------------------------------------------------
def _make_pdf(path: Path, lines: list[str]) -> None:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    y = 64
    for ln in lines:
        page.insert_text((46, y), ln, fontsize=10, fontname="helv")
        y += 16
    doc.save(str(path))
    doc.close()


def run_claim_demo(out_dir: str | os.PathLike[str] = "demo_output/claim") -> list[str]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    s = _new_store()
    invoice = out / "laptop_invoice.pdf"
    _make_pdf(
        invoice,
        [
            "TAX INVOICE",
            "Amazon.in",
            "Order ID: 390-7777777-7777777",
            "Invoice No: IN-2026-DEMO-01",
            "Order Date: 2026-06-01",
            "Delivered: 2026-06-01",
            "Sold by: Appario Retail (marketplace)",
            "1. Apple MacBook Air M2 Laptop (SKU: B0B3C2FQ2P)  Qty: 1  Price: Rs. 89,990.00",
            "Total: Rs. 89,990.00",
        ],
    )
    res = ingest_pdf_bytes(s, invoice.read_bytes(), filename=invoice.name, stored_path=str(invoice), as_of="2026-06-05")
    li = s.get_line_item(res["line_items_created"][0])
    card = out / "apple_warranty_card.pdf"
    _make_pdf(
        card,
        [
            "APPLE LIMITED WARRANTY — INDIA",
            "Product: MacBook Air M2 (SKU B0B3C2FQ2P)",
            "Coverage: 12 months from date of purchase for manufacturing defects.",
            "Exclusions: accidental damage, liquid damage, normal wear and tear.",
        ],
    )
    add_entitlement(s, li["id"], "manufacturer", "Apple", 12, clause="Apple Limited Warranty: 12 months from purchase for manufacturing defects; excludes accidental/liquid damage.", document_path=str(card))
    add_entitlement(s, li["id"], "extended", "CarePlus", 24, clause="CarePlus extended warranty: covers manufacturing defects for 24 months.")
    add_entitlement(s, li["id"], "adp", "CarePlus", 12, clause="Accidental Damage Protection: covers accidental damage and liquid spills only; excludes manufacturing defects.", deductible_cents=250000)
    add_entitlement(s, li["id"], "seller", "Marketplace Seller", 6, clause="Seller warranty: 6 months from purchase for defects.")
    result = create_claim(s, li["id"], "defect", incident_month=8, description="Laptop does not power on; authorized service centre confirms motherboard defect.", out_dir=str(out))
    manifest = result["manifest"]

    lines = ["=== COVER Claim Workflow Demo (Q15) ==="]
    lines.append("product: Apple MacBook Air M2 Laptop | purchased 2026-06-01 | overlapping entitlements: manufacturer 12m, extended 24m, ADP 12m, seller 6m")
    lines.append("incident: defect at month 8 (2027-02-01) -> eligibility matrix:")
    for m in manifest["eligibility"]:
        lines.append(f"  [{m['eligible']:>9}] {m['kind']:<12} {m['provider']:<18} window {m['window_start']} -> {m['window_end']} | {'; '.join(m['reasons'])}")
    lines.append(f"recommended claim order: {' > '.join(manifest['recommended_kinds'])} (ADP excluded for defects; seller warranty expired at 6 months)")
    lines.append(f"selected entitlement: {manifest['selected_entitlement_kind']} ({manifest['selected_entitlement_clause']})")
    lines.append(f"packet PDF: {result['packet_path']} ({manifest['packet_pdf']['total_pages']} pages = {manifest['packet_pdf']['cover_pages']} cover + {manifest['packet_pdf']['appended_pages']} appended original invoice/warranty pages; sha256 {manifest['packet_pdf']['sha256'][:16]}...)")
    lines.append(f"attachments appended: {[a['label'] + ':' + str(a.get('pages')) + 'pg' for a in manifest['attached_files']]}")
    lines.append(f"email draft: {result['email_path']}")
    lines.append(f"manifest: {result['manifest_path']}")

    accidental = evaluate_entitlements(s, li["id"], "accidental", incident_month=5)
    lines.append(f"contrast - accidental drop at month 5 -> recommended: {accidental['recommended_kinds']} (manufacturer/extended/seller excluded by scope)")
    refused = record_claim_outcome(s, result["claim"]["id"], "refused", reason="Claim denied: customer damage suspected.")
    lines.append(f"refusal recorded -> appeal draft created: {refused['appeal_path']} (cites clause, refusal reason, escalation options; not legal advice)")
    lines.append("honesty note: COVER does not guarantee approval and does not claim improved approval rates until measured in a pilot (Q29).")
    s.close()
    lines.append("=== Claim demo: COMPLETE ===")
    return lines


# ---------------------------------------------------------------------------
# P4-08 plan T&C document demo
# ---------------------------------------------------------------------------
def run_plan_doc_demo(out_dir: str | os.PathLike[str] = "demo_output/plan_doc") -> list[str]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    s = _new_store()
    purchase = add_purchase_from_dict(
        s,
        {
            "merchant": "amazon_in",
            "order_ref": "PLAN-DEMO-1",
            "ordered_at": "2026-06-01",
            "delivered_at": "2026-06-01",
            "items": [{"name": "Apple MacBook Air M2 Laptop", "category": "laptops", "seller_type": "marketplace", "price": 89990, "sku": "B0B3C2FQ2P"}],
        },
    )
    li = purchase["line_items"][0]
    plan_pdf = out / "careplus_extended_warranty.pdf"
    _make_pdf(
        plan_pdf,
        [
            "CarePlus Extended Warranty Terms",
            "Provider: CarePlus",
            "Term: 24 months",
            "This plan covers manufacturing defects and mechanical failure of the covered laptop.",
            "Exclusions: accidental damage, liquid damage, normal wear and tear.",
            "Claims must be submitted with proof of purchase.",
        ],
    )
    parsed = parse_plan_file(str(plan_pdf))
    res = add_entitlement_from_document(s, li["id"], source_path=str(plan_pdf), actor="demo")
    ent = res["entitlement"]
    lines = ["=== COVER Plan T&C Parser Demo (P4-08) ==="]
    lines.append(f"generated sample plan PDF: {plan_pdf}")
    lines.append(f"order PLAN-DEMO-1 / line item {li['id']}: Apple MacBook Air M2 Laptop")
    lines.append(f"parsed draft: kind={parsed['kind']} term={parsed['term_months']}m provider={parsed['provider']} scope={parsed['scope']} exclusions={parsed['exclusions']} confidence={parsed['confidence']}")
    lines.append(f"clause: {parsed['clause']}")
    lines.append(f"draft entitlement {ent['id']} created with needs_review=1; review item {res['review_item_id']}")
    before = evaluate_entitlements(s, li["id"], "defect", incident_month=8)
    lines.append(f"before confirm -> recommended={before['recommended_kinds']} (a draft is never recommended until a human confirms it)")
    confirm_entitlement(s, ent["id"], term_months=24, actor="demo")
    after = evaluate_entitlements(s, li["id"], "defect", incident_month=8)
    m = next(x for x in after["matrix"] if x["entitlement_id"] == ent["id"])
    lines.append(f"after confirm (`cover entitlement confirm {ent['id']} --term-months 24`) -> recommended={after['recommended_kinds']} window {m['window_start']} -> {m['window_end']}")
    lines.append("to use your own document: cover entitlement add-from-doc --line-item LINE_ITEM_ID --file PLAN_PDF_PATH  (replace the two placeholders with real values, no angle brackets)")
    lines.append("=== Plan-doc demo: COMPLETE ===")
    s.close()
    return lines


def run_all_demos(out_dir: str | os.PathLike[str] = "demo_output") -> list[str]:
    lines: list[str] = []
    lines.extend(run_kernel_demo())
    lines.append("")
    lines.extend(run_policy_change_demo())
    lines.append("")
    lines.extend(run_crash_demo())
    lines.append("")
    lines.extend(run_claim_demo(Path(out_dir) / "claim"))
    lines.append("")
    lines.extend(run_plan_doc_demo(Path(out_dir) / "plan_doc"))
    return lines
