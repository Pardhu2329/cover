"""Product catalogue normalization with independent signals + remembered corrections.

Signal precedence (strongest first):
  1. remembered user correction for (merchant, SKU) or (merchant, normalized raw name)
  2. exact SKU match in the catalogue
  3. exact GTIN match in the catalogue
  4. exact model token/substring match in the catalogue
  5. fuzzy name similarity (token Jaccard + SequenceMatcher) ONLY when it agrees
     with the independent keyword classifier — disagreement is flagged for review
  6. keyword classifier alone
  7. unknown → flagged (category_unknown), never guessed

A user correction (`correct_line_item_category`) updates the line item, remembers
the mapping for future purchases, resolves related review items, and recomputes
that line item's deadlines (append-only; old versions preserved).
"""
from __future__ import annotations

import difflib
import os
import re
from typing import Any

import yaml

from .ingestion.parsers import classify_category
from .store import Store
from .util import canonical_json, loads, new_id, utcnow

_STOPWORDS = {"the", "and", "for", "with", "of", "in", "to", "a", "an", "new", "gen", "inch", "inches", "wireless", "smart", "smartphone"}
_MODEL_TOKEN_RE = re.compile(r"\b([A-Za-z]{1,5}-?\d{2,}[A-Za-z0-9-]*)\b")


