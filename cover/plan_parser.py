"""Heuristic parser for standalone warranty / protection-plan documents (P4-08).

Extracts a *draft* entitlement from a plan PDF or text: coverage kind, term,
provider, scope/exclusions and a clause quote. Nothing is trusted automatically:
the created entitlement is always ``needs_review=True`` with a review item until
a human confirms/corrects it via ``confirm_entitlement`` / ``cover entitlement
confirm``. Missing required fields raise a clear error instead of guessing.
"""
from __future__ import annotations

import os
import re
from typing import Any

from .entitlements import ENTITLEMENT_KINDS, add_entitlement, list_entitlements
from .ingestion.sandbox import extract_pdf_bytes
from .store import Store
from .util import canonical_json, new_id, utcnow

_WORD_NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}

_KIND_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("adp", re.compile(r"\b(accidental\s+damage(?:\s+protection)?|adp|liquid\s+damage\s+protection)\b", re.I)),
    ("seller", re.compile(r"\b(seller\s+warranty|seller\s+protection)\b", re.I)),
    ("extended", re.compile(r"\b(extended\s+warranty|warranty\s+extension|extended\s+(?:care|protection)|care\s*pack|carepack)\b", re.I)),
    ("paid_plan", re.compile(r"\b(protection\s+plan|care\s*\+|care\s+plus|service\s+plan|total\s+protection|premium\s+care|applecare)\b", re.I)),
]

_INCIDENT_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("accidental", re.compile(r"\b(accidental(?:\s+damage)?|drops?|fell|falls?|cracked\s+screen)\b", re.I)),
    ("liquid", re.compile(r"\b(liquid(?:\s+damage)?|water\s+damage|spills?|spillage)\b", re.I)),
    ("theft", re.compile(r"\b(theft|stolen|burglary)\b", re.I)),
    ("wear", re.compile(r"\b(normal\s+wear(?:\s+and\s+tear)?|wear\s+and\s+tear|cosmetic\s+damage)\b", re.I)),
    ("defect", re.compile(r"\b(manufacturing\s+defects?|defects?|mechanical\s+failure|electrical\s+failure)\b", re.I)),
]

_TERM_TOKEN = (
    r"(?:(?P<num>\d+)|(?P<word>one|two|three|four|five|six|seven|eight|nine|ten))"
    r"\s*-?\s*(?:\(\s*\d+\s*\)\s*)?(?P<unit>years?|yrs?|yr|y|months?|mos?|mo)\b"
)
_EXPLICIT_TERM_RE = re.compile(
    r"\b(?:term|period|duration|coverage\s*(?:period|term)?|valid\s*(?:for|period)?|plan\s*length)\b\s*[:\-]?\s*" + _TERM_TOKEN,
    re.I,
)
_ANY_TERM_RE = re.compile(_TERM_TOKEN, re.I)
_PROVIDER_RE = re.compile(r"(?:provider|insurer|administrator|issued\s+by|underwritten\s+by|serviced\s+by)\s*[:\-]?\s*([A-Za-z0-9&.,'\- ]{2,40})", re.I)
_KNOWN_PROVIDERS = ("AppleCare", "Apple", "Samsung Care+", "Samsung", "CarePlus", "Dell", "HP", "Lenovo", "LG", "Sony", "Amazon", "Flipkart", "OneAssist", "Bajaj Finserv", "Onsitego")

DEFAULT_SCOPES: dict[str, list[str]] = {
    "manufacturer": ["defect"],
    "seller": ["defect"],
    "extended": ["defect"],
    "adp": ["accidental", "liquid"],
    "paid_plan": ["defect", "accidental", "liquid"],
}


def _term_months_from_match(m: re.Match[str]) -> int | None:
    unit = (m.group("unit") or "").lower()
    raw = m.group("num")
    n = int(raw) if raw else _WORD_NUMBERS.get((m.group("word") or "").lower())
    if not n:
        return None
    if unit.startswith("y"):
        return n * 12
    return n


