"""Tier-1/Tier-2 merchant registry + waitlist pages + added-policy pop-up."""
from __future__ import annotations

import json
import threading
import urllib.error
import urllib.parse
import urllib.request

import pytest
from click.testing import CliRunner

from cover.cli import cli
from cover.deadlines import compute_deadlines_for_order
from cover.merchants import (
    TIER1,
    TIER2,
    coverage_summary,
    get_request,
    list_merchants,
    list_requests,
    mark_all_requests_seen,
    mark_request_seen,
    request_merchant,
    resolve_slug,
    unseen_added_requests,
    waiting_count,
)
from cover.orders import add_purchase_from_dict
from cover.policies import import_policy_pack, insert_policy_version
from cover.store import Store
from cover.web import (
    make_server,
    render_dashboard,
    render_merchants,
    render_request_wait,
    render_requests,
    render_reviews,
)

from conftest import FIXTURES

VERIFIED = FIXTURES / "policy_pack" / "verified_public.yaml"


def add_tagged_policy(store: Store, merchant: str = "myntra", tag: str = "myntra_return_7", days: int = 7):
    return insert_policy_version(
        store,
        {
            "policy_key": f"{merchant}:tag_{tag}",
            "version": 1,
            "merchant": merchant,
            "product_policy_tag": tag,
            "precedence": 95,
            "return_days": days,
            "return_type": "refund",
            "start_anchor": "delivery_date",
            "effective_from": "2026-12-30",
            "source_url": "https://example.test/policy",
            "citation": "7 days returnable from the product page.",
            "verified_on": "2026-12-30",
            "ttl_days": 30,
        },
    )


def test_registry_seeds_tier1_and_all_tier2(empty_store):
    rows = list_merchants(empty_store)
    assert len(rows) == len(TIER1) + len(TIER2) == 27
    slugs = {m["slug"] for m in rows}
    for slug, *_ in TIER2:
        assert slug in slugs, f"missing Tier-2 merchant {slug}"
    # Nothing is verified in an empty DB (no tagged policies loaded).
    assert all(m["status"] == "pending_policy" and not m["verified"] and m["tag_count"] == 0 for m in rows)
    s = coverage_summary(empty_store)
    assert s == {"verified_merchants": 0, "pending_merchants": 27, "waiting_requests": 0, "unseen_added": 0}

    # Loading the verified public pack marks the 4 Tier-1 merchants + Pai International
    # (verified merchant-wide rule) as covered; the remaining Tier-2 apps stay pending.
    vstore = Store(":memory:")
    import_policy_pack(vstore, str(VERIFIED))
    vrows = list_merchants(vstore)
    verified = {m["slug"]: m["rule_count"] for m in vrows if m["verified"]}
    assert verified == {
        "amazon_in": 6,
        "flipkart": 9,
        "bigbasket": 2,
        "blinkit": 4,
        "myntra": 5,
        "paiinternational": 1,
        "reliancedigital": 1,
        "bajajelectronics": 1,
        "dmart_ready": 1,
        "vijaysales": 1,
        "croma": 2,
        "nykaa": 1,
    }
    for slug in ("paiinternational", "reliancedigital", "bajajelectronics", "dmart_ready", "vijaysales"):
        m = [x for x in vrows if x["slug"] == slug][0]
        assert m["tag_count"] == 0 and m["rule_count"] == 1 and m["verified"] is True
    croma = [x for x in vrows if x["slug"] == "croma"][0]
    assert croma["verified"] is True and croma["tag_count"] == 1 and croma["rule_count"] == 2
    myntra = [m for m in vrows if m["slug"] == "myntra"][0]
    assert myntra["verified"] is True and myntra["tag_count"] == 5 and myntra["rule_count"] == 5
    assert [m for m in vrows if m["slug"] == "ajio"][0]["verified"] is False
    assert len(vrows) == 27
    vs = coverage_summary(vstore)
    assert vs["verified_merchants"] == 12 and vs["pending_merchants"] == 15
    # Aliases + registry names resolve to slugs
    assert resolve_slug(vstore, "Amazon") == "amazon_in"
    assert resolve_slug(vstore, "Myntra") == "myntra"
    assert resolve_slug(vstore, "Swiggy Instamart") == "swiggy_instamart"
    vstore.close()


