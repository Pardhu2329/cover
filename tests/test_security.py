"""Security regression tests: tenant isolation, CSRF/headers, throttling, file safety."""
from __future__ import annotations

import http.client
import http.cookiejar
import os
import socket
import stat
import threading
import urllib.error
import urllib.parse
import urllib.request

import pytest
import yaml
from click.testing import CliRunner

from cover.auth import AttemptThrottle, AuthStore, hosted_user_dir
from cover.cli import cli
from cover.deadlines import compute_deadlines_for_order
from cover.ingestion.gmail_api import save_token_file
from cover.merchants import clean_website
from cover.orders import add_purchase_from_dict
from cover.policies import validate_policy_pack
from cover.policy_portal import get_submission, submit_pack
from cover.store import Store
from cover.util import sha256_bytes
from cover.web import MAX_POST_BYTES, is_loopback_host, make_server


def _client():
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    return opener, jar


def _register(opener, base, email, password="password1"):
    data = urllib.parse.urlencode({"email": email, "password": password, "password_confirm": password}).encode()
    return opener.open(urllib.request.Request(base + "/register", data=data, method="POST"), timeout=15).read().decode("utf-8")


def _make_pack(base_dir, key="merchantx:categoryx", citation="Items may be returned within 5 days of delivery for a refund."):
    base_dir.mkdir(parents=True, exist_ok=True)
    snap = base_dir / "snap.html"
    snap.write_text(f"<html><body><blockquote>{citation}</blockquote></body></html>", encoding="utf-8")
    pack = {
        "pack_version": 1,
        "policies": [
            {
                "key": key,
                "merchant": "merchantx",
                "category": "categoryx",
                "precedence": 95,
                "versions": [
                    {
                        "version": 1,
                        "effective_from": "2027-01-01",
                        "return_days": 5,
                        "return_type": "refund",
                        "start_anchor": "delivery_date",
                        "source_url": "https://merchantx.example/returns",
                        "citation": citation,
                        "snapshot_path": "snap.html",
                        "verified_on": "2027-01-01",
                        "ttl_days": 90,
                    }
                ],
            }
        ],
    }
    path = base_dir / "pack.yaml"
    path.write_text(yaml.safe_dump(pack, sort_keys=False), encoding="utf-8")
    return path


