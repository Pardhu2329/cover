"""Gmail API OAuth + ingestion tests (P4-03) with injected HTTP transports."""
from __future__ import annotations

import base64
import email.message
import json

import pytest

from cover.ingestion.gmail_api import (
    GMAIL_READONLY_SCOPE,
    GmailAPIClient,
    GmailAPIError,
    build_auth_url,
    exchange_code_for_tokens,
    ingest_gmail,
    load_token_file,
    save_token_file,
)
from cover.policies import import_policy_pack
from cover.store import Store

from conftest import AS_OF, FIXTURES


class Resp:
    def __init__(self, status=200, data=None):
        self.status_code = status
        self._data = data

    def json(self):
        return self._data


def test_build_auth_url_and_exchange_tokens(tmp_path):
    url = build_auth_url("cid.apps.googleusercontent.com", "http://127.0.0.1:8767/", "state123")
    assert url.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
    for token in ("client_id=cid.apps.googleusercontent.com", "response_type=code", "access_type=offline", "prompt=consent", "state=state123"):
        assert token in url
    assert GMAIL_READONLY_SCOPE.replace("/", "%2F").replace(":", "%3A") in url

    calls = []

    def fake_post(url, data=None, headers=None, timeout=20):
        calls.append({"url": url, "data": data, "timeout": timeout})
        return Resp(200, {"access_token": "acc", "refresh_token": "ref", "expires_in": 3600, "scope": GMAIL_READONLY_SCOPE, "token_type": "Bearer"})

    toks = exchange_code_for_tokens("code1", "cid", "secret", "http://127.0.0.1:8767/", post=fake_post)
    assert toks["refresh_token"] == "ref" and toks["access_token"] == "acc" and toks["expires_at"] > 0
    assert calls[0]["data"]["grant_type"] == "authorization_code" and calls[0]["data"]["code"] == "code1"
    tf = tmp_path / "gmail_token.json"
    save_token_file(toks, str(tf))
    assert load_token_file(str(tf))["refresh_token"] == "ref"
    with pytest.raises(GmailAPIError):
        exchange_code_for_tokens("code", "cid", "secret", "http://127.0.0.1:1/", post=lambda *a, **k: Resp(400))
    with pytest.raises(GmailAPIError):
        exchange_code_for_tokens("code", "cid", "secret", "http://127.0.0.1:1/", post=lambda *a, **k: Resp(200, {"access_token": "only-access"}))
    with pytest.raises(GmailAPIError):
        build_auth_url("", "http://127.0.0.1:8767/", "s")


def test_gmail_client_refresh_list_get_raw_and_errors():
    raw_msg = b"From: order-update@amazon.in\r\nTo: me@example.com\r\nSubject: Invoice\r\n\r\nOrder ID: 404-1\r\n"
    raw_b64 = base64.urlsafe_b64encode(raw_msg).decode().rstrip("=")
    calls = []

    def fake_post(url, data=None, headers=None, timeout=20):
        calls.append(("post", url, data))
        return Resp(200, {"access_token": "fresh-access", "expires_in": 3600})

    def fake_get(url, headers=None, params=None, timeout=20):
        calls.append(("get", url, params, headers))
        if url.endswith("/messages"):
            return Resp(200, {"messages": [{"id": "m1"}, {"id": "m2"}]})
        if url.endswith("/messages/m1"):
            return Resp(200, {"raw": raw_b64})
        return Resp(200, {})

    client = GmailAPIClient("cid", "csecret", "refresh-tok", token_file="/nonexistent-path-xyz", post=fake_post, get=fake_get)
    assert client.list_message_ids("from:amazon.in", limit=2) == ["m1", "m2"]
    assert calls[0][0] == "post" and calls[0][2]["grant_type"] == "refresh_token"
    assert calls[1][2] == {"maxResults": 2, "q": "from:amazon.in"}
    assert calls[1][3]["Authorization"] == "Bearer fresh-access"
    assert client.get_message_raw("m1") == raw_msg
    assert calls[-1][2] == {"format": "raw"}

    # list failure clean error
    with pytest.raises(GmailAPIError) as e:
        GmailAPIClient("c", "s", "r", token_file="/nonexistent-path-xyz", post=lambda *a, **k: Resp(200, {"access_token": "a"}), get=lambda *a, **k: Resp(403)).list_message_ids()
    assert "HTTP 403" in str(e.value) and "fresh" not in str(e.value)
    # missing credentials
    with pytest.raises(GmailAPIError) as e2:
        GmailAPIClient(token_file="/nonexistent-path-xyz", env={}).list_message_ids()
    assert "credentials missing" in str(e2.value)
    # refresh failure
    with pytest.raises(GmailAPIError) as e3:
        GmailAPIClient("c", "s", "r", token_file="/nonexistent-path-xyz", post=lambda *a, **k: Resp(400)).list_message_ids()
    assert "token refresh failed" in str(e3.value) and "secret" not in str(e3.value)


def test_ingest_gmail_feeds_eml_pipeline():
    msg = email.message.EmailMessage()
    msg["From"] = "Amazon.in <order-update@amazon.in>"
    msg["To"] = "me@example.com"
    msg["Subject"] = "Invoice for your Amazon.in order 404-1234567-1234567"
    msg.set_content(
        "Order ID: 404-1234567-1234567\nOrder Date: 2026-12-05\n"
        "1. Sony WH-1000XM5 Wireless Headphones Qty: 1 Price: 24990\nOrder Total: 24990\n"
    )
    raw = msg.as_bytes()
    b64 = base64.urlsafe_b64encode(raw).decode().rstrip("=")

    class FakeClient:
        def list_message_ids(self, query="", limit=10):
            return ["m1", "bad"]

        def get_message_raw(self, mid):
            if mid == "bad":
                raise GmailAPIError("fetch failed")
            return raw

    s = Store(":memory:")
    import_policy_pack(s, str(FIXTURES / "policy_pack" / "core.yaml"))
    results = ingest_gmail(s, FakeClient(), query="has:attachment", limit=5, as_of=AS_OF)
    assert len(results) == 2
    ok = [r for r in results if r["status"] != "rejected"][0]
    assert ok["order_id"] and len(ok["line_items_created"]) == 1
    rej = [r for r in results if r["status"] == "rejected"][0]
    assert rej["filename"] == "gmail:bad" and "GmailAPIError" in rej["error"]
    s.close()