def test_request_waiting_then_added_and_notification(empty_store):
    res = request_merchant(empty_store, "Myntra", note="sarees, kurtis")
    assert res["created"] is True and res["already_verified"] is False
    req = res["request"]
    assert req["state"] == "waiting" and req["merchant_slug"] == "myntra"
    # Re-requesting a waiting merchant reuses the same request page.
    again = request_merchant(empty_store, "myntra")
    assert again["created"] is False and again["request"]["id"] == req["id"]
    assert waiting_count(empty_store) == 1
    assert unseen_added_requests(empty_store) == []
    assert len(list_requests(empty_store, state="waiting")) == 1

    # Importing a verified tagged policy for the merchant flips the request to added.
    add_tagged_policy(empty_store, "myntra", "myntra_return_7", 7)
    row = get_request(empty_store, req["id"])
    assert row["state"] == "added" and row["added_at"]
    notes = unseen_added_requests(empty_store)
    assert len(notes) == 1 and notes[0]["id"] == req["id"] and notes[0]["merchant_name"] == "Myntra"
    assert coverage_summary(empty_store)["waiting_requests"] == 0
    assert coverage_summary(empty_store)["unseen_added"] == 1

    assert mark_request_seen(empty_store, req["id"]) is True
    assert mark_request_seen(empty_store, req["id"]) is False
    assert unseen_added_requests(empty_store) == []
    actions = [a["action"] for a in empty_store.audit_list(limit=50)]
    assert "merchant.request.created" in actions
    assert "merchant.request.added" in actions
    assert "merchant.request.notification_seen" in actions


def test_custom_website_request_and_already_verified(empty_store):
    res = request_merchant(empty_store, "Local Saree Store", website="www.localsarees.in", note="sarees")
    req = res["request"]
    assert res["created"] is True and req["merchant_slug"] == "local_saree_store"
    assert req["website"] == "https://www.localsarees.in"
    row = [m for m in list_merchants(empty_store) if m["slug"] == "local_saree_store"][0]
    assert row["category"] == "User-requested" and row["status"] == "pending_policy"
    assert row["waiting_requests"] == 1 and row["waiting_request_id"] == req["id"]
    # Dangerous/non-web schemes are dropped, empty names rejected.
    res2 = request_merchant(empty_store, "Odd Shop", website="javascript:alert(1)")
    assert res2["request"]["website"] is None
    with pytest.raises(ValueError):
        request_merchant(empty_store, "   ")

    vstore = Store(":memory:")
    import_policy_pack(vstore, str(VERIFIED))
    already = request_merchant(vstore, "amazon_in")
    assert already["already_verified"] is True and already["request"] is None
    assert list_requests(vstore) == []  # no waitlist row for an already-verified merchant
    vstore.close()


def test_pai_merchant_wide_rule_flips_request_added_without_tag(empty_store):
    """Requesting Pai International flips to green when the verified pack's merchant-wide rule is imported."""
    req = request_merchant(empty_store, "Pai International")["request"]
    assert req["merchant_slug"] == "paiinternational" and req["state"] == "waiting"
    import_policy_pack(empty_store, str(VERIFIED))
    row = get_request(empty_store, req["id"])
    assert row["state"] == "added" and row["added_at"]
    html = render_request_wait(empty_store, req["id"])
    assert 'data-wait-state="added"' in html and "paiinternational:general_damaged_doa_4d@v1" in html
    assert "within 4 days of delivery" in html and "Merchant-wide rule" in html
    assert "pai_damaged" not in html  # no invented product-page tag for a merchant-wide rule
    merch = render_merchants(empty_store)
    assert 'data-merchant-slug="paiinternational" data-merchant-state="verified"' in merch
    assert "1 verified rule" in merch