def _raw_request(port, method, path, body=b"", headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request(method, path, body=body, headers=headers or {})
        resp = conn.getresponse()
        return resp.status, dict(resp.getheaders()), resp.read().decode("utf-8", errors="replace")
    finally:
        conn.close()


def test_hosted_policy_submissions_are_per_user_and_reviewer_is_authenticated(tmp_path):
    auth_db = tmp_path / "auth.db"
    users_dir = tmp_path / "users"
    shared_subs = tmp_path / "shared_submissions"
    srv = make_server(
        None,
        port=0,
        hosted=True,
        auth_db=str(auth_db),
        users_dir=str(users_dir),
        allow_registration=True,
        submissions_dir=str(shared_subs),
    )
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        alice, _ = _client()
        bob, _ = _client()
        _register(alice, base, "alice@example.com", "password1")
        _register(bob, base, "bob@example.com", "password2")
        a = AuthStore(str(auth_db))
        ids = {u["email"]: u["id"] for u in a.list_users()}
        a.close()

        alice_pack = _make_pack(tmp_path / "alice_src", key="merchantx:alice")
        alice_meta = submit_pack(
            str(alice_pack),
            submitted_by="AliceSubmitter",
            note="alice private note",
            submissions_dir=str(users_dir / ids["alice@example.com"] / "policy_submissions"),
        )
        shared_pack = _make_pack(tmp_path / "shared_src", key="merchantx:shared")
        shared_meta = submit_pack(
            str(shared_pack),
            submitted_by="SharedSecretSubmitter",
            note="must not leak to accounts",
            submissions_dir=str(shared_subs),
        )

        # Bob cannot see Alice's or the server operator's shared submissions.
        bob_page = bob.open(base + "/contribute", timeout=10).read().decode("utf-8")
        assert alice_meta["id"] not in bob_page
        assert shared_meta["id"] not in bob_page
        assert "AliceSubmitter" not in bob_page and "SharedSecretSubmitter" not in bob_page
        assert "alice private note" not in bob_page and "must not leak to accounts" not in bob_page
        # Alice sees only her own submission, not the shared one.
        alice_page = alice.open(base + "/contribute", timeout=10).read().decode("utf-8")
        assert alice_meta["id"] in alice_page and "AliceSubmitter" in alice_page
        assert shared_meta["id"] not in alice_page and "SharedSecretSubmitter" not in alice_page

        # Bob cannot approve/reject Alice's submission by guessing its id.
        data = urllib.parse.urlencode({"reviewer": "spoofed", "note": "bob attempt"}).encode()
        with pytest.raises(urllib.error.HTTPError) as exc:
            bob.open(urllib.request.Request(base + f"/contribute/{alice_meta['id']}/approve", data=data, method="POST"), timeout=10)
        assert exc.value.code == 400
        assert get_submission(alice_meta["id"], submissions_dir=str(users_dir / ids["alice@example.com"] / "policy_submissions"))["state"] == "pending_review"

        # Alice approving is attributed to her authenticated email, not form spoofing.
        data = urllib.parse.urlencode({"reviewer": "Spoofed Reviewer", "note": "approved by alice"}).encode()
        html = alice.open(urllib.request.Request(base + f"/contribute/{alice_meta['id']}/approve", data=data, method="POST"), timeout=10).read().decode("utf-8")
        assert "approved" in html
        alice_meta_after = get_submission(alice_meta["id"], submissions_dir=str(users_dir / ids["alice@example.com"] / "policy_submissions"))
        assert alice_meta_after["state"] == "approved" and alice_meta_after["reviewer"] == "alice@example.com"
        # Alice imported into her own DB only; Bob's DB is unchanged.
        sa = Store(str(users_dir / ids["alice@example.com"] / "cover.db"))
        sb = Store(str(users_dir / ids["bob@example.com"] / "cover.db"))
        assert sa.scalar("SELECT COUNT(*) FROM policy_versions") == 35
        assert sb.scalar("SELECT COUNT(*) FROM policy_versions") == 34
        assert sa.one("SELECT * FROM policy_versions WHERE policy_key=?", ("merchantx:alice",)) is not None
        assert sb.one("SELECT * FROM policy_versions WHERE policy_key=?", ("merchantx:alice",)) is None
        sa.close()
        sb.close()
    finally:
        srv.shutdown()
        srv.server_close()


def test_hosted_cross_user_ids_are_denied_and_actions_are_attributed(tmp_path):
    auth_db = tmp_path / "auth.db"
    users_dir = tmp_path / "users"
    srv = make_server(None, port=0, hosted=True, auth_db=str(auth_db), users_dir=str(users_dir), allow_registration=True)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        alice, _ = _client()
        bob, _ = _client()
        _register(alice, base, "alice@example.com", "password1")
        _register(bob, base, "bob@example.com", "password2")
        a = AuthStore(str(auth_db))
        ids = {u["email"]: u["id"] for u in a.list_users()}
        a.close()
        alice_db = users_dir / ids["alice@example.com"] / "cover.db"
        sa = Store(str(alice_db))
        purchase = add_purchase_from_dict(
            sa,
            {
                "merchant": "amazon_in",
                "order_ref": "ALICE-SECRET-1",
                "ordered_at": "2027-01-05",
                "delivered_at": "2027-01-07",
                "items": [{"name": "AliceConfidentialItem", "category": "audio_headphones", "seller_type": "marketplace", "price": 100, "product_policy_tag": "amazon_replacement_7"}],
            },
        )
        compute_deadlines_for_order(sa, purchase["order"]["id"], as_of="2027-01-10")
        deadline = sa.current_deadlines()[0]
        sa.close()

        # Bob guessing Alice's deadline id cannot read or override it.
        with pytest.raises(urllib.error.HTTPError) as e1:
            bob.open(base + f"/deadlines/{deadline['id']}", timeout=10)
        assert e1.value.code == 404
        data = urllib.parse.urlencode({"due_date": "2027-12-31", "reason": "bob override attempt"}).encode()
        with pytest.raises(urllib.error.HTTPError) as e2:
            bob.open(urllib.request.Request(base + f"/deadlines/{deadline['id']}/override", data=data, method="POST"), timeout=10)
        assert e2.value.code == 404
        assert "AliceConfidentialItem" not in bob.open(base + "/", timeout=10).read().decode("utf-8")

        # Mutating actions in hosted mode record Alice's authenticated email as actor.
        form = urllib.parse.urlencode({"name": "Alice Local Shop", "website": "https://alicelocal.example", "note": "sarees"}).encode()
        alice.open(urllib.request.Request(base + "/merchants/request", data=form, method="POST"), timeout=10).read()
        sa = Store(str(alice_db))
        actors = {a["actor"] for a in sa.audit_list() if a["action"] == "merchant.request.created"}
        sb = Store(str(users_dir / ids["bob@example.com"] / "cover.db"))
        assert "alice@example.com" in actors and "web-ui" not in actors
        assert sb.scalar("SELECT COUNT(*) FROM merchant_requests") == 0
        sa.close()
        sb.close()
    finally:
        srv.shutdown()
        srv.server_close()


def test_hosted_security_headers_csrf_and_body_limit(tmp_path):
    auth_db = tmp_path / "auth.db"
    a = AuthStore(str(auth_db))
    a.create_user("alice@example.com", "password1")
    a.close()
    srv = make_server(None, port=0, hosted=True, auth_db=str(auth_db), users_dir=str(tmp_path / "users"), secure_cookies=True)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    port = srv.server_address[1]
    try:
        status, headers, html = _raw_request(port, "GET", "/login")
        assert status == 200 and "Sign in" in html
        assert headers.get("X-Frame-Options") == "DENY"
        assert headers.get("X-Content-Type-Options") == "nosniff"
        assert headers.get("Referrer-Policy") == "no-referrer"
        assert headers.get("Cache-Control") == "no-store"
        csp = headers.get("Content-Security-Policy", "")
        assert "default-src 'none'" in csp and "frame-ancestors 'none'" in csp and "form-action 'self'" in csp
        assert "Python" not in headers.get("Server", "") and headers.get("Server") == "COVER"

        # Cookie flags on login.
        body = urllib.parse.urlencode({"email": "alice@example.com", "password": "password1"}).encode()
        status, headers, _ = _raw_request(port, "POST", "/login", body=body, headers={"Content-Type": "application/x-www-form-urlencoded", "Origin": f"http://127.0.0.1:{port}"})
        assert status == 303 and headers.get("Location") == "/"
        cookie = headers.get("Set-Cookie", "")
        assert "HttpOnly" in cookie and "SameSite=Lax" in cookie and "Secure" in cookie
        assert headers.get("Strict-Transport-Security", "").startswith("max-age=")

        # Cross-site fetch metadata is rejected even without an Origin header.
        status, _, text = _raw_request(port, "POST", "/login", body=body, headers={"Content-Type": "application/x-www-form-urlencoded", "Sec-Fetch-Site": "cross-site"})
        assert status == 403 and "cross-origin" in text

        # Oversized body is rejected with 413 and connection close (no truncated read/desync).
        sock = socket.create_connection(("127.0.0.1", port), timeout=10)
        try:
            sock.sendall(
                (
                    "POST /login HTTP/1.1\r\n"
                    f"Host: 127.0.0.1:{port}\r\n"
                    f"Content-Length: {MAX_POST_BYTES + 1}\r\n"
                    "Content-Type: application/x-www-form-urlencoded\r\n\r\n"
                ).encode()
            )
            resp = sock.recv(4096).decode("utf-8", errors="replace")
        finally:
            sock.close()
        assert "413" in resp and "Connection: close" in resp
    finally:
        srv.shutdown()
        srv.server_close()


def test_hosted_login_throttle_and_internal_error_hiding(tmp_path, monkeypatch):
    import cover.web as web_mod

    monkeypatch.setattr(web_mod, "LOGIN_MAX_FAILURES", 2)
    monkeypatch.setattr(web_mod, "LOGIN_IP_MAX_FAILURES", 100)
    auth_db = tmp_path / "auth.db"
    a = AuthStore(str(auth_db))
    a.create_user("alice@example.com", "password1")
    a.create_user("bob@example.com", "password2")
    a.close()
    srv = make_server(None, port=0, hosted=True, auth_db=str(auth_db), users_dir=str(tmp_path / "users"))
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    port = srv.server_address[1]
    try:
        bad = urllib.parse.urlencode({"email": "alice@example.com", "password": "wrongpass"}).encode()
        for _ in range(2):
            status, _, _ = _raw_request(port, "POST", "/login", body=bad, headers={"Content-Type": "application/x-www-form-urlencoded"})
            assert status == 401
        status, headers, text = _raw_request(port, "POST", "/login", body=bad, headers={"Content-Type": "application/x-www-form-urlencoded"})
        assert status == 429 and "Too many sign-in attempts" in text and headers.get("Retry-After")

        # Hosted 500s do not leak exception details (use another account not throttled).
        opener, _ = _client()
        good = urllib.parse.urlencode({"email": "bob@example.com", "password": "password2"}).encode()
        opener.open(urllib.request.Request(f"http://127.0.0.1:{port}/login", data=good, method="POST"), timeout=10).read()
        monkeypatch.setattr(web_mod, "render_dashboard", lambda store: (_ for _ in ()).throw(RuntimeError("secret /private/path")))
        with pytest.raises(urllib.error.HTTPError) as exc:
            opener.open(f"http://127.0.0.1:{port}/", timeout=10)
        assert exc.value.code == 500
        body = exc.value.read().decode("utf-8")
        assert body == "internal error" and "secret" not in body and "RuntimeError" not in body
    finally:
        srv.shutdown()
        srv.server_close()

    # Throttle class independently supports expiry/reset.
    t = AttemptThrottle(max_attempts=2, window_seconds=10)
    assert t.retry_after("k", now=100) == 0
    t.record_failure("k", now=100)
    t.record_failure("k", now=101)
    assert t.retry_after("k", now=102) >= 1
    assert t.retry_after("k", now=112) == 0
    t.reset("k")
    assert t.retry_after("k", now=102) == 0


def test_local_web_bind_guard_and_file_archive_hardening(tmp_path, monkeypatch):
    assert is_loopback_host("127.0.0.1") and is_loopback_host("localhost") and is_loopback_host("::1")
    assert not is_loopback_host("0.0.0.0") and not is_loopback_host("192.168.1.10")
    with pytest.raises(ValueError):
        make_server(str(tmp_path / "web.db"), host="0.0.0.0", port=0)
    srv = make_server(str(tmp_path / "web.db"), host="127.0.0.1", port=0)
    srv.server_close()
    runner = CliRunner()
    r = runner.invoke(cli, ["--db", str(tmp_path / "web.db"), "web", "--host", "0.0.0.0"], catch_exceptions=False)
    assert r.exit_code != 0 and "Refusing to bind" in r.output

    s = Store(str(tmp_path / "data" / "cover.db"))
    sha = sha256_bytes(b"%PDF-1.4 test")
    archived = s.archive_document(b"%PDF-1.4 test", sha, ".pdf")
    assert archived and os.path.isfile(archived)
    with pytest.raises(ValueError):
        s.archive_document(b"x", sha, "../../outside")
    with pytest.raises(ValueError):
        s.archive_document(b"x", "../not-a-hash", ".pdf")
    s.close()

    auth = AuthStore(str(tmp_path / "secret" / "auth.db"))
    auth.create_user("alice@example.com", "password1")
    auth.close()
    user_dir = hosted_user_dir(str(tmp_path / "users"), "usr_abc123")
    token_file = save_token_file({"refresh_token": "refresh", "access_token": "access"}, str(tmp_path / "gmail_token.json"))
    if os.name != "nt":
        assert stat.S_IMODE(os.stat(archived).st_mode) == 0o600
        assert stat.S_IMODE(os.stat(tmp_path / "data" / "cover.db").st_mode) == 0o600
        assert stat.S_IMODE(os.stat(tmp_path / "data" / "documents").st_mode) == 0o700
        assert stat.S_IMODE(os.stat(tmp_path / "secret" / "auth.db").st_mode) == 0o600
        assert stat.S_IMODE(os.stat(token_file).st_mode) == 0o600
        assert stat.S_IMODE(os.stat(user_dir).st_mode) == 0o700


def test_url_and_policy_source_validation(tmp_path):
    assert clean_website("javascript:alert(1)") is None
    assert clean_website("data:text/html,<script>alert(1)</script>") is None
    assert clean_website('https://example.test/a" onclick="x') is None
    assert clean_website("www.localsarees.in") == "https://www.localsarees.in"
    assert clean_website("https://example.test/returns") == "https://example.test/returns"

    snap = tmp_path / "snap.html"
    snap.write_text("<html><body>Items may be returned within 5 days of delivery.</body></html>", encoding="utf-8")
    pack = {
        "pack_version": 1,
        "policies": [
            {
                "key": "merchantx:badurl",
                "merchant": "merchantx",
                "category": "categoryx",
                "precedence": 95,
                "versions": [
                    {
                        "version": 1,
                        "effective_from": "2027-01-01",
                        "return_days": 5,
                        "return_type": "refund",
                        "start_anchor": "delivery_date",
                        "source_url": "javascript:alert(1)",
                        "citation": "Items may be returned within 5 days of delivery.",
                        "snapshot_path": "snap.html",
                        "verified_on": "2027-01-01",
                        "ttl_days": 90,
                    }
                ],
            }
        ],
    }
    path = tmp_path / "bad.yaml"
    path.write_text(yaml.safe_dump(pack, sort_keys=False), encoding="utf-8")
    res = validate_policy_pack(str(path))
    assert res["ok"] is False and any("source_url must be http(s)" in e for e in res["errors"])


def test_remote_llm_and_serial_endpoints_require_https_or_loopback():
    from cover.llm_fallback import LLMConfig, LLMFallbackError
    from cover.serial_lookup import HttpLookupAdapter

    with pytest.raises(LLMFallbackError):
        LLMConfig.from_env({"COVER_LLM_API_URL": "http://llm.example/v1/chat", "COVER_LLM_MODEL": "m"})
    with pytest.raises(LLMFallbackError):
        LLMConfig("file:///etc/passwd", "m")
    cfg = LLMConfig.from_env({"COVER_LLM_API_URL": "http://127.0.0.1:11434/v1/chat", "COVER_LLM_MODEL": "m"})
    assert cfg.api_url.startswith("http://127.0.0.1")
    out = HttpLookupAdapter("http://serial.example/lookup").lookup("490154203237518")
    assert out["status"] == "unavailable" and "HTTPS" in out["reason"]
    out2 = HttpLookupAdapter("https://serial.example/lookup", post=lambda *a, **k: None).lookup("490154203237518")
    assert out2["status"] == "unavailable"
