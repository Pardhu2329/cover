"""Overrides, bitemporal corrections and audit-preserving recomputation.

Rules (docs/DESIGN_QA.md Round 1 Q22, Round 2 Q2):
  * deadline_versions are append-only; an override or correction inserts a new
    version with a higher version_seq and ``supersedes_id`` pointing at the old row;
  * old rows, old rule traces and old reminder links are never modified/deleted;
  * corrections are dry-run first (diff preview), then applied atomically;
  * users are told what changed, why, and which reminders were already sent under
    the superseded assumption.
"""
from __future__ import annotations

from typing import Any

from .deadlines import (
    _next_seq,
    compute_deadlines_for_order,
    draft_for_kind,
    get_delivery_info,
    persist_drafts,
)
from .policies import (
    EDITABLE_POLICY_FIELDS,
    STATUS_RESOLVED,
    STATUS_UNRESOLVED,
    get_policy_version,
    insert_policy_version,
    next_version_number,
    normalize_policy_row,
)
from .store import Store
from .util import canonical_json, fmt_date, loads, new_id, utcnow


def cancel_pending_reminders(store: Store, deadline_version_id: str, reason: str) -> list[str]:
    """Cancel pending reminders for a superseded deadline version (state machine only)."""
    rows = store.all(
        "SELECT id FROM reminders WHERE deadline_version_id=? AND state='pending'", (deadline_version_id,)
    )
    ids = [r["id"] for r in rows]
    if ids:
        store.execute(
            "UPDATE reminders SET state='cancelled', last_error=? WHERE deadline_version_id=? AND state='pending'",
            (f"cancelled: {reason}", deadline_version_id),
        )
        store.audit("system", "reminder.cancelled", "deadline_version", deadline_version_id, {"reason": reason, "reminder_ids": ids})
    return ids


def sent_reminders_for(store: Store, deadline_version_id: str) -> list[dict[str, Any]]:
    return store.all(
        "SELECT id, reminder_type, channel, sent_at FROM reminders WHERE deadline_version_id=? AND state='sent' ORDER BY sent_at",
        (deadline_version_id,),
    )


# ---------------------------------------------------------------------------
# Manual override
# ---------------------------------------------------------------------------
def override_deadline(
    store: Store,
    line_item_id: str,
    kind: str,
    new_due_date: Any,
    reason: str,
    actor: str = "user",
    evidence: str | None = None,
) -> dict[str, Any]:
    """Append a user-confirmed deadline version. Returns the new row."""
    li = store.get_line_item(line_item_id)
    if not li:
        raise ValueError(f"line item not found: {line_item_id}")
    if not reason or not reason.strip():
        raise ValueError("override requires a reason")
    kind = kind.upper()
    new_due = fmt_date(new_due_date)
    current = store.current_deadline(line_item_id, kind)
    old_id = current["id"] if current else None
    old_due = current["due_date"] if current else None
    old_status = current["status"] if current else None
    seq = _next_seq(store, line_item_id, kind)
    did = new_id("dl")
    trace = {
        "basis": "user_override",
        "reason": reason,
        "evidence": evidence,
        "old_deadline_version_id": old_id,
        "old_due_date": old_due,
        "old_status": old_status,
        "new_due_date": new_due,
        "actor": actor,
        "overridden_at": utcnow(),
    }
    notice = f"Manually set to {new_due} (was {old_due or 'unset'}): {reason}"
    store.execute(
        "INSERT INTO deadline_versions(id, line_item_id, order_id, kind, due_date, status, policy_version_id, "
        "evidence_strength, confidence, basis, rule_trace, computed_at, version_seq, supersedes_id, correction_id, notice) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            did,
            line_item_id,
            li["order_id"],
            kind,
            new_due,
            "USER_CONFIRMED",
            current["policy_version_id"] if current else None,
            "USER_CONFIRMED",
            1.0,
            "user_override",
            canonical_json(trace),
            utcnow(),
            seq,
            old_id,
            None,
            notice,
        ),
    )
    store.audit(
        actor,
        "deadline.overridden",
        "deadline_version",
        did,
        {"line_item_id": line_item_id, "kind": kind, "old_due_date": old_due, "new_due_date": new_due, "reason": reason, "evidence": evidence},
    )
    if old_id:
        cancel_pending_reminders(store, old_id, "deadline overridden by user")
        store.audit(
            actor,
            "deadline.superseded",
            "deadline_version",
            old_id,
            {"superseded_by": did, "basis": "user_override", "reason": reason},
        )
    row = store.one("SELECT * FROM deadline_versions WHERE id=?", (did,))
    assert row is not None
    return row


