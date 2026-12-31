"""CLI end-to-end tests using Click's CliRunner."""
from __future__ import annotations

import json
import os
import re

import pymupdf
import pytest
from click.testing import CliRunner

from cover.cli import cli
from cover.entitlements import add_entitlement
from cover.ingestion.pipeline import ingest_pdf_bytes
from cover.policies import import_policy_pack
from cover.store import Store

from conftest import AS_OF, FIXTURES

PACK = FIXTURES / "policy_pack" / "core.yaml"
EMAILS = FIXTURES / "emails"
SNAPS = FIXTURES / "policy_snapshots"


@pytest.fixture
def runner():
    return CliRunner()


def invoke(runner, db, *args, **kwargs):
    return runner.invoke(cli, ["--db", str(db), *args], catch_exceptions=False, **kwargs)


HEADPHONE_PAYLOAD = {
    "merchant": "amazon_in",
    "order_ref": "CLI-HP-1",
    "ordered_at": "2026-12-12",
    "delivered_at": "2026-12-14",
    "items": [{"name": "Sony WH-1000XM5 Wireless Headphones", "category": "audio_headphones", "seller_type": "marketplace", "price": 24990, "sku": "B09XS7JWHH"}],
}


def test_init_ingest_deadlines_status(runner, tmp_path):
    db = tmp_path / "cli.db"
    r = invoke(runner, db, "init", "--pack", str(PACK))
    assert r.exit_code == 0 and "Imported 7 policy versions" in r.output
    r2 = invoke(runner, db, "init", "--pack", str(PACK))
    assert "Imported 0 policy versions" in r2.output  # idempotent

    r = invoke(runner, db, "ingest", str(EMAILS), "--as-of", AS_OF)
    assert r.exit_code == 0, r.output
    assert "amazon_invoice.eml" in r.output and "deadlines+2" in r.output
    assert "flipkart_order.eml" in r.output

    r = invoke(runner, db, "deadline", "list")
    assert r.exit_code == 0
    assert "2026-12-21" in r.output and "2026-12-29" in r.output and "amazon_in:audio_headphones@v1" in r.output
    assert "RESOLVED" in r.output

    r = invoke(runner, db, "status")
    info = json.loads(r.output)
    assert info["orders"] == 3 and info["line_items"] == 3 and info["current_deadlines"] == 6
    assert info["policy_versions"] == 7

    # ingest again JSON mode → no_changes
    r = invoke(runner, db, "ingest", str(EMAILS / "amazon_delivery.eml"), "--as-of", AS_OF, "--json")
    data = json.loads(r.output)
    assert data[0]["status"] == "no_changes"


def test_ingest_mailbox_cli(runner, tmp_path):
    import mailbox
    from email import message_from_bytes, policy as email_policy

    db = tmp_path / "cli.db"
    invoke(runner, db, "init", "--pack", str(PACK))
    mbox_path = tmp_path / "takeout.mbox"
    mb = mailbox.mbox(str(mbox_path))
    for name in ("amazon_order_confirmation.eml", "amazon_delivery.eml", "amazon_invoice.eml"):
        mb.add(message_from_bytes((EMAILS / name).read_bytes(), policy=email_policy.default))
    mb.flush()
    mb.close()
    r = invoke(runner, db, "ingest-mailbox", str(mbox_path), "--as-of", AS_OF)
    assert r.exit_code == 0, r.output
    assert "messages=3" in r.output and "line_items=1" in r.output
    # 2 provisional versions (estimated from order date) + 2 superseding versions (delivery arrived)
    assert "deadlines=4" in r.output and "documents=4" in r.output
    s = Store(str(db))
    assert s.scalar("SELECT COUNT(*) FROM orders") == 1
    assert s.scalar("SELECT COUNT(*) FROM current_deadlines") == 2
    assert s.scalar("SELECT COUNT(*) FROM deadline_versions") == 4
    s.close()
    r2 = invoke(runner, db, "ingest-mailbox", str(mbox_path), "--as-of", AS_OF)
    assert "deadlines=0" in r2.output and "line_items=0" in r2.output


