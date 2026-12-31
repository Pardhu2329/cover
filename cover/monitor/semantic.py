"""Semantic policy snapshot extraction + change monitor + review workflow.

Why semantic: a redesign (different HTML/classes/scripts/nav) with the same
policy text must NOT create a policy change event (DESIGN_QA Round 2 Q7).
Genuine rule changes are surfaced as pending events that a human approves;
approval creates a new immutable PolicyVersion with a future effective date.
Existing deadlines are never rewritten by a policy change (pinning).
"""
from __future__ import annotations

import html as _html
import os
import re
from datetime import date
from typing import Any

import requests
from bs4 import BeautifulSoup

from ..policies import (
    EDITABLE_POLICY_FIELDS,
    RULE_FIELDS,
    PolicyError,
    get_policy_version,
    insert_policy_version,
    next_version_number,
)
from ..store import Store
from ..util import fmt_date, new_id, normalize_text, sha256_bytes, sha256_file, truncate, utcnow

SEMANTIC_RULE_FIELDS = ("return_days", "return_type", "replacement_days", "warranty_months", "start_anchor")
_FIELD_PATTERNS = {
    "return_days": re.compile(r"return\s*window\s*[:\-]?\s*(\d+)\s*days?", re.I),
    "replacement_days": re.compile(r"replacement\s*window\s*[:\-]?\s*(\d+)\s*days?", re.I),
    "warranty_months": re.compile(r"warranty(?:\s*period)?\s*[:\-]?\s*(\d+)\s*months?", re.I),
    "return_type": re.compile(r"return\s*type\s*[:\-]?\s*([a-z_]+)", re.I),
    "start_anchor": re.compile(r"start\s*anchor\s*[:\-]?\s*([a-z_]+)", re.I),
    "effective_from": re.compile(r"effective\s*from\s*[:\-]?\s*(\d{4}-\d{2}-\d{2})", re.I),
}
_INT_FIELDS = {"return_days", "replacement_days", "warranty_months"}


class MonitorError(RuntimeError):
    pass


def extract_semantic(html_text: str) -> dict[str, Any]:
    """Extract the policy-relevant semantic model from an HTML page.

    Boilerplate (script/style/nav/header/footer/aside/template) is removed.
    Returns {"ok": bool, "reason"?, "fields", "citation", "canonical_text", "title"}.
    """
    soup = BeautifulSoup(html_text or "", "html.parser")
    for tag in soup(["script", "style", "noscript", "template"]):
        tag.decompose()
    main = soup.find("main") or soup.find("article") or soup.body or soup
    for tag in main.find_all(["script", "style", "noscript", "template", "header", "footer", "nav", "aside"]):
        tag.decompose()
    raw_lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in main.get_text("\n").splitlines()]
    lines = [ln for ln in raw_lines if ln]
    canonical_text = normalize_text(" ".join(lines))
    joined = " \n ".join(lines)

    fields: dict[str, Any] = {}
    for name, rx in _FIELD_PATTERNS.items():
        m = rx.search(joined)
        if not m:
            continue
        val: Any = m.group(1)
        if name in _INT_FIELDS:
            try:
                val = int(val)
            except ValueError:
                continue
        else:
            val = val.strip().lower()
        fields[name] = val

    has_rule = any(fields.get(k) is not None for k in ("return_days", "replacement_days", "warranty_months"))
    if not has_rule:
        return {"ok": False, "reason": "no_policy_fields_found", "fields": fields, "citation": None, "canonical_text": canonical_text, "lines": lines}

    citation = None
    bq = main.find("blockquote")
    if bq is not None:
        citation = " ".join(bq.get_text(" ").split())
    if not citation:
        for ln in lines:
            low = ln.lower()
            if any(tok in low for tok in ("within ", "warranty is", "eligible for", "may be returned")):
                citation = ln
                break
    if not citation:
        return {"ok": False, "reason": "no_clause_anchor", "fields": fields, "citation": None, "canonical_text": canonical_text, "lines": lines}

    h1 = main.find("h1")
    title = " ".join(h1.get_text(" ").split()) if h1 else None
    return {
        "ok": True,
        "fields": fields,
        "citation": citation,
        "canonical_text": canonical_text,
        "title": title,
        "lines": lines,
    }