# ---------------------------------------------------------------------------
# Policy-version corrections (retroactive)
# ---------------------------------------------------------------------------
def _propose_corrected_version(store: Store, bad: dict[str, Any], changes: dict[str, Any], reason: str, actor: str) -> dict[str, Any]:
    unknown = set(changes) - set(EDITABLE_POLICY_FIELDS)
    if unknown:
        raise ValueError(f"cannot correct unknown/immutable fields: {sorted(unknown)}")
    if not reason or not reason.strip():
        raise ValueError("correction requires a reason")
    data = {
        k: bad.get(k)
        for k in (
            "policy_key",
            "merchant",
            "category",
            "seller_type",
            "fulfilment",
            "channel",
            "region",
            "promo_tag",
            "product_policy_tag",
            "precedence",
            "return_days",
            "return_type",
            "replacement_days",
            "warranty_months",
            "start_anchor",
            "effective_from",
            "effective_to",
            "source_url",
            "citation",
            "snapshot_sha256",
            "snapshot_path",
            "verified_on",
            "ttl_days",
        )
    }
    data.update(changes)
    data["version"] = next_version_number(store, bad["policy_key"])
    data["id"] = f"{bad['policy_key']}@v{data['version']}"
    data["created_at"] = utcnow()
    data["created_by"] = actor
    data["change_reason"] = f"Correction of {bad['id']}: {reason}"
    data["supersedes_version_id"] = bad["id"]
    return normalize_policy_row(data)


def _diff_affected(
    store: Store, proposed: dict[str, Any], affected: list[dict[str, Any]], as_of: str
) -> list[dict[str, Any]]:
    diffs: list[dict[str, Any]] = []
    for old in affected:
        order = store.get_order(old["order_id"])
        li = store.get_line_item(old["line_item_id"])
        if not order or not li:
            continue
        delivery_info = get_delivery_info(store, order["id"], li["id"])
        draft = draft_for_kind(proposed, old["kind"], order, delivery_info)
        if draft is None:
            new_due = None
            new_status = STATUS_UNRESOLVED
            notice = (
                f"Corrected policy {proposed['id']} no longer defines a {old['kind']} deadline — "
                "confirm with the merchant or enter a date manually."
            )
            anchor = None
            formula = None
            status_reason = "kind_removed_by_correction"
        else:
            anchor = draft["anchor"]
            formula = draft["formula"]
            new_due = draft["due_date"]
            status_reason = None
            if anchor["estimated"] or anchor["conflict"]:
                from .deadlines import anchor_status_reason

                new_status = "NEEDS_CONFIRMATION"
                status_reason = anchor_status_reason(anchor)
            else:
                new_status = STATUS_RESOLVED
            notice = (
                f"Corrected deadline: {old['due_date']} → {new_due} (policy {old['policy_version_id']} was corrected by {proposed['id']})."
            )
        sent = sent_reminders_for(store, old["id"])
        if sent:
            notice += f" Previous reminders already sent under the old assumption: {len(sent)}."
        if new_due and new_due < as_of:
            notice += " New date is already in the past — potentially missed due to correction; contact the merchant."
        diffs.append(
            {
                "deadline_version_id": old["id"],
                "line_item_id": old["line_item_id"],
                "order_id": old["order_id"],
                "kind": old["kind"],
                "old_due_date": old["due_date"],
                "old_status": old["status"],
                "new_due_date": new_due,
                "new_status": new_status,
                "status_reason": status_reason,
                "changed": (old["due_date"] != new_due) or (old["status"] != new_status),
                "notice": notice,
                "anchor": anchor,
                "formula": formula,
                "reminders_already_sent": sent,
            }
        )
    return diffs