def test_purchase_add_override_show_audit(runner, tmp_path):
    db = tmp_path / "cli.db"
    invoke(runner, db, "init", "--pack", str(PACK))
    payload_file = tmp_path / "purchase.json"
    payload_file.write_text(json.dumps(HEADPHONE_PAYLOAD), encoding="utf-8")
    r = invoke(runner, db, "purchase", "add", "--json", str(payload_file), "--as-of", "2026-12-15")
    assert r.exit_code == 0, r.output
    assert "2026-12-21" in r.output and "RESOLVED" in r.output
    li_id = re.search(r"line_item (li_\w+)", r.output).group(1)

    s = Store(str(db))
    old = s.current_deadline(li_id, "RETURN")
    s.close()

    r = invoke(runner, db, "deadline", "override", "--line-item", li_id, "--kind", "RETURN", "--due", "2026-12-24", "--reason", "merchant confirmed on call", "--evidence", "ref 42")
    assert r.exit_code == 0 and "overridden: RETURN -> 2026-12-24" in r.output
    new_id = re.search(r"id=(dl_\w+)", r.output).group(1)

    r = invoke(runner, db, "deadline", "show", new_id, "--json")
    data = json.loads(r.output)
    assert data["deadline"]["status"] == "USER_CONFIRMED" and data["deadline"]["due_date"] == "2026-12-24"
    assert data["deadline"]["supersedes_id"] == old["id"]
    assert len(data["versions"]) == 2
    assert data["versions"][0]["due_date"] == "2026-12-21" and data["versions"][0]["status"] == "RESOLVED"
    assert data["rule_trace"]["basis"] == "user_override"

    r = invoke(runner, db, "deadline", "show", old["id"])
    assert r.exit_code == 0 and "USER_CONFIRMED" in r.output and "2026-12-21" in r.output and "rule_trace" in r.output

    r = invoke(runner, db, "audit", "--entity", new_id)
    assert "deadline.overridden" in r.output

    r = invoke(runner, db, "purchase", "show", "CLI-HP-1")
    assert json.loads(r.output)["order"]["order_ref"] == "CLI-HP-1"

    r = invoke(runner, db, "purchase", "list")
    assert "CLI-HP-1" in r.output

    r = invoke(runner, db, "purchase", "attach-serial", li_id, "IMEI123456789012345")
    assert "serial attached" in r.output and "IMEI123456789012345" in r.output


def test_policy_check_events_review_cli(runner, tmp_path):
    db = tmp_path / "cli.db"
    invoke(runner, db, "init", "--pack", str(PACK))
    r = invoke(runner, db, "policy", "check", "amazon_in:audio_headphones@v2", "--new-source", str(SNAPS / "amazon_in_audio_headphones_v2_redesign.html"))
    assert r.exit_code == 0 and "classification: no_change" in r.output and "event: -" in r.output

    r = invoke(runner, db, "policy", "check", "amazon_in:audio_headphones@v2", "--new-source", str(SNAPS / "amazon_in_audio_headphones_v2_changed.html"))
    assert r.exit_code == 0 and "classification: material_change" in r.output
    assert "return_days: 10 -> 14" in r.output
    event_id = re.search(r"event: (pce_\w+)", r.output).group(1)

    r = invoke(runner, db, "policy", "events", "--pending")
    assert event_id in r.output and "pending" in r.output
    r = invoke(runner, db, "policy", "review", event_id, "--approve", "--reviewer", "ops")
    assert r.exit_code == 0 and "-> approved" in r.output and "amazon_in:audio_headphones@v3" in r.output
    # reviewing again fails cleanly
    r = invoke(runner, db, "policy", "review", event_id, "--approve")
    assert r.exit_code != 0

    r = invoke(runner, db, "policy", "show", "amazon_in:audio_headphones@v3")
    row = json.loads(r.output)
    assert row["return_days"] == 14 and row["effective_from"] == "2027-06-01" and row["supersedes_version_id"] == "amazon_in:audio_headphones@v2"

    r = invoke(runner, db, "policy", "list", "--merchant", "amazon_in")
    assert "amazon_in:audio_headphones@v3" in r.output

    r = invoke(runner, db, "policy", "check", "amazon_in:audio_headphones@v2", "--new-source", str(SNAPS / "garbage_page.html"))
    assert "classification: extraction_failure" in r.output and "no change event created" in r.output

    r = invoke(runner, db, "policy", "watch", "--watchlist", str(FIXTURES / "policy_pack" / "watchlist.example.yaml"), "--snapshot-dir", str(tmp_path / "snaps"))
    assert r.exit_code == 0, r.output
    assert "=> no_change" in r.output and "layout_changed=True" in r.output and "1 checks" in r.output


