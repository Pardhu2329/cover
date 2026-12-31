"""Deadline derivation engine (pure, deterministic, provenance-first).

Every deadline row references the policy version used, the anchor decision
(delivery vs order date, estimated or not) and the complete rule trace.
Only "current" rows (max version_seq per line item + kind) are shown as current;
older versions remain immutable and queryable for audit/corrections.
"""
from __future__ import annotations

from typing import Any

from .policies import (
    STATUS_CONFLICT,
    STATUS_NEEDS_CONFIRMATION,
    STATUS_RESOLVED,
    STATUS_UNRESOLVED,
    is_non_returnable,
    resolve_policy,
)
from .store import Store
from .util import add_days, add_months, canonical_json, fmt_date, new_id, parse_date, utcnow

DEADLINE_KINDS = ("RETURN", "REPLACEMENT", "WARRANTY")
STATUS_NON_RETURNABLE = "NON_RETURNABLE"


# ---------------------------------------------------------------------------
# Delivery facts
# ---------------------------------------------------------------------------
def add_delivery_event(
    store: Store,
    order_id: str,
    delivered_at: Any,
    source: str = "user",
    line_item_id: str | None = None,
    evidence: str | None = None,
    confirmed: bool = False,
    note: str | None = None,
) -> dict[str, Any]:
    """Append a delivery event (never overwrite earlier signals)."""
    eid = new_id("dlv")
    store.execute(
        "INSERT INTO delivery_events(id, order_id, line_item_id, delivered_at, source, evidence, confirmed, note, recorded_at) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (
            eid,
            order_id,
            line_item_id,
            fmt_date(delivered_at),
            source,
            evidence,
            1 if confirmed else 0,
            note,
            utcnow(),
        ),
    )
    store.audit("system", "delivery.event.added", "delivery_event", eid, {"order_id": order_id, "delivered_at": fmt_date(delivered_at), "source": source})
    return store.one("SELECT * FROM delivery_events WHERE id=?", (eid,)) or {}


def get_delivery_info(store: Store, order_id: str, line_item_id: str) -> dict[str, Any]:
    """Resolve the delivery anchor for a line item.

    Rules (docs/DESIGN_QA.md Round 1 Q5):
      * merchant/carrier-confirmed events win over unconfirmed ones;
      * if several confirmed dates exist, use the earliest (conservative for
        reminder scheduling) and flag the conflict;
      * if only user-reported events exist, use the earliest and flag conflicts;
      * if nothing exists, return no date (caller falls back to order date and
        marks the deadline as estimated / needs confirmation).
    """
    rows = store.all(
        "SELECT * FROM delivery_events WHERE order_id=? AND (line_item_id IS NULL OR line_item_id=?) "
        "ORDER BY delivered_at, recorded_at",
        (order_id, line_item_id),
    )
    if not rows:
        return {"date": None, "source": None, "estimated": True, "conflict": False, "events": []}
    merchant_sources = {"email", "carrier", "invoice", "merchant"}
    merchant_rows = [r for r in rows if r["source"] in merchant_sources]
    pool = merchant_rows or rows
    dates = sorted({r["delivered_at"] for r in pool})
    all_dates = sorted({r["delivered_at"] for r in rows})
    primary = dates[0]
    src = next(r["source"] for r in pool if r["delivered_at"] == primary)
    return {
        "date": primary,
        "source": src,
        "estimated": False,
        "conflict": len(all_dates) > 1,
        "dates_seen": all_dates,
        "events": rows,
    }


# ---------------------------------------------------------------------------
# Draft computation
# ---------------------------------------------------------------------------
def rule_kinds(version: dict[str, Any]) -> list[str]:
    kinds: list[str] = []
    rd = version.get("return_days")
    rt = version.get("return_type")
    if rd is not None and int(rd) > 0 and rt != "none":
        kinds.append("RETURN")
    rpd = version.get("replacement_days")
    if rpd is not None and int(rpd) > 0 and rpd != rd:
        kinds.append("REPLACEMENT")
    wm = version.get("warranty_months")
    if wm is not None and int(wm) > 0:
        kinds.append("WARRANTY")
    return kinds


