"""Append-only multi-device sync bundles + single-sender lease (P4-06).

Design:
  * Facts are exported as deterministic append-only events (order, line_item,
    delivery, entitlement, deadline_override). Event ids are content hashes, so
    importing the same bundle twice is idempotent.
  * Imported events are appended to a per-DB sidecar log
    ``<db>.sync_events.jsonl``; exports relay both locally derived and previously
    imported events (so changes propagate peer-to-peer).
  * After applying facts, deadlines are deterministically recomputed for affected
    orders (``compute_deadlines_for_order(recompute=True)``); user overrides are
    applied after recompute and append new versions preserving history.
  * A single-sender lease file ``<db>.sync.lock`` prevents concurrent sync
    senders; expired leases can be taken over.
  * Policy rules are NOT synced as facts: peers must import the same policy pack
    (e.g. verified_public.yaml) so recomputation is deterministic.
"""
from __future__ import annotations

import json
import os
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from .deadlines import add_delivery_event, compute_deadlines_for_order
from .entitlements import add_entitlement
from .orders import add_line_item, get_or_create_order
from .store import Store
from .util import canonical_json, harden_private_file, sha256_bytes, utcnow

SYNC_SCHEMA = "cover.sync/v1"


class SyncError(ValueError):
    pass


class SyncLeaseError(SyncError):
    pass


def _event_id(event_type: str, payload: dict[str, Any]) -> str:
    h = sha256_bytes(canonical_json({"type": event_type, "payload": payload}).encode("utf-8"))
    return f"sy_{event_type}_{h[:24]}"


def _event(event_type: str, payload: dict[str, Any], *, created_at: str | None = None) -> dict[str, Any]:
    return {"event_id": _event_id(event_type, payload), "type": event_type, "payload": payload, "created_at": created_at or utcnow()}


def _order_ref_key(order: dict[str, Any]) -> tuple[str | None, str | None]:
    return (order.get("merchant"), order.get("order_ref") or order.get("invoice_no"))


def _item_key(item: dict[str, Any]) -> str:
    if item.get("sku"):
        return f"sku:{str(item['sku']).strip().upper()}"
    return "name:" + " ".join(str(item.get("raw_name") or "").lower().split())


def _log_path(store: Store) -> str | None:
    if store.path == ":memory:":
        return None
    return store.path + ".sync_events.jsonl"


def read_sync_log(store: Store) -> list[dict[str, Any]]:
    path = _log_path(store)
    if path is None:
        return list(getattr(store, "_sync_memory_log", []))
    if not os.path.exists(path):
        return []
    out: list[dict[str, Any]] = []
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                ev = json.loads(line)
                if isinstance(ev, dict) and ev.get("event_id"):
                    out.append(ev)
            except Exception:  # noqa: BLE001
                continue
    return out


def _append_sync_log(store: Store, event: dict[str, Any]) -> None:
    path = _log_path(store)
    if path is None:
        store._sync_memory_log = list(getattr(store, "_sync_memory_log", [])) + [event]  # type: ignore[attr-defined]
        return
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as fh:
        fh.write(canonical_json(event) + "\n")
    harden_private_file(path)


def _order_payload(order: dict[str, Any]) -> dict[str, Any]:
    return {
        "merchant": order.get("merchant"),
        "order_ref": order.get("order_ref"),
        "invoice_no": order.get("invoice_no"),
        "ordered_at": order.get("ordered_at"),
        "invoice_date": order.get("invoice_date"),
        "total_cents": order.get("total_cents"),
        "currency": order.get("currency") or "INR",
    }


def _line_item_payload(order: dict[str, Any], li: dict[str, Any]) -> dict[str, Any]:
    return {
        "merchant": order.get("merchant"),
        "order_ref": order.get("order_ref") or order.get("invoice_no"),
        "item_key": _item_key(li),
        "raw_name": li.get("raw_name"),
        "product_name": li.get("product_name"),
        "model": li.get("model"),
        "sku": li.get("sku"),
        "gtin": li.get("gtin"),
        "category": li.get("category"),
        "seller_type": li.get("seller_type"),
        "fulfilment": li.get("fulfilment"),
        "region": li.get("region"),
        "promo_tag": li.get("promo_tag"),
        "product_policy_tag": li.get("product_policy_tag"),
        "quantity": li.get("quantity"),
        "unit_price_cents": li.get("unit_price_cents"),
        "currency": li.get("currency"),
        "serial": li.get("serial"),
    }