def test_policy_correct_cli_dry_run_and_apply(runner, tmp_path):
    db = tmp_path / "cli.db"
    invoke(runner, db, "init", "--pack", str(PACK))
    payload_file = tmp_path / "purchase.json"
    payload_file.write_text(json.dumps(HEADPHONE_PAYLOAD), encoding="utf-8")
    r = invoke(runner, db, "purchase", "add", "--json", str(payload_file), "--as-of", "2026-12-30")
    assert "2026-12-21" in r.output
    s = Store(str(db))
    li_id = s.scalar("SELECT id FROM line_items")
    ret_id = s.current_deadline(li_id, "RETURN")["id"]
    s.close()

    r = invoke(runner, db, "policy", "correct", "amazon_in:audio_headphones@v1", "--reason", "misread clause", "--return-days", "9", "--as-of", "2026-12-30")
    assert r.exit_code == 0, r.output
    assert "DRY RUN" in r.output and "2026-12-21" in r.output and "2026-12-23" in r.output and "counts=" in r.output
    s = Store(str(db))
    assert s.current_deadline(li_id, "RETURN")["due_date"] == "2026-12-21"
    assert s.scalar("SELECT COUNT(*) FROM policy_versions") == 7
    s.close()

    r = invoke(runner, db, "policy", "correct", "amazon_in:audio_headphones@v1", "--reason", "misread clause", "--return-days", "9", "--apply", "--as-of", "2026-12-30")
    assert r.exit_code == 0 and "APPLIED" in r.output and "correction_id=corr_" in r.output
    s = Store(str(db))
    cur = s.current_deadline(li_id, "RETURN")
    assert cur["due_date"] == "2026-12-23" and cur["basis"] == "correction" and cur["supersedes_id"] == ret_id
    assert s.get_deadline(ret_id)["due_date"] == "2026-12-21"
    assert s.scalar("SELECT COUNT(*) FROM policy_versions") == 8
    s.close()
    # apply with no fields → usage error
    r = invoke(runner, db, "policy", "correct", "amazon_in:audio_headphones@v1", "--reason", "x")
    assert r.exit_code != 0


def _laptop_db(tmp_path):
    db = tmp_path / "laptop.db"
    s = Store(str(db))
    import_policy_pack(s, str(PACK))
    invoice = tmp_path / "laptop_invoice.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    y = 64
    for ln in [
        "TAX INVOICE",
        "Amazon.in",
        "Order ID: 390-8888888-8888888",
        "Invoice No: IN-CLI-LAPTOP-1",
        "Order Date: 2026-06-01",
        "Delivered: 2026-06-01",
        "Sold by: Appario Retail (marketplace)",
        "1. Apple MacBook Air M2 Laptop (SKU: B0B3C2FQ2P)  Qty: 1  Price: Rs. 89,990.00",
        "Total: Rs. 89,990.00",
    ]:
        page.insert_text((46, y), ln, fontsize=10)
        y += 16
    doc.save(str(invoice))
    doc.close()
    res = ingest_pdf_bytes(s, invoice.read_bytes(), filename="laptop_invoice.pdf", stored_path=str(invoice), as_of="2026-06-05")
    li_id = res["line_items_created"][0]
    s.close()
    return db, li_id


