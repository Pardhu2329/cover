"""Serial/IMEI validation + lookup adapter tests (P4-07)."""
from __future__ import annotations

import json

from click.testing import CliRunner

from cover.cli import cli
from cover.orders import add_purchase_from_dict
from cover.serial_lookup import HttpLookupAdapter, lookup_serial, validate_serial, verify_line_item_serial
from cover.store import Store


def _valid_imei(base14: str = "49015420323751") -> str:
    from cover.serial_lookup import luhn_valid

    for d in "0123456789":
        cand = base14 + d
        if luhn_valid(cand):
            return cand
    raise AssertionError("no check digit found")


def test_validate_serial_luhn_and_formats():
    imei = _valid_imei()
    assert len(imei) == 15
    r = validate_serial(imei)
    assert r["status"] == "format_valid" and r["format"] == "imei" and r["checksum_valid"] is True
    bad = imei[:-1] + str((int(imei[-1]) + 1) % 10)
    r2 = validate_serial(bad)
    assert r2["status"] == "invalid" and r2["checksum_valid"] is False
    r3 = validate_serial("12345678901234")  # 14 digits
    assert r3["status"] == "invalid" and r3["format"] == "imei14"
    assert validate_serial("1234")["status"] == "invalid"
    r4 = validate_serial("SN-ABC-123")
    assert r4["status"] == "format_valid" and r4["format"] == "serial" and r4["checksum_valid"] is None
    assert validate_serial("")["status"] == "invalid"


def test_checksum_adapter_never_claims_ownership():
    imei = _valid_imei()
    r = lookup_serial(imei, provider="checksum")
    assert r["provider"] == "checksum" and r["status"] == "format_valid"
    assert r["model"] is None and "no manufacturer" in r["note"].lower()
    r_bad = lookup_serial("12345", provider="checksum")
    assert r_bad["status"] == "invalid"


def test_http_adapter_match_mismatch_not_found_and_errors():
    class Resp:
        def __init__(self, status=200, data=None):
            self.status_code = status
            self._data = data

        def json(self):
            return self._data

    calls = []

    def fake_post(url, payload, headers, timeout):
        calls.append({"url": url, "payload": payload, "headers": headers, "timeout": timeout})
        return Resp(200, {"found": True, "serial": payload["serial"], "model": "WH-1000XM5", "brand": "Sony"})

    adapter = HttpLookupAdapter("https://serial.example/lookup", "secret-token", post=fake_post)
    r = adapter.lookup("490154203237518", model="WH-1000XM5")
    assert r["status"] == "verified" and r["brand"] == "Sony" and r["model"] == "WH-1000XM5"
    assert calls[0]["headers"]["Authorization"] == "Bearer secret-token"
    r2 = adapter.lookup("490154203237518", model="Different Model")
    assert r2["status"] == "mismatch"
    # different serial returned
    r3 = HttpLookupAdapter("https://x", post=lambda u, p, h, t: Resp(200, {"found": True, "serial": "OTHER", "model": "M"})).lookup("490154203237518")
    assert r3["status"] == "mismatch"
    r4 = HttpLookupAdapter("https://x", post=lambda u, p, h, t: Resp(200, {"found": False})).lookup("SN-1")
    assert r4["status"] == "not_found"
    r5 = HttpLookupAdapter("https://x", post=lambda u, p, h, t: Resp(503)).lookup("SN-1")
    assert r5["status"] == "unavailable" and "HTTP 503" in r5["reason"]
    r6 = HttpLookupAdapter("https://x", post=lambda u, p, h, t: (_ for _ in ()).throw(ConnectionError("down"))).lookup("SN-1")
    assert r6["status"] == "unavailable" and "request failed" in r6["reason"]
    r7 = HttpLookupAdapter("", post=fake_post).lookup("SN-1")
    assert r7["status"] == "unavailable" and "not configured" in r7["reason"]


def test_verify_line_item_serial_audit_review_and_cli(tmp_path):
    s = Store(":memory:")
    out = add_purchase_from_dict(
        s,
        {
            "merchant": "amazon_in",
            "order_ref": "SER-1",
            "ordered_at": "2027-01-05",
            "items": [{"name": "Sony Headphones", "category": "audio_headphones", "model": "WH-1000XM5", "price": 100}],
        },
    )
    li = out["line_items"][0]
    res = verify_line_item_serial(s, li["id"], "SN-ABC-123", provider="checksum")
    assert res["line_item"]["serial"] == "SN-ABC-123"
    assert res["lookup"]["status"] == "format_valid" and res["lookup"]["model"] is None
    actions = [a["action"] for a in s.audit_list(entity_id=li["id"])]
    assert "line_item.serial.attached" in actions and "line_item.serial.lookup" in actions
    assert s.open_reviews("serial") == []
    # invalid serial creates a review item
    res2 = verify_line_item_serial(s, li["id"], "12345", provider="checksum")
    assert res2["lookup"]["status"] == "invalid" and res2["lookup"].get("review_item_id")
    assert len(s.open_reviews("serial")) == 1
    s.close()

    db = tmp_path / "serial.db"
    s = Store(str(db))
    out = add_purchase_from_dict(
        s,
        {
            "merchant": "amazon_in",
            "order_ref": "SER-CLI-1",
            "ordered_at": "2027-01-05",
            "items": [{"name": "Sony Headphones", "category": "audio_headphones", "price": 100}],
        },
    )
    li_id = out["line_items"][0]["id"]
    s.close()
    runner = CliRunner()
    r = runner.invoke(
        cli,
        ["--db", str(db), "product", "verify-serial", "--line-item", li_id, "--serial", "SN-ABC-123", "--json"],
        catch_exceptions=False,
    )
    assert r.exit_code == 0, r.output
    payload = json.loads(r.output)
    assert payload["serial"] == "SN-ABC-123" and payload["lookup"]["status"] == "format_valid"
    r2 = runner.invoke(
        cli,
        ["--db", str(db), "product", "verify-serial", "--line-item", li_id, "--serial", "12345"],
        catch_exceptions=False,
    )
    assert r2.exit_code == 0 and "status=invalid" in r2.output and "review:" in r2.output
