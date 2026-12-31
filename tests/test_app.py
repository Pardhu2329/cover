"""Desktop app mode + speed/accuracy regression tests."""
from __future__ import annotations

import os
import time
import urllib.request
from datetime import date
from pathlib import Path

import pytest
from click.testing import CliRunner

from cover.app import (
    AppError,
    app_profile_dir,
    build_app_window_command,
    find_app_browser,
    launch_app_window,
    run_app,
    start_app_server,
)
from cover.cli import cli
from cover.deadlines import compute_deadlines_for_order
from cover.ingestion.parsers import extract_invoice, parse_money_to_cents
from cover.merchants import list_merchants, request_merchant
from cover.orders import add_purchase_from_dict
from cover.policies import import_policy_pack
from cover.store import Store
from cover.util import add_days, add_months, money_to_cents

from conftest import FIXTURES

VERIFIED = FIXTURES / "policy_pack" / "verified_public.yaml"
CORE = FIXTURES / "policy_pack" / "core.yaml"


def test_money_and_date_calculations_are_exact():
    assert money_to_cents("19.99") == 1999
    assert money_to_cents("0.29") == 29
    assert money_to_cents("1,299.50") == 129950
    # Binary float would give 100.499999... -> wrong; Decimal gives exact half-up 101.
    assert money_to_cents("1.005") == 101
    assert money_to_cents(None) is None and money_to_cents("not-a-number") is None
    assert parse_money_to_cents("Rs. 89,990.00") is None  # regex strips currency before calling; numeric only
    assert parse_money_to_cents("89,990.00") == 8999000
    assert parse_money_to_cents("19.99") == 1999

    # Month-end/leap-year clamping is deterministic.
    assert add_months(date(2024, 1, 31), 1) == date(2024, 2, 29)
    assert add_months(date(2023, 1, 31), 1) == date(2023, 2, 28)
    assert add_months(date(2024, 2, 29), 12) == date(2025, 2, 28)
    assert add_months(date(2024, 1, 31), 13) == date(2025, 2, 28)
    assert add_days(date(2024, 2, 28), 2) == date(2024, 3, 1)

    s = Store(":memory:")
    out = add_purchase_from_dict(
        s,
        {
            "merchant": "amazon_in",
            "order_ref": "EXACT-1",
            "ordered_at": "2027-01-05",
            "items": [{"name": "Exact Price Item", "category": "audio_headphones", "price": "1,299.50", "sku": "EXACT-SKU"}],
        },
    )
    assert out["line_items"][0]["unit_price_cents"] == 129950
    s.close()


def test_invoice_decimal_arithmetic_does_not_flag_false_mismatch():
    text = (
        "Order ID: 404-1234567-1234567\n"
        "Order Date: 2027-01-05\n"
        "Sold by: Appario Retail (marketplace)\n\n"
        "1. Alpha Cable (SKU: A-1)  Qty: 1  Price: Rs. 19.99\n"
        "2. Beta Adapter (SKU: B-2)  Qty: 1  Price: Rs. 0.29\n"
        "3. Gamma Case (SKU: C-3)  Qty: 1  Price: Rs. 1.15\n"
        "Total: Rs. 21.43\n"
    )
    ext = extract_invoice(text, from_addr="order-update@amazon.in", subject="Invoice")
    assert ext["total_cents"] == 2143
    assert [i["unit_price_cents"] for i in ext["line_items"]] == [1999, 29, 115]
    assert "total_mismatch" not in (ext.get("issues") or [])