def test_entitlement_and_claim_cli(runner, tmp_path):
    db, li_id = _laptop_db(tmp_path)
    for args in (
        ["entitlement", "add", "--line-item", li_id, "--kind", "manufacturer", "--provider", "Apple", "--term-months", "12", "--clause", "Apple Limited Warranty: 12 months for manufacturing defects."],
        ["entitlement", "add", "--line-item", li_id, "--kind", "extended", "--provider", "CarePlus", "--term-months", "24", "--clause", "CarePlus extended warranty: covers defects for 24 months."],
        ["entitlement", "add", "--line-item", li_id, "--kind", "adp", "--provider", "CarePlus", "--term-months", "12", "--clause", "Accidental Damage Protection: accidental/liquid only.", "--deductible-cents", "250000"],
        ["entitlement", "add", "--line-item", li_id, "--kind", "seller", "--provider", "Marketplace Seller", "--term-months", "6", "--clause", "Seller warranty: 6 months for defects."],
    ):
        r = invoke(runner, db, *args)
        assert r.exit_code == 0, r.output
    r = invoke(runner, db, "entitlement", "list", "--line-item", li_id)
    assert "manufacturer" in r.output and "adp" in r.output

    r = invoke(runner, db, "entitlement", "check", "--line-item", li_id, "--incident", "defect", "--month", "8")
    assert r.exit_code == 0, r.output
    assert "recommended claim order: ['manufacturer', 'extended']" in r.output
    assert "[ excluded] adp" in r.output and "[ excluded] seller" in r.output

    r = invoke(runner, db, "entitlement", "check", "--line-item", li_id, "--incident", "accidental", "--month", "5")
    assert "recommended claim order: ['adp']" in r.output

    claims_dir = tmp_path / "claims"
    r = invoke(runner, db, "claim", "create", "--line-item", li_id, "--incident", "defect", "--month", "8", "--description", "Motherboard defect", "--out", str(claims_dir))
    assert r.exit_code == 0, r.output
    assert "selected: manufacturer" in r.output and "recommended order: ['manufacturer', 'extended']" in r.output
    claim_id = re.search(r"claim (clm_\w+) created", r.output).group(1)
    assert "packet:" in r.output and "manifest:" in r.output

    r = invoke(runner, db, "claim", "list")
    assert claim_id in r.output and "draft" in r.output

    r = invoke(runner, db, "claim", "outcome", claim_id, "--outcome", "refused", "--reason", "denied as customer damage")
    assert r.exit_code == 0 and "-> refused" in r.output and "appeal draft:" in r.output

    # no eligible entitlement → clean CLI error
    r = invoke(runner, db, "claim", "create", "--line-item", li_id, "--incident", "theft", "--month", "2", "--out", str(claims_dir))
    assert r.exit_code != 0 and "No eligible entitlement" in r.output


def test_reminder_cli_schedule_run_sink(runner, tmp_path):
    db = tmp_path / "cli.db"
    invoke(runner, db, "init", "--pack", str(PACK))
    payload_file = tmp_path / "purchase.json"
    payload_file.write_text(json.dumps(HEADPHONE_PAYLOAD), encoding="utf-8")
    r = invoke(runner, db, "purchase", "add", "--json", str(payload_file), "--as-of", "2026-12-15")
    assert r.exit_code == 0
    r = invoke(runner, db, "reminder", "schedule", "--now", "2026-12-15T00:00:00")
    assert r.exit_code == 0 and "scheduled 6 reminders" in r.output
    ics_path = tmp_path / "deadlines.ics"
    r = invoke(runner, db, "reminder", "ics", "--out", str(ics_path))
    assert r.exit_code == 0 and "wrote 2 deadline events" in r.output
    ics_text = ics_path.read_text(encoding="utf-8")
    assert "BEGIN:VCALENDAR" in ics_text and ics_text.count("BEGIN:VEVENT") == 2 and "DTSTART;VALUE=DATE:20261221" in ics_text
    sink = tmp_path / "outbox.jsonl"
    r = invoke(runner, db, "reminder", "run", "--now", "2026-12-18T10:00:00", "--sink", str(sink))
    assert r.exit_code == 0 and "claims=1 sent=1 failed=0" in r.output
    assert len(sink.read_text(encoding="utf-8").strip().splitlines()) == 1
    rec = json.loads(sink.read_text(encoding="utf-8").strip())
    assert rec["subject"].startswith("[COVER] 3 days left") and "Sony WH-1000XM5" in rec["subject"]
    r = invoke(runner, db, "reminder", "run", "--now", "2026-12-18T10:05:00", "--sink", str(sink))
    assert "claims=0 sent=0" in r.output
    r = invoke(runner, db, "reminder", "list", "--state", "sent")
    assert "T-3" in r.output and "RETURN" in r.output
    r = invoke(runner, db, "reminder", "run", "--now", "2026-12-22T10:00:00", "--sink", str(sink))
    assert "sent=2" in r.output  # catch-up of T-1 and DUE


