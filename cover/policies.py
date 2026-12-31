"""Policy pack import (policy-as-versioned-data) and the rule resolver.

A policy version is an immutable row keyed by (policy_key, version) with:
  * dimensions: merchant, category, seller_type, channel, region, promo_tag
  * rules: return_days, return_type, replacement_days, warranty_months, start_anchor
  * validity: effective_from/effective_to (valid time), verified_on + ttl_days (staleness)
  * evidence: source_url, citation (quoted span), snapshot_sha256, snapshot_path

Resolution never guesses silently: it returns one of
  RESOLVED | NEEDS_CONFIRMATION | CONFLICT | UNRESOLVED
with a deterministic rule trace, candidates and a conservative choice for conflicts.
"""
from __future__ import annotations

import os
from typing import Any

import yaml

from .store import Store
from .util import canonical_json, fmt_date, parse_date, sha256_file, utcnow

STATUS_RESOLVED = "RESOLVED"
STATUS_NEEDS_CONFIRMATION = "NEEDS_CONFIRMATION"
STATUS_CONFLICT = "CONFLICT"
STATUS_UNRESOLVED = "UNRESOLVED"

RULE_FIELDS = (
    "return_days",
    "return_type",
    "replacement_days",
    "warranty_months",
    "start_anchor",
)
EDITABLE_POLICY_FIELDS = (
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
    "change_reason",
)


class PolicyError(ValueError):
    """Invalid policy definition or evidence."""


def _opt_int(value: Any, name: str, minimum: int = 0) -> int | None:
    if value is None or value == "":
        return None
    try:
        out = int(value)
    except (TypeError, ValueError) as exc:
        raise PolicyError(f"{name} must be an integer, got {value!r}") from exc
    if out < minimum:
        raise PolicyError(f"{name} must be >= {minimum}, got {out}")
    return out


