"""Hosted multi-user auth/session/TLS/isolation tests (P4-05)."""
from __future__ import annotations

import http.cookiejar
import threading
import urllib.error
import urllib.parse
import urllib.request

import pytest
from click.testing import CliRunner

from cover.auth import AuthError, AuthStore, hash_password, verify_password
from cover.cli import cli
from cover.deadlines import compute_deadlines_for_order
from cover.orders import add_purchase_from_dict
from cover.store import Store
from cover.web import make_server


def test_auth_store_user_password_session_expiry(tmp_path):
    a = AuthStore(str(tmp_path / "auth.db"))
    with pytest.raises(AuthError):
        a.create_user("bad-email", "password1")
    with pytest.raises(AuthError):
        a.create_user("a@example.com", "short")
    u = a.create_user("A@Example.com", "password1")
    assert u["email"] == "a@example.com"
    with pytest.raises(AuthError):
        a.create_user("a@example.com", "password2")
    assert a.authenticate("a@example.com", "password1")["id"] == u["id"]
    assert a.authenticate("a@example.com", "wrongpass") is None
    tok = a.create_session(u["id"], ttl_seconds=3600)
    sess = a.get_session(tok)
    assert sess and sess["email"] == "a@example.com" and "password_hash" not in sess
    assert a.get_session("bogus") is None
    # expired session rejected and cleaned
    tok_exp = a.create_session(u["id"], ttl_seconds=0)
    assert a.get_session(tok_exp) is None
    # password set invalidates sessions
    assert a.set_password("a@example.com", "newpassword") is True
    assert a.get_session(tok) is None
    assert a.authenticate("a@example.com", "password1") is None
    assert a.authenticate("a@example.com", "newpassword") is not None
    assert a.delete_user(u["id"]) is True and a.list_users() == []
    # hash/verify roundtrip and malformed hash
    h = hash_password("abcdefgh")
    assert verify_password("abcdefgh", h) and not verify_password("abcdefgi", h)
    assert not verify_password("x", "garbage")
    a.close()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _client():
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    return opener, jar


def test_hosted_register_login_isolation_and_logout(tmp_path):
    auth_db = tmp_path / "auth.db"
    users_dir = tmp_path / "users"
    srv = make_server(None, port=0, hosted=True, auth_db=str(auth_db), users_dir=str(users_dir), allow_registration=True)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        # unauthenticated redirected to login
        opener_a, jar_a = _client()
        html = opener_a.open(base + "/", timeout=10).read().decode("utf-8")
        assert "Sign in" in html and "Each account gets its own isolated COVER database" in html

        # register A -> logged in, per-user DB initialized with verified pack
        data = urllib.parse.urlencode({"email": "alice@example.com", "password": "password1", "password_confirm": "password1"}).encode()
        html = opener_a.open(urllib.request.Request(base + "/register", data=data, method="POST"), timeout=10).read().decode("utf-8")
        assert "Dashboard" in html and "alice@example.com" in html and "Sign out" in html
        assert any(c.name == "cover_session" for c in jar_a)
        a = AuthStore(str(auth_db))
        users = {u["email"]: u for u in a.list_users()}
        a.close()
        alice = users["alice@example.com"]
        alice_db = users_dir / alice["id"] / "cover.db"
        assert alice_db.is_file()
        sa = Store(str(alice_db))
        assert sa.document_dir == str(users_dir / alice["id"] / "documents")
        assert not (users_dir / "documents").exists()
        assert sa.scalar("SELECT COUNT(*) FROM policy_versions") == 34
        out = add_purchase_from_dict(
            sa,
            {
                "merchant": "amazon_in",
                "order_ref": "ALICE-1",
                "ordered_at": "2027-01-05",
                "delivered_at": "2027-01-07",
                "items": [{"name": "AlicePrivateProduct", "category": "audio_headphones", "seller_type": "marketplace", "price": 100, "product_policy_tag": "amazon_replacement_7"}],
            },
        )
        compute_deadlines_for_order(sa, out["order"]["id"], as_of="2027-01-10")
        sa.close()
        dash_a = opener_a.open(base + "/", timeout=10).read().decode("utf-8")
        assert "AlicePrivateProduct" in dash_a

        # register B in separate session; cannot see Alice's data
        opener_b, jar_b = _client()
        data_b = urllib.parse.urlencode({"email": "bob@example.com", "password": "password2", "password_confirm": "password2"}).encode()
        dash_b = opener_b.open(urllib.request.Request(base + "/register", data=data_b, method="POST"), timeout=10).read().decode("utf-8")
        assert "bob@example.com" in dash_b and "AlicePrivateProduct" not in dash_b
        assert "No deadlines yet" in dash_b
        a = AuthStore(str(auth_db))
        bob = next(u for u in a.list_users() if u["email"] == "bob@example.com")
        a.close()
        assert (users_dir / bob["id"] / "cover.db").is_file()
        assert not (users_dir / "documents").exists()

        # duplicate registration -> 400; wrong login -> 401
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(urllib.request.Request(base + "/register", data=data_b, method="POST"), timeout=10)
        assert e.value.code == 400
        opener_x, _ = _client()
        bad = urllib.parse.urlencode({"email": "alice@example.com", "password": "wrongpass"}).encode()
        with pytest.raises(urllib.error.HTTPError) as e2:
            opener_x.open(urllib.request.Request(base + "/login", data=bad, method="POST"), timeout=10)
        assert e2.value.code == 401 and "Invalid email or password" in e2.value.read().decode("utf-8")

        # cross-origin POST rejected
        req = urllib.request.Request(base + "/login", data=urllib.parse.urlencode({"email": "alice@example.com", "password": "password1"}).encode(), method="POST", headers={"Origin": "http://evil.example"})
        with pytest.raises(urllib.error.HTTPError) as e3:
            opener_x.open(req, timeout=10)
        assert e3.value.code == 403

        # logout clears cookie and redirects to login; protected page requires login again
        bye = opener_a.open(base + "/logout", timeout=10).read().decode("utf-8")
        assert "Sign in" in bye
        after = opener_a.open(base + "/", timeout=10).read().decode("utf-8")
        assert "Sign in" in after
        # health endpoint public
        assert urllib.request.urlopen(base + "/healthz", timeout=10).read().decode() == "ok"
    finally:
        srv.shutdown()
        srv.server_close()