def test_reminder_cli_whatsapp_channel(runner, tmp_path, monkeypatch):
    import requests

    db = tmp_path / "cli.db"
    invoke(runner, db, "init", "--pack", str(PACK))
    payload_file = tmp_path / "purchase.json"
    payload_file.write_text(json.dumps(HEADPHONE_PAYLOAD), encoding="utf-8")
    assert invoke(runner, db, "purchase", "add", "--json", str(payload_file), "--as-of", "2026-12-15").exit_code == 0
    assert "scheduled 6 reminders" in invoke(runner, db, "reminder", "schedule", "--now", "2026-12-15T00:00:00").output
    calls = []

    class FakeResp:
        status_code = 200

        @staticmethod
        def json():
            return {"messages": [{"id": "wamid.77"}]}

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append((url, headers, json, timeout))
        return FakeResp()

    monkeypatch.setattr(requests, "post", fake_post)
    r = invoke(
        runner,
        db,
        "reminder",
        "run",
        "--now",
        "2026-12-18T10:00:00",
        "--whatsapp-token-env",
        "COVER_WA_TOKEN",
        "--whatsapp-phone-number-id",
        "123456",
        "--whatsapp-to",
        "919876543210",
        env={"COVER_WA_TOKEN": "EAAG-token"},
    )
    assert r.exit_code == 0, r.output
    assert "claims=1 sent=1 failed=0" in r.output and "sink=whatsapp:to 919876543210" in r.output
    assert calls and calls[0][0].endswith("/v20.0/123456/messages")
    assert calls[0][1]["Authorization"] == "Bearer EAAG-token"
    assert calls[0][2]["to"] == "919876543210" and "Sony WH-1000XM5" in calls[0][2]["text"]["body"]

    # WhatsApp cannot be combined with Telegram
    r2 = invoke(
        runner,
        db,
        "reminder",
        "run",
        "--now",
        "2026-12-20T10:00:00",
        "--telegram-token-env",
        "COVER_TG_TOKEN",
        "--telegram-chat-id",
        "555",
        "--whatsapp-token-env",
        "COVER_WA_TOKEN",
        "--whatsapp-phone-number-id",
        "123456",
        "--whatsapp-to",
        "919876543210",
        env={"COVER_TG_TOKEN": "123:XYZ", "COVER_WA_TOKEN": "EAAG-token"},
    )
    assert r2.exit_code != 0 and "choose one delivery channel" in r2.output