def _norm_name(raw: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", (raw or "").lower()))


def _tokens(raw: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+", (raw or "").lower()) if len(t) >= 2 and t not in _STOPWORDS}


def name_similarity(a: str, b: str) -> float:
    """0..1 blend of token Jaccard (0.65 weight) and character SequenceMatcher (0.35)."""
    ta, tb = _tokens(a), _tokens(b)
    jac = len(ta & tb) / len(ta | tb) if (ta | tb) else 0.0
    seq = difflib.SequenceMatcher(None, _norm_name(a), _norm_name(b)).ratio() if a and b else 0.0
    return round(0.65 * jac + 0.35 * seq, 4)


def extract_model_token(raw_name: str) -> str | None:
    m = _MODEL_TOKEN_RE.search(raw_name or "")
    return m.group(1).upper() if m else None


def add_catalog_entry(
    store: Store,
    name: str,
    category: str,
    *,
    sku: str | None = None,
    gtin: str | None = None,
    model: str | None = None,
    brand: str | None = None,
    aliases: list[str] | None = None,
    actor: str = "user",
) -> dict[str, Any]:
    if not name or not name.strip():
        raise ValueError("name is required")
    if not category or not category.strip():
        raise ValueError("category is required")
    sku = (sku or "").strip().upper() or None
    gtin = (gtin or "").strip() or None
    existing = None
    if sku:
        existing = store.one("SELECT * FROM catalog_entries WHERE UPPER(sku)=?", (sku,))
    if existing is None:
        existing = store.one("SELECT * FROM catalog_entries WHERE LOWER(name)=LOWER(?)", (name.strip(),))
    if existing is not None:
        return existing
    cid = new_id("cat")
    store.execute(
        "INSERT INTO catalog_entries(id, name, category, sku, gtin, model, brand, aliases, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
        (cid, name.strip(), category.strip(), sku, gtin, (model or "").strip() or None, (brand or "").strip() or None, canonical_json(aliases or []), utcnow()),
    )
    store.audit(actor, "catalog.entry.added", "catalog_entry", cid, {"name": name.strip(), "sku": sku, "gtin": gtin, "model": model, "category": category})
    row = store.one("SELECT * FROM catalog_entries WHERE id=?", (cid,))
    assert row is not None
    return row


def import_catalog(store: Store, yaml_path: str, *, actor: str = "catalog_pack") -> list[dict[str, Any]]:
    """Import a catalogue YAML (idempotent on SKU or exact name)."""
    with open(yaml_path, "r", encoding="utf-8") as fh:
        doc = yaml.safe_load(fh) or {}
    inserted: list[dict[str, Any]] = []
    for entry in doc.get("products", []):
        before = store.scalar("SELECT COUNT(*) FROM catalog_entries") or 0
        skip = False
        sku = (entry.get("sku") or "").strip().upper() or None
        if sku and store.one("SELECT id FROM catalog_entries WHERE UPPER(sku)=?", (sku,)):
            skip = True
        if not skip and store.one("SELECT id FROM catalog_entries WHERE LOWER(name)=LOWER(?)", (entry.get("name", "").strip(),)):
            skip = True
        if skip:
            continue
        row = add_catalog_entry(
            store,
            entry.get("name", ""),
            entry.get("category", ""),
            sku=sku,
            gtin=entry.get("gtin"),
            model=entry.get("model"),
            brand=entry.get("brand"),
            aliases=entry.get("aliases") or [],
            actor=actor,
        )
        if (store.scalar("SELECT COUNT(*) FROM catalog_entries") or 0) > before:
            inserted.append(row)
    return inserted


def list_catalog(store: Store) -> list[dict[str, Any]]:
    return store.all("SELECT * FROM catalog_entries ORDER BY name")


def list_corrections(store: Store) -> list[dict[str, Any]]:
    return store.all("SELECT * FROM product_corrections ORDER BY created_at DESC")


def _find_remembered(store: Store, merchant: str | None, sku: str | None, raw_norm: str) -> dict[str, Any] | None:
    rows = store.all("SELECT * FROM product_corrections WHERE merchant IN (?, '*') ORDER BY created_at DESC", ((merchant or "").lower(),))
    if sku:
        for r in rows:
            if r.get("sku") and r["sku"].upper() == sku.upper():
                return r
    for r in rows:
        if r["raw_name_norm"] == raw_norm and not r.get("sku"):
            return r
    for r in rows:
        if r["raw_name_norm"] == raw_norm:
            return r
    return None


def _catalog_match(store: Store, raw_name: str, sku: str | None, gtin: str | None) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """Look for the strongest catalogue signal. Returns (entry, signal_info)."""
    entries = store.all("SELECT * FROM catalog_entries")
    info: dict[str, Any] = {"catalog_entries": len(entries)}
    if not entries:
        return None, info
    if sku:
        for e in entries:
            if e.get("sku") and e["sku"].upper() == sku.upper():
                info.update({"signal": "sku_exact", "score": 1.0})
                return e, info
    if gtin:
        for e in entries:
            if e.get("gtin") and e["gtin"] == gtin:
                info.update({"signal": "gtin_exact", "score": 1.0})
                return e, info
    low = (raw_name or "").lower()
    model_hits: list[tuple[int, dict[str, Any]]] = []
    for e in entries:
        model = (e.get("model") or "").strip()
        if model and len(model) >= 2 and model.lower() in low:
            model_hits.append((len(model), e))
    if model_hits:
        model_hits.sort(key=lambda t: t[0], reverse=True)
        info.update({"signal": "model_exact", "score": 1.0, "model": model_hits[0][1].get("model")})
        return model_hits[0][1], info
    best_entry, best_score = None, 0.0
    for e in entries:
        names = [e["name"]] + list(loads(e.get("aliases"), []) or [])
        score = max(name_similarity(raw_name, n) for n in names if n)
        if score > best_score:
            best_score, best_entry = score, e
    info.update({"signal": "name_fuzzy", "score": best_score, "best_entry": best_entry["name"] if best_entry else None})
    info["fuzzy_entry"] = best_entry
    return None, info


def normalize_product(
    raw_name: str,
    *,
    sku: str | None = None,
    gtin: str | None = None,
    merchant: str | None = None,
    store: Store | None = None,
) -> dict[str, Any]:
    """Normalize a product line into canonical name/category/model with confidence + flags."""
    raw = (raw_name or "").strip()
    sku = (sku or "").strip().upper() or None
    raw_norm = _norm_name(raw)
    kw_cat, kw_conf, kw_word = classify_category(raw)
    signals: dict[str, Any] = {
        "keyword": {"category": kw_cat, "confidence": kw_conf, "keyword": kw_word},
        "remembered": None,
        "catalog": None,
    }

    if store is not None:
        corr = _find_remembered(store, merchant, sku, raw_norm)
        if corr is not None:
            signals["remembered"] = {"correction_id": corr["id"], "category": corr["category"]}
            return {
                "raw_name": raw,
                "product_name": corr["product_name"] or raw,
                "category": corr["category"],
                "model": corr.get("model"),
                "sku": sku,
                "gtin": gtin,
                "match_method": "remembered_correction",
                "match_confidence": 1.0,
                "needs_review": False,
                "review_reasons": [],
                "signals": signals,
            }
        entry, info = _catalog_match(store, raw, sku, gtin)
        signals["catalog"] = info
        if entry is not None:
            return {
                "raw_name": raw,
                "product_name": entry["name"],
                "category": entry["category"],
                "model": entry.get("model"),
                "sku": sku or entry.get("sku"),
                "gtin": gtin or entry.get("gtin"),
                "match_method": info["signal"],
                "match_confidence": 0.99 if info["signal"] in ("sku_exact", "gtin_exact") else 0.97,
                "needs_review": False,
                "review_reasons": [],
                "signals": signals,
            }
        fuzzy_entry = info.get("fuzzy_entry")
        fuzzy_score = float(info.get("score") or 0.0)
        if fuzzy_entry is not None and fuzzy_score >= 0.78:
            if kw_cat is None or kw_cat == fuzzy_entry["category"]:
                conf = round(min(0.95, 0.68 + 0.30 * fuzzy_score), 2)
                return {
                    "raw_name": raw,
                    "product_name": fuzzy_entry["name"],
                    "category": fuzzy_entry["category"],
                    "model": fuzzy_entry.get("model"),
                    "sku": sku,
                    "gtin": gtin,
                    "match_method": "name_fuzzy",
                    "match_confidence": conf,
                    "needs_review": False,
                    "review_reasons": [],
                    "signals": signals,
                }
            # Independent signals disagree: catalogue says one category, keyword classifier another.
            return {
                "raw_name": raw,
                "product_name": fuzzy_entry["name"],
                "category": fuzzy_entry["category"],
                "model": fuzzy_entry.get("model"),
                "sku": sku,
                "gtin": gtin,
                "match_method": "signal_disagreement",
                "match_confidence": 0.5,
                "needs_review": True,
                "review_reasons": ["product_signal_disagreement"],
                "signals": {**signals, "disagreement": {"catalog_category": fuzzy_entry["category"], "keyword_category": kw_cat, "fuzzy_score": fuzzy_score}},
            }

    if kw_cat:
        return {
            "raw_name": raw,
            "product_name": raw,
            "category": kw_cat,
            "model": extract_model_token(raw),
            "sku": sku,
            "gtin": gtin,
            "match_method": "category_keyword",
            "match_confidence": kw_conf,
            "needs_review": False,
            "review_reasons": [],
            "signals": signals,
        }
    return {
        "raw_name": raw,
        "product_name": raw,
        "category": None,
        "model": extract_model_token(raw),
        "sku": sku,
        "gtin": gtin,
        "match_method": "unknown",
        "match_confidence": 0.0,
        "needs_review": True,
        "review_reasons": ["category_unknown"],
        "signals": signals,
    }


def remember_correction(
    store: Store,
    *,
    merchant: str | None,
    sku: str | None,
    raw_name: str,
    product_name: str,
    category: str,
    model: str | None = None,
    actor: str = "user",
) -> dict[str, Any]:
    cid = new_id("pcor")
    store.execute(
        "INSERT INTO product_corrections(id, merchant, sku, raw_name_norm, product_name, category, model, corrected_by, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
        (
            cid,
            (merchant or "*").lower() or "*",
            (sku or "").strip().upper() or None,
            _norm_name(raw_name),
            product_name,
            category,
            model,
            actor,
            utcnow(),
        ),
    )
    store.audit(actor, "product.correction.remembered", "product_correction", cid, {"merchant": merchant, "sku": sku, "raw_name_norm": _norm_name(raw_name), "category": category, "product_name": product_name})
    row = store.one("SELECT * FROM product_corrections WHERE id=?", (cid,))
    assert row is not None
    return row


def correct_line_item_category(
    store: Store,
    line_item_id: str,
    category: str,
    *,
    product_name: str | None = None,
    model: str | None = None,
    as_of: Any = None,
    actor: str = "user",
) -> dict[str, Any]:
    """Apply a human correction to a line item, remember it, and recompute its deadlines."""
    from datetime import date

    from .deadlines import recompute_line_item_deadlines

    li = store.get_line_item(line_item_id)
    if not li:
        raise ValueError(f"line item not found: {line_item_id}")
    category = (category or "").strip()
    if not category:
        raise ValueError("category is required")
    order = store.get_order(li["order_id"])
    new_name = (product_name or "").strip() or li["raw_name"]
    new_model = (model or "").strip() or li.get("model")
    as_of_s = str(as_of)[:10] if as_of else date.today().isoformat()
    with store.tx():
        store.execute(
            "UPDATE line_items SET product_name=?, category=?, model=?, match_method='user_correction', match_confidence=1.0, needs_review=0, review_reasons='[]' WHERE id=?",
            (new_name, category, new_model, line_item_id),
        )
        store.audit(actor, "product.corrected", "line_item", line_item_id, {"old_category": li.get("category"), "new_category": category, "old_product_name": li.get("product_name"), "new_product_name": new_name, "raw_name": li["raw_name"], "sku": li.get("sku")})
        corr = remember_correction(
            store,
            merchant=order["merchant"] if order else "*",
            sku=li.get("sku"),
            raw_name=li["raw_name"],
            product_name=new_name,
            category=category,
            model=new_model,
            actor=actor,
        )
        for rev in store.all(
            "SELECT id FROM review_items WHERE state='open' AND entity_id=? AND reason IN ('category_unknown','product_signal_disagreement')",
            (line_item_id,),
        ):
            store.resolve_review(rev["id"], f"resolved by user correction to {category}")
    dl = recompute_line_item_deadlines(store, line_item_id, as_of=as_of_s, actor=actor)
    return {"line_item": store.get_line_item(line_item_id), "correction": corr, "deadlines": dl}