def _full_page_text(html_text: str) -> str:
    """Normalized full-page visible text (scripts/styles removed) for citation checks."""
    soup = BeautifulSoup(html_text or "", "html.parser")
    for tag in soup(["script", "style", "noscript", "template", "svg"]):
        tag.decompose()
    body = soup.body or soup
    lines = [" ".join(ln.split()) for ln in body.get_text("\n").splitlines() if ln.strip()]
    return normalize_text(_html.unescape(" ".join(lines)))


def semantic_from_version(version: dict[str, Any]) -> dict[str, Any]:
    """Semantic model for an existing policy version (from its archived snapshot when possible)."""
    path = version.get("snapshot_path")
    if path and os.path.exists(path):
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            sem = extract_semantic(fh.read())
        if sem.get("ok"):
            return sem
    citation = version.get("citation") or ""
    fields = {
        "return_days": version.get("return_days"),
        "return_type": version.get("return_type"),
        "replacement_days": version.get("replacement_days"),
        "warranty_months": version.get("warranty_months"),
        "start_anchor": version.get("start_anchor"),
        "effective_from": version.get("effective_from"),
    }
    text = normalize_text(
        " ".join(
            f"{k} {v}"
            for k, v in fields.items()
            if v is not None
        )
        + " "
        + citation
    )
    return {"ok": bool(citation), "fields": {k: v for k, v in fields.items() if v is not None}, "citation": citation or None, "canonical_text": text, "title": None, "synthetic_from_row": True}


def read_source(source: str, timeout: int = 20, max_bytes: int = 10_000_000) -> bytes:
    """Read a local snapshot path or fetch an http(s) page (bounded)."""
    if source.startswith(("http://", "https://")):
        try:
            resp = requests.get(
                source,
                timeout=timeout,
                headers={
                    "User-Agent": "COVER-policy-monitor/0.1 (evidence snapshots)",
                    "Accept-Language": "en-IN,en;q=0.9",
                },
            )
        except requests.RequestException as exc:
            raise MonitorError(f"fetch failed: {exc}") from exc
        if resp.status_code >= 400:
            raise MonitorError(f"fetch failed: HTTP {resp.status_code}")
        if len(resp.content) > max_bytes:
            raise MonitorError(f"source too large: {len(resp.content)} bytes")
        return resp.content
    if not os.path.exists(source):
        raise MonitorError(f"source not found: {source}")
    if os.path.getsize(source) > max_bytes:
        raise MonitorError(f"source too large: {os.path.getsize(source)} bytes")
    with open(source, "rb") as fh:
        return fh.read()


def _store_snapshot(data: bytes, source: str, snapshot_dir: str) -> str:
    os.makedirs(snapshot_dir, exist_ok=True)
    sha = sha256_bytes(data)
    path = os.path.abspath(os.path.join(snapshot_dir, f"snapshot_{sha[:16]}.html"))
    if not os.path.exists(path):
        with open(path, "wb") as fh:
            fh.write(data)
    return path


def _base_fields(sem: dict[str, Any], version: dict[str, Any]) -> dict[str, Any]:
    out = {}
    for field in SEMANTIC_RULE_FIELDS:
        if sem.get("synthetic_from_row"):
            out[field] = version.get(field)
        elif sem.get("ok"):
            out[field] = sem["fields"].get(field, None)
        else:
            out[field] = version.get(field)
    return out


def _new_fields(sem: dict[str, Any]) -> dict[str, Any]:
    return {field: sem["fields"].get(field, None) for field in SEMANTIC_RULE_FIELDS}


