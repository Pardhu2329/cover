"""P4-06 multi-device sync tests: export/import, idempotency, recompute, lease, CLI."""
from __future__ import annotations

import json
import time

import pytest
from click.testing import CliRunner

from cover.cli import cli
from cover.corrections import override_deadline
from cover.deadlines import compute_deadlines_for_order
from cover.entitlements import add_entitlement
from cover.orders import add_purchase_from_dict
from cover.policies import import_policy_pack
from cover.store import Store
from cover.sync import (
    SYNC_SCHEMA,
    SyncError,
    SyncLeaseError,
    acquire_sync_lease,
    export_sync_bundle,
    import_sync_bundle,
    read_sync_bundle,
    release_sync_lease,
    write_sync_bundle,
)

from conftest import AS_OF, FIXTURES


def _seed(tmp_path, name="device.db", ref="SYNC-1"):
    s = Store(str(tmp_path / name))
    import_policy_pack(s, str(FIXTURES / "policy_pack" / "core.yaml"))
    out = add_purchase_from_dict(
        s,
        {
            "merchant": "amazon_in",
            "order_ref": ref,
            "ordered_at": "2026-12-12",
            "delivered_at": "2026-12-14",
            "items": [{"name": "Sony WH-1000XM5 Wireless Headphones", "category": "audio_headphones", "seller_type": "marketplace", "price": 24990, "sku": "B09XS7JWHH"}],
        },
    )
    li = out["line_items"][0]
    compute_deadlines_for_order(s, out["order"]["id"], as_of=AS_OF)
    add_entitlement(s, li["id"], "extended", "CarePlus", 24, clause="Extended plan clause")
    override_deadline(s, li["id"], "RETURN", "2026-12-23", "support extension", actor="tester")
    return s, out["order"], li


def test_export_import_idempotent_and_deterministic(tmp_path):
    a, order, li = _seed(tmp_path, "a.db")
    bundle = export_sync_bundle(a, device_id="laptop")
    types = {e["type"] for e in bundle["events"]}
    assert {"order", "line_item", "delivery", "entitlement", "deadline_override"} <= types
    assert bundle["schema"] == SYNC_SCHEMA and bundle["device_id"] == "laptop"
    a.close()

    b = Store(str(tmp_path / "b.db"))
    import_policy_pack(b, str(FIXTURES / "policy_pack" / "core.yaml"))
    res = import_sync_bundle(b, bundle, as_of=AS_OF)
    assert res["orders_created"] == 1 and res["line_items_created"] == 1 and res["deliveries_created"] == 1
    assert res["entitlements_created"] == 1 and res["overrides_applied"] == 1
    bo = b.get_order_by_ref("amazon_in", "SYNC-1")
    bli = b.line_items(bo["id"])[0]
    assert b.current_deadline(bli["id"], "RETURN")["due_date"] == "2026-12-23"
    assert b.current_deadline(bli["id"], "WARRANTY")["due_date"] == "2027-12-14"
    dl_count = b.scalar("SELECT COUNT(*) FROM deadline_versions")
    ent = b.all("SELECT * FROM entitlements WHERE line_item_id=?", (bli["id"],))[0]
    assert ent["kind"] == "extended" and ent["term_months"] == 24

    # Import again: all events skipped, no new deadline versions / duplicates
    res2 = import_sync_bundle(b, bundle, as_of=AS_OF)
    assert res2["events_applied"] == 0 and res2["events_skipped"] == len(bundle["events"])
    assert b.scalar("SELECT COUNT(*) FROM deadline_versions") == dl_count
    assert b.scalar("SELECT COUNT(*) FROM entitlements") == 1
    assert b.scalar("SELECT COUNT(*) FROM delivery_events") == 1
    # Exported bundle from B contains relayed events
    b_events = {e["event_id"] for e in export_sync_bundle(b)["events"]}
    assert {e["event_id"] for e in bundle["events"]} <= b_events
    b.close()