def normalize_policy_row(data: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalize a policy version dict. Raises PolicyError."""
    key = str(data.get("policy_key") or "").strip()
    if not key:
        raise PolicyError("policy_key is required")
    merchant = str(data.get("merchant") or "").strip()
    if not merchant:
        raise PolicyError("merchant is required")
    try:
        version = int(data.get("version"))
    except (TypeError, ValueError) as exc:
        raise PolicyError("version must be a positive integer") from exc
    if version < 1:
        raise PolicyError("version must be >= 1")

    def dim(name: str) -> str:
        v = data.get(name)
        return "*" if v in (None, "") else str(v).strip()

    promo = data.get("promo_tag")
    promo_tag = None if promo in (None, "", "*") else str(promo).strip()
    ppt = data.get("product_policy_tag")
    product_policy_tag = "*" if ppt in (None, "", "*") else str(ppt).strip()

    start_anchor = str(data.get("start_anchor") or "delivery_date")
    if start_anchor not in ("order_date", "delivery_date", "invoice_date"):
        raise PolicyError("start_anchor must be 'order_date', 'delivery_date' or 'invoice_date'")

    return_type = data.get("return_type")
    if return_type in ("", None):
        return_type = None
    if return_type not in (None, "refund", "replacement_only", "none"):
        raise PolicyError("return_type must be refund|replacement_only|none")

    effective_from = fmt_date(data["effective_from"]) if data.get("effective_from") else None
    if not effective_from:
        raise PolicyError("effective_from is required")
    effective_to = fmt_date(data["effective_to"]) if data.get("effective_to") else None
    if effective_to and effective_to < effective_from:
        raise PolicyError("effective_to must be >= effective_from")

    source_url = data.get("source_url")
    citation = data.get("citation")
    verified_on = fmt_date(data["verified_on"]) if data.get("verified_on") else None
    if not source_url:
        raise PolicyError("source_url is required (evidence)")
    if not citation:
        raise PolicyError("citation is required (quoted evidence span)")
    if not verified_on:
        raise PolicyError("verified_on is required (freshness evidence)")

    row = {
        "id": str(data.get("id") or f"{key}@v{version}"),
        "policy_key": key,
        "version": version,
        "merchant": merchant,
        "category": dim("category"),
        "seller_type": dim("seller_type"),
        "fulfilment": dim("fulfilment"),
        "channel": dim("channel"),
        "region": dim("region"),
        "promo_tag": promo_tag,
        "product_policy_tag": product_policy_tag,
        "precedence": int(data.get("precedence") if data.get("precedence") is not None else 50),
        "return_days": _opt_int(data.get("return_days"), "return_days", 0),
        "return_type": return_type,
        "replacement_days": _opt_int(data.get("replacement_days"), "replacement_days", 0),
        "warranty_months": _opt_int(data.get("warranty_months"), "warranty_months", 0),
        "start_anchor": start_anchor,
        "effective_from": effective_from,
        "effective_to": effective_to,
        "source_url": str(source_url),
        "citation": str(citation),
        "snapshot_sha256": data.get("snapshot_sha256"),
        "snapshot_path": data.get("snapshot_path"),
        "verified_on": verified_on,
        "ttl_days": int(data.get("ttl_days") if data.get("ttl_days") is not None else 90),
        "created_at": data.get("created_at") or utcnow(),
        "created_by": data.get("created_by") or "policy_pack",
        "change_reason": data.get("change_reason"),
        "supersedes_version_id": data.get("supersedes_version_id"),
    }
    if row["return_type"] is None and row["return_days"] is not None:
        row["return_type"] = "refund"
    if row["return_type"] == "none" and row["return_days"] not in (None, 0):
        raise PolicyError("return_type 'none' must not have return_days")
    all_rule_fields_absent = row["return_days"] is None and row["replacement_days"] is None and row["warranty_months"] is None
    # An explicit non-returnable policy (return_type 'none' with no return/replacement
    # days) is a valid rule: it resolves coverage and produces a NON_RETURNABLE record
    # instead of inventing a deadline or falling through to no_policy.
    explicit_non_returnable = row["return_type"] == "none" and row["return_days"] in (None, 0) and row["replacement_days"] in (None, 0)
    if all_rule_fields_absent and not explicit_non_returnable:
        raise PolicyError(f"policy {row['id']} defines no rules")
    if row["ttl_days"] < 0:
        raise PolicyError("ttl_days must be >= 0")
    return row


def is_non_returnable(version: dict[str, Any]) -> bool:
    """True when a policy version explicitly states there is no return/replacement window."""
    return (
        version.get("return_type") == "none"
        and not (version.get("return_days") is not None and int(version.get("return_days") or 0) > 0)
        and not (version.get("replacement_days") is not None and int(version.get("replacement_days") or 0) > 0)
    )


def insert_policy_version(store: Store, data: dict[str, Any]) -> dict[str, Any]:
    """Insert one immutable policy version. Existing id -> PolicyError."""
    row = normalize_policy_row(data)
    if store.one("SELECT id FROM policy_versions WHERE id=?", (row["id"],)):
        raise PolicyError(f"policy version already exists: {row['id']}")
    cols = list(row.keys())
    store.execute(
        f"INSERT INTO policy_versions({','.join(cols)}) VALUES ({','.join(['?'] * len(cols))})",
        [row[c] for c in cols],
    )
    store.audit(
        row["created_by"],
        "policy.version.created",
        "policy_version",
        row["id"],
        {
            "policy_key": row["policy_key"],
            "version": row["version"],
            "effective_from": row["effective_from"],
            "citation": row["citation"],
        },
    )
    # Notify waiting merchant requests when a verified policy version arrives:
    # either a product-page-tagged rule or a verified merchant-wide rule (precedence 95).
    is_verified_rule = row.get("product_policy_tag") not in (None, "", "*") or int(row.get("precedence") or 0) >= 95
    if is_verified_rule:
        try:
            from .merchants import sync_requests

            sync_requests(store)
        except Exception:  # pragma: no cover - additive notification; never block import
            pass
    return row


def import_policy_pack(store: Store, yaml_path: str, actor: str = "policy_pack") -> list[dict[str, Any]]:
    """Import a policy pack YAML. Idempotent: existing version ids are skipped."""
    with open(yaml_path, "r", encoding="utf-8") as fh:
        doc = yaml.safe_load(fh) or {}
    base_dir = os.path.dirname(os.path.abspath(yaml_path))
    inserted: list[dict[str, Any]] = []
    for group in doc.get("policies", []):
        key = group.get("key")
        if not key:
            raise PolicyError("policy group missing key")
        merchant = group.get("merchant")
        defaults = {
            "category": group.get("category", "*"),
            "seller_type": group.get("seller_type", "*"),
            "channel": group.get("channel", "*"),
            "region": group.get("region", "*"),
            "promo_tag": group.get("promo_tag"),
            "product_policy_tag": group.get("product_policy_tag", "*"),
            "precedence": group.get("precedence", 50),
        }
        for ver in group.get("versions", []):
            row = {**defaults, **ver, "policy_key": key, "merchant": merchant}
            row["version"] = ver.get("version")
            row.setdefault("created_by", actor)
            snap = row.get("snapshot_path")
            if snap:
                # store path relative to the YAML file; hash absolute resolution
                abs_snap = snap if os.path.isabs(snap) else os.path.normpath(os.path.join(base_dir, snap))
                if os.path.exists(abs_snap):
                    row["snapshot_sha256"] = row.get("snapshot_sha256") or sha256_file(abs_snap)
            normalized = normalize_policy_row(row)
            if store.one("SELECT id FROM policy_versions WHERE id=?", (normalized["id"],)):
                continue
            if row.get("snapshot_path"):
                abs_snap = row["snapshot_path"] if os.path.isabs(row["snapshot_path"]) else os.path.normpath(
                    os.path.join(base_dir, row["snapshot_path"])
                )
                normalized["snapshot_path"] = abs_snap
                if os.path.exists(abs_snap):
                    normalized["snapshot_sha256"] = sha256_file(abs_snap)
            insert_policy_version(store, normalized)
            inserted.append(normalized)
    return inserted


def validate_policy_pack(yaml_path: str) -> dict[str, Any]:
    """Strict, non-throwing validation of a policy pack for contributors/CI.

    Returns {"ok", "errors", "warnings", "versions", "policies"}. Every version must
    pass schema rules, cite a clause, archive an existing snapshot whose SHA-256
    matches when declared, and avoid duplicate (key, version) pairs inside the pack.
    """
    errors: list[str] = []
    warnings: list[str] = []
    versions = 0
    keys = 0
    try:
        with open(yaml_path, "r", encoding="utf-8") as fh:
            doc = yaml.safe_load(fh) or {}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "errors": [f"YAML parse error: {exc}"], "warnings": [], "versions": 0, "policies": 0}
    if not isinstance(doc, dict):
        return {"ok": False, "errors": ["pack must be a YAML mapping with a 'policies' list"], "warnings": [], "versions": 0, "policies": 0}
    if "pack_version" not in doc:
        warnings.append("pack_version is missing (add pack_version: 1)")
    base_dir = os.path.dirname(os.path.abspath(yaml_path))
    groups = doc.get("policies")
    if not isinstance(groups, list) or not groups:
        errors.append("policies must be a non-empty list")
        groups = []
    seen: set[tuple[str, int]] = set()
    for gi, group in enumerate(groups):
        if not isinstance(group, dict):
            errors.append(f"policies[{gi}] is not a mapping")
            continue
        key = group.get("key")
        merchant = group.get("merchant")
        if not key:
            errors.append(f"policies[{gi}] is missing key")
            continue
        if not merchant:
            errors.append(f"policy {key}: missing merchant")
        keys += 1
        vers = group.get("versions")
        if not isinstance(vers, list) or not vers:
            errors.append(f"policy {key}: versions must be a non-empty list")
            continue
        defaults = {k: group[k] for k in ("category", "seller_type", "fulfilment", "channel", "region", "promo_tag", "product_policy_tag", "precedence") if k in group}
        for vi, ver in enumerate(vers):
            if not isinstance(ver, dict):
                errors.append(f"policy {key}: versions[{vi}] is not a mapping")
                continue
            row = {**defaults, **ver, "policy_key": key, "merchant": merchant}
            row["version"] = ver.get("version")
            row_id = f"{key}@v{ver.get('version')}"
            try:
                norm = normalize_policy_row(row)
            except PolicyError as exc:
                errors.append(f"{row_id}: {exc}")
                continue
            versions += 1
            pair = (key, int(norm["version"]))
            if pair in seen:
                errors.append(f"{row_id}: duplicate policy key + version inside this pack")
            seen.add(pair)
            if not str(norm["source_url"]).startswith(("http://", "https://")):
                warnings.append(f"{row_id}: source_url is not http(s): {norm['source_url']}")
            citation_text = str(norm["citation"]).strip()
            # Explicit non-returnable product-page descriptors are legitimately short
            # (e.g. Flipkart's observed "No returns"); other rules should quote a clause.
            short_ok = norm.get("return_type") == "none" and len(citation_text) >= 8
            if len(citation_text) < 15 and not short_ok:
                warnings.append(f"{row_id}: citation is very short - quote the actual clause")
            snap = ver.get("snapshot_path")
            if not snap:
                errors.append(f"{row_id}: snapshot_path is required (archived HTML evidence)")
            else:
                abs_snap = snap if os.path.isabs(snap) else os.path.normpath(os.path.join(base_dir, snap))
                if not os.path.exists(abs_snap):
                    errors.append(f"{row_id}: snapshot_path does not exist: {snap}")
                else:
                    declared = ver.get("snapshot_sha256")
                    actual = sha256_file(abs_snap)
                    if declared and declared != actual:
                        errors.append(f"{row_id}: declared snapshot_sha256 does not match {snap}")
            if norm["return_days"] == 0 or norm["warranty_months"] == 0:
                warnings.append(f"{row_id}: zero-length rule (is that intentional?)")
    return {"ok": not errors, "errors": errors, "warnings": warnings, "versions": versions, "policies": keys}


def tag_vocabulary(store: Store, merchant: str | None = None) -> list[dict[str, Any]]:
    """Latest policy version per (merchant, product_policy_tag) — the tag chooser for users."""
    rows = store.all("SELECT * FROM policy_versions WHERE product_policy_tag IS NOT NULL AND product_policy_tag != '*' ORDER BY merchant, product_policy_tag, effective_from, version")
    latest: dict[tuple[str, str], dict[str, Any]] = {}
    for r in rows:
        key = (r["merchant"], r["product_policy_tag"])
        cur = latest.get(key)
        if cur is None or (r["effective_from"], int(r["version"])) > (cur["effective_from"], int(cur["version"])):
            latest[key] = r
    out = [
        {
            "merchant": r["merchant"],
            "product_policy_tag": r["product_policy_tag"],
            "policy_version_id": r["id"],
            "return_days": r["return_days"],
            "return_type": r["return_type"],
            "replacement_days": r["replacement_days"],
            "warranty_months": r["warranty_months"],
            "start_anchor": r["start_anchor"],
            "citation": r["citation"],
            "source_url": r["source_url"],
            "verified_on": r["verified_on"],
        }
        for r in sorted(latest.values(), key=lambda x: (x["merchant"], x["product_policy_tag"]))
    ]
    if merchant:
        out = [x for x in out if x["merchant"] == merchant]
    return out


def verified_merchant_rules(store: Store, merchant: str) -> list[dict[str, Any]]:
    """Latest verified merchant-wide rule per policy key (no product-page tag needed).

    These are precedence-95 wildcard-tag rules such as Pai International's damaged/DOA
    4-day return window. Product-page-tag rules are listed separately by
    :func:`tag_vocabulary`.
    """
    rows = store.all(
        "SELECT * FROM policy_versions WHERE merchant=? AND product_policy_tag='*' AND precedence >= 95 "
        "ORDER BY policy_key, effective_from, version",
        (merchant,),
    )
    latest: dict[str, dict[str, Any]] = {}
    for r in rows:
        key = r["policy_key"]
        cur = latest.get(key)
        if cur is None or (r["effective_from"], int(r["version"])) > (cur["effective_from"], int(cur["version"])):
            latest[key] = r
    return [latest[k] for k in sorted(latest)]


def get_policy_version(store: Store, version_id: str) -> dict[str, Any] | None:
    return store.one("SELECT * FROM policy_versions WHERE id=?", (version_id,))


def list_policy_versions(store: Store, merchant: str | None = None, policy_key: str | None = None) -> list[dict[str, Any]]:
    sql = "SELECT * FROM policy_versions"
    clauses, params = [], []
    if merchant:
        clauses.append("merchant=?")
        params.append(merchant)
    if policy_key:
        clauses.append("policy_key=?")
        params.append(policy_key)
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY merchant, policy_key, version"
    return store.all(sql, params)


def next_version_number(store: Store, policy_key: str) -> int:
    current = store.scalar("SELECT MAX(version) FROM policy_versions WHERE policy_key=?", (policy_key,))
    return int(current or 0) + 1


def is_stale(version: dict[str, Any], as_of: Any) -> bool:
    """A policy version is stale when today's date is past verified_on + ttl_days."""
    if not version.get("verified_on"):
        return True
    verified = parse_date(version["verified_on"])
    as_of_d = parse_date(as_of)
    ttl = int(version.get("ttl_days") if version.get("ttl_days") is not None else 90)
    return (as_of_d - verified).days > ttl


def _effective_versions(store: Store, merchant: str, pin_date: str) -> list[dict[str, Any]]:
    """All policy versions in force for merchant at pin_date, newest version per policy_key."""
    rows = store.all(
        "SELECT * FROM policy_versions WHERE merchant=? AND effective_from <= ? "
        "AND (effective_to IS NULL OR effective_to >= ?)",
        (merchant, pin_date, pin_date),
    )
    by_key: dict[str, dict[str, Any]] = {}
    for row in rows:
        cur = by_key.get(row["policy_key"])
        if cur is None or (row["effective_from"], row["version"]) > (cur["effective_from"], cur["version"]):
            by_key[row["policy_key"]] = row
    return list(by_key.values())


def _dim_match(version: dict[str, Any], facts: dict[str, Any]) -> bool:
    for dim in ("category", "seller_type", "fulfilment", "channel", "region"):
        val = version.get(dim) or "*"
        fact = facts.get(dim)
        if val != "*" and fact != val:
            return False
    promo = version.get("promo_tag")
    if promo not in (None, "*") and facts.get("promo_tag") != promo:
        return False
    tag = version.get("product_policy_tag")
    if tag not in (None, "", "*") and facts.get("product_policy_tag") != tag:
        return False
    return True


def _specificity(version: dict[str, Any], facts: dict[str, Any]) -> dict[str, int]:
    return {
        "policy_tag_exact": 1 if facts.get("product_policy_tag") and version.get("product_policy_tag") == facts.get("product_policy_tag") else 0,
        "category_exact": 1 if facts.get("category") and version.get("category") == facts.get("category") else 0,
        "promo_exact": 1 if facts.get("promo_tag") and version.get("promo_tag") == facts.get("promo_tag") else 0,
        "seller_exact": 1 if facts.get("seller_type") and version.get("seller_type") == facts.get("seller_type") else 0,
        "fulfilment_exact": 1 if facts.get("fulfilment") and version.get("fulfilment") == facts.get("fulfilment") else 0,
        "region_exact": 1 if facts.get("region") and version.get("region") == facts.get("region") else 0,
        "channel_exact": 1 if facts.get("channel") and version.get("channel") == facts.get("channel") else 0,
    }


def _rank_tuple(version: dict[str, Any], spec: dict[str, int]) -> tuple:
    return (
        int(version.get("precedence") or 0),
        spec["policy_tag_exact"],
        spec["category_exact"],
        spec["promo_exact"],
        spec["seller_exact"],
        spec["fulfilment_exact"],
        spec["region_exact"],
        spec["channel_exact"],
        version["effective_from"],
        int(version["version"]),
    )


def _fingerprint(version: dict[str, Any]) -> tuple:
    return tuple(version.get(f) for f in RULE_FIELDS)


def _compatible_ignoring(version: dict[str, Any], facts: dict[str, Any], ignore: str) -> bool:
    for dim in ("category", "seller_type", "fulfilment", "channel", "region"):
        if dim == ignore:
            continue
        val = version.get(dim) or "*"
        if val != "*" and facts.get(dim) != val:
            return False
    promo = version.get("promo_tag")
    if promo not in (None, "*") and facts.get("promo_tag") != promo:
        return False
    if ignore != "product_policy_tag":
        tag = version.get("product_policy_tag")
        if tag not in (None, "", "*") and facts.get("product_policy_tag") != tag:
            return False
    return True


def resolve_policy(store: Store, facts: dict[str, Any], as_of: Any) -> dict[str, Any]:
    """Resolve the applicable policy version for a purchase.

    facts keys: merchant, category, seller_type, fulfilment, channel, region,
    promo_tag, product_policy_tag, pin_date. Returns a serializable resolution dict; see
    module docstring.
    """
    as_of_s = fmt_date(as_of)
    pin_date = facts.get("pin_date")
    merchant = facts.get("merchant")
    trace: dict[str, Any] = {"facts": dict(facts), "as_of": as_of_s}

    def unresolved(reason: str, stale: bool = False, candidates: list | None = None, version=None):
        trace["reason"] = reason
        return {
            "status": STATUS_UNRESOLVED,
            "reason": reason,
            "stale": stale,
            "version": version,
            "candidates": candidates or [],
            "conflict_versions": [],
            "uncertainties": [],
            "trace": trace,
        }

    if not merchant:
        return unresolved("missing_merchant")
    if not pin_date:
        return unresolved("missing_order_date")
    pin_date = fmt_date(pin_date)

    effective = _effective_versions(store, merchant, pin_date)
    matching = [v for v in effective if _dim_match(v, facts)]
    if not matching:
        trace["effective_keys"] = sorted({v["policy_key"] for v in effective})
        return unresolved("no_policy")

    scored = []
    for v in matching:
        spec = _specificity(v, facts)
        scored.append((_rank_tuple(v, spec), spec, v))
    scored.sort(key=lambda item: item[0], reverse=True)
    top_rank, top_spec, top = scored[0]

    # Uncertainty: a wildcard matched while a known fact is missing and a more
    # specific applicable policy exists for this merchant.
    uncertainties: list[str] = []
    for dim in ("product_policy_tag", "category", "seller_type", "fulfilment", "channel"):
        if facts.get(dim) is None and (top.get(dim) in (None, "*")):
            more_specific = [
                v
                for v in effective
                if (v.get(dim) not in (None, "*")) and _compatible_ignoring(v, facts, dim)
            ]
            if more_specific:
                uncertainties.append(f"{dim}_unknown")

    # Conflict: same precedence + same specificity bucket, different rule fingerprint.
    bucket = top_rank[:-2]
    conflict_versions = []
    distinct = {_fingerprint(top)}
    for rank, _spec, v in scored:
        if rank[:-2] == bucket and _fingerprint(v) not in {_fingerprint(top)}:
            conflict_versions.append(v)
            distinct.add(_fingerprint(v))
    if conflict_versions:
        conflict_versions = [top] + conflict_versions

    stale = is_stale(top, as_of_s)
    trace.update(
        {
            "pin_date": pin_date,
            "matched_policy_version": top["id"],
            "candidates": [
                {
                    "id": v["id"],
                    "policy_key": v["policy_key"],
                    "precedence": v["precedence"],
                    "specificity": spec,
                    "rank": list(rank),
                }
                for rank, spec, v in scored
            ],
            "top_specificity": top_spec,
            "uncertainties": uncertainties,
            "stale": stale,
            "verified_on": top.get("verified_on"),
            "ttl_days": top.get("ttl_days"),
        }
    )

    if stale:
        trace["reason"] = "policy_stale"
        return {
            "status": STATUS_UNRESOLVED,
            "reason": "policy_stale",
            "stale": True,
            "version": top,
            "candidates": [v["id"] for _, _, v in scored],
            "conflict_versions": [],
            "uncertainties": uncertainties,
            "trace": trace,
        }

    if conflict_versions:
        trace["reason"] = "conflicting_rules_same_specificity"
        trace["conflict_version_ids"] = [v["id"] for v in conflict_versions]
        return {
            "status": STATUS_CONFLICT,
            "reason": "conflicting_rules_same_specificity",
            "stale": False,
            "version": top,
            "candidates": [v["id"] for _, _, v in scored],
            "conflict_versions": conflict_versions,
            "uncertainties": uncertainties,
            "trace": trace,
        }

    if uncertainties:
        trace["reason"] = "partial_match_missing_facts"
        return {
            "status": STATUS_NEEDS_CONFIRMATION,
            "reason": "partial_match_missing_facts",
            "stale": False,
            "version": top,
            "candidates": [v["id"] for _, _, v in scored],
            "conflict_versions": [],
            "uncertainties": uncertainties,
            "trace": trace,
        }

    trace["reason"] = "exact_match"
    return {
        "status": STATUS_RESOLVED,
        "reason": "exact_match",
        "stale": False,
        "version": top,
        "candidates": [v["id"] for _, _, v in scored],
        "conflict_versions": [],
        "uncertainties": [],
        "trace": trace,
    }


def rule_fingerprint_json(version: dict[str, Any]) -> str:
    return canonical_json({f: version.get(f) for f in RULE_FIELDS})