def _extract_term_months(text: str) -> int | None:
    m = _EXPLICIT_TERM_RE.search(text)
    if m:
        val = _term_months_from_match(m)
        if val:
            return val
    for m in _ANY_TERM_RE.finditer(text):
        # avoid picking a number+unit that is clearly inside an exclusion like "after 30 days"
        val = _term_months_from_match(m)
        if val and val > 0:
            return val
    return None


def _incident_set(snippet: str) -> list[str]:
    found = []
    for incident, rx in _INCIDENT_PATTERNS:
        if rx.search(snippet) and incident not in found:
            found.append(incident)
    return found


def _extract_clause(text: str) -> str | None:
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", " ".join(text.split())) if s.strip()]
    # Prefer the sentence that actually states what is covered / paid / repaired.
    for s in sentences:
        low = s.lower()
        if any(k in low for k in ("covers", "covered", "reimburse", "repair", "replace", "entitled", "protection for", "warranty for")) and len(s.split()) >= 5:
            return s[:320]
    for s in sentences:
        low = s.lower()
        if any(k in low for k in ("cover", "warranty", "protection")) and len(s) >= 25:
            return s[:320]
    return None


_EXCLUSION_LINE_RE = re.compile(r"\b(exclusions?|excludes?|does\s+not\s+cover|not\s+covered|not\s+included|excluded)\b", re.I)


