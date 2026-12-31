"""Policy monitor: redesign-vs-change, review/version workflow, timelines (Q7, Q8, Q13)."""
from __future__ import annotations

import json

import pytest

from cover.deadlines import compute_deadlines_for_order
from cover.monitor.semantic import (
    MonitorError,
    check_policy_source,
    extract_semantic,
    review_policy_event,
    run_watchlist,
)
from cover.orders import add_purchase_from_dict
from cover.policies import get_policy_version, list_policy_versions, resolve_policy

from conftest import FIXTURES

SNAP = FIXTURES / "policy_snapshots"
REDESIGN = SNAP / "amazon_in_audio_headphones_v2_redesign.html"
CHANGED = SNAP / "amazon_in_audio_headphones_v2_changed.html"
GARBAGE = SNAP / "garbage_page.html"


def make_purchase(store, ref, ordered_at, delivered_at):
    out = add_purchase_from_dict(
        store,
        {
            "merchant": "amazon_in",
            "order_ref": ref,
            "ordered_at": ordered_at,
            "delivered_at": delivered_at,
            "items": [{"name": "Sony WH-1000XM5 Wireless Headphones", "category": "audio_headphones", "seller_type": "marketplace", "price": 24990, "sku": "B09XS7JWHH"}],
        },
    )
    return out["order"], out["line_items"][0]


def test_redesign_same_content_emits_no_event(store):
    v2 = get_policy_version(store, "amazon_in:audio_headphones@v2")
    res = check_policy_source(store, v2["id"], str(REDESIGN))
    assert res["classification"] == "no_change"
    assert res["event_id"] is None
    assert res["layout_changed"] is True
    assert store.scalar("SELECT COUNT(*) FROM policy_change_events") == 0
    actions = [a["action"] for a in store.audit_list(entity_id=v2["id"])]
    assert "policy.monitor.no_change" in actions
    # no version added
    assert len(list_policy_versions(store, policy_key="amazon_in:audio_headphones")) == 2


def test_extraction_failure_creates_review_not_phantom_change(store):
    res = check_policy_source(store, "amazon_in:audio_headphones@v2", str(GARBAGE))
    assert res["classification"] == "extraction_failure"
    assert res["event_id"] is None
    assert store.scalar("SELECT COUNT(*) FROM policy_change_events") == 0
    reviews = store.open_reviews("policy")
    assert len(reviews) == 1 and reviews[0]["reason"] == "extraction_failure"


def test_material_change_detect_review_version_and_pin_safety(store):
    # Existing purchase pinned to v2 (10-day refund window)
    old_order, old_li = make_purchase(store, "OLD-V2", "2027-02-01", "2027-02-03")
    compute_deadlines_for_order(store, old_order["id"], as_of="2027-02-10")
    old_ret = store.current_deadline(old_li["id"], "RETURN")
    assert old_ret["due_date"] == "2027-02-13"  # 10 days after delivery
    assert old_ret["policy_version_id"] == "amazon_in:audio_headphones@v2"

    # Monitor detects the changed page (14 days, effective 2027-06-01)
    res = check_policy_source(store, "amazon_in:audio_headphones@v2", str(CHANGED))
    assert res["classification"] == "material_change"
    assert res["event_id"] is not None
    event = res["event"]
    assert event["review_state"] == "pending"
    assert event["proposed_effective_from"] == "2027-06-01"
    changes = json.loads(event["changes"])["rule_changes"]
    assert {"field": "return_days", "old": 10, "new": 14} in changes
    # Detection alone does not create a version or change deadlines.
    assert len(list_policy_versions(store, policy_key="amazon_in:audio_headphones")) == 2
    assert store.current_deadline(old_li["id"], "RETURN")["id"] == old_ret["id"]

    # Human approves → new immutable PolicyVersion v3 with effective date
    approved = review_policy_event(store, event["id"], approve=True, reviewer="policy-ops")
    new_version = approved["new_version"]
    assert new_version["id"] == "amazon_in:audio_headphones@v3"
    assert new_version["return_days"] == 14 and new_version["replacement_days"] == 14
    assert new_version["effective_from"] == "2027-06-01"
    assert new_version["supersedes_version_id"] == "amazon_in:audio_headphones@v2"
    ev = approved["event"]
    assert ev["review_state"] == "approved" and ev["new_version_id"] == new_version["id"]
    # Approval cannot be repeated.
    with pytest.raises(MonitorError):
        review_policy_event(store, event["id"], approve=True)

    # Existing purchase record + deadline untouched (pinned to v2, still 10 days)
    assert store.current_deadline(old_li["id"], "RETURN")["id"] == old_ret["id"]
    assert store.current_deadline(old_li["id"], "RETURN")["due_date"] == "2027-02-13"
    assert store.current_deadline(old_li["id"], "RETURN")["policy_version_id"] == "amazon_in:audio_headphones@v2"
    assert store.scalar("SELECT COUNT(*) FROM deadline_versions WHERE line_item_id=?", (old_li["id"],)) == 2

    # New purchase after effective date resolves v3 → 14-day return window
    new_order, new_li = make_purchase(store, "NEW-V3", "2027-06-05", "2027-06-07")
    compute_deadlines_for_order(store, new_order["id"], as_of="2027-06-10")
    new_ret = store.current_deadline(new_li["id"], "RETURN")
    assert new_ret["policy_version_id"] == "amazon_in:audio_headphones@v3"
    assert new_ret["due_date"] == "2027-06-21"  # 14 days after 2027-06-07

    # A purchase between v2 and v3 stays on v2
    mid_order, mid_li = make_purchase(store, "MID-V2", "2027-03-01", "2027-03-03")
    compute_deadlines_for_order(store, mid_order["id"], as_of="2027-03-10")
    mid_ret = store.current_deadline(mid_li["id"], "RETURN")
    assert mid_ret["policy_version_id"] == "amazon_in:audio_headphones@v2"
    assert mid_ret["due_date"] == "2027-03-13"