def compare_semantics(base_sem: dict[str, Any], base_version: dict[str, Any], new_sem: dict[str, Any], new_sha: str, base_sha: str | None) -> dict[str, Any]:
    """Compare semantics; returns classification + changes."""
    old_fields = _base_fields(base_sem, base_version)
    new_fields = _new_fields(new_sem)
    changes: list[dict[str, Any]] = []
    for field in SEMANTIC_RULE_FIELDS:
        if old_fields.get(field) != new_fields.get(field):
            changes.append({"field": field, "old": old_fields.get(field), "new": new_fields.get(field)})
    old_cit = normalize_text(base_sem.get("citation"))
    new_cit = normalize_text(new_sem.get("citation"))
    citation_changed = old_cit != new_cit
    effective_changed = False
    old_eff = base_sem.get("fields", {}).get("effective_from") or base_version.get("effective_from")
    new_eff = new_sem.get("fields", {}).get("effective_from")
    effective_changed = bool(new_eff and old_eff and new_eff != old_eff)
    layout_changed = bool(base_sha and new_sha and base_sha != new_sha)

    if changes:
        classification = "material_change"
    elif citation_changed or base_sem.get("canonical_text") != new_sem.get("canonical_text"):
        classification = "editorial"
    else:
        classification = "no_change"
    return {
        "classification": classification,
        "changes": changes,
        "citation_changed": citation_changed,
        "old_citation": base_sem.get("citation"),
        "new_citation": new_sem.get("citation"),
        "effective_changed": effective_changed,
        "new_effective_from": new_eff,
        "layout_changed": layout_changed,
    }