def test_bidirectional_override_and_recompute(tmp_path):
    a, _, _ = _seed(tmp_path, "a.db")
    bundle_a = export_sync_bundle(a, device_id="a")
    b = Store(str(tmp_path / "b.db"))
    import_policy_pack(b, str(FIXTURES / "policy_pack" / "core.yaml"))
    import_sync_bundle(b, bundle_a, as_of=AS_OF)
    bo = b.get_order_by_ref("amazon_in", "SYNC-1")
    bli = b.line_items(bo["id"])[0]
    override_deadline(b, bli["id"], "RETURN", "2026-12-24", "customer care followup", actor="b")
    bundle_b = export_sync_bundle(b, device_id="b")
    res = import_sync_bundle(a, bundle_b, as_of=AS_OF)
    assert res["overrides_applied"] == 1
    ao = a.get_order_by_ref("amazon_in", "SYNC-1")
    ali = a.line_items(ao["id"])[0]
    assert a.current_deadline(ali["id"], "RETURN")["due_date"] == "2026-12-24"
    # history preserved (original + first override + second override)
    hist = a.all("SELECT due_date FROM deadline_versions WHERE line_item_id=? AND kind='RETURN' ORDER BY version_seq", (ali["id"],))
    assert [h["due_date"] for h in hist][-1] == "2026-12-24" and len(hist) >= 3
    a.close()
    b.close()


def test_single_sender_lease_conflict_expiry_and_release(tmp_path):
    s = Store(str(tmp_path / "lease.db"))
    l1 = acquire_sync_lease(s, "device-a", ttl_seconds=60)
    assert l1["owner"] == "device-a"
    with pytest.raises(SyncLeaseError) as e:
        acquire_sync_lease(s, "device-b", ttl_seconds=60)
    assert "held by device-a" in str(e.value)
    assert release_sync_lease(s, "device-b") is False
    assert release_sync_lease(s, "device-a") is True
    acquire_sync_lease(s, "device-b", ttl_seconds=60)
    assert release_sync_lease(s, "device-b") is True
    # expired lease can be taken over
    lock = str(tmp_path / "lease.db.sync.lock")
    with open(lock, "w", encoding="utf-8") as fh:
        json.dump({"owner": "stale", "expires_at": time.time() - 10}, fh)
    lease = acquire_sync_lease(s, "device-c", ttl_seconds=60)
    assert lease["owner"] == "device-c"
    # in-memory store lease
    m = Store(":memory:")
    acquire_sync_lease(m, "m1", ttl_seconds=60)
    with pytest.raises(SyncLeaseError):
        acquire_sync_lease(m, "m2", ttl_seconds=60)
    assert release_sync_lease(m, "m1") is True
    s.close()
    m.close()


def test_sync_corruption_and_cli_roundtrip(tmp_path):
    a, _, _ = _seed(tmp_path, "cli_a.db")
    b = Store(str(tmp_path / "cli_b.db"))
    import_policy_pack(b, str(FIXTURES / "policy_pack" / "core.yaml"))
    a.close()
    b.close()
    out = tmp_path / "bundle.json"
    runner = CliRunner()
    r = runner.invoke(cli, ["--db", str(tmp_path / "cli_a.db"), "sync", "export", "--out", str(out), "--owner", "cli-a", "--device-id", "A"], catch_exceptions=False)
    assert r.exit_code == 0 and "sync export:" in r.output and out.is_file()
    r2 = runner.invoke(cli, ["--db", str(tmp_path / "cli_b.db"), "sync", "import", "--in", str(out), "--owner", "cli-b", "--as-of", AS_OF, "--json"], catch_exceptions=False)
    assert r2.exit_code == 0, r2.output
    payload = json.loads(r2.output)
    assert payload["orders_created"] == 1 and payload["overrides_applied"] == 1
    r3 = runner.invoke(cli, ["--db", str(tmp_path / "cli_b.db"), "sync", "import", "--in", str(out), "--owner", "cli-b", "--as-of", AS_OF, "--json"], catch_exceptions=False)
    assert r3.exit_code == 0 and json.loads(r3.output)["events_applied"] == 0

    # corrupt/tampered bundle rejected
    bundle = read_sync_bundle(str(out))
    bundle["events"][0]["event_id"] = "sy_order_tampered"
    with pytest.raises(SyncError) as e:
        import_sync_bundle(b := Store(str(tmp_path / "cli_b.db")), bundle, as_of=AS_OF)
    assert "event id mismatch" in str(e.value)
    b.close()
    with pytest.raises(SyncError):
        import_sync_bundle(Store(":memory:"), {"schema": "wrong", "events": []})
    # lease prevents CLI concurrent use
    s = Store(str(tmp_path / "cli_b.db"))
    acquire_sync_lease(s, "holder", ttl_seconds=60)
    s.close()
    r4 = runner.invoke(cli, ["--db", str(tmp_path / "cli_b.db"), "sync", "import", "--in", str(out), "--owner", "other"], catch_exceptions=False)
    assert r4.exit_code != 0 and "sync lease held" in r4.output