def test_rejected_event_creates_no_version(store):
    res = check_policy_source(store, "amazon_in:audio_headphones@v2", str(CHANGED))
    rej = review_policy_event(store, res["event_id"], approve=False, reviewer="policy-ops")
    assert rej["review_state"] == "rejected"
    assert rej["new_version_id"] is None
    assert len(list_policy_versions(store, policy_key="amazon_in:audio_headphones")) == 2


def test_editorial_citation_change_is_flagged_not_auto(store):
    html = REDESIGN.read_text(encoding="utf-8").replace(
        "Headphones may be returned within 10 days of delivery for a refund or replacement.",
        "Headphones can be sent back within 10 days of delivery for a refund or a replacement.",
    )
    tmp = store  # noqa: F841
    import tempfile, os

    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False, encoding="utf-8") as fh:
        fh.write(html)
        path = fh.name
    try:
        res = check_policy_source(store, "amazon_in:audio_headphones@v2", path)
        assert res["classification"] == "editorial"
        assert res["event_id"] is not None
        assert res["changes"] == []
        assert res["citation_changed"] is True
        assert len(list_policy_versions(store, policy_key="amazon_in:audio_headphones")) == 2
    finally:
        os.unlink(path)


def test_multiple_changes_reversal_timeline(store):
    """v1 → v2 → v3(14d) → v4(reversal to 10d): pin date selects the right version."""
    res = check_policy_source(store, "amazon_in:audio_headphones@v2", str(CHANGED))
    assert res["classification"] == "material_change"
    review_policy_event(store, res["event_id"], approve=True)

    # Reversal page: back to 10 days, effective 2027-09-01
    reversal_html = """<!doctype html><html><body><main><h1>Headphones policy</h1>
<p>Category: audio_headphones</p><p>Return window: 10 days</p><p>Return type: refund</p>
<p>Replacement window: 10 days</p><p>Warranty: 12 months</p><p>Start anchor: delivery_date</p>
<p>Effective from: 2027-09-01</p>
<blockquote>Headphones may be returned within 10 days of delivery for a refund or replacement.</blockquote>
</main></body></html>"""
    import tempfile, os

    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False, encoding="utf-8") as fh:
        fh.write(reversal_html)
        path = fh.name
    try:
        res2 = check_policy_source(store, "amazon_in:audio_headphones@v3", path)
        assert res2["classification"] == "material_change"
        # v3 → 10 days is a real change because v3 has 14 days
        assert {"field": "return_days", "old": 14, "new": 10} in res2["changes"]
        approved = review_policy_event(store, res2["event_id"], approve=True)
        v4 = approved["new_version"]
        assert v4["id"] == "amazon_in:audio_headphones@v4"
        assert v4["return_days"] == 10 and v4["effective_from"] == "2027-09-01"
    finally:
        os.unlink(path)

    facts = {
        "merchant": "amazon_in",
        "category": "audio_headphones",
        "seller_type": "marketplace",
        "channel": "online",
        "region": "IN",
        "promo_tag": None,
    }
    expectations = {
        "2026-12-15": "amazon_in:audio_headphones@v1",  # 7d replacement_only
        "2027-02-01": "amazon_in:audio_headphones@v2",  # 10d
        "2027-06-10": "amazon_in:audio_headphones@v3",  # 14d
        "2027-09-10": "amazon_in:audio_headphones@v4",  # reversal: 10d
    }
    for pin, expected in expectations.items():
        r = resolve_policy(store, {**facts, "pin_date": pin}, as_of="2027-09-15")
        assert r["status"] == "RESOLVED", (pin, r)
        assert r["version"]["id"] == expected, (pin, r["version"]["id"])