def check_policy_source(
    store: Store,
    version_id: str,
    new_source: str,
    *,
    effective_from: Any = None,
    actor: str = "monitor",
    snapshot_dir: str = ".cover_snapshots",
    citation_fallback: bool = False,
) -> dict[str, Any]:
    """Monitor check one policy version against a new page snapshot.

    Never rewrites existing records. Material/editorial differences create a
    pending PolicyChangeEvent for human review; layout-only differences create no
    event; extraction failures become a review item (never a phantom change).

    ``citation_fallback=True`` is for verified full-page policies whose snapshots
    do not use the synthetic "return window: N days" markup. When the semantic
    extractor finds no labelled fields, the monitor checks whether the policy's
    verbatim citation still appears in the full page text: present → ``no_change``;
    missing → pending ``citation_missing`` event for human review (never auto-applied).
    """
    base = get_policy_version(store, version_id)
    if not base:
        raise MonitorError(f"policy version not found: {version_id}")
    data = read_source(new_source)
    new_sha = sha256_bytes(data)
    html_text = data.decode("utf-8", errors="replace")
    new_sem = extract_semantic(html_text)
    base_sem = semantic_from_version(base)
    base_sha = base.get("snapshot_sha256")
    result: dict[str, Any] = {
        "base_version_id": version_id,
        "policy_key": base["policy_key"],
        "new_source": new_source,
        "new_snapshot_sha256": new_sha,
        "base_snapshot_sha256": base_sha,
    }
    if not new_sem.get("ok") and citation_fallback and base.get("citation"):
        page_norm = _full_page_text(html_text)
        cit_norm = normalize_text(_html.unescape(base["citation"]))
        layout_changed = bool(base_sha and new_sha and base_sha != new_sha)
        if cit_norm and cit_norm in page_norm:
            store.audit(
                actor,
                "policy.monitor.citation_present",
                "policy_version",
                version_id,
                {"new_sha256": new_sha, "layout_changed": layout_changed},
            )
            result.update(
                {
                    "classification": "no_change",
                    "event_id": None,
                    "layout_changed": layout_changed,
                    "changes": [],
                    "citation_present": True,
                    "citation_fallback": True,
                }
            )
            return result
        # Citation missing: a human must review; never auto-apply anything.
        existing_event = store.one(
            "SELECT * FROM policy_change_events WHERE base_version_id=? AND new_snapshot_sha256=? AND review_state='pending' ORDER BY created_at LIMIT 1",
            (version_id, new_sha),
        )
        if existing_event is not None:
            result.update(
                {
                    "classification": "citation_missing",
                    "event_id": existing_event["id"],
                    "event": existing_event,
                    "changes": [],
                    "citation_present": False,
                    "citation_fallback": True,
                    "layout_changed": layout_changed,
                    "deduplicated": True,
                }
            )
            return result
        snap_path = os.path.abspath(new_source) if os.path.exists(new_source) else _store_snapshot(data, new_source, snapshot_dir)
        event_id = new_id("pce")
        changes_payload = {
            "rule_changes": [],
            "citation_changed": True,
            "old_citation": base["citation"],
            "new_citation": None,
            "citation_missing": True,
            "layout_changed": layout_changed,
        }
        store.execute(
            "INSERT INTO policy_change_events(id, created_at, policy_key, base_version_id, classification, changes, new_source, "
            "new_snapshot_sha256, new_snapshot_path, new_citation, proposed_effective_from, review_state, note) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?, 'pending', ?)",
            (
                event_id,
                utcnow(),
                base["policy_key"],
                version_id,
                "citation_missing",
                __import__("json").dumps(changes_payload, sort_keys=True),
                new_source,
                new_sha,
                snap_path,
                None,
                None,
                "Policy citation not found in monitored page — review manually (page may have changed wording/structure).",
            ),
        )
        store.audit(
            actor,
            "policy.change.detected",
            "policy_change_event",
            event_id,
            {"base_version_id": version_id, "classification": "citation_missing", "changes": [], "citation_present": False},
        )
        event = store.one("SELECT * FROM policy_change_events WHERE id=?", (event_id,))
        result.update(
            {
                "classification": "citation_missing",
                "event_id": event_id,
                "event": event,
                "changes": [],
                "citation_present": False,
                "citation_fallback": True,
                "layout_changed": layout_changed,
            }
        )
        return result

    if not new_sem.get("ok"):
        rid = store.add_review(
            "policy",
            "extraction_failure",
            "policy_version",
            version_id,
            payload={"reason": new_sem.get("reason"), "new_source": new_source, "new_sha256": new_sha},
        )
        store.audit(actor, "policy.monitor.extraction_failed", "policy_version", version_id, {"reason": new_sem.get("reason"), "new_source": new_source})
        result.update({"classification": "extraction_failure", "event_id": None, "review_item_id": rid, "reason": new_sem.get("reason")})
        return result

    cmp = compare_semantics(base_sem, base, new_sem, new_sha, base_sha)
    snap_path = os.path.abspath(new_source) if os.path.exists(new_source) else _store_snapshot(data, new_source, snapshot_dir)

    if cmp["classification"] == "no_change":
        store.audit(
            actor,
            "policy.monitor.no_change",
            "policy_version",
            version_id,
            {"layout_changed": cmp["layout_changed"], "new_sha256": new_sha},
        )
        result.update({"classification": "no_change", "event_id": None, "layout_changed": cmp["layout_changed"], "changes": [], **{k: cmp[k] for k in ("citation_changed", "effective_changed", "new_effective_from")}})
        return result

    # Idempotent monitoring: repeated checks that observe the same pending change
    # (same base version + same new snapshot hash) return the existing event
    # instead of piling up duplicates on every scheduled watch run.
    existing_event = store.one(
        "SELECT * FROM policy_change_events WHERE base_version_id=? AND new_snapshot_sha256=? AND review_state='pending' ORDER BY created_at LIMIT 1",
        (version_id, new_sha),
    )
    if existing_event is not None:
        result.update(
            {
                "classification": cmp["classification"],
                "event_id": existing_event["id"],
                "event": existing_event,
                "changes": cmp["changes"],
                "deduplicated": True,
                **{k: cmp[k] for k in ("citation_changed", "effective_changed", "new_effective_from", "layout_changed")},
            }
        )
        return result

    event_id = new_id("pce")
    proposed_eff = fmt_date(effective_from) if effective_from else (cmp.get("new_effective_from") or None)
    changes_payload = {
        "rule_changes": cmp["changes"],
        "citation_changed": cmp["citation_changed"],
        "old_citation": cmp["old_citation"],
        "new_citation": cmp["new_citation"],
        "layout_changed": cmp["layout_changed"],
    }
    import json as _json

    store.execute(
        "INSERT INTO policy_change_events(id, created_at, policy_key, base_version_id, classification, changes, new_source, "
        "new_snapshot_sha256, new_snapshot_path, new_citation, proposed_effective_from, review_state, note) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?, 'pending', ?)",
        (
            event_id,
            utcnow(),
            base["policy_key"],
            version_id,
            cmp["classification"],
            _json.dumps(changes_payload, sort_keys=True),
            new_source,
            new_sha,
            snap_path,
            cmp["new_citation"],
            proposed_eff,
            "layout changed but policy text identical" if cmp.get("layout_changed") and not cmp["changes"] else None,
        ),
    )
    store.audit(
        actor,
        "policy.change.detected",
        "policy_change_event",
        event_id,
        {"base_version_id": version_id, "classification": cmp["classification"], "changes": cmp["changes"], "effective_from": proposed_eff},
    )
    event = store.one("SELECT * FROM policy_change_events WHERE id=?", (event_id,))
    result.update({"classification": cmp["classification"], "event_id": event_id, "event": event, "changes": cmp["changes"], **{k: cmp[k] for k in ("citation_changed", "effective_changed", "new_effective_from", "layout_changed")}})
    return result


