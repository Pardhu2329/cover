"""IMAP ingestion tests using an injected fake IMAP server (no network/credentials)."""
from __future__ import annotations

import pytest
from click.testing import CliRunner

from cover.cli import cli
from cover.ingestion.imap import ImapError, fetch_imap_messages, ingest_imap
from cover.store import Store

from conftest import AS_OF, FIXTURES

EMAILS = FIXTURES / "emails"
PACK = FIXTURES / "policy_pack" / "core.yaml"


def fixture_messages():
    return {str(i + 1).encode(): (EMAILS / name).read_bytes() for i, name in enumerate(("amazon_order_confirmation.eml", "amazon_delivery.eml", "amazon_invoice.eml"))}


class FakeIMAP:
    instances: list["FakeIMAP"] = []
    messages: dict[bytes, bytes] = {}
    fail_login = False
    fail_select = False

    def __init__(self, host, port, timeout=None):
        self.host, self.port, self.timeout = host, port, timeout
        self.login_creds = None
        self.selected = None
        self.readonly = None
        self.search_calls: list[tuple] = []
        self.fetch_calls: list[tuple] = []
        self.logged_out = False
        FakeIMAP.instances.append(self)

    def login(self, user, password):
        if FakeIMAP.fail_login:
            raise RuntimeError("authentication failed")
        self.login_creds = (user, password)
        return "OK", [b"logged in"]

    def select(self, mailbox, readonly=False):
        if FakeIMAP.fail_select:
            return "NO", [b"no such mailbox"]
        self.selected, self.readonly = mailbox, readonly
        return "OK", [b"3"]

    def search(self, charset, *criteria):
        self.search_calls.append(criteria)
        if criteria and criteria[0] == "SINCE":
            return "OK", [b"2 3"]
        return "OK", [b" ".join(FakeIMAP.messages.keys())]

    def fetch(self, mid, parts):
        self.fetch_calls.append((mid, parts))
        if mid not in FakeIMAP.messages:
            return "NO", [None]
        raw = FakeIMAP.messages[mid]
        return "OK", [(b"1 (RFC822 {%d}" % len(raw), raw), b")"]

    def logout(self):
        self.logged_out = True
        return "BYE", [b"bye"]


@pytest.fixture(autouse=True)
def _reset_fake():
    FakeIMAP.instances = []
    FakeIMAP.messages = fixture_messages()
    FakeIMAP.fail_login = False
    FakeIMAP.fail_select = False
    yield
    FakeIMAP.instances = []


def factory(host, port, timeout=None):
    return FakeIMAP(host, port, timeout)


def test_fetch_and_ingest_imap_with_fake_server(store):
    res = ingest_imap(
        store,
        host="imap.example.test",
        username="me@example.test",
        password="app-password",
        mailbox="INBOX",
        imap_factory=factory,
        as_of=AS_OF,
    )
    assert res["fetched"] == 3 and res["matched_ids"] == 3
    assert res["statuses"] == {"ok": 3}
    inst = FakeIMAP.instances[-1]
    assert inst.host == "imap.example.test" and inst.port == 993 and inst.timeout == 30
    assert inst.login_creds == ("me@example.test", "app-password")
    assert inst.selected == "INBOX" and inst.readonly is True  # read-only: never marks read/deletes
    assert inst.search_calls == [("ALL",)]
    assert inst.logged_out is True
    # messages were processed exactly like .eml files: clustered into one order with resolved deadlines
    assert store.scalar("SELECT COUNT(*) FROM orders") == 1
    assert store.scalar("SELECT COUNT(*) FROM line_items") == 1
    deadlines = {d["kind"]: d for d in store.current_deadlines()}
    assert deadlines["RETURN"]["due_date"] == "2026-12-21" and deadlines["RETURN"]["status"] == "RESOLVED"
    assert deadlines["WARRANTY"]["due_date"] == "2027-12-14"
    assert store.scalar("SELECT COUNT(*) FROM documents WHERE kind='invoice_pdf'") == 1


def test_search_criteria_and_limit_newest_messages(store):
    fetched = fetch_imap_messages(
        host="imap.example.test",
        username="me@example.test",
        password="pw",
        search="SINCE 01-Dec-2026",
        limit=2,
        imap_factory=factory,
    )
    assert fetched["matched_ids"] == 2 and fetched["fetched_ids"] == 2 and len(fetched["messages"]) == 2
    inst = FakeIMAP.instances[-1]
    assert inst.search_calls == [("SINCE", "01-Dec-2026")]
    assert [mid for mid, _ in inst.fetch_calls] == [b"2", b"3"]  # newest two (highest sequence numbers)
    assert inst.fetch_calls[0][1] == "(RFC822)"


def test_imap_errors_are_explicit(store):
    with pytest.raises(ImapError) as exc:
        fetch_imap_messages(host="h", username="u", password="", imap_factory=factory)
    assert "password is required" in str(exc.value)
    FakeIMAP.fail_login = True
    with pytest.raises(ImapError) as exc2:
        fetch_imap_messages(host="h", username="u", password="bad", imap_factory=factory)
    assert "login failed" in str(exc2.value)
    FakeIMAP.fail_login = False
    FakeIMAP.fail_select = True
    with pytest.raises(ImapError) as exc3:
        fetch_imap_messages(host="h", username="u", password="pw", mailbox="Missing", imap_factory=factory)
    assert "cannot select mailbox" in str(exc3.value)


def test_cli_ingest_imap_with_fake_server(tmp_path, monkeypatch):
    class FakeSSL(FakeIMAP):
        def __init__(self, host, port, ssl_context=None, timeout=None):
            self.ssl_context = ssl_context
            super().__init__(host, port, timeout)

    import cover.ingestion.imap as imap_mod

    monkeypatch.setattr(imap_mod.imaplib, "IMAP4_SSL", FakeSSL)
    db = tmp_path / "cli.db"
    runner = CliRunner()
    r = runner.invoke(cli, ["--db", str(db), "init", "--pack", str(PACK)], catch_exceptions=False)
    assert r.exit_code == 0
    r = runner.invoke(
        cli,
        ["--db", str(db), "ingest-imap", "--host", "imap.gmail.com", "--user", "me@gmail.com", "--limit", "10", "--as-of", AS_OF],
        env={"COVER_IMAP_PASSWORD": "app-password"},
        catch_exceptions=False,
    )
    assert r.exit_code == 0, r.output
    assert "fetched=3" in r.output and "statuses={'ok': 3}" in r.output
    assert FakeIMAP.instances[-1].ssl_context is not None and FakeIMAP.instances[-1].login_creds == ("me@gmail.com", "app-password")
    s = Store(str(db))
    assert s.scalar("SELECT COUNT(*) FROM orders") == 1
    assert s.scalar("SELECT COUNT(*) FROM current_deadlines") == 2
    s.close()

    # missing password env → clean error, no connection attempt
    before = len(FakeIMAP.instances)
    r = runner.invoke(cli, ["--db", str(db), "ingest-imap", "--host", "imap.gmail.com", "--user", "me@gmail.com"], env={"COVER_IMAP_PASSWORD": ""}, catch_exceptions=False)
    assert r.exit_code != 0 and "COVER_IMAP_PASSWORD" in r.output
    assert len(FakeIMAP.instances) == before