def test_watchlist_runner_dedupes_pending_changes_and_flags_fetch_failures(store, tmp_path):
    import yaml

    from cover.monitor.semantic import run_watchlist

    watchlist = tmp_path / "watch.yaml"
    entries = [
        {"version_id": "amazon_in:audio_headphones@v2", "source": str(CHANGED)},
        {"version_id": "amazon_in:audio_headphones@v2", "source": str(CHANGED)},  # same observed change again
        {"version_id": "amazon_in:audio_headphones@v2", "source": str(REDESIGN)},
        {"version_id": "amazon_in:audio_headphones@v2", "source": str(tmp_path / "does-not-exist.html")},
        {"version_id": "missing:version@v9", "source": str(REDESIGN)},
    ]
    watchlist.write_text(yaml.safe_dump({"watch": entries}), encoding="utf-8")
    results = run_watchlist(store, str(watchlist), snapshot_dir=str(tmp_path / "snaps"))
    assert [r["classification"] for r in results] == [
        "material_change",
        "material_change",
        "no_change",
        "fetch_failed",
        "fetch_failed",
    ]
    # Second identical observation reuses the pending event instead of creating a duplicate.
    assert results[0]["event_id"] == results[1]["event_id"]
    assert results[1]["deduplicated"] is True
    assert store.scalar("SELECT COUNT(*) FROM policy_change_events") == 1
    assert store.scalar("SELECT COUNT(*) FROM policy_change_events WHERE review_state='pending'") == 1
    # Layout-only change creates no event; fetch failures become review items, not crashes/phantom changes.
    assert results[2]["event_id"] is None and results[2]["layout_changed"] is True
    assert "review_item_id" in results[3] and "review_item_id" in results[4]
    failed_reviews = [r for r in store.open_reviews("policy") if r["reason"] == "monitor_fetch_failed"]
    assert len(failed_reviews) == 2
    assert any(a["action"] == "policy.monitor.fetch_failed" for a in store.audit_list(limit=50))
    # A new pending change was never auto-approved; versions unchanged (v1, v2 only)
    assert len(list_policy_versions(store, policy_key="amazon_in:audio_headphones")) == 2


def test_missing_source_raises(store):
    with pytest.raises(MonitorError):
        check_policy_source(store, "amazon_in:audio_headphones@v2", "nope/missing.html")


def test_policy_pack_validation_catches_bad_contributions(tmp_path):
    import yaml
    from click.testing import CliRunner

    from cover.cli import cli
    from cover.policies import validate_policy_pack

    ok = validate_policy_pack(str(FIXTURES / "policy_pack" / "core.yaml"))
    assert ok["ok"] is True and ok["versions"] == 7 and ok["policies"] == 6
    assert ok["errors"] == [] and ok["warnings"] == []

    (tmp_path / "snap.html").write_text(
        "<html><body><main><p>Return window: 5 days</p><blockquote>Items may be returned within 5 days.</blockquote></main></body></html>",
        encoding="utf-8",
    )
    good_v = {
        "effective_from": "2026-01-01",
        "return_days": 5,
        "return_type": "refund",
        "warranty_months": 12,
        "start_anchor": "delivery_date",
        "source_url": "https://example.test/policy",
        "citation": "Items may be returned within 5 days of delivery for a refund.",
        "snapshot_path": "snap.html",
        "verified_on": "2026-01-01",
        "ttl_days": 90,
    }
    bad = {
        "pack_version": 1,
        "policies": [
            {
                "key": "m1:cat",
                "merchant": "m1",
                "category": "cat",
                "versions": [
                    {**good_v, "version": 1, "source_url": "ftp://bad", "snapshot_sha256": "deadbeef"},
                    {**good_v, "version": 1, "return_days": 6},  # duplicate key+version
                    {k: v for k, v in {**good_v, "version": 2}.items() if k != "citation"},  # missing citation
                    {**good_v, "version": 3, "snapshot_path": "missing.html"},  # missing snapshot file
                ],
            },
            {  # group missing merchant
                "key": "m2:cat",
                "versions": [{**good_v, "version": 1, "merchant": None, "return_days": 0, "warranty_months": None}],
            },
            {  # zero-length rule → warning, not error
                "key": "m3:cat",
                "merchant": "m3",
                "category": "cat",
                "versions": [{**good_v, "version": 1, "return_days": 0, "warranty_months": None}],
            },
        ],
    }
    bad_path = tmp_path / "bad_pack.yaml"
    bad_path.write_text(yaml.safe_dump(bad), encoding="utf-8")
    res = validate_policy_pack(str(bad_path))
    assert res["ok"] is False
    joined = "\n".join(res["errors"])
    assert "snapshot_sha256 does not match" in joined
    assert "duplicate policy key + version" in joined
    assert "citation is required" in joined
    assert "snapshot_path does not exist" in joined
    assert "missing merchant" in joined
    assert any("source_url must be http(s)" in e for e in res["errors"])
    assert any("zero-length rule" in w for w in res["warnings"])

    runner = CliRunner()
    r = runner.invoke(cli, ["policy", "validate", str(FIXTURES / "policy_pack" / "core.yaml")], catch_exceptions=False)
    assert r.exit_code == 0 and "OK: 7 versions across 6 policies" in r.output
    r = runner.invoke(cli, ["policy", "validate", str(bad_path)], catch_exceptions=False)
    assert r.exit_code == 1 and "INVALID:" in r.output and "ERROR: m1:cat@v1" in r.output