def run_watchlist(
    store: Store,
    watchlist_path: str,
    *,
    actor: str = "watcher",
    snapshot_dir: str = ".cover_snapshots",
) -> list[dict[str, Any]]:
    """Run policy checks for every entry in a watchlist YAML.

    YAML shape:
        watch:
          - version_id: amazon_in:audio_headphones@v2
            source: https://merchant.example/returns/headphones   # or local snapshot path

    Designed to be invoked from cron / systemd timer / Task Scheduler / GitHub
    Actions. Fetch errors become review items, repeated observations of the same
    pending change are deduplicated, and no existing deadline is ever modified.
    """
    import yaml

    with open(watchlist_path, "r", encoding="utf-8") as fh:
        doc = yaml.safe_load(fh) or {}
    entries = doc.get("watch") or []
    base_dir = os.path.dirname(os.path.abspath(watchlist_path))
    results: list[dict[str, Any]] = []
    for entry in entries:
        version_ids = entry.get("version_ids")
        if not isinstance(version_ids, list) or not version_ids:
            version_ids = [entry.get("version_id")] if entry.get("version_id") else []
        source = entry.get("source")
        if not version_ids or not source:
            results.append({"version_id": entry.get("version_id"), "source": source, "classification": "invalid_entry"})
            continue
        src = str(source)
        if not src.startswith(("http://", "https://")) and not os.path.exists(src):
            alt = os.path.normpath(os.path.join(base_dir, src))
            if os.path.exists(alt):
                src = alt
        citation_fallback = bool(entry.get("citation_fallback") or entry.get("mode") == "citation")
        for version_id in version_ids:
            try:
                res = check_policy_source(
                    store,
                    version_id,
                    src,
                    actor=actor,
                    snapshot_dir=snapshot_dir,
                    citation_fallback=citation_fallback,
                )
                results.append(
                    {
                        "version_id": version_id,
                        "source": source,
                        "classification": res["classification"],
                        "event_id": res.get("event_id"),
                        "layout_changed": res.get("layout_changed"),
                        "deduplicated": res.get("deduplicated", False),
                        "citation_present": res.get("citation_present"),
                        "changes": res.get("changes") or [],
                    }
                )
            except MonitorError as exc:
                rid = store.add_review("policy", "monitor_fetch_failed", "policy_version", version_id, payload={"source": source, "error": str(exc)})
                store.audit(actor, "policy.monitor.fetch_failed", "policy_version", version_id, {"source": source, "error": str(exc)})
                results.append({"version_id": version_id, "source": source, "classification": "fetch_failed", "error": str(exc), "review_item_id": rid})
    return results


def list_policy_events(store: Store, state: str | None = None) -> list[dict[str, Any]]:
    if state:
        return store.all("SELECT * FROM policy_change_events WHERE review_state=? ORDER BY created_at DESC", (state,))
    return store.all("SELECT * FROM policy_change_events ORDER BY created_at DESC")