def correct_policy_version(
    store: Store,
    bad_version_id: str,
    changes: dict[str, Any],
    reason: str,
    actor: str = "user",
    apply: bool = False,
    as_of: Any = None,
) -> dict[str, Any]:
    """Correct a mis-parsed/incomplete policy version without destroying history.

    Dry-run (apply=False) computes the diff and returns it without writing.
    apply=True atomically inserts the corrected policy version, a correction
    event, and new deadline versions that supersede affected ones; old rows stay.
    """
    from .util import fmt_date as _fmt

    as_of_s = _fmt(as_of) if as_of else _fmt(utcnow())
    bad = get_policy_version(store, bad_version_id)
    if not bad:
        raise ValueError(f"policy version not found: {bad_version_id}")
    proposed = _propose_corrected_version(store, bad, changes, reason, actor)
    affected = store.all(
        "SELECT * FROM current_deadlines WHERE policy_version_id=? ORDER BY order_id, line_item_id, kind",
        (bad_version_id,),
    )
    diffs = _diff_affected(store, proposed, affected, as_of_s)
    counts = {
        "affected": len(diffs),
        "changed": sum(1 for d in diffs if d["changed"]),
        "earlier": sum(1 for d in diffs if d["changed"] and d["new_due_date"] and (d["old_due_date"] is None or d["new_due_date"] < d["old_due_date"])),
        "later": sum(1 for d in diffs if d["changed"] and d["new_due_date"] and d["old_due_date"] and d["new_due_date"] > d["old_due_date"]),
        "reminders_already_sent": sum(len(d["reminders_already_sent"]) for d in diffs),
    }
    if not apply:
        store.audit(actor, "correction.previewed", "policy_version", bad_version_id, {"reason": reason, "changes": changes, "counts": counts})
        return {
            "applied": False,
            "correction_id": None,
            "bad_version_id": bad_version_id,
            "proposed_version": proposed,
            "changes": changes,
            "reason": reason,
            "diffs": diffs,
            "counts": counts,
        }

    correction_id = new_id("corr")
    created_deadlines: list[dict[str, Any]] = []
    now = utcnow()
    with store.tx():
        store.execute(
            "INSERT INTO correction_events(id, created_at, kind, policy_version_id, replacement_policy_version_id, "
            "reason, evidence, approved_by, state, applied_at, summary) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                correction_id,
                now,
                "policy_correction",
                bad_version_id,
                proposed["id"],
                reason,
                canonical_json(changes) if changes else None,
                actor,
                "applying",
                now,
                None,
            ),
        )
        insert_policy_version(store, proposed)
        for diff in diffs:
            trace = {
                "basis": "correction",
                "correction_id": correction_id,
                "reason": reason,
                "changes": changes,
                "bad_policy_version_id": bad_version_id,
                "replacement_policy_version_id": proposed["id"],
                "old_deadline_version_id": diff["deadline_version_id"],
                "old_due_date": diff["old_due_date"],
                "new_due_date": diff["new_due_date"],
                "status_reason": diff["status_reason"],
                "anchor": diff["anchor"],
                "formula": diff["formula"],
                "reminders_already_sent": diff["reminders_already_sent"],
            }
            draft = {
                "kind": diff["kind"],
                "due_date": diff["new_due_date"],
                "status": diff["new_status"],
                "policy_version_id": proposed["id"] if diff["new_due_date"] is not None else None,
                "evidence_strength": "POLICY_SNAPSHOT_AT_PURCHASE" if diff["new_due_date"] else "UNRESOLVED",
                "confidence": 0.95 if diff["new_status"] == STATUS_RESOLVED else 0.5,
                "basis": "correction",
                "rule_trace": trace,
                "notice": diff["notice"],
            }
            rows = persist_drafts(
                store,
                diff["order_id"],
                diff["line_item_id"],
                [draft],
                actor=actor,
                basis="correction",
                correction_id=correction_id,
                supersedes={diff["kind"]: diff["deadline_version_id"]},
            )
            created_deadlines.extend(rows)
            cancel_pending_reminders(store, diff["deadline_version_id"], f"deadline corrected by {correction_id}")
            store.audit(
                actor,
                "correction.deadline.superseded",
                "deadline_version",
                diff["deadline_version_id"],
                {"correction_id": correction_id, "replacement_deadline_version_id": rows[0]["id"] if rows else None, "new_due_date": diff["new_due_date"]},
            )
        summary = {"counts": counts, "diffs": diffs, "created_deadline_ids": [r["id"] for r in created_deadlines]}
        store.execute(
            "UPDATE correction_events SET state='applied', applied_at=?, summary=? WHERE id=?",
            (utcnow(), canonical_json(summary), correction_id),
        )
        store.audit(
            actor,
            "correction.applied",
            "correction_event",
            correction_id,
            {"bad_version_id": bad_version_id, "replacement_version_id": proposed["id"], "reason": reason, "counts": counts},
        )
    return {
        "applied": True,
        "correction_id": correction_id,
        "bad_version_id": bad_version_id,
        "proposed_version": proposed,
        "changes": changes,
        "reason": reason,
        "diffs": diffs,
        "counts": counts,
        "created_deadlines": created_deadlines,
    }


def correction_history(store: Store) -> list[dict[str, Any]]:
    return store.all("SELECT * FROM correction_events ORDER BY created_at DESC")


__all__ = [
    "cancel_pending_reminders",
    "compute_deadlines_for_order",
    "correct_policy_version",
    "correction_history",
    "override_deadline",
    "sent_reminders_for",
]