def build_local_events(store: Store) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for order in store.all("SELECT * FROM orders ORDER BY created_at, id"):
        if not (order.get("order_ref") or order.get("invoice_no")):
            continue
        events.append(_event("order", _order_payload(order), created_at=order.get("created_at")))
        for li in store.line_items(order["id"]):
            events.append(_event("line_item", _line_item_payload(order, li), created_at=li.get("created_at")))
            for ent in store.all("SELECT * FROM entitlements WHERE line_item_id=? ORDER BY created_at, id", (li["id"],)):
                payload = {
                    "merchant": order.get("merchant"),
                    "order_ref": order.get("order_ref") or order.get("invoice_no"),
                    "item_key": _item_key(li),
                    "kind": ent.get("kind"),
                    "provider": ent.get("provider"),
                    "term_months": ent.get("term_months"),
                    "start_anchor": ent.get("start_anchor"),
                    "concurrent": bool(ent.get("concurrent")),
                    "incident_scope": json.loads(ent["incident_scope"]) if ent.get("incident_scope") else None,
                    "exclusions": json.loads(ent["exclusions"]) if ent.get("exclusions") else None,
                    "clause": ent.get("clause"),
                    "source": ent.get("source"),
                    "needs_review": bool(ent.get("needs_review")),
                }
                events.append(_event("entitlement", payload, created_at=ent.get("created_at")))
        for d in store.all("SELECT * FROM delivery_events WHERE order_id=? ORDER BY recorded_at, id", (order["id"],)):
            payload = {
                "merchant": order.get("merchant"),
                "order_ref": order.get("order_ref") or order.get("invoice_no"),
                "delivered_at": d.get("delivered_at"),
                "source": d.get("source"),
                "confirmed": bool(d.get("confirmed")),
                "evidence": d.get("evidence"),
                "note": d.get("note"),
            }
            events.append(_event("delivery", payload, created_at=d.get("recorded_at")))
    for row in store.all("SELECT dv.* FROM deadline_versions dv WHERE dv.basis='user_override' ORDER BY dv.computed_at, dv.id"):
        li = store.get_line_item(row["line_item_id"])
        if not li:
            continue
        order = store.get_order(li["order_id"])
        if not order or not (order.get("order_ref") or order.get("invoice_no")):
            continue
        trace = json.loads(row.get("rule_trace") or "{}")
        payload = {
            "merchant": order.get("merchant"),
            "order_ref": order.get("order_ref") or order.get("invoice_no"),
            "item_key": _item_key(li),
            "kind": row.get("kind"),
            "due_date": row.get("due_date"),
            "reason": trace.get("reason") or trace.get("override_reason") or "synced user override",
            "evidence": trace.get("evidence"),
        }
        events.append(_event("deadline_override", payload, created_at=row.get("computed_at")))
    return events


def export_sync_bundle(store: Store, *, device_id: str | None = None) -> dict[str, Any]:
    """Build a portable sync bundle from local facts + previously imported events."""
    merged: dict[str, dict[str, Any]] = {}
    for ev in read_sync_log(store):
        merged[ev["event_id"]] = ev
    for ev in build_local_events(store):
        merged.setdefault(ev["event_id"], ev)
    order_rank = {"order": 0, "line_item": 1, "delivery": 2, "entitlement": 3, "deadline_override": 4}
    events = sorted(merged.values(), key=lambda e: (order_rank.get(e.get("type"), 9), e["event_id"]))
    return {
        "schema": SYNC_SCHEMA,
        "exported_at": utcnow(),
        "device_id": device_id or os.environ.get("COVER_DEVICE_ID") or "device",
        "events": events,
    }


def _find_order(store: Store, merchant: str, order_ref: str) -> dict[str, Any] | None:
    o = store.get_order_by_ref(merchant, order_ref)
    if o:
        return o
    return store.one("SELECT * FROM orders WHERE merchant=? AND invoice_no=?", (merchant, order_ref))


def _find_item(store: Store, order_id: str, item_key: str) -> dict[str, Any] | None:
    for li in store.line_items(order_id):
        if _item_key(li) == item_key:
            return li
    return None


