"""Reminder outbox, catch-up, idempotency and crash fault-injection tests (Q14)."""
from __future__ import annotations

from datetime import datetime

from cover.deadlines import compute_deadlines_for_order
from cover.orders import add_purchase_from_dict
from cover.reminders import (
    RecordingSink,
    SimulatedCrash,
    build_reminder_payload,
    list_reminders,
    process_due,
    run_fault_injection_demo,
    schedule_reminders,
)
from cover.store import Store
import pytest

from conftest import AS_OF

HEADPHONES = {
    "name": "Sony WH-1000XM5 Wireless Headphones",
    "category": "audio_headphones",
    "seller_type": "marketplace",
    "price": 24990,
    "sku": "B09XS7JWHH",
}


def setup_order(store, items=None, ref="REM-1", ordered="2026-12-12", delivered="2026-12-14"):
    out = add_purchase_from_dict(
        store,
        {"merchant": "amazon_in", "order_ref": ref, "ordered_at": ordered, "delivered_at": delivered, "items": items or [HEADPHONES]},
    )
    compute_deadlines_for_order(store, out["order"]["id"], as_of="2026-12-15")
    return out["order"], out["line_items"]


def test_schedule_offsets_and_idempotency(store):
    setup_order(store)
    created = schedule_reminders(store, now="2026-12-15T00:00:00")
    assert len(created) == 6  # RETURN: 3 + WARRANTY: 3
    rows = list_reminders(store)
    by_kind_type = {(r["kind"], r["reminder_type"]): r for r in rows}
    assert by_kind_type[("RETURN", "T-3")]["due_at"] == "2026-12-18T09:00:00"
    assert by_kind_type[("RETURN", "T-1")]["due_at"] == "2026-12-20T09:00:00"
    assert by_kind_type[("RETURN", "DUE")]["due_at"] == "2026-12-21T09:00:00"
    assert by_kind_type[("WARRANTY", "T-3")]["due_at"] == "2027-12-11T09:00:00"
    assert by_kind_type[("WARRANTY", "DUE")]["due_at"] == "2027-12-14T09:00:00"
    for r in rows:
        assert r["state"] == "pending" and r["attempts"] == 0
        assert r["idempotency_key"] == f"{r['deadline_version_id']}:{r['reminder_type']}:email"
    # rescheduling is a no-op
    assert schedule_reminders(store, now="2026-12-15T00:00:00") == []
    assert len(list_reminders(store)) == 6


def test_schedule_skips_past_slots(store):
    setup_order(store)
    created = schedule_reminders(store, now="2026-12-20T10:00:00")
    ret = sorted(r["reminder_type"] for r in created if r["kind"] == "RETURN")
    assert ret == ["DUE"]  # T-3 and T-1 slots already passed
    war = sorted(r["reminder_type"] for r in created if r["kind"] == "WARRANTY")
    assert war == ["DUE", "T-1", "T-3"]
    assert len(created) == 4


def test_worker_sends_each_due_reminder_once(store):
    setup_order(store)
    schedule_reminders(store, now="2026-12-15T00:00:00")
    sink = RecordingSink()

    r1 = process_due(store, sink, now="2026-12-18T10:00:00")
    assert len(r1["sent"]) == 1 and r1["sent"][0]["reminder_type"] == "T-3"
    assert sink.sends[0]["subject"].startswith("[COVER] 3 days left")
    assert "Sony WH-1000XM5" in sink.sends[0]["subject"]
    # repeated run at same time is a no-op
    r2 = process_due(store, sink, now="2026-12-18T11:00:00")
    assert r2["sent"] == [] and len(sink.sends) == 1

    r3 = process_due(store, sink, now="2026-12-20T09:30:00")
    assert [s["reminder_type"] for s in r3["sent"]] == ["T-1"]
    r4 = process_due(store, sink, now="2026-12-21T08:00:00")
    assert r4["sent"] == []  # 09:00 not reached yet today for DUE
    r5 = process_due(store, sink, now="2026-12-21T10:00:00")
    assert [s["reminder_type"] for s in r5["sent"]] == ["DUE"]
    assert len(sink.sends) == 3 and sink.duplicate_keys() == {}
    assert all(s["idempotency_key"] for s in sink.sends)

    # warranty reminders remain pending far in the future
    pending = list_reminders(store, state="pending")
    assert len(pending) == 3 and all(p["kind"] == "WARRANTY" for p in pending)
    assert store.scalar("SELECT COUNT(*) FROM reminder_sends") == 3
    sent_kinds = [r["kind"] for r in list_reminders(store, state="sent")]
    assert sent_kinds.count("RETURN") == 3 and "WARRANTY" not in sent_kinds


