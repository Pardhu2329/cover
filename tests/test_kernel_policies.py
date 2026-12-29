"""Policy pack import + resolver tests (dimensions, precedence, abstention, staleness)."""
from __future__ import annotations

from cover.policies import (
    STATUS_CONFLICT,
    STATUS_NEEDS_CONFIRMATION,
    STATUS_RESOLVED,
    STATUS_UNRESOLVED,
    import_policy_pack,
    insert_policy_version,
    resolve_policy,
)
from cover.store import Store

from conftest import AS_OF, PACK


def base_facts(**over):
    facts = {
        "merchant": "amazon_in",
        "category": "audio_headphones",
        "seller_type": "marketplace",
        "channel": "online",
        "region": "IN",
        "promo_tag": None,
        "pin_date": "2026-12-12",
    }
    facts.update(over)
    return facts


def test_import_idempotent_and_versions():
    s = Store(":memory:")
    first = import_policy_pack(s, str(PACK))
    second = import_policy_pack(s, str(PACK))
    assert len(first) == 7
    assert second == []
    rows = s.all("SELECT * FROM policy_versions WHERE policy_key='amazon_in:audio_headphones' ORDER BY version")
    assert [r["id"] for r in rows] == ["amazon_in:audio_headphones@v1", "amazon_in:audio_headphones@v2"]
    assert rows[0]["snapshot_sha256"] and rows[1]["snapshot_sha256"]
    s.close()


def test_specific_category_beats_general(store):
    res = resolve_policy(store, base_facts(), as_of=AS_OF)
    assert res["status"] == STATUS_RESOLVED
    assert res["version"]["id"] == "amazon_in:audio_headphones@v1"
    assert res["version"]["return_days"] == 7
    assert res["version"]["return_type"] == "replacement_only"
    trace = res["trace"]
    assert trace["reason"] == "exact_match"
    assert len(trace["candidates"]) == 2  # specific + general
    # Top candidate outranks general by specificity/precedence.
    assert trace["candidates"][0]["id"] == "amazon_in:audio_headphones@v1"


def test_known_category_without_specific_rule_uses_general(store):
    res = resolve_policy(store, base_facts(category="toys"), as_of=AS_OF)
    assert res["status"] == STATUS_RESOLVED
    assert res["version"]["id"] == "amazon_in:general@v1"
    assert res["version"]["return_days"] == 10
    assert res["uncertainties"] == []


def test_missing_category_with_specific_rules_abstains_to_confirmation(store):
    res = resolve_policy(store, base_facts(category=None), as_of=AS_OF)
    assert res["status"] == STATUS_NEEDS_CONFIRMATION
    assert res["reason"] == "partial_match_missing_facts"
    assert "category_unknown" in res["uncertainties"]
    assert res["version"]["id"] == "amazon_in:general@v1"


def test_missing_seller_type_with_specific_rule_abstains(store):
    res = resolve_policy(store, base_facts(seller_type=None), as_of=AS_OF)
    assert res["status"] == STATUS_NEEDS_CONFIRMATION
    assert "seller_type_unknown" in res["uncertainties"]
    assert res["version"]["id"] == "amazon_in:general@v1"


def test_pin_date_selects_effective_version(store):
    before = resolve_policy(store, base_facts(pin_date="2026-12-31"), as_of=AS_OF)
    after = resolve_policy(store, base_facts(pin_date="2027-01-05"), as_of="2027-01-10")
    assert before["version"]["id"] == "amazon_in:audio_headphones@v1"
    assert after["version"]["id"] == "amazon_in:audio_headphones@v2"
    assert after["version"]["return_days"] == 10
    assert after["version"]["return_type"] == "refund"


def test_stale_policy_is_unresolved_not_guessed(store):
    res = resolve_policy(store, base_facts(), as_of="2028-01-01")
    assert res["status"] == STATUS_UNRESOLVED
    assert res["reason"] == "policy_stale"
    assert res["stale"] is True
    assert res["version"]["id"] == "amazon_in:audio_headphones@v1"


def test_missing_facts_are_unresolved(store):
    assert resolve_policy(store, base_facts(pin_date=None), as_of=AS_OF)["reason"] == "missing_order_date"
    assert resolve_policy(store, base_facts(merchant=None), as_of=AS_OF)["reason"] == "missing_merchant"
    res = resolve_policy(store, base_facts(merchant="acme"), as_of=AS_OF)
    assert res["status"] == STATUS_UNRESOLVED and res["reason"] == "no_policy"


def test_promo_specificity(store):
    insert_policy_version(
        store,
        {
            "policy_key": "amazon_in:headphones_promo",
            "version": 1,
            "merchant": "amazon_in",
            "category": "audio_headphones",
            "seller_type": "marketplace",
            "channel": "online",
            "region": "IN",
            "promo_tag": "diwali_2026",
            "precedence": 80,
            "return_days": 15,
            "return_type": "refund",
            "warranty_months": 12,
            "start_anchor": "delivery_date",
            "effective_from": "2026-10-01",
            "effective_to": "2026-11-15",
            "source_url": "https://example.test/promo",
            "citation": "Festive offer: 15-day returns on headphones.",
            "verified_on": "2026-10-01",
            "ttl_days": 365,
        },
    )
    # During the promo, with the promo tag, promo rule wins.
    res = resolve_policy(store, base_facts(pin_date="2026-10-20", promo_tag="diwali_2026"), as_of="2026-12-30")
    assert res["status"] == STATUS_RESOLVED
    assert res["version"]["id"] == "amazon_in:headphones_promo@v1"
    assert res["version"]["return_days"] == 15
    # Without promo tag, promo rule does not match; specific base v1 wins.
    res2 = resolve_policy(store, base_facts(pin_date="2026-10-20"), as_of="2026-12-30")
    assert res2["version"]["id"] == "amazon_in:audio_headphones@v1"
    # Outside the promo window the promo rule is not in force even with the tag.
    res3 = resolve_policy(store, base_facts(pin_date="2026-12-20", promo_tag="diwali_2026"), as_of="2026-12-30")
    assert res3["version"]["id"] == "amazon_in:audio_headphones@v1"


def test_equal_specificity_conflict_is_flagged_with_candidates(store):
    for key, days, cit in (("amazon_in:dup_a", 5, "Dup A says 5 days."), ("amazon_in:dup_b", 9, "Dup B says 9 days.")):
        insert_policy_version(
            store,
            {
                "policy_key": key,
                "version": 1,
                "merchant": "amazon_in",
                "category": "audio_headphones",
                "seller_type": "marketplace",
                "channel": "online",
                "region": "IN",
                "precedence": 80,
                "return_days": days,
                "return_type": "refund",
                "warranty_months": 12,
                "start_anchor": "delivery_date",
                "effective_from": "2025-01-01",
                "source_url": f"https://example.test/{key}",
                "citation": cit,
                "verified_on": "2026-12-01",
                "ttl_days": 365,
            },
        )
    res = resolve_policy(store, base_facts(), as_of=AS_OF)
    assert res["status"] == STATUS_CONFLICT
    ids = {v["id"] for v in res["conflict_versions"]}
    assert "amazon_in:dup_a@v1" in ids and "amazon_in:dup_b@v1" in ids
    assert res["trace"]["reason"] == "conflicting_rules_same_specificity"
