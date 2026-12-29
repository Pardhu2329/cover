"""Bitemporal correction + audit preservation tests (DESIGN_QA Round 2 Q2)."""
from __future__ import annotations

import json

from cover.corrections import correct_policy_version, override_deadline
from cover.deadlines import compute_deadlines_for_order
from cover.orders import add_purchase_from_dict
from cover.policies import get_policy_version, resolve_policy

from conftest import AS_OF


def make_order(store, merchant="amazon_in", ordered_at="2026-12-12", delivered_at="2026-12-14", ref="C-1", name="Sony WH-1000XM5 Wireless Headphones", category="audio_headphones"):
    out = add_purchase_from_dict(
        store,
        {
            "merchant": merchant,
            "order_ref": ref,
            "ordered_at": ordered_at,
            "delivered_at": delivered_at,
            "items": [{"name": name, "category": category, "seller_type": "marketplace", "price": 24990, "sku": "SKU-1"}],
        },
    )
    return out["order"], out["line_items"][0]


def test_correction_dry_run_preview_has_no_db_writes(store):
    order, li = make_order(store, ref="CORR-1")
    compute_deadlines_for_order(store, order["id"], as_of=AS_OF)
    before_versions = store.scalar("SELECT COUNT(*) FROM policy_versions")
    before_deadlines = store.scalar("SELECT COUNT(*) FROM deadline_versions")
    res = correct_policy_version(
        store,
        "amazon_in:audio_headphones@v1",
        {"return_days": 9},
        "Clause actually grants 9 days; previous parsing picked the replacement window",
        apply=False,
        as_of=AS_OF,
    )
    assert res["applied"] is False
    assert res["proposed_version"]["return_days"] == 9
    assert res["proposed_version"]["version"] == 3  # v1 + v2 already exist in the pack
    assert res["proposed_version"]["supersedes_version_id"] == "amazon_in:audio_headphones@v1"
    diffs = {d["kind"]: d for d in res["diffs"]}
    assert diffs["RETURN"]["old_due_date"] == "2026-12-21"
    assert diffs["RETURN"]["new_due_date"] == "2026-12-23"
    assert diffs["RETURN"]["changed"] is True
    assert diffs["WARRANTY"]["changed"] is False
    assert res["counts"]["affected"] == 2 and res["counts"]["changed"] == 1
    # nothing written
    assert store.scalar("SELECT COUNT(*) FROM policy_versions") == before_versions
    assert store.scalar("SELECT COUNT(*) FROM deadline_versions") == before_deadlines
    assert get_policy_version(store, res["proposed_version"]["id"]) is None


def test_correction_apply_preserves_history_and_notifies(store):
    order, li = make_order(store, ref="CORR-2")
    compute_deadlines_for_order(store, order["id"], as_of=AS_OF)
    old_ret = store.current_deadline(li["id"], "RETURN")
    old_war = store.current_deadline(li["id"], "WARRANTY")
    # simulate one reminder already sent under the old assumption and one pending
    store.execute(
        "INSERT INTO reminders(id, deadline_version_id, line_item_id, kind, reminder_type, channel, due_at, state, attempts, idempotency_key, created_at, sent_at) "
        "VALUES ('rem_sent', ?, ?, 'RETURN', 'T-3', 'email', '2026-12-18T09:00:00+00:00', 'sent', 1, 'k-sent', ?, '2026-12-18T09:00:00+00:00')",
        (old_ret["id"], li["id"], AS_OF),
    )
    store.execute(
        "INSERT INTO reminders(id, deadline_version_id, line_item_id, kind, reminder_type, channel, due_at, state, attempts, idempotency_key, created_at) "
        "VALUES ('rem_pending', ?, ?, 'RETURN', 'T-1', 'email', '2026-12-20T09:00:00+00:00', 'pending', 0, 'k-pending', ?)",
        (old_ret["id"], li["id"], AS_OF),
    )

    res = correct_policy_version(
        store,
        "amazon_in:audio_headphones@v1",
        {"return_days": 9},
        "Misread clause corrected to 9 days",
        actor="auditor",
        apply=True,
        as_of=AS_OF,
    )
    assert res["applied"] is True
    corr_id = res["correction_id"]
    new_pv = get_policy_version(store, res["proposed_version"]["id"])
    assert new_pv is not None and new_pv["return_days"] == 9 and new_pv["version"] == 3

    # old deadline rows are byte-identical to before
    assert store.get_deadline(old_ret["id"])["due_date"] == old_ret["due_date"]
    assert store.get_deadline(old_ret["id"])["status"] == old_ret["status"]
    assert store.get_deadline(old_ret["id"])["rule_trace"] == old_ret["rule_trace"]
    assert store.get_deadline(old_war["id"])["rule_trace"] == old_war["rule_trace"]

    # warranty was unchanged but still got a correction version referencing the correction
    new_ret = store.current_deadline(li["id"], "RETURN")
    assert new_ret["due_date"] == "2026-12-23"
    assert new_ret["supersedes_id"] == old_ret["id"]
    assert new_ret["correction_id"] == corr_id
    assert new_ret["basis"] == "correction"
    assert "Corrected deadline" in (new_ret["notice"] or "")
    assert "Previous reminders already sent" in (new_ret["notice"] or "")
    assert new_ret["policy_version_id"] == new_pv["id"]
    trace = json.loads(new_ret["rule_trace"])
    assert trace["old_due_date"] == "2026-12-21"
    assert trace["new_due_date"] == "2026-12-23"
    assert len(trace["reminders_already_sent"]) == 1
    new_war = store.current_deadline(li["id"], "WARRANTY")
    assert new_war["due_date"] == old_war["due_date"]
    assert new_war["supersedes_id"] == old_war["id"]

    # old policy version still exists unchanged
    bad = get_policy_version(store, "amazon_in:audio_headphones@v1")
    assert bad["return_days"] == 7
    # correction event recorded
    ev = store.one("SELECT * FROM correction_events WHERE id=?", (corr_id,))
    assert ev["state"] == "applied" and ev["policy_version_id"] == "amazon_in:audio_headphones@v1"
    assert ev["replacement_policy_version_id"] == new_pv["id"]
    summary = json.loads(ev["summary"])
    assert summary["counts"]["changed"] == 1

    # pending reminder for superseded deadline cancelled; sent one remains sent
    assert store.one("SELECT state FROM reminders WHERE id='rem_sent'")["state"] == "sent"
    assert store.one("SELECT state FROM reminders WHERE id='rem_pending'")["state"] == "cancelled"

    # new purchases after correction resolve the corrected version
    fut_order, fut_li = make_order(store, ref="CORR-3")
    compute_deadlines_for_order(store, fut_order["id"], as_of=AS_OF)
    assert store.current_deadline(fut_li["id"], "RETURN")["due_date"] == "2026-12-23"
    assert store.current_deadline(fut_li["id"], "RETURN")["policy_version_id"] == new_pv["id"]


