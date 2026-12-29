"""Entitlements and the incident → eligibility matrix.

An entitlement is a typed coverage record (manufacturer, seller, extended, ADP,
paid plan). Overlapping entitlements are never collapsed to one date: at claim
time an incident intake produces an eligibility matrix with clause references and
a recommended claim order (docs/DESIGN_QA.md Round 2 Q3).
"""
from __future__ import annotations

from typing import Any

from .store import Store
from .util import add_months, canonical_json, fmt_date, loads, new_id, parse_date, utcnow

ENTITLEMENT_KINDS = ("manufacturer", "seller", "extended", "adp", "paid_plan")
INCIDENT_TYPES = ("defect", "accidental", "liquid", "wear", "theft")

DEFAULT_SCOPES: dict[str, list[str]] = {
    "manufacturer": ["defect"],
    "seller": ["defect"],
    "extended": ["defect"],
    "adp": ["accidental", "liquid"],
    "paid_plan": ["defect", "accidental", "liquid"],
}

# Which coverage to try first for a given incident type. The rationale:
# never burn an accidental-damage allowance on a manufacturing defect; use the
# plan whose scope matches the failure, then prefer lower friction / lower cost.
CLAIM_PRIORITY: dict[str, list[str]] = {
    "defect": ["manufacturer", "seller", "extended", "paid_plan", "adp"],
    "accidental": ["adp", "paid_plan", "extended", "seller", "manufacturer"],
    "liquid": ["adp", "paid_plan", "extended", "seller", "manufacturer"],
    "wear": ["paid_plan", "extended", "adp", "seller", "manufacturer"],
    "theft": ["paid_plan", "adp", "extended", "seller", "manufacturer"],
}


def add_entitlement(
    store: Store,
    line_item_id: str,
    kind: str,
    provider: str,
    term_months: int,
    start_anchor: str = "purchase",
    concurrent: bool = True,
    incident_scope: list[str] | None = None,
    exclusions: list[str] | None = None,
    clause: str | None = None,
    source: str | None = None,
    document_path: str | None = None,
    deductible_cents: int = 0,
    needs_review: bool = False,
    actor: str = "user",
) -> dict[str, Any]:
    if not store.get_line_item(line_item_id):
        raise ValueError(f"line item not found: {line_item_id}")
    kind = kind.lower()
    if kind not in ENTITLEMENT_KINDS:
        raise ValueError(f"kind must be one of {ENTITLEMENT_KINDS}")
    if start_anchor not in ("purchase", "after_base"):
        raise ValueError("start_anchor must be 'purchase' or 'after_base'")
    if int(term_months) <= 0:
        raise ValueError("term_months must be > 0")
    scope = list(incident_scope) if incident_scope is not None else list(DEFAULT_SCOPES[kind])
    excl = list(exclusions or [])
    bad = [x for x in scope + excl if x not in INCIDENT_TYPES]
    if bad:
        raise ValueError(f"unknown incident types: {bad}")
    eid = new_id("ent")
    store.execute(
        "INSERT INTO entitlements(id, line_item_id, kind, provider, term_months, start_anchor, concurrent, "
        "incident_scope, exclusions, clause, source, document_path, deductible_cents, needs_review, created_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            eid,
            line_item_id,
            kind,
            provider,
            int(term_months),
            start_anchor,
            1 if concurrent else 0,
            canonical_json(scope),
            canonical_json(excl),
            clause,
            source,
            document_path,
            int(deductible_cents or 0),
            1 if needs_review else 0,
            utcnow(),
        ),
    )
    store.audit(
        actor,
        "entitlement.added",
        "entitlement",
        eid,
        {"line_item_id": line_item_id, "kind": kind, "provider": provider, "term_months": int(term_months), "start_anchor": start_anchor, "scope": scope, "exclusions": excl},
    )
    row = store.one("SELECT * FROM entitlements WHERE id=?", (eid,))
    assert row is not None
    return row


def list_entitlements(store: Store, line_item_id: str) -> list[dict[str, Any]]:
    return store.all("SELECT * FROM entitlements WHERE line_item_id=? ORDER BY created_at, kind", (line_item_id,))


