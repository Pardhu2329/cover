"""Web UI tests: real HTTP server on an ephemeral port + form actions."""
from __future__ import annotations

import json
import threading
import urllib.parse
import urllib.request

import pytest

from cover.ingestion.pipeline import ingest_directory
from cover.monitor.semantic import check_policy_source
from cover.policies import import_policy_pack
from cover.store import Store
from cover.web import make_server, render_audit, render_dashboard, render_deadline, render_policies, render_reviews

from conftest import AS_OF, FIXTURES


def make_db(tmp_path):
    db = tmp_path / "web.db"
    s = Store(str(db))
    import_policy_pack(s, str(FIXTURES / "policy_pack" / "core.yaml"))
    ingest_directory(s, str(FIXTURES / "emails"), as_of=AS_OF)
    # one flagged doc so the review queue has something to show
    ingest_directory(s, str(FIXTURES / "eval_corpus" / "docs"), as_of=AS_OF)
    return db, s


def test_render_functions_direct(empty_store):
    html = render_dashboard(empty_store, as_of=AS_OF)
    assert "COVER" in html and "Dashboard" in html and "No deadlines yet" in html
    assert "No open review items" in render_reviews(empty_store)
    assert "No policy versions imported" in render_policies(empty_store, as_of=AS_OF)
    assert "No audit events yet" in render_audit(empty_store)


def test_dashboard_uncovered_merchant_points_to_review_queue(empty_store):
    from cover.deadlines import compute_deadlines_for_order
    from cover.orders import add_purchase_from_dict

    out = add_purchase_from_dict(
        empty_store,
        {
            "merchant": "croma",
            "order_ref": "CROMA-1",
            "ordered_at": "2026-12-12",
            "delivered_at": "2026-12-14",
            "items": [{"name": "LG 55 inch 4K Smart TV", "category": "television", "seller_type": "marketplace", "price": 54990}],
        },
    )
    res = compute_deadlines_for_order(empty_store, out["order"]["id"], as_of=AS_OF)
    assert res["deadlines"] == [] and any(i["reason"] == "no_policy" for i in res["issues"])
    html = render_dashboard(empty_store, as_of=AS_OF)
    assert "No deadlines yet" in html and "need review" in html
    assert "no_policy" in html and "Open review queue" in html
    assert "cover init --pack fixtures/policy_pack/core.yaml" not in html


def test_web_server_pages_and_actions(tmp_path):
    db, s = make_db(tmp_path)
    # flag review items exist (from eval docs: Myntra category_unknown, unknown merchant, etc.)
    open_reviews = s.open_reviews()
    assert open_reviews
    deadline_id = [d for d in s.current_deadlines() if d["due_date"] == "2026-12-21"][0]["id"]
    event = check_policy_source(s, "amazon_in:audio_headphones@v2", str(FIXTURES / "policy_snapshots" / "amazon_in_audio_headphones_v2_changed.html"))
    event_id = event["event_id"]
    s.close()

    srv = make_server(str(db), port=0)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        # Dashboard
        html = urllib.request.urlopen(base + "/", timeout=10).read().decode("utf-8")
        assert "COVER" in html and "Sony WH-1000XM5" in html and "2026-12-21" in html
        assert "RESOLVED" in html

        # Policies
        html = urllib.request.urlopen(base + "/policies", timeout=10).read().decode("utf-8")
        assert "amazon_in:audio_headphones@v1" in html and "STALE" not in html

        # Reviews page shows flagged items + pending policy event
        html = urllib.request.urlopen(base + "/reviews", timeout=10).read().decode("utf-8")
        assert "category_unknown" in html and "unsupported_merchant" in html
        assert event_id in html and "material_change" in html

        # Resolve one review item via POST
        rid = open_reviews[0]["id"]
        data = urllib.parse.urlencode({"note": "checked by web test"}).encode()
        req = urllib.request.Request(f"{base}/reviews/{rid}/resolve", data=data, method="POST")
        resp = urllib.request.urlopen(req, timeout=10)
        assert resp.status == 200 and "Review queue" in resp.read().decode("utf-8")
        s2 = Store(str(db))
        assert s2.one("SELECT state FROM review_items WHERE id=?", (rid,))["state"] == "resolved"
        s2.close()

        # Deadline detail page
        html = urllib.request.urlopen(f"{base}/deadlines/{deadline_id}", timeout=10).read().decode("utf-8")
        assert "Rule trace (evidence)" in html and "Manual override" in html and "All versions (immutable history)" in html
        assert "amazon_in:audio_headphones@v1" in html and "DELIVERY" not in html

        # Override via POST (follows redirect to detail page)
        data = urllib.parse.urlencode({"due_date": "2026-12-24", "reason": "merchant confirmed extension on call", "evidence": "call ref 42"}).encode()
        req = urllib.request.Request(f"{base}/deadlines/{deadline_id}/override", data=data, method="POST")
        html = urllib.request.urlopen(req, timeout=10).read().decode("utf-8")
        assert "USER_CONFIRMED" in html and "2026-12-24" in html
        assert "2026-12-21" in html  # old version still listed in history
        s2 = Store(str(db))
        cur = s2.current_deadline(s2.get_deadline(deadline_id)["line_item_id"], "RETURN")
        assert cur["due_date"] == "2026-12-24" and cur["basis"] == "user_override" and cur["supersedes_id"] == deadline_id
        assert s2.get_deadline(deadline_id)["due_date"] == "2026-12-21"
        s2.close()

        # Approve the pending policy event via POST
        data = urllib.parse.urlencode({"effective_from": "2027-06-01"}).encode()
        req = urllib.request.Request(f"{base}/policy/events/{event_id}/approve", data=data, method="POST")
        html = urllib.request.urlopen(req, timeout=10).read().decode("utf-8")
        assert "Review queue" in html and event_id not in html  # no longer pending
        s2 = Store(str(db))
        nv = s2.one("SELECT * FROM policy_versions WHERE id='amazon_in:audio_headphones@v3'")
        assert nv is not None and nv["return_days"] == 14 and nv["effective_from"] == "2027-06-01"
        s2.close()

        # Audit page shows actions
        html = urllib.request.urlopen(base + "/audit", timeout=10).read().decode("utf-8")
        assert "deadline.overridden" in html and "policy.change.approved" in html and "review.resolved" in html

        # 404 (unknown page) uses a friendly styled not-found page
        with pytest.raises(urllib.error.HTTPError) as exc:
            urllib.request.urlopen(base + "/nope", timeout=10)
        assert exc.value.code == 404
        assert "Page not found" in exc.value.read().decode("utf-8")
        # stale deadline id (e.g. from a deleted database) → friendly page pointing back to dashboard
        with pytest.raises(urllib.error.HTTPError) as exc_stale:
            urllib.request.urlopen(base + "/deadlines/dl_607f92afb93a", timeout=10)
        assert exc_stale.value.code == 404
        stale_body = exc_stale.value.read().decode("utf-8")
        assert "Deadline not found" in stale_body and "Go to dashboard" in stale_body
        assert 'href="/"' in stale_body
        assert "dl_607f92afb93a" in stale_body
        # invalid override is rejected with 400
        data = urllib.parse.urlencode({"due_date": "2026-12-24", "reason": ""}).encode()
        req = urllib.request.Request(f"{base}/deadlines/{deadline_id}/override", data=data, method="POST")
        with pytest.raises(urllib.error.HTTPError) as exc2:
            urllib.request.urlopen(req, timeout=10)
        assert exc2.value.code == 400
    finally:
        srv.shutdown()
        srv.server_close()
        thread.join(timeout=5)