def test_catch_up_sends_missed_reminders_after_machine_off(store):
    setup_order(store)
    schedule_reminders(store, now="2026-12-15T00:00:00")
    sink = RecordingSink()
    # Machine was off from 12-17 until 12-22: all three RETURN reminders are overdue.
    res = process_due(store, sink, now="2026-12-22T10:00:00")
    assert len(res["sent"]) == 3
    assert {s["reminder_type"] for s in res["sent"]} == {"T-3", "T-1", "DUE"}
    assert len(sink.sends) == 3 and sink.duplicate_keys() == {}
    assert all(r["state"] == "sent" for r in list_reminders(store) if r["kind"] == "RETURN")
    audit_actions = [a for a in store.audit_list() if a["action"] == "reminder.sent"]
    assert len(audit_actions) == 3
    assert all('"catch_up":true' in (a["details"] or "") for a in audit_actions)
    # subsequent runs do nothing
    assert process_due(store, sink, now="2026-12-23T10:00:00")["sent"] == []


def test_randomized_crash_injection_only_duplicates_in_documented_window(store):
    """Randomised crash points (seeded): lost must always be 0; duplicates allowed only for
    a crash after provider send before local commit with a non-idempotent sender."""
    import random
    from datetime import timedelta

    from cover.reminders import iso_dt, norm_dt

    base_now = norm_dt("2026-12-21T10:00:00")
    lease = 300
    stages = ["before_claim", "after_claim", "after_send", "after_commit", "mid_batch"]
    rng = random.Random(20261230)
    scenarios = []
    for _ in range(12):
        stage = rng.choice(stages)
        occurrence = rng.choice([1, 2, 3])
        dedupe = rng.choice([False, True])
        scenarios.append((stage, occurrence, dedupe))
    for idx, (stage, occurrence, dedupe) in enumerate(scenarios):
        s = Store(":memory:")
        try:
            from conftest import PACK
            from cover.policies import import_policy_pack

            import_policy_pack(s, str(PACK))
            setup_order(s, ref=f"RAND-{idx}")
            schedule_reminders(s, now="2026-12-15T00:00:00")
            sink = RecordingSink(dedupe=dedupe)
            counts = {"before_claim": 0, "after_claim": 0, "after_send": 0, "after_commit": 0, "mid_batch": 0}
            fired = {"done": False}

            def hook(st, payload):
                if fired["done"]:
                    return
                if st == "after_commit":
                    counts["after_commit"] += 1
                    if stage == "after_commit" and counts["after_commit"] == occurrence:
                        fired["done"] = True
                        raise SimulatedCrash("random after_commit")
                elif st == "before_claim":
                    # 'mid_batch' crashes before a later claim, i.e. after >=1 send/commit
                    if stage == "mid_batch" and sink.sends:
                        counts["mid_batch"] += 1
                        if counts["mid_batch"] == occurrence:
                            fired["done"] = True
                            raise SimulatedCrash("random mid_batch")
                    if stage == "before_claim":
                        counts["before_claim"] += 1
                        if counts["before_claim"] == occurrence:
                            fired["done"] = True
                            raise SimulatedCrash("random before_claim")
                elif st == "after_claim_before_send" and stage == "after_claim":
                    counts["after_claim"] += 1
                    if counts["after_claim"] == occurrence:
                        fired["done"] = True
                        raise SimulatedCrash("random after_claim")
                elif st == "after_send_before_commit" and stage == "after_send":
                    counts["after_send"] += 1
                    if counts["after_send"] == occurrence:
                        fired["done"] = True
                        raise SimulatedCrash("random after_send")

            crashed = False
            try:
                process_due(s, sink, now=base_now, crash_hook=hook, lease_seconds=lease)
            except SimulatedCrash:
                crashed = True
            assert crashed, (stage, occurrence)
            restart = base_now + timedelta(seconds=lease + 5)
            process_due(s, sink, now=restart, worker_id="restart-1", lease_seconds=lease)
            process_due(s, sink, now=restart + timedelta(seconds=10), worker_id="restart-2", lease_seconds=lease)

            due_rows = [r for r in s.all("SELECT * FROM reminders") if r["due_at"] <= iso_dt(restart)]
            expected_keys = {r["idempotency_key"] for r in due_rows}
            assert len(expected_keys) == 3
            sent_keys = {x["idempotency_key"] for x in sink.sends}
            assert expected_keys <= sent_keys, f"lost reminders in scenario {(stage, occurrence, dedupe)}"
            assert all(r["state"] == "sent" for r in due_rows)
            dups = sink.duplicate_keys()
            if stage == "after_send" and not dedupe:
                # the retry may hit the same idempotency key once more; at most one duplicate key, count 2
                assert len(dups) <= 1 and all(v == 2 for v in dups.values()), (stage, occurrence, dedupe, dups)
            else:
                assert dups == {}, (stage, occurrence, dedupe, dups)
            assert s.scalar("SELECT COUNT(*) FROM reminder_sends") == 3
        finally:
            s.close()