def test_correction_does_not_touch_other_orders_or_policies(store):
    o1, li1 = make_order(store, ref="CORR-A")
    o2, li2 = make_order(store, ref="CORR-B", category="laptops", name="Apple MacBook Air M2 Laptop")
    compute_deadlines_for_order(store, o1["id"], as_of=AS_OF)
    compute_deadlines_for_order(store, o2["id"], as_of=AS_OF)
    o2_before = store.current_deadline(li2["id"], "RETURN")["rule_trace"]
    res = correct_policy_version(store, "amazon_in:audio_headphones@v1", {"return_days": 9}, "fix", apply=True, as_of=AS_OF)
    assert res["counts"]["affected"] == 2  # only the two deadlines of the headphones order
    assert store.current_deadline(li2["id"], "RETURN")["rule_trace"] == o2_before
    # laptop policy version untouched
    assert get_policy_version(store, "amazon_in:laptops@v1")["return_days"] == 7


def test_correction_can_remove_a_kind_and_flags_it(store):
    order, li = make_order(store, ref="CORR-REMOVE")
    compute_deadlines_for_order(store, order["id"], as_of=AS_OF)
    res = correct_policy_version(store, "amazon_in:audio_headphones@v1", {"warranty_months": None}, "No warranty for this SKU", apply=True, as_of=AS_OF)
    new_war = store.current_deadline(li["id"], "WARRANTY")
    assert new_war["due_date"] is None
    assert new_war["status"] == "UNRESOLVED"
    assert "no longer defines" in (new_war["notice"] or "")
    assert res["diffs"][0]["new_status"] in ("UNRESOLVED", "RESOLVED")


def test_correction_rejects_unknown_fields_and_empty_reason(store):
    import pytest

    with pytest.raises(ValueError):
        correct_policy_version(store, "amazon_in:audio_headphones@v1", {"id": "hack"}, "x", as_of=AS_OF)
    with pytest.raises(ValueError):
        correct_policy_version(store, "amazon_in:audio_headphones@v1", {"return_days": 9}, "   ", as_of=AS_OF)
    with pytest.raises(ValueError):
        correct_policy_version(store, "missing@v1", {"return_days": 9}, "x", as_of=AS_OF)


def test_override_requires_reason_and_valid_date(store):
    import pytest

    order, li = make_order(store, ref="OVR-R")
    compute_deadlines_for_order(store, order["id"], as_of=AS_OF)
    with pytest.raises(ValueError):
        override_deadline(store, li["id"], "RETURN", "2026-12-24", "")
    with pytest.raises(ValueError):
        override_deadline(store, li["id"], "RETURN", "not-a-date", "reason")