def review_policy_event(
    store: Store,
    event_id: str,
    approve: bool,
    *,
    effective_from: Any = None,
    reviewer: str = "reviewer",
) -> dict[str, Any]:
    """Approve (create new immutable PolicyVersion) or reject a pending change event.

    Approval never touches existing deadlines or the base policy version.
    """
    event = store.one("SELECT * FROM policy_change_events WHERE id=?", (event_id,))
    if not event:
        raise MonitorError(f"policy change event not found: {event_id}")
    if event["review_state"] != "pending":
        raise MonitorError(f"policy change event is not pending (state={event['review_state']})")
    now = utcnow()
    if not approve:
        store.execute(
            "UPDATE policy_change_events SET review_state='rejected', reviewed_at=?, reviewer=? WHERE id=?",
            (now, reviewer, event_id),
        )
        store.audit(reviewer, "policy.change.rejected", "policy_change_event", event_id, {})
        return store.one("SELECT * FROM policy_change_events WHERE id=?", (event_id,)) or event

    base = get_policy_version(store, event["base_version_id"])
    if not base:
        raise MonitorError(f"base policy version missing: {event['base_version_id']}")
    snap_path = event.get("new_snapshot_path")
    if not snap_path or not os.path.exists(snap_path):
        raise MonitorError("new snapshot file missing; cannot approve")
    with open(snap_path, "r", encoding="utf-8", errors="replace") as fh:
        sem = extract_semantic(fh.read())
    if not sem.get("ok"):
        raise MonitorError(f"new snapshot has no extractable policy rules: {sem.get('reason')}")
    new_fields = _new_fields(sem)
    eff = fmt_date(effective_from) if effective_from else (event.get("proposed_effective_from") or sem["fields"].get("effective_from"))
    if not eff:
        raise MonitorError("effective_from is required to approve (no effective date found in snapshot metadata or event)")
    next_ver = next_version_number(store, base["policy_key"])
    data = {
        "id": f"{base['policy_key']}@v{next_ver}",
        "policy_key": base["policy_key"],
        "version": next_ver,
        "merchant": base["merchant"],
        "category": base["category"],
        "seller_type": base["seller_type"],
        "fulfilment": base.get("fulfilment") or "*",
        "channel": base["channel"],
        "region": base["region"],
        "promo_tag": base["promo_tag"],
        "product_policy_tag": base.get("product_policy_tag") or "*",
        "precedence": base["precedence"],
        **new_fields,
        "effective_from": eff,
        "effective_to": None,
        "source_url": base["source_url"],
        "citation": sem.get("citation") or event.get("new_citation") or base["citation"],
        "snapshot_sha256": event.get("new_snapshot_sha256"),
        "snapshot_path": snap_path,
        "verified_on": date.today().isoformat(),
        "ttl_days": base.get("ttl_days") or 90,
        "created_at": now,
        "created_by": reviewer,
        "change_reason": f"Approved policy change {event_id} from {base['id']}",
        "supersedes_version_id": base["id"],
    }
    if not data.get("return_type") and data.get("return_days"):
        data["return_type"] = "refund"
    try:
        row = insert_policy_version(store, data)
    except PolicyError as exc:
        raise MonitorError(f"cannot approve event: {exc}") from exc
    store.execute(
        "UPDATE policy_change_events SET review_state='approved', reviewed_at=?, reviewer=?, new_version_id=?, proposed_effective_from=? WHERE id=?",
        (now, reviewer, row["id"], eff, event_id),
    )
    store.audit(
        reviewer,
        "policy.change.approved",
        "policy_change_event",
        event_id,
        {"new_version_id": row["id"], "base_version_id": base["id"], "effective_from": eff},
    )
    updated = store.one("SELECT * FROM policy_change_events WHERE id=?", (event_id,))
    return {"event": updated, "new_version": row}


__all__ = [
    "MonitorError",
    "SEMANTIC_RULE_FIELDS",
    "check_policy_source",
    "compare_semantics",
    "extract_semantic",
    "list_policy_events",
    "read_source",
    "review_policy_event",
    "run_watchlist",
    "semantic_from_version",
]
