"""Durable reminder outbox + idempotent worker.

Guarantees (docs/DESIGN_QA.md Round 1 Q18/Q19, Round 2 Q14):
  * reminders are durable SQLite rows scheduled at T-3, T-1 and DUE (09:00);
  * claiming is an atomic CAS state transition pending→sending with a lease, so
    a restarted worker never double-claims a pending reminder;
  * catch-up: anything due while the machine was off is picked up on next run;
  * crash semantics (documented honestly):
      - crash before claim / after claim before send: restart sends once;
      - crash after send before commit: at-least-once window → a retry may call the
        sender again with the SAME idempotency_key; channels supporting provider
        idempotency dedupe it, plain SMTP can produce one labelled duplicate;
      - crash after sent commit: never re-sent.
    A fault-injection suite (cover.demo / tests) asserts lost=0 at every stage.
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import date, datetime, time, timedelta
from typing import Any, Callable

from .store import Store
from .util import harden_private_file, new_id, utcnow

REMINDER_OFFSETS: dict[str, int] = {"T-3": 3, "T-1": 1, "DUE": 0}
DEFAULT_REMINDER_CHANNEL = "email"
DEFAULT_LEASE_SECONDS = 300


class SimulatedCrash(Exception):
    """Raised by fault-injection hooks to simulate process death at a stage."""


# ---------------------------------------------------------------------------
# Time helpers (naive local ISO strings, lexicographically sortable)
# ---------------------------------------------------------------------------
def norm_dt(value: Any) -> datetime:
    if value is None:
        return datetime.now().replace(microsecond=0)
    if isinstance(value, datetime):
        return value.replace(tzinfo=None, microsecond=0)
    if isinstance(value, date):
        return datetime.combine(value, time(0, 0, 0))
    s = str(value).strip()
    if len(s) == 10:
        return datetime.fromisoformat(s + "T00:00:00")
    dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    if dt.tzinfo is not None:
        dt = dt.replace(tzinfo=None)
    return dt.replace(microsecond=0)


def iso_dt(dt: datetime) -> str:
    return dt.replace(microsecond=0).isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# Scheduling
# ---------------------------------------------------------------------------
def _deadline_reminder_rows(store: Store, deadline_version_ids: list[str] | None = None) -> list[dict[str, Any]]:
    if deadline_version_ids:
        rows = []
        for did in deadline_version_ids:
            r = store.one("SELECT * FROM current_deadlines WHERE id=?", (did,))
            if r:
                rows.append(r)
        return rows
    return store.current_deadlines()


def schedule_reminders(
    store: Store,
    *,
    now: Any = None,
    channel: str = DEFAULT_REMINDER_CHANNEL,
    include_past: bool = False,
    deadline_version_ids: list[str] | None = None,
    actor: str = "scheduler",
) -> list[dict[str, Any]]:
    """Schedule T-3/T-1/DUE reminders for current deadlines with a due date.

    Idempotent on (deadline_version_id, reminder_type, channel). By default past
    slots (relative to ``now``) are skipped so enabling COVER on old orders does
    not spam historical reminders; catch-up of already-scheduled future slots is
    handled by the worker.
    """
    now_dt = norm_dt(now)
    created: list[dict[str, Any]] = []
    for d in _deadline_reminder_rows(store, deadline_version_ids):
        if not d.get("due_date") or d.get("status") == "UNRESOLVED":
            continue
        due = date.fromisoformat(str(d["due_date"])[:10])
        for rtype, days_before in REMINDER_OFFSETS.items():
            at = datetime.combine(due - timedelta(days=days_before), time(9, 0, 0))
            if not include_past and at <= now_dt:
                continue
            key = f"{d['id']}:{rtype}:{channel}"
            if store.one("SELECT id FROM reminders WHERE idempotency_key=?", (key,)):
                continue
            rid = new_id("rem")
            store.execute(
                "INSERT INTO reminders(id, deadline_version_id, line_item_id, kind, reminder_type, channel, due_at, state, attempts, idempotency_key, created_at) "
                "VALUES (?,?,?,?,?,?,?, 'pending', 0, ?, ?)",
                (rid, d["id"], d["line_item_id"], d["kind"], rtype, channel, iso_dt(at), key, utcnow()),
            )
            store.audit(actor, "reminder.scheduled", "reminder", rid, {"deadline_version_id": d["id"], "reminder_type": rtype, "due_at": iso_dt(at), "channel": channel})
            row = store.one("SELECT * FROM reminders WHERE id=?", (rid,))
            if row:
                created.append(row)
    return created


def list_reminders(store: Store, state: str | None = None) -> list[dict[str, Any]]:
    sql = (
        "SELECT r.*, li.raw_name, o.merchant, o.order_ref "
        "FROM reminders r JOIN line_items li ON li.id=r.line_item_id JOIN orders o ON o.id=li.order_id"
    )
    if state:
        return store.all(sql + " WHERE r.state=? ORDER BY r.due_at, r.id", (state,))
    return store.all(sql + " ORDER BY r.due_at, r.id")


class SmtpSender:
    """Real SMTP sender adapter with a deterministic Message-ID per idempotency key.

    Unit-tested with an injected fake SMTP factory; a live mailbox send is not part
    of the automated test suite. On a retry after the post-send/pre-commit crash
    window the same RFC Message-ID is reused, so mail clients/providers that dedupe
    on Message-ID can suppress the second copy.
    """

    def __init__(
        self,
        host: str,
        port: int = 587,
        username: str | None = None,
        password: str | None = None,
        sender: str = "cover@localhost",
        recipients: list[str] | None = None,
        use_starttls: bool = True,
        timeout: int = 15,
        smtp_factory: Any = None,
    ) -> None:
        self.host = host
        self.port = int(port)
        self.username = username
        self.password = password or ""
        self.sender = sender
        self.recipients = list(recipients or [sender])
        self.use_starttls = use_starttls
        self.timeout = timeout
        self._smtp_factory = smtp_factory

    def message_id_for(self, key: str) -> str:
        domain = self.sender.split("@")[-1] or "cover.local"
        return f"<{hashlib.sha1(key.encode('utf-8')).hexdigest()[:16]}@{domain}>"

    def __call__(self, payload: dict[str, Any]) -> str:
        from email.message import EmailMessage

        key = payload["idempotency_key"]
        message_id = self.message_id_for(key)
        msg = EmailMessage()
        msg["From"] = self.sender
        msg["To"] = ", ".join(self.recipients)
        msg["Subject"] = payload["subject"]
        msg["Message-ID"] = message_id
        msg["Idempotency-Key"] = key
        msg["X-COVER-Reminder-Id"] = payload["reminder_id"]
        msg.set_content(payload["body"])
        factory = self._smtp_factory
        if factory is None:
            import smtplib

            factory = smtplib.SMTP
        smtp = factory(self.host, self.port, timeout=self.timeout)
        try:
            if self.use_starttls and hasattr(smtp, "starttls"):
                smtp.starttls()
            if self.username:
                smtp.login(self.username, self.password)
            smtp.send_message(msg)
        finally:
            try:
                smtp.quit()
            except Exception:  # noqa: BLE001
                pass
        return message_id


class TelegramSender:
    """Telegram Bot API channel (stdlib HTTP via requests) with injected-post test seam.

    Token comes from an environment variable at the CLI layer and is never logged;
    errors never include the request URL (which embeds the token). Telegram has no
    idempotency key, so a retry in the documented crash window can produce a
    duplicate message — the reminder text includes the Idempotency-Key line.
    """

    def __init__(
        self,
        bot_token: str,
        chat_id: str,
        *,
        timeout: int = 15,
        post: Any = None,
        api_base: str = "https://api.telegram.org",
    ) -> None:
        if not bot_token:
            raise ValueError("telegram bot token is required")
        if not str(chat_id).strip():
            raise ValueError("telegram chat id is required")
        self.bot_token = bot_token
        self.chat_id = str(chat_id).strip()
        self.timeout = timeout
        self.api_base = api_base.rstrip("/")
        self._post = post

    def __call__(self, payload: dict[str, Any]) -> str:
        text = f"{payload['subject']}\n\n{payload['body']}"
        if len(text) > 4096:
            text = text[:4090] + "\n..."
        post = self._post
        if post is None:
            import requests

            post = requests.post
        url = f"{self.api_base}/bot{self.bot_token}/sendMessage"
        try:
            resp = post(url, data={"chat_id": self.chat_id, "text": text, "disable_web_page_preview": True}, timeout=self.timeout)
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(f"telegram request failed: {type(exc).__name__}") from exc
        if getattr(resp, "status_code", 0) != 200:
            raise RuntimeError(f"telegram send failed: HTTP {getattr(resp, 'status_code', '?')}")
        try:
            data = resp.json()
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError("telegram returned invalid JSON") from exc
        if not isinstance(data, dict) or not data.get("ok"):
            raise RuntimeError("telegram API rejected the message")
        message_id = (data.get("result") or {}).get("message_id")
        return f"telegram:{self.chat_id}:{message_id}"


class WhatsAppSender:
    """WhatsApp Cloud API channel (Meta Graph API) with injected-post test seam.

    Uses the official WhatsApp Business Cloud API text message endpoint:
    ``POST https://graph.facebook.com/{version}/{phone_number_id}/messages`` with
    ``Authorization: Bearer <access_token>``. Access token comes from an env var at
    the CLI layer, is never logged, and error messages never include it. WhatsApp
    text messages must be within a 24-hour customer service window unless a
    pre-approved template is used; this sender sends plain text (the reminder text
    includes the Idempotency-Key line). WhatsApp has no idempotency key, so a retry
    in the documented crash window can produce a duplicate message.
    """

    def __init__(
        self,
        access_token: str,
        phone_number_id: str,
        to: str,
        *,
        timeout: int = 15,
        post: Any = None,
        api_base: str = "https://graph.facebook.com",
        api_version: str = "v20.0",
    ) -> None:
        if not access_token:
            raise ValueError("whatsapp access token is required")
        if not str(phone_number_id).strip():
            raise ValueError("whatsapp phone number id is required")
        if not str(to).strip():
            raise ValueError("whatsapp recipient phone number is required")
        self.access_token = access_token
        self.phone_number_id = str(phone_number_id).strip()
        self.to = str(to).strip()
        self.timeout = timeout
        self.api_base = api_base.rstrip("/")
        self.api_version = api_version.strip("/")
        self._post = post

    def __call__(self, payload: dict[str, Any]) -> str:
        text = f"{payload['subject']}\n\n{payload['body']}"
        if len(text) > 4096:
            text = text[:4090] + "\n..."
        post = self._post
        if post is None:
            import requests

            post = requests.post
        url = f"{self.api_base}/{self.api_version}/{self.phone_number_id}/messages"
        body = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": self.to,
            "type": "text",
            "text": {"body": text, "preview_url": False},
        }
        try:
            resp = post(
                url,
                headers={"Authorization": f"Bearer {self.access_token}", "Content-Type": "application/json"},
                json=body,
                timeout=self.timeout,
            )
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(f"whatsapp request failed: {type(exc).__name__}") from exc
        if getattr(resp, "status_code", 0) != 200:
            raise RuntimeError(f"whatsapp send failed: HTTP {getattr(resp, 'status_code', '?')}")
        try:
            data = resp.json()
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError("whatsapp returned invalid JSON") from exc
        if not isinstance(data, dict):
            raise RuntimeError("whatsapp API returned invalid response")
        messages = data.get("messages")
        if not isinstance(messages, list) or not messages:
            raise RuntimeError("whatsapp API rejected the message")
        message_id = (messages[0] or {}).get("id") if isinstance(messages[0], dict) else None
        return f"whatsapp:{self.to}:{message_id}"


def _ics_escape(text: Any) -> str:
    s = str(text or "")
    s = s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
    s = s.replace("\r\n", "\\n").replace("\n", "\\n").replace("\r", "\\n")
    return s


def _ics_fold(line: str) -> str:
    """Fold content lines to <=75 octets per RFC 5545 (continuation lines start with one space)."""
    if len(line.encode("utf-8")) <= 75:
        return line
    out: list[str] = []
    current = b""
    limit = 75
    for ch in line:
        b = ch.encode("utf-8")
        if len(current) + len(b) > limit:
            out.append(current.decode("utf-8"))
            current = b" " + b
        else:
            current += b
    if current:
        out.append(current.decode("utf-8"))
    return "\r\n".join(out)


def build_ics(store: Store) -> str:
    """Build an RFC 5545 all-day calendar export for current deadlines with a due date.

    Portable fallback when the reminder worker cannot run (machine off): the user's
    phone/cloud calendar holds the events and alarms even if COVER is offline.
    """
    stamp = datetime.fromisoformat(utcnow()).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//COVER//Deadlines//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-CALNAME:COVER deadlines",
    ]
    count = 0
    for d in store.current_deadlines():
        if not d.get("due_date"):
            continue
        due = date.fromisoformat(str(d["due_date"])[:10])
        fmt = lambda dt: dt.strftime("%Y%m%d")  # noqa: E731
        summary = f"COVER: {d['kind']} deadline - {d.get('raw_name') or d['line_item_id']}"
        desc_parts = [
            f"Due: {due.isoformat()}",
            f"Status: {d['status']}",
            f"Product: {d.get('raw_name') or ''}",
            f"Merchant: {d.get('merchant') or ''} | Order: {d.get('order_ref') or ''}",
            f"Policy: {d.get('policy_version_id') or 'n/a'}",
        ]
        if d.get("notice"):
            desc_parts.append(f"Note: {d['notice']}")
        desc = "\n".join(desc_parts)
        lines.extend(
            [
                "BEGIN:VEVENT",
                f"UID:{d['id']}@cover.local",
                f"DTSTAMP:{stamp}",
                f"DTSTART;VALUE=DATE:{fmt(due)}",
                f"DTEND;VALUE=DATE:{fmt(due + timedelta(days=1))}",
                f"SUMMARY:{_ics_escape(summary)}",
                f"DESCRIPTION:{_ics_escape(desc)}",
                f"CATEGORIES:COVER,{_ics_escape(d['kind'])}",
                f"X-COVER-STATUS:{_ics_escape(d['status'])}",
                f"X-COVER-POLICY:{_ics_escape(d.get('policy_version_id') or '')}",
                "BEGIN:VALARM",
                "TRIGGER:-P3D",
                "ACTION:DISPLAY",
                f"DESCRIPTION:{_ics_escape('COVER: 3 days left - ' + summary)}",
                "END:VALARM",
                "BEGIN:VALARM",
                "TRIGGER:-P1D",
                "ACTION:DISPLAY",
                f"DESCRIPTION:{_ics_escape('COVER: 1 day left - ' + summary)}",
                "END:VALARM",
                "END:VEVENT",
            ]
        )
        count += 1
    lines.append("END:VCALENDAR")
    return "\r\n".join(_ics_fold(ln) for ln in lines) + "\r\n"


# ---------------------------------------------------------------------------
# Payload building
# ---------------------------------------------------------------------------
def build_reminder_payload(store: Store, reminder: dict[str, Any]) -> dict[str, Any]:
    li = store.get_line_item(reminder["line_item_id"]) or {}
    order = store.get_order(li.get("order_id", "")) or {}
    deadline = store.get_deadline(reminder["deadline_version_id"]) or {}
    product = li.get("raw_name") or li.get("product_name") or "your item"
    kind_label = {"RETURN": "return/replacement window", "REPLACEMENT": "replacement window", "WARRANTY": "warranty"}.get(reminder["kind"], reminder["kind"].lower())
    prefix = {"T-3": "3 days left", "T-1": "1 day left", "DUE": "closes today"}.get(reminder["reminder_type"], reminder["reminder_type"])
    subject = f"[COVER] {prefix}: {kind_label} for {product}"
    lines = [
        f"COVER reminder ({reminder['reminder_type']}): {kind_label} for {product}",
        f"Merchant: {order.get('merchant', 'unknown')} | Order: {order.get('order_ref') or order.get('id', '')}",
        f"Deadline: {deadline.get('due_date')} [{deadline.get('status')}] (policy {deadline.get('policy_version_id') or 'n/a'})",
    ]
    if deadline.get("notice"):
        lines.append(f"Verification note: {deadline['notice']}")
    if deadline.get("status") in ("NEEDS_CONFIRMATION", "CONFLICT"):
        lines.append("This deadline is flagged — verify with the merchant before relying on it.")
    trace = json.loads(deadline.get("rule_trace") or "{}")
    if trace.get("citation"):
        lines.append(f'Policy citation: "{trace["citation"]}" — {trace.get("source_url") or ""}')
    lines.append(f"Idempotency-Key: {reminder['idempotency_key']}")
    return {
        "reminder_id": reminder["id"],
        "idempotency_key": reminder["idempotency_key"],
        "channel": reminder["channel"],
        "to": "user@localhost",
        "subject": subject,
        "body": "\n".join(lines),
        "text": "\n".join(lines),
        "attempts": reminder.get("attempts", 0),
        "reminder_type": reminder["reminder_type"],
        "deadline_version_id": reminder["deadline_version_id"],
    }


# ---------------------------------------------------------------------------
# Senders
# ---------------------------------------------------------------------------
class RecordingSink:
    """In-memory sender for tests/demos. Optionally simulates provider idempotency.

    ``dedupe=True`` models an email API that honours Idempotency-Key: a retry with
    the same key returns the original message id and does NOT record a 2nd send.
    """

    def __init__(self, dedupe: bool = False) -> None:
        self.dedupe = dedupe
        self.sends: list[dict[str, Any]] = []
        self._seen: dict[str, str] = {}

    def __call__(self, payload: dict[str, Any]) -> str:
        key = payload["idempotency_key"]
        mid = f"<{hashlib.sha1(key.encode('utf-8')).hexdigest()[:16]}@cover.local>"
        if self.dedupe and key in self._seen:
            return self._seen[key]
        self._seen[key] = mid
        self.sends.append(
            {
                "reminder_id": payload["reminder_id"],
                "idempotency_key": key,
                "channel": payload["channel"],
                "message_id": mid,
                "attempt": payload.get("attempts", 0),
                "subject": payload["subject"],
                "recorded_at": utcnow(),
            }
        )
        return mid

    def count_for_key(self, key: str) -> int:
        return sum(1 for s in self.sends if s["idempotency_key"] == key)

    def duplicate_keys(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for s in self.sends:
            counts[s["idempotency_key"]] = counts.get(s["idempotency_key"], 0) + 1
        return {k: v for k, v in counts.items() if v > 1}


class JsonlFileSink:
    """File-backed sender used by CLI/demo: appends every send to a JSONL file."""

    def __init__(self, path: str) -> None:
        self.path = path
        parent = os.path.dirname(os.path.abspath(path))
        if parent:
            os.makedirs(parent, exist_ok=True)

    def __call__(self, payload: dict[str, Any]) -> str:
        key = payload["idempotency_key"]
        mid = f"<{hashlib.sha1(key.encode('utf-8')).hexdigest()[:16]}@cover.local>"
        record = {
            "reminder_id": payload["reminder_id"],
            "idempotency_key": key,
            "channel": payload["channel"],
            "message_id": mid,
            "attempt": payload.get("attempts", 0),
            "subject": payload["subject"],
            "body": payload["body"],
            "sent_at": utcnow(),
        }
        fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, sort_keys=True) + "\n")
        harden_private_file(self.path)
        return mid


# ---------------------------------------------------------------------------
# Worker
# ---------------------------------------------------------------------------
def _claim_one(store: Store, now_s: str, worker_id: str, lease_seconds: int) -> dict[str, Any] | None:
    """Atomically claim one due (or lease-expired) reminder. Returns claimed row or None."""
    with store.tx():
        row = store.conn.execute(
            "SELECT * FROM reminders WHERE (state='pending' AND due_at <= ?) "
            "OR (state='sending' AND lease_until IS NOT NULL AND lease_until <= ?) "
            "ORDER BY due_at, id LIMIT 1",
            (now_s, now_s),
        ).fetchone()
        if row is None:
            return None
        lease_until = iso_dt(datetime.fromisoformat(now_s) + timedelta(seconds=lease_seconds))
        cur = store.conn.execute(
            "UPDATE reminders SET state='sending', lease_owner=?, lease_until=?, attempts=attempts+1, last_error=NULL "
            "WHERE id=? AND (state='pending' OR (state='sending' AND lease_until IS NOT NULL AND lease_until <= ?))",
            (worker_id, lease_until, row["id"], now_s),
        )
        if cur.rowcount != 1:
            return None
        claimed = store.conn.execute("SELECT * FROM reminders WHERE id=?", (row["id"],)).fetchone()
        return dict(claimed) if claimed is not None else None


def process_due(
    store: Store,
    sender: Callable[[dict[str, Any]], str],
    *,
    now: Any = None,
    worker_id: str = "worker-1",
    lease_seconds: int = DEFAULT_LEASE_SECONDS,
    crash_hook: Callable[[str, dict[str, Any] | None], None] | None = None,
    batch_limit: int = 100,
    actor: str = "worker",
) -> dict[str, Any]:
    """Send all reminders that are due at ``now`` (including catch-up and lease retries).

    ``crash_hook(stage, payload)`` is invoked at stages:
      before_claim, after_claim_before_send, after_send_before_commit, after_commit
    Raising from the hook simulates a process crash at that point.
    """
    now_dt = norm_dt(now)
    now_s = iso_dt(now_dt)
    sent: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []
    claims = 0
    for _ in range(batch_limit):
        if crash_hook:
            crash_hook("before_claim", None)
        reminder = _claim_one(store, now_s, worker_id, lease_seconds)
        if reminder is None:
            break
        claims += 1
        if crash_hook:
            crash_hook("after_claim_before_send", reminder)
        payload = build_reminder_payload(store, reminder)
        try:
            message_id = sender(payload)
        except Exception as exc:  # noqa: BLE001 - sender failure (not simulated crash)
            store.execute(
                "UPDATE reminders SET state='pending', lease_owner=NULL, lease_until=NULL, last_error=? WHERE id=? AND state='sending'",
                (f"{type(exc).__name__}: {exc}", reminder["id"]),
            )
            store.audit(actor, "reminder.send_failed", "reminder", reminder["id"], {"error": str(exc), "attempt": reminder["attempts"]})
            failed.append({"reminder_id": reminder["id"], "error": str(exc)})
            break
        if crash_hook:
            crash_hook("after_send_before_commit", {**reminder, "message_id": message_id})
        with store.tx():
            store.conn.execute(
                "UPDATE reminders SET state='sent', sent_at=?, lease_owner=NULL, lease_until=NULL, last_error=NULL "
                "WHERE id=? AND state='sending'",
                (now_s, reminder["id"]),
            )
            send_id = new_id("send")
            store.conn.execute(
                "INSERT INTO reminder_sends(id, reminder_id, idempotency_key, channel, message_id, sent_at, attempt, worker) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (send_id, reminder["id"], reminder["idempotency_key"], reminder["channel"], message_id, now_s, reminder["attempts"], worker_id),
            )
            store.audit(
                actor,
                "reminder.sent",
                "reminder",
                reminder["id"],
                {"message_id": message_id, "attempt": reminder["attempts"], "idempotency_key": reminder["idempotency_key"], "worker": worker_id, "catch_up": reminder["due_at"] < now_s},
            )
        sent.append({"reminder_id": reminder["id"], "message_id": message_id, "attempts": reminder["attempts"], "idempotency_key": reminder["idempotency_key"], "reminder_type": reminder["reminder_type"], "kind": reminder["kind"]})
        if crash_hook:
            crash_hook("after_commit", reminder)
    return {"now": now_s, "worker_id": worker_id, "claims": claims, "sent": sent, "failed": failed}


def run_fault_injection_demo(now: Any = "2026-12-21T10:00:00", lease_seconds: int = 300) -> list[dict[str, Any]]:
    """Run the Q14 crash matrix on an isolated in-memory database.

    Scenario: headphones order, RETURN deadline 2026-12-21 → three reminders due
    by 2026-12-21T10:00 (T-3, T-1, DUE on 12-21 09:00). Each stage crashes once
    at a different point, then a second worker restarts after the lease expires
    and a third run verifies nothing further is sent.

    Returns one row per stage with: sends, expected_due, lost, duplicate_keys,
    attempts, send_log_rows.
    """
    from datetime import datetime as _dt
    from pathlib import Path

    from .deadlines import compute_deadlines_for_order
    from .orders import add_purchase_from_dict
    from .paths import default_pack_path
    from .policies import import_policy_pack

    pack = default_pack_path()
    base_now = norm_dt(now)

    def new_store() -> Store:
        s = Store(":memory:")
        import_policy_pack(s, str(pack))
        out = add_purchase_from_dict(
            s,
            {
                "merchant": "amazon_in",
                "order_ref": "FI-1",
                "ordered_at": "2026-12-12",
                "delivered_at": "2026-12-14",
                "items": [{"name": "Sony WH-1000XM5 Wireless Headphones", "category": "audio_headphones", "seller_type": "marketplace", "price": 24990, "sku": "B09XS7JWHH"}],
            },
        )
        compute_deadlines_for_order(s, out["order"]["id"], as_of="2026-12-15")
        schedule_reminders(s, now=_dt(2026, 12, 15, 0, 0, 0), include_past=False)
        return s

    def run_stage(stage: str) -> dict[str, Any]:
        s = new_store()
        sink = RecordingSink()
        state = {"crashed": False}

        def hook(st: str, payload: dict[str, Any] | None) -> None:
            if state["crashed"]:
                return
            if st == "before_claim" and stage == "a_before_claim":
                state["crashed"] = True
                raise SimulatedCrash("crash before claim")
            if st == "after_claim_before_send" and stage == "b_after_claim":
                state["crashed"] = True
                raise SimulatedCrash("crash after claim before send")
            if st == "after_send_before_commit" and stage == "c_after_send":
                state["crashed"] = True
                raise SimulatedCrash("crash after send before commit")
            if st == "after_commit" and stage == "d_after_commit":
                state["crashed"] = True
                raise SimulatedCrash("crash after commit")
            if st == "before_claim" and stage == "e_mid_batch" and sink.sends:
                # first reminder was sent & committed; crash before claiming the next one
                state["crashed"] = True
                raise SimulatedCrash("crash mid batch")

        crashed = False
        try:
            process_due(s, sink, now=base_now, crash_hook=hook, lease_seconds=lease_seconds)
        except SimulatedCrash:
            crashed = True
        restart_now = base_now + timedelta(seconds=lease_seconds + 5)
        process_due(s, sink, now=restart_now, worker_id="worker-2", lease_seconds=lease_seconds)
        # Third run must be a no-op.
        process_due(s, sink, now=restart_now + timedelta(seconds=10), worker_id="worker-3", lease_seconds=lease_seconds)

        due_rows = [r for r in s.all("SELECT * FROM reminders") if r["due_at"] <= iso_dt(restart_now)]
        keys_expected = {r["idempotency_key"] for r in due_rows}
        sent_keys = {x["idempotency_key"] for x in sink.sends}
        lost = sorted(keys_expected - sent_keys)
        dups = {k: v for k, v in sink.duplicate_keys().items() if k in keys_expected}
        return {
            "stage": stage,
            "crashed": crashed,
            "sends": len([x for x in sink.sends if x["idempotency_key"] in keys_expected]),
            "expected_due": len(keys_expected),
            "lost": lost,
            "duplicate_keys": dups,
            "all_sent": all(r["state"] == "sent" for r in due_rows),
            "attempts": sorted({r["attempts"] for r in due_rows}),
            "send_log_rows": s.scalar("SELECT COUNT(*) FROM reminder_sends"),
            "scheduled_total": s.scalar("SELECT COUNT(*) FROM reminders"),
        }

    return [run_stage(st) for st in ("a_before_claim", "b_after_claim", "c_after_send", "d_after_commit", "e_mid_batch")]