def test_two_workers_racing_claim_each_reminder_exactly_once(tmp_path):
    """P3-13: two separate worker processes (connections) racing on the same DB must not double-send."""
    import threading

    from conftest import PACK
    from cover.policies import import_policy_pack

    db = tmp_path / "race.db"
    s = Store(str(db))
    import_policy_pack(s, str(PACK))
    setup_order(s, ref="RACE-1")
    created = schedule_reminders(s, now="2026-12-15T00:00:00")
    assert len(created) == 6  # 3 RETURN + 3 WARRANTY; only the 3 RETURN reminders are due at 2026-12-21T10
    s.close()

    sinks = [RecordingSink(), RecordingSink()]
    barrier = threading.Barrier(2)
    errors: list[BaseException] = []

    def work(i: int) -> None:
        st = Store(str(db))
        try:
            barrier.wait(timeout=5)
            process_due(st, sinks[i], now="2026-12-21T10:00:00", worker_id=f"worker-{i}", lease_seconds=300)
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)
        finally:
            st.close()

    threads = [threading.Thread(target=work, args=(i,)) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=20)
    assert not errors, errors
    all_sends = sinks[0].sends + sinks[1].sends
    keys = [x["idempotency_key"] for x in all_sends]
    assert len(keys) == 3 and len(set(keys)) == 3, keys  # each due reminder sent exactly once in total
    assert sinks[0].duplicate_keys() == {} and sinks[1].duplicate_keys() == {}
    s2 = Store(str(db))
    try:
        due_rows = [r for r in s2.all("SELECT * FROM reminders WHERE due_at <= '2026-12-21T10:00:00'")]
        assert len(due_rows) == 3 and all(r["state"] == "sent" for r in due_rows)
        assert s2.scalar("SELECT COUNT(*) FROM reminder_sends") == 3
        future = [r for r in s2.all("SELECT * FROM reminders WHERE due_at > '2026-12-21T10:00:00'")]
        assert len(future) == 3 and all(r["state"] == "pending" for r in future)
    finally:
        s2.close()


def test_active_lease_is_not_claimed_until_expiry(store):
    setup_order(store)
    schedule_reminders(store, now="2026-12-15T00:00:00")
    sink = RecordingSink()
    hook_calls = {"n": 0}

    def hook(stage, payload):
        if stage == "after_claim_before_send" and hook_calls["n"] == 0:
            hook_calls["n"] += 1
            raise SimulatedCrash("claim then crash")

    try:
        process_due(store, sink, now="2026-12-18T10:00:00", crash_hook=hook, lease_seconds=300)
        assert False, "expected simulated crash"
    except SimulatedCrash:
        pass
    assert sink.sends == []
    claimed = [r for r in list_reminders(store) if r["state"] == "sending"]
    assert len(claimed) == 1 and claimed[0]["attempts"] == 1 and claimed[0]["lease_until"] == "2026-12-18T10:05:00"
    # While lease is active the reminder is not claimed again.
    res = process_due(store, sink, now="2026-12-18T10:02:00", worker_id="worker-2")
    assert res["sent"] == [] and sink.sends == []
    # After lease expiry, worker-2 takes over and sends once.
    res = process_due(store, sink, now="2026-12-18T10:06:00", worker_id="worker-2")
    assert len(res["sent"]) == 1 and res["sent"][0]["attempts"] == 2
    assert len(sink.sends) == 1
    row = store.one("SELECT state, attempts FROM reminders WHERE id=?", (claimed[0]["id"],))
    assert row["state"] == "sent" and row["attempts"] == 2