def resolve_anchor(version: dict[str, Any], order: dict[str, Any], delivery_info: dict[str, Any]) -> dict[str, Any] | None:
    """Return {date, source, estimated, conflict, notes} or None when impossible."""
    start_anchor = version.get("start_anchor") or "delivery_date"
    order_date = order.get("ordered_at")
    notes: list[str] = []
    estimated = False
    if start_anchor == "delivery_date":
        if delivery_info.get("date"):
            anchor_date = fmt_date(delivery_info["date"])
            source = f"delivery:{delivery_info.get('source') or 'unknown'}"
        elif order_date:
            anchor_date = fmt_date(order_date)
            source = "order_date_fallback"
            estimated = True
            notes.append("Delivery date unknown — anchor estimated from order date (conservative).")
        else:
            return None
    elif start_anchor == "invoice_date":
        if order.get("invoice_date"):
            anchor_date = fmt_date(order["invoice_date"])
            source = "invoice_date"
        elif order_date:
            anchor_date = fmt_date(order_date)
            source = "order_date_invoice_fallback"
            estimated = True
            notes.append("Invoice date unknown — anchor estimated from order date (conservative).")
        else:
            return None
    else:
        if not order_date:
            return None
        anchor_date = fmt_date(order_date)
        source = "order_date"
    if delivery_info.get("conflict"):
        notes.append(
            "Conflicting delivery dates observed ("
            + ", ".join(delivery_info.get("dates_seen") or [])
            + ") — earliest used conservatively."
        )
    return {
        "date": anchor_date,
        "source": source,
        "estimated": estimated,
        "conflict": bool(delivery_info.get("conflict")),
        "notes": notes,
        "start_anchor": start_anchor,
    }


def draft_for_kind(
    version: dict[str, Any],
    kind: str,
    order: dict[str, Any],
    delivery_info: dict[str, Any],
) -> dict[str, Any] | None:
    """Compute one deadline draft for an explicit policy version + kind (or None)."""
    if kind not in rule_kinds(version):
        return None
    anchor = resolve_anchor(version, order, delivery_info)
    if anchor is None:
        return None
    if kind == "RETURN":
        due = add_days(anchor["date"], int(version["return_days"]))
        formula = f"{anchor['date']} + {int(version['return_days'])} days (return window)"
    elif kind == "REPLACEMENT":
        due = add_days(anchor["date"], int(version["replacement_days"]))
        formula = f"{anchor['date']} + {int(version['replacement_days'])} days (replacement window)"
    elif kind == "WARRANTY":
        due = add_months(anchor["date"], int(version["warranty_months"]))
        formula = f"{anchor['date']} + {int(version['warranty_months'])} months (warranty term)"
    else:  # pragma: no cover - defensive
        raise ValueError(f"unknown deadline kind: {kind}")
    return {
        "kind": kind,
        "due_date": due.isoformat(),
        "anchor": anchor,
        "formula": formula,
        "policy_version_id": version["id"],
    }


def anchor_status_reason(anchor: dict[str, Any]) -> str:
    """Review/flag reason for an estimated or conflicting anchor."""
    if anchor.get("estimated"):
        sa = anchor.get("start_anchor") or "delivery_date"
        return "delivery_missing_estimated" if sa == "delivery_date" else f"{sa}_missing_estimated"
    return "delivery_conflict"


def _status_from_anchor(base_status: str, anchor: dict[str, Any]) -> tuple[str, str | None]:
    if base_status == STATUS_RESOLVED and (anchor["estimated"] or anchor["conflict"]):
        return STATUS_NEEDS_CONFIRMATION, anchor_status_reason(anchor)
    return base_status, None