def test_wait_component_orange_then_green_and_popup(empty_store):
    req = request_merchant(empty_store, "Myntra", note="sarees")["request"]
    rid = req["id"]

    # Waiting page: dedicated page, orange/red component, auto-refresh, no pop-up yet.
    wait_html = render_request_wait(empty_store, rid)
    assert wait_html is not None
    assert 'data-wait-state="waiting"' in wait_html and "wait-card waiting" in wait_html
    assert "WAITING FOR POLICY" in wait_html and "orange/red" in wait_html
    assert 'http-equiv="refresh"' in wait_html and 'content="30"' in wait_html
    assert "added-popup" not in wait_html

    # Dashboard + sidebar show the orange/red waiting state; all Tier-2 apps are listed.
    dash = render_dashboard(empty_store, as_of="2026-12-30")
    assert 'data-state="waiting"' in dash and "Waiting for policy coverage" in dash
    assert f'href="/requests/{rid}"' in dash and "side-badge wait" in dash
    assert "added-popup" not in dash

    merch = render_merchants(empty_store)
    assert 'data-merchant-slug="myntra" data-merchant-state="pending"' in merch
    assert "POLICY PENDING" in merch and 'action="/merchants/request"' in merch
    for name in ["Myntra", "AJIO", "Meesho", "Nykaa", "Tira", "Purplle", "Tata Cliq", "JioMart", "Zepto",
                 "Swiggy Instamart", "Flipkart Minutes", "Croma", "Reliance Digital", "Vijay Sales",
                 "Bajaj Electronics", "Pai International", "DMart Ready", "Snapdeal", "Decathlon", "IKEA",
                 "Apple Store India", "Samsung Shop", "Brand stores"]:
        assert name in merch, f"Tier-2 app missing from merchants page: {name}"
    reqs_html = render_requests(empty_store)
    assert f'data-request-id="{rid}" data-wait-state="waiting"' in reqs_html and "WAITING" in reqs_html

    # Policy added → wait page turns green, tag rules shown, pop-up appears everywhere.
    add_tagged_policy(empty_store, "myntra", "myntra_return_7", 7)
    wait_added = render_request_wait(empty_store, rid)
    assert 'data-wait-state="added"' in wait_added and "wait-card added" in wait_added
    assert "ADDED · POLICY VERIFIED" in wait_added and "myntra_return_7" in wait_added
    assert "WAITING FOR POLICY" not in wait_added and 'http-equiv="refresh"' not in wait_added
    for page in [render_dashboard(empty_store, as_of="2026-12-30"), wait_added, render_requests(empty_store)]:
        assert 'id="added-popup"' in page and 'data-popup="merchant-added"' in page
        assert "Myntra" in page and 'action="/requests/notify/dismiss"' in page
    assert "1 requested merchant added to COVER" in render_dashboard(empty_store, as_of="2026-12-30")
    assert 'data-merchant-slug="myntra" data-merchant-state="verified"' in render_merchants(empty_store)
    assert "ADDED · NEW" in render_requests(empty_store)

    # Dismissing the pop-up clears it but keeps the green coverage state.
    assert mark_all_requests_seen(empty_store) == 1
    dash_after = render_dashboard(empty_store, as_of="2026-12-30")
    assert "added-popup" not in dash_after and 'id="coverage-banner"' in dash_after
    assert "1 verified merchant" in dash_after and "26 pending Tier-2 apps" in dash_after
    assert "ADDED · NEW" not in render_requests(empty_store)
    assert 'data-wait-state="added"' in render_request_wait(empty_store, rid)
    assert render_request_wait(empty_store, "req_missing") is None


def test_review_queue_links_uncovered_merchant_to_request(empty_store):
    out = add_purchase_from_dict(
        empty_store,
        {
            "merchant": "croma",
            "order_ref": "CROMA-REQ-1",
            "ordered_at": "2026-12-12",
            "delivered_at": "2026-12-14",
            "items": [{"name": "LG 55 inch TV", "category": "television", "seller_type": "marketplace", "price": 54990}],
        },
    )
    compute_deadlines_for_order(empty_store, out["order"]["id"], as_of="2026-12-30")
    html = render_reviews(empty_store)
    assert "no_policy" in html
    assert "Request croma coverage" in html and 'href="/merchants?name=croma"' in html