def test_reminder_cli_telegram_channel(runner, tmp_path, monkeypatch):
    import requests

    db = tmp_path / "cli.db"
    invoke(runner, db, "init", "--pack", str(PACK))
    payload_file = tmp_path / "purchase.json"
    payload_file.write_text(json.dumps(HEADPHONE_PAYLOAD), encoding="utf-8")
    r = invoke(runner, db, "purchase", "add", "--json", str(payload_file), "--as-of", "2026-12-15")
    assert r.exit_code == 0
    r = invoke(runner, db, "reminder", "schedule", "--now", "2026-12-15T00:00:00")
    assert "scheduled 6 reminders" in r.output

    calls = []

    class FakeResp:
        status_code = 200

        @staticmethod
        def json():
            return {"ok": True, "result": {"message_id": 77}}

    def fake_post(url, data=None, timeout=None):
        calls.append((url, data, timeout))
        return FakeResp()

    monkeypatch.setattr(requests, "post", fake_post)
    r = invoke(
        runner,
        db,
        "reminder",
        "run",
        "--now",
        "2026-12-18T10:00:00",
        "--telegram-token-env",
        "COVER_TG_TOKEN",
        "--telegram-chat-id",
        "555",
        env={"COVER_TG_TOKEN": "123:XYZ"},
    )
    assert r.exit_code == 0, r.output
    assert "claims=1 sent=1 failed=0" in r.output and "sink=telegram:chat 555" in r.output
    assert calls and calls[0][0].endswith("/bot123:XYZ/sendMessage") and calls[0][1]["chat_id"] == "555"
    assert "Sony WH-1000XM5" in calls[0][1]["text"]

    # missing token env → clean error and no HTTP call
    before = len(calls)
    r = invoke(
        runner,
        db,
        "reminder",
        "run",
        "--now",
        "2026-12-20T10:00:00",
        "--telegram-token-env",
        "COVER_TG_TOKEN",
        "--telegram-chat-id",
        "555",
        env={"COVER_TG_TOKEN": ""},
    )
    assert r.exit_code != 0 and "COVER_TG_TOKEN" in r.output and len(calls) == before
    # both channels at once → usage error
    r = invoke(
        runner,
        db,
        "reminder",
        "run",
        "--now",
        "2026-12-20T10:00:00",
        "--smtp-host",
        "smtp.example.test",
        "--telegram-token-env",
        "COVER_TG_TOKEN",
        "--telegram-chat-id",
        "555",
    )
    assert r.exit_code != 0 and "choose one delivery channel" in r.output


def test_eval_and_reviews_cli(runner, tmp_path):
    db = tmp_path / "cli.db"
    invoke(runner, db, "init", "--pack", str(PACK))
    out_dir = tmp_path / "reports"
    r = invoke(runner, db, "eval", "--corpus", str(FIXTURES / "eval_corpus"), "--out", str(out_dir), "--as-of", AS_OF)
    assert r.exit_code == 0, r.output
    assert "documents=8 auto_correct=4 manual_intervention=4 silent_wrong=0" in r.output
    assert "deadlines: total=9 auto_correct=8 flagged=1 silent_wrong=0" in r.output
    assert (out_dir / "eval_report.md").exists() and (out_dir / "eval_report.json").exists()
    assert "insufficient_sample" in (out_dir / "eval_report.md").read_text(encoding="utf-8")

    # review queue via CLI
    r = invoke(runner, db, "ingest", str(FIXTURES / "eval_corpus" / "docs" / "h04_myntra_fashion.eml"), "--as-of", AS_OF)
    assert r.exit_code == 0
    r = invoke(runner, db, "reviews")
    assert "category_unknown" in r.output
    rid = re.search(r"(rev_\w+)", r.output).group(1)
    r = invoke(runner, db, "resolve-review", rid, "--note", "checked")
    assert "resolved" in r.output
    r = invoke(runner, db, "reviews")
    assert "category_unknown" not in r.output or "no open review items" in r.output

    r = invoke(runner, db, "deadline", "list", "--all")
    assert "2027-01-03" in r.output  # myntra general return date computed and flagged status
    assert "NEEDS_CONFIRMATION" in r.output or "RESOLVED" in r.output