def compute_draft_deadlines(
    store: Store, order: dict[str, Any], line_item: dict[str, Any], as_of: Any
) -> dict[str, Any]:
    """Compute all deadline drafts for one line item without writing them."""
    facts = {
        "merchant": order.get("merchant"),
        "category": line_item.get("category"),
        "seller_type": line_item.get("seller_type"),
        "fulfilment": line_item.get("fulfilment"),
        "channel": "online",
        "region": line_item.get("region"),
        "promo_tag": line_item.get("promo_tag"),
        "product_policy_tag": line_item.get("product_policy_tag"),
        "pin_date": order.get("ordered_at"),
    }
    resolution = resolve_policy(store, facts, as_of=as_of)
    issues: list[dict[str, Any]] = []
    drafts: list[dict[str, Any]] = []
    base_trace = resolution["trace"]
    delivery_info = get_delivery_info(store, order["id"], line_item["id"])

    if resolution["status"] == STATUS_UNRESOLVED:
        issues.append({"reason": resolution["reason"], "trace": base_trace, "facts": facts})
        return {"resolution": resolution, "drafts": drafts, "issues": issues, "facts": facts}

    if resolution["status"] == STATUS_CONFLICT:
        versions = resolution["conflict_versions"]
        by_kind: dict[str, list[tuple[dict, dict]]] = {}
        for version in versions:
            for kind in rule_kinds(version):
                draft = draft_for_kind(version, kind, order, delivery_info)
                if draft is not None:
                    by_kind.setdefault(kind, []).append((version, draft))
        for kind, options in by_kind.items():
            options.sort(key=lambda vd: vd[1]["due_date"])
            chosen_version, chosen_draft = options[0]
            anchor = chosen_draft["anchor"]
            status, status_reason = _status_from_anchor(STATUS_CONFLICT, anchor)
            notes = []
            if status_reason:
                notes.append(str(status_reason))
            for n in anchor["notes"]:
                notes.append(n)
            notes.append(
                "Conflicting policies at equal specificity — earliest deadline shown conservatively; verify with merchant."
            )
            confidence = 0.35 if anchor["estimated"] or anchor["conflict"] else 0.5
            trace = {
                "resolution_status": STATUS_CONFLICT,
                "resolution_reason": resolution["reason"],
                "facts": facts,
                "chosen_policy_version_id": chosen_version["id"],
                "conflict_options": [
                    {
                        "policy_version_id": v["id"],
                        "due_date": d["due_date"],
                        "fingerprint": {k: v.get(k) for k in ("return_days", "return_type", "replacement_days", "warranty_months", "start_anchor")},
                    }
                    for v, d in options
                ],
                "anchor": anchor,
                "formula": chosen_draft["formula"],
                "uncertainties": resolution["uncertainties"],
                "effective_status_reason": status_reason or "conflicting_policies",
            }
            drafts.append(
                {
                    "kind": kind,
                    "due_date": chosen_draft["due_date"],
                    "status": status,
                    "policy_version_id": chosen_version["id"],
                    "confidence": confidence,
                    "basis": "policy",
                    "evidence_strength": "POLICY_SNAPSHOT_AT_PURCHASE",
                    "rule_trace": trace,
                    "notice": " ".join(notes) or None,
                }
            )
        return {"resolution": resolution, "drafts": drafts, "issues": issues, "facts": facts}

    version = resolution["version"]
    assert version is not None
    for kind in rule_kinds(version):
        draft = draft_for_kind(version, kind, order, delivery_info)
        if draft is None:
            issues.append({"reason": "anchor_unresolvable", "facts": facts, "kind": kind})
            continue
        anchor = draft["anchor"]
        status, status_reason = _status_from_anchor(resolution["status"], anchor)
        notes = list(anchor["notes"])
        if resolution["status"] == STATUS_NEEDS_CONFIRMATION:
            notes.append(
                "Matched a general rule, but missing facts ("
                + ", ".join(resolution["uncertainties"])
                + ") prevent confirming a more specific policy — verify."
            )
        if status_reason and status_reason not in notes:
            notes.append("Status: " + status_reason)
        if status == STATUS_RESOLVED:
            confidence = 0.95
        elif status == STATUS_NEEDS_CONFIRMATION:
            confidence = 0.6
        else:
            confidence = 0.5
        if anchor["estimated"]:
            confidence = min(confidence, 0.45)
        trace = {
            "resolution_status": resolution["status"],
            "resolution_reason": resolution["reason"],
            "facts": facts,
            "chosen_policy_version_id": version["id"],
            "policy_key": version["policy_key"],
            "policy_version": version["version"],
            "candidates": base_trace.get("candidates", []),
            "uncertainties": resolution["uncertainties"],
            "anchor": anchor,
            "formula": draft["formula"],
            "effective_status_reason": status_reason or resolution["reason"],
            "citation": version.get("citation"),
            "source_url": version.get("source_url"),
            "snapshot_sha256": version.get("snapshot_sha256"),
            "verified_on": version.get("verified_on"),
        }
        drafts.append(
            {
                "kind": kind,
                "due_date": draft["due_date"],
                "status": status,
                "policy_version_id": version["id"],
                "confidence": confidence,
                "basis": "policy",
                "evidence_strength": "POLICY_SNAPSHOT_AT_PURCHASE",
                "rule_trace": trace,
                "notice": " ".join(notes) or None,
            }
        )
    if is_non_returnable(version):
        # Explicit policy statement: no return/replacement window. Keep a versioned
        # record (due_date None) so the outcome is visible & audited; no reminder ever
        # schedules for a deadline without a due date.
        nr_status = STATUS_NON_RETURNABLE if resolution["status"] == STATUS_RESOLVED else resolution["status"]
        nr_notes: list[str] = []
        if resolution["status"] == STATUS_NEEDS_CONFIRMATION:
            nr_notes.append(
                "Matched a general non-returnable rule, but missing facts ("
                + ", ".join(resolution["uncertainties"])
                + ") prevent confirming a more specific policy — verify."
            )
        if nr_status in (STATUS_NEEDS_CONFIRMATION, STATUS_CONFLICT):
            nr_notes.append("Status: " + str(resolution["reason"]))
        nr_trace = {
            "resolution_status": resolution["status"],
            "resolution_reason": resolution["reason"],
            "facts": facts,
            "chosen_policy_version_id": version["id"],
            "policy_key": version["policy_key"],
            "policy_version": version["version"],
            "candidates": base_trace.get("candidates", []),
            "uncertainties": resolution["uncertainties"],
            "anchor": None,
            "formula": "No return/replacement window — policy states non-returnable",
            "effective_status_reason": resolution["reason"],
            "citation": version.get("citation"),
            "source_url": version.get("source_url"),
            "snapshot_sha256": version.get("snapshot_sha256"),
            "verified_on": version.get("verified_on"),
        }
        drafts.append(
            {
                "kind": "RETURN",
                "due_date": None,
                "status": nr_status,
                "policy_version_id": version["id"],
                "confidence": 0.95 if nr_status == STATUS_NON_RETURNABLE else 0.6,
                "basis": "policy",
                "evidence_strength": "POLICY_SNAPSHOT_AT_PURCHASE",
                "rule_trace": nr_trace,
                "notice": "Explicit non-returnable policy: no return/replacement window after delivery. "
                + " ".join(nr_notes).strip(),
            }
        )
    if not drafts and not issues:
        issues.append({"reason": "policy_defines_no_deadlines", "facts": facts})
    return {"resolution": resolution, "drafts": drafts, "issues": issues, "facts": facts}


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------
def _next_seq(store: Store, line_item_id: str, kind: str) -> int:
    return int(store.scalar(
        "SELECT COALESCE(MAX(version_seq), 0) FROM deadline_versions WHERE line_item_id=? AND kind=?",
        (line_item_id, kind),
    ) or 0) + 1