def test_crash_matrix_all_stages(store):
    rows = run_fault_injection_demo()
    by_stage = {r["stage"]: r for r in rows}
    assert list(by_stage) == ["a_before_claim", "b_after_claim", "c_after_send", "d_after_commit", "e_mid_batch"]
    for stage, r in by_stage.items():
        assert r["crashed"] is True, stage
        assert r["expected_due"] == 3, stage
        assert r["lost"] == [], stage  # lost reminders must be zero at every stage
        assert r["all_sent"] is True, stage
        assert r["send_log_rows"] == 3, stage
        assert r["scheduled_total"] == 6, stage
    # No duplicates except the documented post-send/pre-commit window (stage c).
    assert by_stage["a_before_claim"]["sends"] == 3 and by_stage["a_before_claim"]["duplicate_keys"] == {}
    assert by_stage["b_after_claim"]["sends"] == 3 and by_stage["b_after_claim"]["duplicate_keys"] == {}
    assert by_stage["d_after_commit"]["sends"] == 3 and by_stage["d_after_commit"]["duplicate_keys"] == {}
    assert by_stage["e_mid_batch"]["sends"] == 3 and by_stage["e_mid_batch"]["duplicate_keys"] == {}
    stage_c = by_stage["c_after_send"]
    assert stage_c["sends"] == 4  # one retry re-called the sender with the same idempotency key
    assert len(stage_c["duplicate_keys"]) == 1
    assert list(stage_c["duplicate_keys"].values()) == [2]
    assert 2 in stage_c["attempts"]


def test_stage_c_with_provider_idempotency_produces_no_duplicate_send(store):
    setup_order(store)
    schedule_reminders(store, now="2026-12-15T00:00:00")
    sink = RecordingSink(dedupe=True)
    crashed = {"done": False}

    def hook(stage, payload):
        if stage == "after_send_before_commit" and not crashed["done"]:
            crashed["done"] = True
            raise SimulatedCrash("crash after send before commit")

    try:
        process_due(store, sink, now="2026-12-18T10:00:00", crash_hook=hook, lease_seconds=300)
    except SimulatedCrash:
        pass
    assert len(sink.sends) == 1
    res = process_due(store, sink, now="2026-12-18T10:06:00", worker_id="worker-2", lease_seconds=300)
    assert len(res["sent"]) == 1  # retry completed
    assert len(sink.sends) == 1  # provider idempotency key prevented a second send
    assert sink.duplicate_keys() == {}
    key = sink.sends[0]["idempotency_key"]
    assert store.scalar("SELECT COUNT(*) FROM reminders WHERE idempotency_key=? AND state='sent'", (key,)) == 1


def test_sender_failure_returns_to_pending_and_retries(store):
    setup_order(store)
    schedule_reminders(store, now="2026-12-15T00:00:00")

    def broken_sender(payload):
        raise RuntimeError("smtp unavailable")

    res = process_due(store, broken_sender, now="2026-12-18T10:00:00")
    assert len(res["failed"]) == 1 and res["sent"] == []
    row = [r for r in list_reminders(store) if r["reminder_type"] == "T-3" and r["kind"] == "RETURN"][0]
    assert row["state"] == "pending" and row["attempts"] == 1 and "smtp unavailable" in (row["last_error"] or "")
    # retry succeeds later
    sink = RecordingSink()
    res2 = process_due(store, sink, now="2026-12-18T10:05:00")
    assert len(res2["sent"]) == 1 and len(sink.sends) == 1
    assert store.one("SELECT state, attempts, last_error FROM reminders WHERE id=?", (row["id"],))["state"] == "sent"


def test_flagged_deadline_reminder_carries_verification_warning(store):
    out = add_purchase_from_dict(
        store,
        {
            "merchant": "amazon_in",
            "order_ref": "FLAG-1",
            "ordered_at": "2026-12-12",
            "delivered_at": "2026-12-14",
            "items": [{"name": "Mystery Gadget", "category": None, "seller_type": "marketplace", "price": 1200}],
        },
    )
    compute_deadlines_for_order(store, out["order"]["id"], as_of="2026-12-15")
    created = schedule_reminders(store, now="2026-12-15T00:00:00")
    assert created
    payload = build_reminder_payload(store, created[0])
    assert "verify with the merchant" in payload["body"]
    assert "flagged" in payload["body"] or "NEEDS_CONFIRMATION" in payload["body"]