def _apply_event(store: Store, event: dict[str, Any], results: dict[str, Any], affected_orders: set[str]) -> None:
    etype = event["type"]
    p = event["payload"]
    merchant = (p.get("merchant") or "").strip().lower()
    ref = p.get("order_ref")
    if not merchant or not ref:
        results["ignored"].append(event["event_id"])
        return
    if etype == "order":
        order, created = get_or_create_order(
            store,
            merchant=merchant,
            order_ref=ref,
            ordered_at=p.get("ordered_at"),
            currency=p.get("currency") or "INR",
            total_cents=p.get("total_cents"),
            invoice_no=p.get("invoice_no"),
            invoice_date=p.get("invoice_date"),
            actor="sync",
        )
        affected_orders.add(order["id"])
        if created:
            results["orders_created"] += 1
        return
    if etype == "line_item":
        order = _find_order(store, merchant, ref)
        if not order:
            results["ignored"].append(event["event_id"])
            return
        existing = _find_item(store, order["id"], p.get("item_key") or "")
        if existing is None:
            li = add_line_item(
                store,
                order["id"],
                raw_name=p.get("raw_name") or "Unnamed item",
                product_name=p.get("product_name"),
                category=p.get("category"),
                seller_type=p.get("seller_type") or "marketplace",
                fulfilment=p.get("fulfilment"),
                region=p.get("region") or "IN",
                promo_tag=p.get("promo_tag"),
                product_policy_tag=p.get("product_policy_tag"),
                quantity=int(p.get("quantity") or 1),
                unit_price_cents=p.get("unit_price_cents"),
                currency=p.get("currency"),
                sku=p.get("sku"),
                gtin=p.get("gtin"),
                model=p.get("model"),
                serial=p.get("serial"),
                actor="sync",
            )
            results["line_items_created"] += 1
        else:
            li = existing
            updates: dict[str, Any] = {}
            for f in ("product_name", "model", "sku", "gtin", "category", "seller_type", "fulfilment", "region", "promo_tag", "product_policy_tag", "quantity", "unit_price_cents", "currency", "serial"):
                if p.get(f) is not None and li.get(f) != p.get(f):
                    updates[f] = p.get(f)
            if updates:
                sets = ", ".join(f"{k}=?" for k in updates)
                store.execute(f"UPDATE line_items SET {sets} WHERE id=?", [*updates.values(), li["id"]])
                store.audit("sync", "line_item.synced_update", "line_item", li["id"], updates)
                results["line_items_updated"] += 1
        affected_orders.add(order["id"])
        return
    if etype == "delivery":
        order = _find_order(store, merchant, ref)
        if not order:
            results["ignored"].append(event["event_id"])
            return
        exists = store.one(
            "SELECT id FROM delivery_events WHERE order_id=? AND line_item_id IS NULL AND delivered_at=? AND source=?",
            (order["id"], p.get("delivered_at"), p.get("source") or "sync"),
        )
        if not exists:
            add_delivery_event(
                store,
                order["id"],
                p.get("delivered_at"),
                source=p.get("source") or "sync",
                evidence=p.get("evidence"),
                confirmed=bool(p.get("confirmed")),
                note=p.get("note") or "synced",
            )
            results["deliveries_created"] += 1
        affected_orders.add(order["id"])
        return
    if etype == "entitlement":
        order = _find_order(store, merchant, ref)
        if not order:
            results["ignored"].append(event["event_id"])
            return
        li = _find_item(store, order["id"], p.get("item_key") or "")
        if not li:
            results["ignored"].append(event["event_id"])
            return
        existing = store.one(
            "SELECT id FROM entitlements WHERE line_item_id=? AND kind=? AND IFNULL(provider,'')=? AND term_months=? AND IFNULL(clause,'')=?",
            (li["id"], p.get("kind"), p.get("provider") or "", p.get("term_months"), p.get("clause") or ""),
        )
        if not existing:
            add_entitlement(
                store,
                li["id"],
                p.get("kind"),
                p.get("provider"),
                int(p.get("term_months") or 0),
                start_anchor=p.get("start_anchor") or "purchase",
                concurrent=bool(p.get("concurrent", True)),
                incident_scope=p.get("incident_scope"),
                exclusions=p.get("exclusions"),
                clause=p.get("clause"),
                source=p.get("source") or "sync",
                needs_review=bool(p.get("needs_review")),
                actor="sync",
            )
            results["entitlements_created"] += 1
        affected_orders.add(order["id"])
        return
    if etype == "deadline_override":
        order = _find_order(store, merchant, ref)
        if not order:
            results["ignored"].append(event["event_id"])
            return
        li = _find_item(store, order["id"], p.get("item_key") or "")
        if not li:
            results["ignored"].append(event["event_id"])
            return
        kind = str(p.get("kind") or "").upper()
        exists = store.one(
            "SELECT id FROM deadline_versions WHERE line_item_id=? AND kind=? AND basis='user_override' AND due_date=?",
            (li["id"], kind, p.get("due_date")),
        )
        if not exists:
            from .corrections import override_deadline

            override_deadline(store, li["id"], kind, p.get("due_date"), str(p.get("reason") or "synced override"), evidence=p.get("evidence"), actor="sync")
            results["overrides_applied"] += 1
        return
    results["ignored"].append(event["event_id"])