def test_app_server_initializes_verified_pack_and_is_fast(tmp_path):
    db = tmp_path / "app.db"
    srv = start_app_server(str(db), port=0)
    try:
        assert srv.url.startswith("http://127.0.0.1:")
        s = Store(str(db))
        assert s.scalar("SELECT COUNT(*) FROM policy_versions") == 34
        s.close()
        # First page + repeated page loads should be effectively instant locally.
        body = urllib.request.urlopen(srv.url, timeout=10).read().decode("utf-8")
        assert "Dashboard" in body and "34 policy versions" in body
        timings = []
        for _ in range(10):
            t = time.perf_counter()
            resp = urllib.request.urlopen(srv.url, timeout=10)
            assert resp.status == 200
            resp.read()
            timings.append(time.perf_counter() - t)
        timings.sort()
        median = timings[len(timings) // 2]
        assert median < 0.5, f"dashboard median too slow: {median * 1000:.1f} ms"
    finally:
        srv.stop()


def test_dashboard_100_orders_scales_and_aggregate_merchant_counts(tmp_path):
    db = tmp_path / "scale.db"
    s = Store(str(db))
    import_policy_pack(s, str(VERIFIED))
    merchants = list_merchants(s)
    verified = [m for m in merchants if m["verified"]]
    pending = [m for m in merchants if not m["verified"]]
    assert len(verified) == 12 and len(pending) == 15
    assert sum(m["tag_count"] for m in verified) == 27
    assert sum(m["rule_count"] for m in verified) == 34
    # Waiting request count/id aggregate works in the single-pass implementation.
    res = request_merchant(s, "Local Perf Shop", website="https://perf.example")
    rid = res["request"]["id"]
    local = [m for m in list_merchants(s) if m["slug"] == res["merchant"]["slug"]][0]
    assert local["waiting_requests"] == 1 and local["waiting_request_id"] == rid
    for i in range(100):
        out = add_purchase_from_dict(
            s,
            {
                "merchant": "amazon_in",
                "order_ref": f"PERF-{i}",
                "ordered_at": "2027-01-05",
                "delivered_at": "2027-01-07",
                "items": [
                    {
                        "name": f"Perf Product {i}",
                        "category": "audio_headphones",
                        "seller_type": "marketplace",
                        "price": 100,
                        "product_policy_tag": "amazon_replacement_7",
                    }
                ],
            },
        )
        compute_deadlines_for_order(s, out["order"]["id"], as_of="2027-01-10")
    from cover.web import render_dashboard

    t = time.perf_counter()
    html = render_dashboard(s)
    elapsed = time.perf_counter() - t
    assert "Perf Product 99" in html
    assert elapsed < 1.5, f"dashboard render too slow with 100 orders: {elapsed * 1000:.1f} ms"

    # Deterministic recomputation: computing again must match exactly.
    order = s.get_order_by_ref("amazon_in", "PERF-0")
    li = s.line_items(order["id"])[0]
    dl = [d for d in s.current_deadlines(line_item_id=li["id"]) if d.get("due_date")][0]
    kind, before = dl["kind"], dl["due_date"]
    compute_deadlines_for_order(s, order["id"], as_of="2027-01-10", recompute=True)
    assert s.current_deadline(li["id"], kind)["due_date"] == before
    s.close()


def test_standalone_app_window_command_and_launcher(tmp_path, monkeypatch):
    fake_browser = tmp_path / "msedge.exe"
    fake_browser.write_text("stub", encoding="utf-8")
    monkeypatch.setenv("COVER_APP_BROWSER", str(fake_browser))
    assert find_app_browser() == str(fake_browser)
    profile = tmp_path / "profile"
    cmd = build_app_window_command("http://127.0.0.1:8765/", str(fake_browser), profile)
    assert cmd[0] == str(fake_browser)
    assert "--app=http://127.0.0.1:8765/" in cmd
    assert f"--user-data-dir={profile}" in cmd
    assert "--disable-background-mode" in cmd and "--disable-extensions" in cmd
    assert "--window-size=1280,860" in cmd

    seen = []
    out = launch_app_window("http://127.0.0.1:8765/", launcher=lambda url: seen.append(url) or "launched")
    assert out == "launched" and seen == ["http://127.0.0.1:8765/"]
    monkeypatch.setenv("COVER_APP_PROFILE_DIR", str(tmp_path / "prof2"))
    assert app_profile_dir() == tmp_path / "prof2"
    with pytest.raises(AppError):
        launch_app_window("http://127.0.0.1:8765/", browser_path=str(tmp_path / "missing-browser.exe"))


def test_run_app_injected_launcher_and_cli(tmp_path, monkeypatch, capsys):
    db = tmp_path / "runapp.db"
    seen = []
    rc = run_app(str(db), port=0, launcher=lambda url: seen.append(url), wait=False)
    assert rc == 0 and seen and seen[0].startswith("http://127.0.0.1:")
    out = capsys.readouterr().out
    assert "COVER app ready at" in out
    s = Store(str(db))
    assert s.scalar("SELECT COUNT(*) FROM policy_versions") == 34
    s.close()

    called = {}

    def fake_run_app(**kwargs):
        called.update(kwargs)
        return 0

    monkeypatch.setattr("cover.app.run_app", fake_run_app)
    runner = CliRunner()
    r = runner.invoke(cli, ["app", "--db", str(db), "--port", "0"], catch_exceptions=False)
    assert r.exit_code == 0 and called["db_path"] == str(db) and called["port"] == 0
    r_help = runner.invoke(cli, ["app", "--help"], catch_exceptions=False)
    assert r_help.exit_code == 0 and "--no-window" in r_help.output and "--browser" in r_help.output
    launcher = Path(__file__).resolve().parents[1] / "COVER.cmd"
    assert launcher.is_file() and "cover app" in launcher.read_text(encoding="utf-8").lower()