def test_build_ics_export_contains_deadlines_and_alarms(store):
    from cover.reminders import _ics_fold, build_ics

    setup_order(store)
    ics = build_ics(store)
    assert ics.startswith("BEGIN:VCALENDAR\r\n") and ics.endswith("END:VCALENDAR\r\n")
    assert ics.count("BEGIN:VEVENT") == 2  # RETURN + WARRANTY current deadlines
    assert "DTSTART;VALUE=DATE:20261221" in ics and "DTSTART;VALUE=DATE:20271214" in ics
    assert "COVER: RETURN deadline - Sony WH-1000XM5" in ics
    assert "X-COVER-POLICY:amazon_in:audio_headphones@v1" in ics
    assert "X-COVER-STATUS:RESOLVED" in ics
    assert ics.count("TRIGGER:-P3D") == 2 and ics.count("TRIGGER:-P1D") == 2
    assert ics.count("BEGIN:VALARM") == 4 and ics.count("END:VEVENT") == 2
    # RFC 5545 folding: every physical line <= 75 octets; unfolding restores the content
    for line in ics.split("\r\n"):
        assert len(line.encode("utf-8")) <= 75
    folded = _ics_fold("DESCRIPTION:" + "x" * 200)
    parts = folded.split("\r\n")
    assert len(parts) > 1 and all(p.startswith(" ") for p in parts[1:])
    assert parts[0] + "".join(p[1:] for p in parts[1:]) == "DESCRIPTION:" + "x" * 200
    # unresolved deadlines (no due date) produce no event
    s2 = Store(":memory:")
    from cover.deadlines import compute_deadlines_for_order
    from cover.orders import add_purchase_from_dict

    out = add_purchase_from_dict(s2, {"merchant": "acme", "order_ref": "NO-POL", "ordered_at": "2026-12-12", "items": [{"name": "Thing", "category": "toys", "price": 10}]})
    compute_deadlines_for_order(s2, out["order"]["id"], as_of=AS_OF)
    assert "BEGIN:VEVENT" not in build_ics(s2)
    s2.close()


def test_smtp_sender_adapter_deterministic_message_id(store):
    from cover.reminders import SmtpSender

    setup_order(store)
    created = schedule_reminders(store, now="2026-12-15T00:00:00")
    payload = build_reminder_payload(store, created[0])

    class FakeSMTP:
        instances = []

        def __init__(self, host, port, timeout=None):
            self.host, self.port, self.timeout = host, port, timeout
            self.started_tls = False
            self.login_creds = None
            self.sent = []
            self.quit_called = False
            FakeSMTP.instances.append(self)

        def starttls(self):
            self.started_tls = True

        def login(self, user, password):
            self.login_creds = (user, password)

        def send_message(self, msg):
            self.sent.append(msg)

        def quit(self):
            self.quit_called = True

    factory = lambda host, port, timeout=None: FakeSMTP(host, port, timeout)  # noqa: E731
    sender = SmtpSender("smtp.example.test", 587, username="user", password="secret", sender="cover@example.test", recipients=["me@example.test"], smtp_factory=factory)
    mid1 = sender(payload)
    mid2 = sender(payload)
    assert mid1 == mid2 == sender.message_id_for(payload["idempotency_key"])
    assert mid1.startswith("<") and mid1.endswith(">")
    assert len(FakeSMTP.instances) == 2
    for inst in FakeSMTP.instances:
        assert inst.host == "smtp.example.test" and inst.port == 587 and inst.timeout == 15
        assert inst.started_tls is True and inst.login_creds == ("user", "secret") and inst.quit_called is True
        msg = inst.sent[0]
        assert msg["Message-ID"] == mid1
        assert msg["Idempotency-Key"] == payload["idempotency_key"]
        assert msg["To"] == "me@example.test" and msg["From"] == "cover@example.test"
        assert "Sony WH-1000XM5" in msg["Subject"]
        assert "COVER reminder" in msg.get_content()