def import_sync_bundle(store: Store, bundle: dict[str, Any], *, actor: str = "sync", as_of: Any = None) -> dict[str, Any]:
    if not isinstance(bundle, dict) or bundle.get("schema") != SYNC_SCHEMA or not isinstance(bundle.get("events"), list):
        raise SyncError(f"invalid sync bundle (expected schema {SYNC_SCHEMA})")
    known = {e["event_id"] for e in read_sync_log(store)}
    results: dict[str, Any] = {
        "schema": SYNC_SCHEMA,
        "events_received": len(bundle["events"]),
        "events_applied": 0,
        "events_skipped": 0,
        "orders_created": 0,
        "line_items_created": 0,
        "line_items_updated": 0,
        "deliveries_created": 0,
        "entitlements_created": 0,
        "overrides_applied": 0,
        "ignored": [],
        "deadlines_created": 0,
        "orders_recomputed": [],
    }
    affected_orders: set[str] = set()
    overrides: list[dict[str, Any]] = []
    for ev in bundle["events"]:
        if not isinstance(ev, dict) or not ev.get("event_id") or not ev.get("type") or not isinstance(ev.get("payload"), dict):
            raise SyncError("invalid event in sync bundle")
        # Recompute event id to reject tampered/mismatched ids (content-addressed log).
        expected = _event_id(ev["type"], ev["payload"])
        if ev["event_id"] != expected:
            raise SyncError(f"event id mismatch (tampered/corrupt): {ev.get('event_id')}")
        if ev["event_id"] in known:
            results["events_skipped"] += 1
            continue
        if ev["type"] == "deadline_override":
            overrides.append(ev)
        else:
            _apply_event(store, ev, results, affected_orders)
        known.add(ev["event_id"])
        _append_sync_log(store, ev)
        results["events_applied"] += 1
    # Deterministic recompute for affected orders after facts are applied.
    from datetime import date

    as_of_s = str(as_of)[:10] if as_of else date.today().isoformat()
    for oid in sorted(affected_orders):
        dl = compute_deadlines_for_order(store, oid, as_of=as_of_s, recompute=True, actor=actor)
        results["deadlines_created"] += len(dl["created"])
        results["orders_recomputed"].append(oid)
    # Overrides are applied after base deadlines so they supersede cleanly.
    for ev in overrides:
        _apply_event(store, ev, results, set())
        _append_sync_log(store, ev)
        results["events_applied"] += 1
    return results


def write_sync_bundle(bundle: dict[str, Any], path: str) -> str:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(bundle, indent=2, sort_keys=True), encoding="utf-8")
    harden_private_file(p)
    return str(p)


def read_sync_bundle(path: str) -> dict[str, Any]:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise SyncError(f"could not read sync bundle: {type(exc).__name__}") from exc


# ---------------------------------------------------------------------------
# Single-sender lease
# ---------------------------------------------------------------------------
def _lease_path(store: Store) -> str | None:
    if store.path == ":memory:":
        return None
    return store.path + ".sync.lock"


def acquire_sync_lease(store: Store, owner: str, ttl_seconds: int = 300) -> dict[str, Any]:
    owner = (owner or "").strip()
    if not owner:
        raise SyncLeaseError("lease owner is required")
    now = time.time()
    path = _lease_path(store)
    if path is None:
        cur = getattr(store, "_sync_lease", None)
        if cur and cur.get("owner") != owner and cur.get("expires_at", 0) > now:
            raise SyncLeaseError(f"sync lease held by {cur.get('owner')} until {int(cur.get('expires_at', 0))}")
        lease = {"owner": owner, "expires_at": now + max(1, int(ttl_seconds))}
        store._sync_lease = lease  # type: ignore[attr-defined]
        return lease
    lease = {"owner": owner, "expires_at": now + max(1, int(ttl_seconds))}
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(lease, fh)
        harden_private_file(path)
        return lease
    except FileExistsError:
        try:
            cur = json.loads(Path(path).read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            cur = {}
        if cur.get("owner") != owner and float(cur.get("expires_at") or 0) > now:
            raise SyncLeaseError(f"sync lease held by {cur.get('owner')} until {int(float(cur.get('expires_at') or 0))}")
        fd = os.open(path, os.O_WRONLY | os.O_TRUNC)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(lease, fh)
        harden_private_file(path)
        return lease


def release_sync_lease(store: Store, owner: str) -> bool:
    path = _lease_path(store)
    if path is None:
        cur = getattr(store, "_sync_lease", None)
        if cur and cur.get("owner") == owner:
            delattr(store, "_sync_lease")
            return True
        return False
    if not os.path.exists(path):
        return False
    try:
        cur = json.loads(Path(path).read_text(encoding="utf-8"))
        if cur.get("owner") != owner:
            return False
        os.remove(path)
        return True
    except OSError:
        return False


@contextmanager
def sync_lease(store: Store, owner: str, ttl_seconds: int = 300):
    acquire_sync_lease(store, owner, ttl_seconds)
    try:
        yield
    finally:
        release_sync_lease(store, owner)