def entitlement_windows(store: Store, line_item_id: str) -> list[dict[str, Any]]:
    """Compute start/end dates for each entitlement of a line item."""
    li = store.get_line_item(line_item_id)
    if not li:
        raise ValueError(f"line item not found: {line_item_id}")
    order = store.get_order(li["order_id"])
    if not order or not order.get("ordered_at"):
        raise ValueError("purchase date unknown for this line item")
    purchase = parse_date(order["ordered_at"])
    ents = list_entitlements(store, line_item_id)
    mfr_ends = [
        add_months(purchase, int(e["term_months"]))
        for e in ents
        if e["kind"] == "manufacturer" and e.get("term_months")
    ]
    base_end = max(mfr_ends) if mfr_ends else None
    out: list[dict[str, Any]] = []
    for e in ents:
        rec = dict(e)
        rec["scope_list"] = loads(e.get("incident_scope"), DEFAULT_SCOPES.get(e["kind"], []))
        rec["exclusions_list"] = loads(e.get("exclusions"), [])
        if e["start_anchor"] == "after_base":
            if base_end is None:
                rec["window_start"] = None
                rec["window_end"] = None
                rec["window_error"] = "base manufacturer warranty end unknown"
            else:
                rec["window_start"] = base_end
                rec["window_end"] = add_months(base_end, int(e["term_months"]))
        else:
            rec["window_start"] = purchase
            rec["window_end"] = add_months(purchase, int(e["term_months"]))
        out.append(rec)
    return out


def evaluate_entitlements(
    store: Store,
    line_item_id: str,
    incident_type: str,
    incident_month: int | None = None,
    incident_date: Any = None,
) -> dict[str, Any]:
    """Build the eligibility matrix + recommended claim order for an incident."""
    incident_type = incident_type.lower()
    if incident_type not in INCIDENT_TYPES:
        raise ValueError(f"incident_type must be one of {INCIDENT_TYPES}")
    li = store.get_line_item(line_item_id)
    if not li:
        raise ValueError(f"line item not found: {line_item_id}")
    order = store.get_order(li["order_id"])
    if not order or not order.get("ordered_at"):
        raise ValueError("purchase date unknown for this line item")
    purchase = parse_date(order["ordered_at"])
    if incident_date is not None:
        incident_d = parse_date(incident_date)
    elif incident_month is not None:
        incident_d = add_months(purchase, int(incident_month))
    else:
        raise ValueError("provide incident_date or incident_month")

    windows = entitlement_windows(store, line_item_id)
    matrix: list[dict[str, Any]] = []
    for e in windows:
        reasons: list[str] = []
        status = "eligible"
        scope = e["scope_list"]
        excl = e["exclusions_list"]
        start, end = e.get("window_start"), e.get("window_end")
        if end is None:
            status = "needs_review"
            reasons.append(f"cannot compute coverage window: {e.get('window_error', 'unknown term')}")
        if e.get("needs_review"):
            status = "needs_review"
            reasons.append("entitlement terms flagged for human review (unparsed clause)")
        if incident_type in excl:
            status = "excluded"
            reasons.append(f"explicitly excluded: {incident_type}")
        elif incident_type not in scope:
            status = "excluded"
            reasons.append(f"incident '{incident_type}' outside coverage scope {scope}")
        if end is not None:
            if incident_d < start:
                status = "excluded"
                reasons.append(f"coverage starts {start.isoformat()} (incident {incident_d.isoformat()})")
            elif incident_d > end:
                status = "excluded"
                reasons.append(f"coverage expired {end.isoformat()} (incident {incident_d.isoformat()})")
        if status == "eligible":
            reasons.append(
                f"{incident_type} within scope {scope}; active {start.isoformat()} -> {end.isoformat()}; "
                f"no exclusion applies"
            )
        matrix.append(
            {
                "entitlement_id": e["id"],
                "kind": e["kind"],
                "provider": e["provider"],
                "eligible": status,
                "reasons": reasons,
                "window_start": start.isoformat() if start else None,
                "window_end": end.isoformat() if end else None,
                "scope": scope,
                "exclusions": excl,
                "clause": e.get("clause"),
                "deductible_cents": e.get("deductible_cents", 0),
                "document_path": e.get("document_path"),
            }
        )

    priority = CLAIM_PRIORITY.get(incident_type, [])
    eligible = [m for m in matrix if m["eligible"] == "eligible"]
    eligible.sort(
        key=lambda m: (
            priority.index(m["kind"]) if m["kind"] in priority else 99,
            m["deductible_cents"],
            m["window_end"] or "9999-12-31",
        )
    )
    recommended = [m["entitlement_id"] for m in eligible]
    notes: list[str] = []
    if not windows:
        notes.append("No entitlements recorded for this line item - add warranty/plan documents first.")
    elif not eligible:
        notes.append("No entitlement covers this incident - check exclusions, dates and plan clauses before contacting the merchant.")
    elif incident_type == "defect" and any(m["kind"] == "adp" for m in matrix):
        notes.append("Do not spend the accidental-damage allowance on a manufacturing defect: ADP is ranked last (or excluded) for defects.")
    return {
        "line_item_id": line_item_id,
        "order_id": li["order_id"],
        "incident_type": incident_type,
        "incident_date": incident_d.isoformat(),
        "purchase_date": purchase.isoformat(),
        "matrix": matrix,
        "recommended": recommended,
        "recommended_kinds": [
            next(m["kind"] for m in matrix if m["entitlement_id"] == rid) for rid in recommended
        ],
        "notes": notes,
        "evaluated_at": utcnow(),
    }