def test_telegram_sender_payload_and_error_handling(store):
    from cover.reminders import TelegramSender

    setup_order(store)
    created = schedule_reminders(store, now="2026-12-15T00:00:00")
    payload = build_reminder_payload(store, created[0])
    calls = []

    class FakeResp:
        def __init__(self, status=200, data=None):
            self.status_code = status
            self._data = data if data is not None else {"ok": True, "result": {"message_id": 42}}

        def json(self):
            return self._data

    def fake_post(url, data=None, timeout=None):
        calls.append({"url": url, "data": data, "timeout": timeout})
        return FakeResp()

    sender = TelegramSender("123:ABC", "9999", post=fake_post)
    mid = sender(payload)
    assert mid == "telegram:9999:42"
    assert calls[0]["url"] == "https://api.telegram.org/bot123:ABC/sendMessage"
    assert calls[0]["timeout"] == 15
    assert calls[0]["data"]["chat_id"] == "9999" and calls[0]["data"]["disable_web_page_preview"] is True
    assert payload["subject"] in calls[0]["data"]["text"]
    assert payload["idempotency_key"] in calls[0]["data"]["text"]
    assert "Sony WH-1000XM5" in calls[0]["data"]["text"]

    with pytest.raises(RuntimeError) as e1:
        TelegramSender("secret-token", "c", post=lambda *a, **k: FakeResp(500)).__call__(payload)
    assert "HTTP 500" in str(e1.value) and "secret-token" not in str(e1.value)
    with pytest.raises(RuntimeError) as e2:
        TelegramSender("t", "c", post=lambda *a, **k: FakeResp(200, {"ok": False, "description": "bad chat"})).__call__(payload)
    assert "rejected" in str(e2.value)
    with pytest.raises(RuntimeError) as e3:
        TelegramSender("t", "c", post=lambda *a, **k: (_ for _ in ()).throw(ConnectionError("offline"))).__call__(payload)
    assert "telegram request failed" in str(e3.value)
    with pytest.raises(ValueError):
        TelegramSender("", "c")
    with pytest.raises(ValueError):
        TelegramSender("t", "   ")


def test_whatsapp_sender_payload_and_error_handling(store):
    from cover.reminders import WhatsAppSender

    setup_order(store)
    created = schedule_reminders(store, now="2026-12-15T00:00:00")
    payload = build_reminder_payload(store, created[0])
    calls = []

    class FakeResp:
        def __init__(self, status=200, data=None):
            self.status_code = status
            self._data = data if data is not None else {
                "messaging_product": "whatsapp",
                "messages": [{"id": "wamid.ABC123"}],
            }

        def json(self):
            return self._data

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append({"url": url, "headers": headers, "json": json, "timeout": timeout})
        return FakeResp()

    sender = WhatsAppSender("EAAG-secret-token", "1234567890", "919876543210", post=fake_post)
    mid = sender(payload)
    assert mid == "whatsapp:919876543210:wamid.ABC123"
    assert calls[0]["url"] == "https://graph.facebook.com/v20.0/1234567890/messages"
    assert calls[0]["headers"]["Authorization"] == "Bearer EAAG-secret-token"
    assert calls[0]["headers"]["Content-Type"] == "application/json"
    assert calls[0]["timeout"] == 15
    body = calls[0]["json"]
    assert body["messaging_product"] == "whatsapp" and body["to"] == "919876543210" and body["type"] == "text"
    assert payload["subject"] in body["text"]["body"] and payload["idempotency_key"] in body["text"]["body"]
    assert "Sony WH-1000XM5" in body["text"]["body"]

    # long text is clamped
    sender({**payload, "body": "x" * 5000})
    assert len(calls[-1]["json"]["text"]["body"]) <= 4096

    with pytest.raises(RuntimeError) as e2:
        WhatsAppSender("secret-token", "p", "a", post=lambda *a, **k: FakeResp(500))(payload)
    assert "HTTP 500" in str(e2.value) and "secret-token" not in str(e2.value)
    with pytest.raises(RuntimeError) as e3:
        WhatsAppSender("t", "p", "a", post=lambda *a, **k: FakeResp(200, {"error": "bad"}))(payload)
    assert "rejected" in str(e3.value)
    with pytest.raises(RuntimeError) as e4:
        WhatsAppSender("t", "p", "a", post=lambda *a, **k: (_ for _ in ()).throw(ConnectionError("offline")))(payload)
    assert "whatsapp request failed" in str(e4.value)
    with pytest.raises(ValueError):
        WhatsAppSender("", "p", "a")
    with pytest.raises(ValueError):
        WhatsAppSender("t", " ", "a")
    with pytest.raises(ValueError):
        WhatsAppSender("t", "p", " ")


def test_unresolved_deadlines_are_not_scheduled(store):
    out = add_purchase_from_dict(
        store,
        {
            "merchant": "acme",
            "order_ref": "NO-POLICY",
            "ordered_at": "2026-12-12",
            "delivered_at": "2026-12-14",
            "items": [{"name": "Thing", "category": "toys", "seller_type": "marketplace", "price": 100}],
        },
    )
    compute_deadlines_for_order(store, out["order"]["id"], as_of=AS_OF)
    assert schedule_reminders(store, now="2026-12-15T00:00:00") == []
    assert list_reminders(store) == []