def test_cli_merchants_requests_and_popup_dismiss(tmp_path):
    runner = CliRunner()
    db = tmp_path / "beta.db"
    r = runner.invoke(cli, ["--db", str(db), "merchants"], catch_exceptions=False)
    assert r.exit_code == 0, r.output
    assert "[Tier 1]" in r.output and "[Tier 2]" in r.output
    assert "0 verified, 27 pending policy" in r.output
    assert "amazon_in" in r.output and "PENDING" in r.output and "myntra" in r.output
    assert "request-website NAME" in r.output

    r = runner.invoke(
        cli,
        ["--db", str(db), "request-website", "Myntra", "--website", "https://www.myntra.com", "--note", "sarees"],
        catch_exceptions=False,
    )
    assert r.exit_code == 0, r.output
    assert "WAITING: Myntra" in r.output and "orange/red" in r.output
    r_json = runner.invoke(cli, ["--db", str(db), "request-website", "myntra", "--json"], catch_exceptions=False)
    assert r_json.exit_code == 0
    payload = json.loads(r_json.output)
    assert payload["created"] is False
    rid = payload["request"]["id"]

    r = runner.invoke(cli, ["--db", str(db), "requests"], catch_exceptions=False)
    assert r.exit_code == 0 and rid in r.output and "WAITING" in r.output and "Myntra" in r.output
    r = runner.invoke(cli, ["--db", str(db), "requests", "--json"], catch_exceptions=False)
    rows = json.loads(r.output)
    assert len(rows) == 1 and rows[0]["state"] == "waiting" and rows[0]["id"] == rid

    # Add verified tag policy for Myntra → request flips to added + pop-up pending.
    store = Store(str(db))
    add_tagged_policy(store, "myntra", "myntra_return_7", 7)
    store.close()
    r = runner.invoke(cli, ["--db", str(db), "requests"], catch_exceptions=False)
    assert "ADDED" in r.output and "pop-up pending" in r.output
    r = runner.invoke(cli, ["--db", str(db), "merchants", "--status", "verified"], catch_exceptions=False)
    assert "myntra" in r.output and "VERIFIED" in r.output and "tags=1" in r.output
    r = runner.invoke(cli, ["--db", str(db), "requests-seen", rid], catch_exceptions=False)
    assert r.exit_code == 0 and "dismissed pop-up" in r.output
    r = runner.invoke(cli, ["--db", str(db), "requests"], catch_exceptions=False)
    assert "pop-up pending" not in r.output
    r = runner.invoke(cli, ["--db", str(db), "requests-seen", rid], catch_exceptions=False)
    assert r.exit_code != 0

    # Verified merchant request is rejected as already covered.
    db2 = tmp_path / "verified.db"
    s2 = Store(str(db2))
    import_policy_pack(s2, str(VERIFIED))
    s2.close()
    r = runner.invoke(cli, ["--db", str(db2), "request-website", "amazon_in"], catch_exceptions=False)
    assert r.exit_code == 0 and "already has verified policy coverage" in r.output