def persist_drafts(
    store: Store,
    order_id: str,
    line_item_id: str,
    drafts: list[dict[str, Any]],
    actor: str = "system",
    basis: str | None = None,
    correction_id: str | None = None,
    supersedes: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Append a new immutable deadline_version row per draft and return rows."""
    out: list[dict[str, Any]] = []
    now = utcnow()
    for draft in drafts:
        seq = _next_seq(store, line_item_id, draft["kind"])
        did = new_id("dl")
        sup = (supersedes or {}).get(draft["kind"])
        store.execute(
            "INSERT INTO deadline_versions(id, line_item_id, order_id, kind, due_date, status, policy_version_id, "
            "evidence_strength, confidence, basis, rule_trace, computed_at, version_seq, supersedes_id, correction_id, notice) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                did,
                line_item_id,
                order_id,
                draft["kind"],
                draft.get("due_date"),
                draft["status"],
                draft.get("policy_version_id"),
                draft.get("evidence_strength", "POLICY_SNAPSHOT_AT_PURCHASE"),
                draft.get("confidence"),
                basis or draft.get("basis", "policy"),
                canonical_json(draft.get("rule_trace", {})),
                now,
                seq,
                sup,
                correction_id,
                draft.get("notice"),
            ),
        )
        row = store.one("SELECT * FROM deadline_versions WHERE id=?", (did,))
        store.audit(
            actor,
            "deadline.version.created",
            "deadline_version",
            did,
            {
                "line_item_id": line_item_id,
                "kind": draft["kind"],
                "due_date": draft.get("due_date"),
                "status": draft["status"],
                "version_seq": seq,
                "policy_version_id": draft.get("policy_version_id"),
                "supersedes_id": sup,
            },
        )
        if row:
            out.append(row)
    return out


def _review_flagged_drafts(
    store: Store, order_id: str, line_item_id: str, drafts: list[dict[str, Any]], rows: list[dict[str, Any]]
) -> None:
    for draft, row in zip(drafts, rows):
        if draft["status"] in ("NEEDS_CONFIRMATION", "CONFLICT"):
            trace = draft.get("rule_trace") or {}
            reason = str(trace.get("effective_status_reason") or draft["status"].lower())
            payload = {
                "order_id": order_id,
                "line_item_id": line_item_id,
                "deadline_version_id": row["id"],
                "kind": draft["kind"],
                "due_date": draft.get("due_date"),
                "policy_version_id": draft.get("policy_version_id"),
                "reason": reason,
                "notice": draft.get("notice"),
            }
            store.add_review("deadline", reason, "deadline_version", row["id"], payload=payload)


def compute_deadlines_for_order(
    store: Store,
    order_id: str,
    as_of: Any,
    recompute: bool = False,
    actor: str = "system",
) -> dict[str, Any]:
    """Derive and persist deadlines for every line item of an order.

    Without ``recompute`` a line item that already has any current deadline is
    left untouched (pinning). With ``recompute`` new versions are appended for
    every draft; old versions remain in the database.
    """
    order = store.get_order(order_id)
    if not order:
        raise ValueError(f"order not found: {order_id}")
    created: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    for li in store.line_items(order_id):
        current = store.current_deadlines(line_item_id=li["id"])
        if current and not recompute:
            continue
        prev_by_kind = {c["kind"]: c["id"] for c in current}
        result = compute_draft_deadlines(store, order, li, as_of=as_of)
        if result["issues"]:
            for issue in result["issues"]:
                payload = {
                    "order_id": order_id,
                    "line_item_id": li["id"],
                    "facts": issue.get("facts"),
                    "trace": issue.get("trace"),
                }
                store.add_review("deadline", issue["reason"], "line_item", li["id"], payload=payload)
                store.audit(
                    actor,
                    "deadline.unresolved",
                    "line_item",
                    li["id"],
                    {"reason": issue["reason"], "order_id": order_id},
                )
                issues.append({"line_item_id": li["id"], **issue})
        if result["drafts"]:
            rows = persist_drafts(store, order_id, li["id"], result["drafts"], actor=actor, supersedes=prev_by_kind if recompute else None)
            created.extend(rows)
            _review_flagged_drafts(store, order_id, li["id"], result["drafts"], rows)
    return {
        "order_id": order_id,
        "created": created,
        "issues": issues,
        "deadlines": store.current_deadlines(order_id=order_id),
    }


def recompute_line_item_deadlines(
    store: Store, line_item_id: str, as_of: Any, actor: str = "system"
) -> dict[str, Any]:
    """Append fresh deadline versions for one line item after its facts changed.

    Used when a human corrects a product category/identity. Old versions stay
    immutable; pending reminders for superseded versions are cancelled and review
    items tied to the superseded versions are resolved.
    """
    li = store.get_line_item(line_item_id)
    if not li:
        raise ValueError(f"line item not found: {line_item_id}")
    order = store.get_order(li["order_id"])
    if not order:
        raise ValueError(f"order not found: {li['order_id']}")
    current = store.current_deadlines(line_item_id=line_item_id)
    prev_by_kind = {c["kind"]: c["id"] for c in current}
    result = compute_draft_deadlines(store, order, li, as_of=as_of)
    created: list[dict[str, Any]] = []
    issues = list(result["issues"])
    if result["drafts"]:
        rows = persist_drafts(store, order["id"], line_item_id, result["drafts"], actor=actor, supersedes=prev_by_kind)
        created.extend(rows)
        _review_flagged_drafts(store, order["id"], line_item_id, result["drafts"], rows)
        for old_id in prev_by_kind.values():
            store.execute(
                "UPDATE reminders SET state='cancelled', last_error=? WHERE deadline_version_id=? AND state='pending'",
                ("superseded: line item facts corrected", old_id),
            )
            for rev in store.all("SELECT id FROM review_items WHERE state='open' AND entity_id=? AND kind='deadline'", (old_id,)):
                store.resolve_review(rev["id"], "recomputed after line item correction")
        store.audit(
            actor,
            "deadline.recomputed",
            "line_item",
            line_item_id,
            {
                "reason": "line_item_facts_corrected",
                "superseded_deadline_ids": list(prev_by_kind.values()),
                "created_deadline_ids": [r["id"] for r in created],
            },
        )
    for issue in result["issues"]:
        store.add_review(
            "deadline",
            issue["reason"],
            "line_item",
            line_item_id,
            payload={"order_id": order["id"], "line_item_id": line_item_id, "facts": issue.get("facts")},
        )
    return {"created": created, "issues": issues, "deadlines": store.current_deadlines(line_item_id=line_item_id)}


def explain_deadline(row: dict[str, Any]) -> str:
    """Human-readable rule trace summary for CLI/web."""
    from .util import loads

    trace = loads(row.get("rule_trace"), {}) or {}
    parts = [f"{row['kind']} due {row.get('due_date') or '—'} [{row['status']}]"]
    if trace.get("formula"):
        parts.append(trace["formula"])
    if row.get("policy_version_id"):
        parts.append(f"policy {row['policy_version_id']}")
    if row.get("notice"):
        parts.append(row["notice"])
    return " | ".join(parts)