def test_citation_fallback_monitor_and_watchlist_version_ids(store, tmp_path):
    from cover.policies import insert_policy_version

    vid = "shopx:tag_shopx_7@v1"
    insert_policy_version(
        store,
        {
            "policy_key": "shopx:tag_shopx_7",
            "version": 1,
            "merchant": "shopx",
            "product_policy_tag": "shopx_7",
            "precedence": 95,
            "return_days": 7,
            "return_type": "refund",
            "start_anchor": "delivery_date",
            "effective_from": "2026-12-31",
            "source_url": "https://shopx.example/returns",
            "citation": "Easy 7 days returns and exchanges",
            "verified_on": "2026-12-31",
            "ttl_days": 30,
        },
    )
    ok_page = tmp_path / "ok.html"
    ok_page.write_text("<html><body><h1>Returns</h1><p>Easy 7 days returns and exchanges</p></body></html>", encoding="utf-8")
    gone_page = tmp_path / "gone.html"
    gone_page.write_text("<html><body><p>Now 10 days returns only</p></body></html>", encoding="utf-8")

    # Citation present -> no_change (no event, no review item).
    res = check_policy_source(store, vid, str(ok_page), citation_fallback=True)
    assert res["classification"] == "no_change" and res["citation_present"] is True and res["event_id"] is None
    assert store.open_reviews("policy") == []
    # Citation missing -> pending event for human review, deduped on repeat.
    res2 = check_policy_source(store, vid, str(gone_page), citation_fallback=True)
    assert res2["classification"] == "citation_missing" and res2["citation_present"] is False
    ev_id = res2["event_id"]
    assert ev_id and store.one("SELECT review_state, classification FROM policy_change_events WHERE id=?", (ev_id,))["classification"] == "citation_missing"
    res3 = check_policy_source(store, vid, str(gone_page), citation_fallback=True)
    assert res3["event_id"] == ev_id and res3["deduplicated"] is True
    assert store.scalar("SELECT COUNT(*) FROM policy_change_events") == 1
    # Without citation_fallback the old synthetic extraction-failure behaviour remains.
    garbage = tmp_path / "garbage.html"
    garbage.write_text("<html><body><p>hello</p></body></html>", encoding="utf-8")
    res4 = check_policy_source(store, vid, str(garbage))
    assert res4["classification"] == "extraction_failure"

    # Watchlist supports `version_ids` list + `mode: citation`.
    wl = tmp_path / "watch.yaml"
    wl.write_text(
        "watch:\n"
        f"  - source: {ok_page.as_posix()}\n"
        "    mode: citation\n"
        "    version_ids:\n"
        f"      - {vid}\n",
        encoding="utf-8",
    )
    results = run_watchlist(store, str(wl), snapshot_dir=str(tmp_path / "snaps"))
    assert len(results) == 1 and results[0]["version_id"] == vid and results[0]["classification"] == "no_change"


def test_extract_semantic_failure_reason():
    assert extract_semantic("<html><body><p>hello</p></body></html>")["ok"] is False