def test_catalog_and_product_correction_cli(runner, tmp_path):
    db = tmp_path / "cli.db"
    r = invoke(runner, db, "init", "--pack", str(PACK))
    assert r.exit_code == 0 and "Imported 5 catalogue entries" in r.output
    r = invoke(runner, db, "catalog", "list")
    assert "Sony WH-1000XM5 Wireless Headphones" in r.output and "audio_headphones" in r.output
    r = invoke(runner, db, "product", "normalize", "--name", "SONY wh1000xm5 headset", "--sku", "b09xs7jwhh")
    import json as _json

    norm = _json.loads(r.output)
    assert norm["match_method"] == "sku_exact" and norm["category"] == "audio_headphones" and norm["needs_review"] is False
    r = invoke(runner, db, "catalog", "add", "--name", "Acme Fridge 300L", "--category", "appliances", "--sku", "ACM-FR300", "--model", "FR300")
    assert "catalogue entry" in r.output
    r = invoke(runner, db, "catalog", "list")
    assert "Acme Fridge 300L" in r.output

    # ingest an unknown product → flagged; then correct it through the CLI
    from email.message import EmailMessage

    msg = EmailMessage()
    msg["From"] = "Amazon.in <order-update@amazon.in>"
    msg["To"] = "me@example.com"
    msg["Subject"] = "Order confirmed: 490-1111111-2222222"
    msg.set_content(
        "Order ID: 490-1111111-2222222\nOrder Date: 2026-12-12\nSold by: Appario Retail (marketplace)\n\n"
        "1. Mystery Gadget Deluxe (SKU: MYS-9)  Qty: 1  Price: Rs. 45,000.00\nTotal: Rs. 45,000.00\nDelivered on 2026-12-14\n"
    )
    eml = tmp_path / "mystery.eml"
    eml.write_bytes(msg.as_bytes())
    r = invoke(runner, db, "ingest", str(eml), "--as-of", AS_OF)
    assert r.exit_code == 0 and "needs_review" in r.output
    s = Store(str(db))
    li_id = s.scalar("SELECT id FROM line_items")
    old_ret = s.current_deadline(li_id, "RETURN")
    s.close()
    assert old_ret["status"] == "NEEDS_CONFIRMATION"

    r = invoke(runner, db, "product", "correct", "--line-item", li_id, "--category", "laptops", "--product-name", "Mystery Laptop", "--as-of", AS_OF)
    assert r.exit_code == 0, r.output
    assert "corrected line item" in r.output and "remembered correction pcor_" in r.output
    assert "2026-12-21 [RESOLVED] amazon_in:laptops@v1" in r.output
    s = Store(str(db))
    cur = s.current_deadline(li_id, "RETURN")
    assert cur["due_date"] == "2026-12-21" and cur["status"] == "RESOLVED" and cur["supersedes_id"] == old_ret["id"]
    assert s.get_deadline(old_ret["id"])["status"] == "NEEDS_CONFIRMATION"
    s.close()
    r = invoke(runner, db, "product", "corrections")
    assert "Mystery Laptop" in r.output and "laptops" in r.output


def test_demo_commands(runner, tmp_path):
    r = invoke(runner, None if False else tmp_path / "x.db", "demo", "kernel") if False else runner.invoke(cli, ["demo", "kernel"], catch_exceptions=False)
    assert r.exit_code == 0 and "ALL CHECKS PASSED" in r.output
    r = runner.invoke(cli, ["demo", "policy-change"], catch_exceptions=False)
    assert r.exit_code == 0 and "Policy change demo: ALL CHECKS PASSED" in r.output
    r = runner.invoke(cli, ["demo", "crash"], catch_exceptions=False)
    assert r.exit_code == 0 and "Crash demo: ALL CHECKS PASSED" in r.output
    out = tmp_path / "demo_out"
    r = runner.invoke(cli, ["demo", "claim", "--out", str(out)], catch_exceptions=False)
    assert r.exit_code == 0 and "Claim demo: COMPLETE" in r.output
    assert any(name.startswith("claim_clm_") and name.endswith(".pdf") for name in os.listdir(out / "claim"))
    r = runner.invoke(cli, ["demo", "plan", "--out", str(out)], catch_exceptions=False)
    assert r.exit_code == 0 and "Plan-doc demo: COMPLETE" in r.output and "recommended=['extended']" in r.output
    assert (out / "plan_doc" / "careplus_extended_warranty.pdf").exists()