def test_web_http_waitlist_flow(tmp_path):
    db = tmp_path / "webmerchants.db"
    Store(str(db)).close()  # initialise schema + registry
    srv = make_server(str(db), port=0)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        # Directory lists Tier-2 pending in orange/red state with request form.
        html = urllib.request.urlopen(base + "/merchants", timeout=10).read().decode("utf-8")
        assert "Request a website or app" in html and "Myntra" in html and "Bajaj Electronics" in html
        assert 'data-merchant-slug="myntra" data-merchant-state="pending"' in html
        assert "POLICY PENDING" in html

        # POST request for a custom website → redirect to its dedicated wait page.
        data = urllib.parse.urlencode(
            {"name": "Local Saree Store", "website": "www.localsarees.in", "note": "sarees and kurtis"}
        ).encode()
        req = urllib.request.Request(base + "/merchants/request", data=data, method="POST")
        wait_html = urllib.request.urlopen(req, timeout=10).read().decode("utf-8")
        assert "Local Saree Store" in wait_html and 'data-wait-state="waiting"' in wait_html
        assert "WAITING FOR POLICY" in wait_html and "orange/red" in wait_html
        req_id = wait_html.split('data-request-id="', 1)[1].split('"', 1)[0]

        # Dashboard + waitlist show the orange/red pending component.
        dash = urllib.request.urlopen(base + "/", timeout=10).read().decode("utf-8")
        assert 'data-state="waiting"' in dash and f"/requests/{req_id}" in dash
        lst = urllib.request.urlopen(base + "/requests", timeout=10).read().decode("utf-8")
        assert f'data-request-id="{req_id}" data-wait-state="waiting"' in lst and "Local Saree Store" in lst

        # Importing a verified tagged policy for that merchant flips the request + pop-up.
        s = Store(str(db))
        add_tagged_policy(s, "local_saree_store", "local_saree_return_7", 7)
        s.close()
        wait_added = urllib.request.urlopen(f"{base}/requests/{req_id}", timeout=10).read().decode("utf-8")
        assert 'data-wait-state="added"' in wait_added and "ADDED · POLICY VERIFIED" in wait_added
        assert "local_saree_return_7" in wait_added
        dash = urllib.request.urlopen(base + "/", timeout=10).read().decode("utf-8")
        assert 'id="added-popup"' in dash and "Local Saree Store" in dash
        assert "1 requested merchant added to COVER" in dash

        # Dismiss the pop-up via POST; coverage stays green and pop-up disappears.
        data = urllib.parse.urlencode({}).encode()
        req = urllib.request.Request(base + "/requests/notify/dismiss", data=data, method="POST")
        dash = urllib.request.urlopen(req, timeout=10).read().decode("utf-8")
        assert "added-popup" not in dash
        wait_after = urllib.request.urlopen(f"{base}/requests/{req_id}", timeout=10).read().decode("utf-8")
        assert 'data-wait-state="added"' in wait_after

        # Tier-2 Myntra request via form → request page; adding policy + dismissing single pop-up.
        data = urllib.parse.urlencode({"name": "myntra"}).encode()
        req = urllib.request.Request(base + "/merchants/request", data=data, method="POST")
        wait_m = urllib.request.urlopen(req, timeout=10).read().decode("utf-8")
        myn_id = wait_m.split('data-request-id="', 1)[1].split('"', 1)[0]
        assert 'data-wait-state="waiting"' in wait_m and "Myntra" in wait_m
        s = Store(str(db))
        add_tagged_policy(s, "myntra", "myntra_return_7", 7)
        s.close()
        data = urllib.parse.urlencode({}).encode()
        req = urllib.request.Request(f"{base}/requests/{myn_id}/dismiss", data=data, method="POST")
        page = urllib.request.urlopen(req, timeout=10).read().decode("utf-8")
        assert "Myntra" in page and 'data-wait-state="added"' in page
        dash = urllib.request.urlopen(base + "/", timeout=10).read().decode("utf-8")
        assert "added-popup" not in dash

        # Already-verified Amazon request via form → flash on merchants page, no waitlist row.
        s = Store(str(db))
        import_policy_pack(s, str(VERIFIED))
        s.close()
        data = urllib.parse.urlencode({"name": "amazon_in"}).encode()
        req = urllib.request.Request(base + "/merchants/request", data=data, method="POST")
        page = urllib.request.urlopen(req, timeout=10).read().decode("utf-8")
        assert "already has verified policy coverage" in page and "Amazon.in" in page

        # Empty name rejected; unknown request page friendly 404.
        data = urllib.parse.urlencode({"name": ""}).encode()
        req = urllib.request.Request(base + "/merchants/request", data=data, method="POST")
        with pytest.raises(urllib.error.HTTPError) as exc:
            urllib.request.urlopen(req, timeout=10)
        assert exc.value.code == 400
        with pytest.raises(urllib.error.HTTPError) as exc2:
            urllib.request.urlopen(base + "/requests/req_nope", timeout=10)
        assert exc2.value.code == 404
        body = exc2.value.read().decode("utf-8")
        assert "Coverage request not found" in body and "Merchants" in body
    finally:
        srv.shutdown()
        srv.server_close()
        thread.join(timeout=5)