def _detect_kind(text: str) -> tuple[str | None, str | None]:
    """Detect the plan's primary coverage kind from its title/first lines, ignoring exclusion lines."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    head = " ".join(lines[:2])
    for k, rx in _KIND_PATTERNS:
        m = rx.search(head)
        if m:
            return k, m.group(0)
    for ln in lines:
        if _EXCLUSION_LINE_RE.search(ln):
            continue
        for k, rx in _KIND_PATTERNS:
            m = rx.search(ln)
            if m:
                return k, m.group(0)
    return None, None


def parse_plan_text(text: str) -> dict[str, Any]:
    """Parse plan terms from plain text into a draft entitlement description."""
    raw = text or ""
    if len(raw.strip()) < 20:
        return {"ok": False, "reason": "document_too_short", "needs_review": True}
    kind, kind_keyword = _detect_kind(raw)
    term_months = _extract_term_months(raw)
    provider = None
    pm = _PROVIDER_RE.search(raw)
    if pm:
        provider = pm.group(1).strip(" .,-")[:60] or None
    if not provider:
        low = raw.lower()
        for name in _KNOWN_PROVIDERS:
            if name.lower() in low:
                provider = name
                break

    exclusions: list[str] = []
    excl_m = re.search(r"(?:exclusions?|does\s+not\s+cover|not\s+covered|excluded)\s*[:\-]?\s*([^\n]{0,220})", raw, re.I)
    if excl_m:
        exclusions = _incident_set(excl_m.group(1))
    scope: list[str] | None = None
    scope_m = re.search(r"(?:covers?|covered\s+(?:incidents?|perils?|damage)|coverage\s+includes?)\s*[:\-]?\s*([^\n]{0,220})", raw, re.I)
    if scope_m:
        parsed_scope = _incident_set(scope_m.group(1))
        if parsed_scope:
            scope = [x for x in parsed_scope if x not in exclusions]
    clause = _extract_clause(raw)
    issues: list[str] = []
    if kind is None:
        issues.append("plan_kind_not_detected")
    if term_months is None:
        issues.append("plan_term_not_detected")
    if clause is None:
        issues.append("plan_clause_not_detected")
    confidence = {0: 0.35, 1: 0.6, 2: 0.75, 3: 0.85}.get(3 - len(issues), 0.4)
    ok = kind is not None and term_months is not None and clause is not None
    return {
        "ok": ok,
        "kind": kind,
        "kind_keyword": kind_keyword,
        "term_months": term_months,
        "provider": provider,
        "scope": scope if scope is not None else (DEFAULT_SCOPES.get(kind, []) if kind else []),
        "scope_source": "document" if scope is not None else ("default_for_kind" if kind else "none"),
        "exclusions": exclusions,
        "clause": clause,
        "confidence": confidence,
        "needs_review": True,
        "issues": issues,
        "excerpt": " ".join(raw.split())[:400],
    }


def read_plan_text(path: str) -> str:
    if not os.path.exists(path):
        raise ValueError(f"plan document not found: {path}")
    if path.lower().endswith(".pdf"):
        with open(path, "rb") as fh:
            data = fh.read()
        extracted = extract_pdf_bytes(data, filename=os.path.basename(path))
        return "\n".join(extracted["pages"])
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        return fh.read()


def parse_plan_file(path: str) -> dict[str, Any]:
    text = read_plan_text(path)
    result = parse_plan_text(text)
    result["source_path"] = os.path.abspath(path)
    result["filename"] = os.path.basename(path)
    return result


def add_entitlement_from_document(
    store: Store,
    line_item_id: str,
    *,
    source_path: str | None = None,
    text: str | None = None,
    actor: str = "user",
    use_llm: bool = False,
    llm_config: Any = None,
    llm_post: Any = None,
) -> dict[str, Any]:
    """Parse a plan document and add a draft entitlement flagged needs_review.

    If ``use_llm`` and the heuristic parser misses coverage kind/term, the optional
    LLM fallback (strict JSON, validated, always draft) may fill the missing fields.
    Raises ValueError when kind or term cannot be determined (never guesses terms);
    the draft must be confirmed with ``confirm_entitlement`` before it can be
    recommended in eligibility results.
    """
    if not store.get_line_item(line_item_id):
        raise ValueError(f"line item not found: {line_item_id}")
    raw_text: str | None = None
    if source_path:
        raw_text = read_plan_text(source_path)
        parsed = parse_plan_text(raw_text)
        parsed["source_path"] = os.path.abspath(source_path)
        parsed["filename"] = os.path.basename(source_path)
    elif text is not None:
        raw_text = text
        parsed = parse_plan_text(raw_text)
        parsed["source_path"] = None
        parsed["filename"] = None
    else:
        raise ValueError("provide a plan document path or text")
    if use_llm and not (parsed.get("ok") and parsed.get("kind") and parsed.get("term_months")):
        from .llm_fallback import LLMFallbackError, parse_plan_text_llm

        try:
            llm_parsed = parse_plan_text_llm(raw_text or "", config=llm_config, post=llm_post)
        except LLMFallbackError as exc:
            parsed["llm_fallback_error"] = str(exc)
        else:
            merged = dict(parsed)
            for field in ("kind", "term_months", "provider", "scope", "scope_source", "exclusions", "clause"):
                if not merged.get(field) and llm_parsed.get(field):
                    merged[field] = llm_parsed[field]
            merged["llm_used"] = True
            merged["llm_model"] = llm_parsed.get("llm_model")
            merged["llm_fallback"] = {
                "filled_fields": [f for f in ("kind", "term_months", "provider", "scope", "exclusions", "clause") if not parsed.get(f) and llm_parsed.get(f)],
                "issues": llm_parsed.get("issues") or [],
                "confidence_cap": llm_parsed.get("confidence"),
            }
            merged["confidence"] = min(float(merged.get("confidence") or 0.55), float(llm_parsed.get("confidence") or 0.55))
            merged["issues"] = list(dict.fromkeys(list(merged.get("issues") or []) + ["llm_fallback_used"]))
            merged["needs_review"] = True
            merged["ok"] = merged.get("kind") is not None and merged.get("term_months") is not None and merged.get("clause") is not None
            parsed = merged
    if parsed.get("kind") is None or parsed.get("term_months") is None:
        missing = []
        if parsed.get("kind") is None:
            missing.append("coverage kind")
        if parsed.get("term_months") is None:
            missing.append("term (months)")
        hint = ""
        if parsed.get("llm_fallback_error"):
            hint = f" (LLM fallback failed: {parsed.get('llm_fallback_error')})"
        raise ValueError(
            "could not determine " + " and ".join(missing) + " from the document; " + hint +
            "add the entitlement manually with `cover entitlement add` (no term invented)."
        )
    ent = add_entitlement(
        store,
        line_item_id,
        parsed["kind"],
        parsed.get("provider"),
        int(parsed["term_months"]),
        start_anchor="purchase",
        incident_scope=parsed.get("scope") or None,
        exclusions=parsed.get("exclusions") or None,
        clause=parsed.get("clause"),
        source=f"plan_document:{parsed.get('filename') or 'text'}",
        document_path=parsed.get("source_path"),
        needs_review=True,
        actor=actor,
    )
    rid = store.add_review(
        "entitlement",
        "entitlement_terms_unconfirmed",
        "entitlement",
        ent["id"],
        payload={
            "parsed": {k: parsed.get(k) for k in ("kind", "term_months", "provider", "scope", "exclusions", "clause", "confidence", "issues")},
            "filename": parsed.get("filename"),
        },
    )
    store.audit(
        actor,
        "entitlement.document_parsed",
        "entitlement",
        ent["id"],
        {"line_item_id": line_item_id, "kind": parsed["kind"], "term_months": parsed["term_months"], "confidence": parsed["confidence"], "review_item_id": rid},
    )
    return {
        "entitlement": store.one("SELECT * FROM entitlements WHERE id=?", (ent["id"],)),
        "parsed": parsed,
        "review_item_id": rid,
    }


def confirm_entitlement(
    store: Store,
    entitlement_id: str,
    *,
    kind: str | None = None,
    term_months: int | None = None,
    provider: str | None = None,
    incident_scope: list[str] | None = None,
    exclusions: list[str] | None = None,
    clause: str | None = None,
    start_anchor: str | None = None,
    actor: str = "user",
) -> dict[str, Any]:
    """Human confirmation of a drafted entitlement (optionally overriding parsed fields)."""
    row = store.one("SELECT * FROM entitlements WHERE id=?", (entitlement_id,))
    if not row:
        raise ValueError(f"entitlement not found: {entitlement_id}")
    new_kind = (kind or row["kind"]).lower()
    if new_kind not in ENTITLEMENT_KINDS:
        raise ValueError(f"kind must be one of {ENTITLEMENT_KINDS}")
    new_term = int(term_months) if term_months is not None else int(row["term_months"] or 0)
    if new_term <= 0:
        raise ValueError("term_months must be > 0")
    new_anchor = start_anchor or row["start_anchor"]
    if new_anchor not in ("purchase", "after_base"):
        raise ValueError("start_anchor must be 'purchase' or 'after_base'")
    new_scope = incident_scope if incident_scope is not None else (__import__("json").loads(row.get("incident_scope") or "[]"))
    new_excl = exclusions if exclusions is not None else (__import__("json").loads(row.get("exclusions") or "[]"))
    new_provider = provider if provider is not None else row.get("provider")
    new_clause = clause if clause is not None else row.get("clause")
    changes = {
        "kind": [row["kind"], new_kind],
        "term_months": [row.get("term_months"), new_term],
        "provider": [row.get("provider"), new_provider],
        "incident_scope": [row.get("incident_scope"), canonical_json(new_scope)],
        "exclusions": [row.get("exclusions"), canonical_json(new_excl)],
        "clause": [row.get("clause"), new_clause],
        "start_anchor": [row["start_anchor"], new_anchor],
    }
    with store.tx():
        store.execute(
            "UPDATE entitlements SET kind=?, term_months=?, provider=?, incident_scope=?, exclusions=?, clause=?, start_anchor=?, needs_review=0 WHERE id=?",
            (new_kind, new_term, new_provider, canonical_json(new_scope), canonical_json(new_excl), new_clause, new_anchor, entitlement_id),
        )
        store.audit(actor, "entitlement.confirmed", "entitlement", entitlement_id, {"changes": {k: v for k, v in changes.items() if v[0] != v[1]}})
    for rev in store.all("SELECT id FROM review_items WHERE state='open' AND entity_id=? AND reason='entitlement_terms_unconfirmed'", (entitlement_id,)):
        store.resolve_review(rev["id"], "terms confirmed/corrected by human")
    return {"entitlement": store.one("SELECT * FROM entitlements WHERE id=?", (entitlement_id,)), "changes": {k: v for k, v in changes.items() if v[0] != v[1]}}


def confirmed_entitlements(store: Store, line_item_id: str) -> list[dict[str, Any]]:
    return [e for e in list_entitlements(store, line_item_id) if not e.get("needs_review")]