def test_hosted_registration_disabled_and_tls_validation(tmp_path):
    srv = make_server(None, port=0, hosted=True, auth_db=str(tmp_path / "a.db"), users_dir=str(tmp_path / "u"), allow_registration=False)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        page = urllib.request.urlopen(base + "/login", timeout=10).read().decode()
        assert "Registration is disabled" in page
        data = urllib.parse.urlencode({"email": "x@example.com", "password": "password1", "password_confirm": "password1"}).encode()
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(urllib.request.Request(base + "/register", data=data, method="POST"), timeout=10)
        assert e.value.code == 403
    finally:
        srv.shutdown()
        srv.server_close()
    with pytest.raises(ValueError):
        make_server(None, port=0, hosted=True, tls_cert="cert.pem", tls_key=None)
    with pytest.raises(FileNotFoundError):
        make_server(None, port=0, hosted=True, tls_cert=str(tmp_path / "missing.pem"), tls_key=str(tmp_path / "missing.key"))


def test_hosted_cli_flags_and_auth_commands(tmp_path):
    runner = CliRunner()
    r = runner.invoke(cli, ["web", "--help"], catch_exceptions=False)
    assert r.exit_code == 0 and "--hosted" in r.output and "--tls-cert" in r.output and "--no-registration" in r.output
    auth_db = tmp_path / "cli_auth.db"
    r1 = runner.invoke(cli, ["auth", "create-user", "--email", "cli@example.com", "--password", "password1", "--auth-db", str(auth_db)], catch_exceptions=False)
    assert r1.exit_code == 0 and "created user" in r1.output
    r2 = runner.invoke(cli, ["auth", "list-users", "--auth-db", str(auth_db)], catch_exceptions=False)
    assert r2.exit_code == 0 and "cli@example.com" in r2.output
    r_keep = runner.invoke(cli, ["auth", "create-user", "--email", "keep@example.com", "--password", "password2", "--auth-db", str(auth_db)], catch_exceptions=False)
    assert r_keep.exit_code == 0 and "created user" in r_keep.output
    a = AuthStore(str(auth_db))
    ids = {u["email"]: u["id"] for u in a.list_users()}
    a.close()
    users_dir = tmp_path / "users"
    (users_dir / ids["cli@example.com"] / "documents").mkdir(parents=True)
    (users_dir / ids["cli@example.com"] / "cover.db").write_bytes(b"cli")
    (users_dir / ids["cli@example.com"] / "documents" / "receipt.txt").write_text("private", encoding="utf-8")
    (users_dir / ids["keep@example.com"] / "documents").mkdir(parents=True)
    (users_dir / ids["keep@example.com"] / "cover.db").write_bytes(b"keep")
    (users_dir / ids["keep@example.com"] / "documents" / "keep.txt").write_text("keep", encoding="utf-8")
    (users_dir / "documents").mkdir(parents=True)
    (users_dir / "documents" / "shared.txt").write_text("legacy", encoding="utf-8")
    r3 = runner.invoke(cli, ["auth", "delete-user", "cli@example.com", "--auth-db", str(auth_db), "--users-dir", str(users_dir), "--delete-db"], catch_exceptions=False)
    assert r3.exit_code == 0 and "deleted user" in r3.output
    assert not (users_dir / ids["cli@example.com"]).exists()
    assert (users_dir / ids["keep@example.com"] / "cover.db").is_file()
    assert (users_dir / ids["keep@example.com"] / "documents" / "keep.txt").read_text(encoding="utf-8") == "keep"
    assert (users_dir / "documents" / "shared.txt").read_text(encoding="utf-8") == "legacy"
    a = AuthStore(str(auth_db))
    assert [u["email"] for u in a.list_users()] == ["keep@example.com"]
    a.close()
