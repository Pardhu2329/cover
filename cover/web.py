"""Minimal stdlib HTTP UI for COVER (dashboard, review queue, policies, audit, override).

Kept intentionally dependency-light (http.server + Jinja2). It is a local/reference
UI: no authentication is built in - do not expose it to untrusted networks.
"""
from __future__ import annotations

import json
import os
import re
import ssl
from datetime import date
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlparse

from jinja2 import Environment, FileSystemLoader, select_autoescape

from .auth import SESSION_TTL_SECONDS, AttemptThrottle, AuthError, AuthStore, hosted_user_db_path, normalize_email
from .corrections import override_deadline
from .paths import verified_pack_path
from .policies import import_policy_pack
from .merchants import (
    coverage_summary,
    get_request,
    list_merchants,
    list_requests,
    mark_all_requests_seen,
    mark_request_seen,
    merchant_status,
    request_merchant,
    unseen_added_requests,
)
from .monitor.semantic import MonitorError, list_policy_events, review_policy_event
from .policies import is_stale, list_policy_versions, tag_vocabulary, verified_merchant_rules
from .policy_portal import PolicySubmissionError, default_submissions_dir, list_submissions, review_submission
from .store import Store
from .util import harden_private_dir, is_loopback_host, loads, pretty_json

TEMPLATE_DIR = Path(__file__).resolve().parent / "templates"
_env = Environment(loader=FileSystemLoader(str(TEMPLATE_DIR)), autoescape=select_autoescape(["html", "xml"]))

MAX_POST_BYTES = 1_000_000
LOGIN_MAX_FAILURES = 10
LOGIN_WINDOW_SECONDS = 300
LOGIN_IP_MAX_FAILURES = 50
REGISTER_MAX_ATTEMPTS = 30
REGISTER_WINDOW_SECONDS = 3600
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; img-src 'self' data:; form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
    "Cache-Control": "no-store",
    "Pragma": "no-cache",
}


def _today(as_of: Any = None) -> date:
    if as_of is None:
        return date.today()
    return date.fromisoformat(str(as_of)[:10])


def _base_ctx(store: Store, active: str = "", *, coverage: dict[str, Any] | None = None) -> dict[str, Any]:
    summary = coverage if coverage is not None else coverage_summary(store)
    return {
        "nav_open_reviews": store.scalar("SELECT COUNT(*) FROM review_items WHERE state='open'") or 0,
        "nav_waiting_requests": summary["waiting_requests"],
        "nav_unseen_added": summary["unseen_added"],
        "added_notifications": unseen_added_requests(store),
        "active_nav": active,
        "current_user": getattr(store, "_current_user", None),
    }


def render_login(*, error: str | None = None, email: str = "", allow_registration: bool = True) -> str:
    return _env.get_template("login.html").render(error=error, email=email, allow_registration=allow_registration)


def render_register(*, error: str | None = None, email: str = "") -> str:
    return _env.get_template("register.html").render(error=error, email=email)


def render_dashboard(store: Store, *, as_of: Any = None) -> str:
    today = _today(as_of)
    coverage = coverage_summary(store)
    waiting_requests = list_requests(store, state="waiting")
    counts = {
        "orders": store.scalar("SELECT COUNT(*) FROM orders") or 0,
        "line_items": store.scalar("SELECT COUNT(*) FROM line_items") or 0,
        "current_deadlines": store.scalar("SELECT COUNT(*) FROM current_deadlines WHERE due_date IS NOT NULL") or 0,
        "open_reviews": store.scalar("SELECT COUNT(*) FROM review_items WHERE state='open'") or 0,
        "pending_policy_events": store.scalar("SELECT COUNT(*) FROM policy_change_events WHERE review_state='pending'") or 0,
        "pending_reminders": store.scalar("SELECT COUNT(*) FROM reminders WHERE state='pending'") or 0,
        "claims": store.scalar("SELECT COUNT(*) FROM claims") or 0,
        "policy_versions": store.scalar("SELECT COUNT(*) FROM policy_versions") or 0,
    }
    deadlines = store.current_deadlines()
    for d in deadlines:
        if d.get("due_date"):
            try:
                d["days_left"] = (date.fromisoformat(str(d["due_date"])[:10]) - today).days
            except ValueError:
                d["days_left"] = None
        else:
            d["days_left"] = None
    claims = store.all("SELECT * FROM claims ORDER BY created_at DESC LIMIT 5")
    tpl = _env.get_template("dashboard.html")
    return tpl.render(
        **_base_ctx(store, "dashboard", coverage=coverage),
        counts=counts,
        deadlines=deadlines,
        claims=claims,
        coverage=coverage,
        waiting_requests=waiting_requests,
    )


def render_reviews(store: Store) -> str:
    reviews = store.open_reviews()
    for r in reviews:
        payload = loads(r.get("payload"), {}) or {}
        facts = payload.get("facts") if isinstance(payload, dict) else None
        merchant = facts.get("merchant") if isinstance(facts, dict) else None
        hint = None
        if merchant and r.get("reason") in ("no_policy", "product_policy_tag_unknown"):
            # Only offer a coverage request when the merchant isn't already verified
            # (a verified merchant with an unknown tag needs the tag chooser instead).
            status = merchant_status(store, merchant)
            if not status["verified"]:
                hint = status["slug"]
        r["request_merchant_hint"] = hint
    events = list_policy_events(store, state="pending")
    tpl = _env.get_template("reviews.html")
    return tpl.render(**_base_ctx(store, "reviews"), reviews=reviews, events=events)


def render_merchants(
    store: Store,
    *,
    prefill_name: str = "",
    notice: str | None = None,
    notice_merchant: str | None = None,
) -> str:
    all_merchants = list_merchants(store)
    verified = [m for m in all_merchants if m["verified"]]
    pending = [m for m in all_merchants if not m["verified"]]
    requests = list_requests(store)
    notice_info = merchant_status(store, notice_merchant) if notice_merchant else None
    tpl = _env.get_template("merchants.html")
    return tpl.render(
        **_base_ctx(store, "merchants"),
        verified=verified,
        pending=pending,
        requests=requests,
        prefill_name=prefill_name,
        notice=notice,
        notice_info=notice_info,
    )


def render_requests(store: Store) -> str:
    requests = list_requests(store)
    tpl = _env.get_template("requests.html")
    return tpl.render(
        **_base_ctx(store, "requests"),
        requests=requests,
        waiting_count=sum(1 for r in requests if r["state"] == "waiting"),
        added_count=sum(1 for r in requests if r["state"] == "added"),
    )


def render_request_wait(store: Store, request_id: str) -> str | None:
    req = get_request(store, request_id)
    if not req:
        return None
    merchant = merchant_status(store, req["merchant_slug"])
    added = req["state"] == "added"
    tags = tag_vocabulary(store, req["merchant_slug"]) if added else []
    rules = verified_merchant_rules(store, req["merchant_slug"]) if added else []
    tpl = _env.get_template("wait.html")
    return tpl.render(
        **_base_ctx(store, "requests"),
        req=req,
        merchant=merchant,
        tags=tags,
        rules=rules,
        state=req["state"],
    )


def render_deadline(store: Store, deadline_id: str, *, as_of: Any = None) -> str | None:
    row = store.one("SELECT * FROM deadline_versions WHERE id=?", (deadline_id,))
    if not row:
        return None
    versions = store.all(
        "SELECT * FROM deadline_versions WHERE line_item_id=? AND kind=? ORDER BY version_seq",
        (row["line_item_id"], row["kind"]),
    )
    line_item = store.get_line_item(row["line_item_id"])
    audit = []
    for a in store.audit_list(limit=500):
        if a.get("entity_id") in {v["id"] for v in versions} or any(v["id"] in (a.get("details") or "") for v in versions):
            audit.append(a)
    trace = loads(row.get("rule_trace"), {})
    tpl = _env.get_template("deadline.html")
    return tpl.render(**_base_ctx(store, "dashboard"), deadline=row, versions=versions, line_item=line_item, audit=audit, trace_json=pretty_json(trace))


def render_not_found(store: Store, heading: str, message: str, ref: str | None = None) -> str:
    tpl = _env.get_template("not_found.html")
    return tpl.render(**_base_ctx(store), heading=heading, message=message, ref=ref)


def deadline_not_found_message() -> str:
    return (
        "This deadline link doesn't exist in the current database. Deadline IDs are regenerated "
        "when cover.db is recreated, so links from an older demo database will not resolve. "
        "Go back to the dashboard and open a current deadline."
    )


def render_policies(store: Store, *, as_of: Any = None) -> str:
    today = _today(as_of)
    rows = list_policy_versions(store)
    for r in rows:
        r["stale"] = is_stale(r, today)
    tpl = _env.get_template("policies.html")
    return tpl.render(**_base_ctx(store, "policies"), policies=rows)


def render_audit(store: Store, limit: int = 200) -> str:
    events = store.audit_list(limit=limit)
    tpl = _env.get_template("audit.html")
    return tpl.render(**_base_ctx(store, "audit"), events=events)


def render_contribute(store: Store, *, submissions_dir: str | None = None, notice: str | None = None) -> str:
    submissions = list_submissions(submissions_dir or default_submissions_dir())
    tpl = _env.get_template("contribute.html")
    return tpl.render(**_base_ctx(store, "contribute"), submissions=submissions, notice=notice)


class CoverRequestHandler(BaseHTTPRequestHandler):
    server_version = "COVER"
    protocol_version = "HTTP/1.1"
    timeout = 30

    def version_string(self) -> str:  # do not advertise Python version
        return "COVER"

    def log_message(self, fmt: str, *args: Any) -> None:  # quiet by default
        return

    def end_headers(self) -> None:
        headers = dict(SECURITY_HEADERS)
        if getattr(self.server, "secure_cookies", False) or getattr(self.server, "tls_context", None) is not None:
            headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        headers.update(getattr(self, "_response_headers", None) or {})
        for name, value in headers.items():
            self.send_header(name, value)
        self._response_headers = {}
        super().end_headers()

    def _send_html(self, html: str, status: int = 200, headers: dict[str, str] | None = None) -> None:
        data = html.encode("utf-8")
        self._response_headers = dict(headers or {})
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_text(self, text: str, status: int = 200, headers: dict[str, str] | None = None) -> None:
        data = text.encode("utf-8")
        self._response_headers = dict(headers or {})
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _redirect(self, location: str) -> None:
        self._response_headers = {}
        self.send_response(303)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _redirect_with_cookie(self, location: str, token: str | None = None, *, clear: bool = False) -> None:
        self._response_headers = {}
        self.send_response(303)
        self.send_header("Location", location)
        if token is not None or clear:
            self.send_header("Set-Cookie", self._cookie_header(token or "", clear=clear))
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _internal_error(self, exc: Exception) -> None:
        if getattr(self.server, "hosted", False):
            # Do not leak exception messages, paths or SQL details to hosted users.
            self._send_text("internal error", 500)
        else:
            self._send_text(f"internal error: {type(exc).__name__}: {exc}", 500)

    # -- hosted auth helpers (P4-05) ---------------------------------------
    def _cookies(self) -> SimpleCookie:
        c = SimpleCookie()
        try:
            c.load(self.headers.get("Cookie", ""))
        except Exception:  # noqa: BLE001
            pass
        return c

    def _session_token(self) -> str | None:
        c = self._cookies()
        m = c.get("cover_session")
        return m.value if m is not None and m.value else None

    def _hosted_user(self) -> dict[str, Any] | None:
        if not getattr(self.server, "hosted", False):
            return None
        token = self._session_token()
        if not token:
            return None
        auth = AuthStore(self.server.auth_db)
        try:
            return auth.get_session(token)
        finally:
            auth.close()

    def _cookie_header(self, token: str, *, clear: bool = False) -> str:
        parts = [f"cover_session={'' if clear else token}", "Path=/", "HttpOnly", "SameSite=Lax"]
        parts.append("Max-Age=0" if clear else f"Max-Age={SESSION_TTL_SECONDS}")
        if getattr(self.server, "secure_cookies", False):
            parts.append("Secure")
        return "; ".join(parts)

    def _cookie_header(self, token: str, *, clear: bool = False) -> str:
        parts = [f"cover_session={'' if clear else token}", "Path=/", "HttpOnly", "SameSite=Lax"]
        parts.append("Max-Age=0" if clear else f"Max-Age={SESSION_TTL_SECONDS}")
        if clear:
            parts.append("Expires=Thu, 01 Jan 1970 00:00:00 GMT")
        if getattr(self.server, "secure_cookies", False):
            parts.append("Secure")
        return "; ".join(parts)

    def _same_origin_ok(self) -> bool:
        if not getattr(self.server, "hosted", False):
            return True
        fetch_site = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
        if fetch_site and fetch_site not in ("same-origin", "none"):
            return False
        origin = self.headers.get("Origin") or self.headers.get("Referer") or ""
        if not origin:
            # Non-browser clients (tests/curl) omit Origin. Browser CSRF is still
            # blocked by SameSite=Lax cookies + the Sec-Fetch-Site check above.
            return True
        host = (self.headers.get("Host") or "").strip().lower()
        if not host:
            return False
        try:
            parsed = urlparse(origin)
            return parsed.scheme in ("http", "https") and parsed.netloc.strip().lower() == host
        except Exception:  # noqa: BLE001
            return False

    def _actor(self, store: Store) -> str:
        user = getattr(store, "_current_user", None)
        return str((user or {}).get("email") or "web-ui")

    def _client_ip(self) -> str:
        try:
            return str(self.client_address[0])
        except Exception:  # noqa: BLE001
            return "unknown"

    def _submissions_dir(self, store: Store) -> str:
        """Hosted accounts only see their own policy-submission queue."""
        if getattr(self.server, "hosted", False):
            return str(Path(store.path).parent / "policy_submissions")
        return getattr(self.server, "submissions_dir", None) or default_submissions_dir()

    def _store_for_request(self) -> Store | None:
        if not getattr(self.server, "hosted", False):
            return Store(self.server.db_path)  # type: ignore[attr-defined]
        user = self._hosted_user()
        if not user:
            return None
        db_path = hosted_user_db_path(self.server.users_dir, user["id"])
        harden_private_dir(db_path.parent)
        s = Store(str(db_path))
        if (s.scalar("SELECT COUNT(*) FROM policy_versions") or 0) == 0:
            try:
                import_policy_pack(s, str(verified_pack_path()), actor=f"hosted-init:{user['email']}")
            except Exception:
                s.close()
                raise
        s._current_user = {k: v for k, v in user.items() if k != "session_token_hash"}  # type: ignore[attr-defined]
        return s

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        qs = parse_qs(parsed.query)
        hosted = bool(getattr(self.server, "hosted", False))
        if hosted:
            if path == "/healthz":
                return self._send_text("ok")
            if path == "/logout":
                token = self._session_token()
                if token:
                    auth = AuthStore(self.server.auth_db)
                    try:
                        auth.delete_session(token)
                    finally:
                        auth.close()
                return self._redirect_with_cookie("/login", clear=True)
            if path in ("/login", "/register"):
                if self._hosted_user():
                    return self._redirect("/")
                if path == "/login":
                    return self._send_html(render_login(allow_registration=bool(self.server.allow_registration)))
                if not self.server.allow_registration:
                    return self._send_text("registration is disabled on this server", 403)
                return self._send_html(render_register())
            if not self._hosted_user():
                return self._redirect("/login")
        try:
            store = self._store_for_request()
        except Exception as exc:  # noqa: BLE001
            return self._internal_error(exc)
        if store is None:
            return self._redirect("/login")
        try:
            if path == "/":
                self._send_html(render_dashboard(store))
            elif path == "/reviews":
                self._send_html(render_reviews(store))
            elif path == "/policies":
                self._send_html(render_policies(store))
            elif path == "/audit":
                self._send_html(render_audit(store))
            elif path == "/contribute":
                notice = (qs.get("notice") or [None])[0]
                self._send_html(render_contribute(store, submissions_dir=self._submissions_dir(store), notice=notice))
            elif path == "/merchants":
                self._send_html(
                    render_merchants(
                        store,
                        prefill_name=(qs.get("name") or [""])[0][:120],
                        notice=(qs.get("notice") or [None])[0],
                        notice_merchant=(qs.get("merchant") or [None])[0],
                    )
                )
            elif path == "/requests":
                self._send_html(render_requests(store))
            elif path.startswith("/requests/"):
                rid = unquote(path.split("/", 2)[2])
                html = render_request_wait(store, rid)
                if html is None:
                    self._send_html(
                        render_not_found(
                            store,
                            "Coverage request not found",
                            "This waitlist request doesn't exist in the current database. Browse merchants to request coverage for a website or app.",
                            ref=rid,
                        ),
                        404,
                    )
                else:
                    self._send_html(html)
            elif path.startswith("/deadlines/"):
                did = unquote(path.split("/", 2)[2])
                html = render_deadline(store, did)
                if html is None:
                    self._send_html(
                        render_not_found(store, "Deadline not found", deadline_not_found_message(), ref=did),
                        404,
                    )
                else:
                    self._send_html(html)
            else:
                self._send_html(
                    render_not_found(store, "Page not found", "That page does not exist. Use the navigation to continue.", ref=path),
                    404,
                )
        except Exception as exc:  # noqa: BLE001
            self._internal_error(exc)
        finally:
            store.close()

    def do_POST(self) -> None:  # noqa: N802
        self._response_headers = {}
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            return self._send_text("invalid content length", 400)
        if length < 0:
            return self._send_text("invalid content length", 400)
        if length > MAX_POST_BYTES:
            self.close_connection = True
            return self._send_text("request body too large", 413, headers={"Connection": "close"})
        raw = self.rfile.read(length).decode("utf-8", errors="replace") if length else ""
        form = parse_qs(raw)
        path = urlparse(self.path).path.rstrip("/")
        hosted = bool(getattr(self.server, "hosted", False))
        if hosted:
            if not self._same_origin_ok():
                return self._send_text("cross-origin request rejected", 403)
            auth = AuthStore(self.server.auth_db)
            try:
                if path == "/login":
                    email = (form.get("email") or [""])[0]
                    password = (form.get("password") or [""])[0]
                    client_ip = self._client_ip()
                    email_key = f"{client_ip}|{normalize_email(email)[:254]}"
                    ip_key = f"login-ip|{client_ip}"
                    retry = max(
                        self.server.login_throttle.retry_after(email_key),
                        self.server.login_ip_throttle.retry_after(ip_key),
                    )
                    if retry:
                        return self._send_text(
                            "Too many sign-in attempts. Try again later.",
                            429,
                            headers={"Retry-After": str(retry)},
                        )
                    user = auth.authenticate(email, password)
                    if not user:
                        self.server.login_throttle.record_failure(email_key)
                        self.server.login_ip_throttle.record_failure(ip_key)
                        return self._send_html(
                            render_login(error="Invalid email or password", email=email[:254], allow_registration=bool(self.server.allow_registration)),
                            401,
                        )
                    self.server.login_throttle.reset(email_key)
                    old_token = self._session_token()
                    if old_token:
                        auth.delete_session(old_token)
                    token = auth.create_session(user["id"])
                    return self._redirect_with_cookie("/", token)
                if path == "/register":
                    if not self.server.allow_registration:
                        return self._send_text("registration is disabled on this server", 403)
                    reg_key = f"register-ip|{self._client_ip()}"
                    retry = self.server.register_throttle.retry_after(reg_key)
                    if retry:
                        return self._send_text(
                            "Too many registration attempts. Try again later.",
                            429,
                            headers={"Retry-After": str(retry)},
                        )
                    self.server.register_throttle.record_failure(reg_key)
                    email = (form.get("email") or [""])[0]
                    password = (form.get("password") or [""])[0]
                    confirm = (form.get("password_confirm") or [""])[0]
                    if password != confirm:
                        return self._send_html(render_register(error="Passwords do not match", email=email[:254]), 400)
                    try:
                        user = auth.create_user(email, password)
                    except AuthError as exc:
                        return self._send_html(render_register(error=str(exc), email=email[:254]), 400)
                    token = auth.create_session(user["id"])
                    return self._redirect_with_cookie("/", token)
                if path == "/logout":
                    auth.delete_session(self._session_token())
                    return self._redirect_with_cookie("/login", clear=True)
                if not self._hosted_user():
                    return self._redirect("/login")
            finally:
                auth.close()
        try:
            store = self._store_for_request()
        except Exception as exc:  # noqa: BLE001
            return self._internal_error(exc)
        if store is None:
            return self._redirect("/login")
        try:
            actor = self._actor(store)
            if path == "/merchants/request":
                name = (form.get("name") or [""])[0]
                website = (form.get("website") or [""])[0]
                note = (form.get("note") or [""])[0]
                try:
                    res = request_merchant(store, name, display_name=name, website=website, note=note, actor=actor)
                except ValueError as exc:
                    return self._send_text(f"request rejected: {exc}", 400)
                if res["already_verified"]:
                    slug = res["merchant"]["slug"]
                    return self._redirect(f"/merchants?notice=already_verified&merchant={quote(slug)}")
                rid = res["request"]["id"]
                return self._redirect(f"/requests/{rid}")
            if path == "/requests/notify/dismiss":
                mark_all_requests_seen(store, actor=actor)
                return self._redirect("/")
            m = re.fullmatch(r"/requests/([^/]+)/dismiss", path)
            if m:
                rid = unquote(m.group(1))
                req = get_request(store, rid)
                if not req:
                    return self._send_text("request not found", 404)
                mark_request_seen(store, rid, actor=actor)
                return self._redirect(f"/requests/{rid}")
            m = re.fullmatch(r"/deadlines/([^/]+)/override", path)
            if m:
                did = unquote(m.group(1))
                row = store.one("SELECT * FROM deadline_versions WHERE id=?", (did,))
                if not row:
                    return self._send_text("deadline not found", 404)
                line_item_id = (form.get("line_item_id") or [row["line_item_id"]])[0]
                kind = (form.get("kind") or [row["kind"]])[0]
                due = (form.get("due_date") or [""])[0]
                reason = (form.get("reason") or [""])[0]
                evidence = (form.get("evidence") or [None])[0] or None
                if line_item_id != row["line_item_id"] or kind.upper() != str(row["kind"]).upper():
                    return self._send_text("override rejected: line item/kind mismatch", 400)
                try:
                    new_row = override_deadline(store, line_item_id, kind, due, reason, evidence=evidence, actor=actor)
                except ValueError as exc:
                    return self._send_text(f"override rejected: {exc}", 400)
                return self._redirect(f"/deadlines/{did}")
            m = re.fullmatch(r"/reviews/([^/]+)/resolve", path)
            if m:
                rid = unquote(m.group(1))
                note = (form.get("note") or ["resolved via web UI"])[0]
                store.resolve_review(rid, note)
                store.audit(actor, "review.resolved", "review_item", rid, {"note": note})
                return self._redirect("/reviews")
            m = re.fullmatch(r"/contribute/([^/]+)/(approve|reject)", path)
            if m:
                sid, action = unquote(m.group(1)), m.group(2)
                reviewer = actor if hosted else ((form.get("reviewer") or ["web-reviewer"])[0] or "web-reviewer")
                note = (form.get("note") or [None])[0] or None
                try:
                    review_submission(
                        sid,
                        approve=(action == "approve"),
                        reviewer=reviewer,
                        note=note,
                        submissions_dir=self._submissions_dir(store),
                        store=store if action == "approve" else None,
                        actor=actor,
                    )
                except PolicySubmissionError as exc:
                    return self._send_text(f"submission review rejected: {exc}", 400)
                return self._redirect(f"/contribute?notice={action}d")
            m = re.fullmatch(r"/policy/events/([^/]+)/(approve|reject)", path)
            if m:
                eid, action = unquote(m.group(1)), m.group(2)
                eff = (form.get("effective_from") or [None])[0] or None
                reviewer = actor if hosted else "web-ui"
                try:
                    review_policy_event(store, eid, approve=(action == "approve"), effective_from=eff, reviewer=reviewer)
                except MonitorError as exc:
                    return self._send_text(f"policy review rejected: {exc}", 400)
                return self._redirect("/reviews")
            self._send_text("not found", 404)
        except Exception as exc:  # noqa: BLE001
            self._internal_error(exc)
        finally:
            store.close()


class CoverHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 64

    def __init__(
        self,
        server_address: tuple[str, int],
        db_path: str | None,
        submissions_dir: str | None = None,
        *,
        hosted: bool = False,
        auth_db: str | None = None,
        users_dir: str | None = None,
        allow_registration: bool = True,
        secure_cookies: bool = False,
        tls_context: ssl.SSLContext | None = None,
    ):
        self.db_path = db_path
        self.submissions_dir = submissions_dir or default_submissions_dir()
        self.hosted = bool(hosted)
        self.auth_db = auth_db or (str(Path(db_path).with_name("cover_auth.db")) if db_path else "cover_auth.db")
        self.users_dir = users_dir or "cover_users"
        self.allow_registration = bool(allow_registration)
        self.tls_context = tls_context
        self.secure_cookies = bool(secure_cookies or tls_context is not None)
        self.login_throttle = AttemptThrottle(LOGIN_MAX_FAILURES, LOGIN_WINDOW_SECONDS)
        self.login_ip_throttle = AttemptThrottle(LOGIN_IP_MAX_FAILURES, LOGIN_WINDOW_SECONDS)
        self.register_throttle = AttemptThrottle(REGISTER_MAX_ATTEMPTS, REGISTER_WINDOW_SECONDS)
        if self.hosted:
            harden_private_dir(self.users_dir)
        super().__init__(server_address, CoverRequestHandler)

    def get_request(self):  # type: ignore[override]
        sock, addr = super().get_request()
        if self.tls_context is not None:
            try:
                sock = self.tls_context.wrap_socket(sock, server_side=True)
            except Exception:
                try:
                    sock.close()
                except OSError:
                    pass
                raise
        return sock, addr


def make_server(
    db_path: str | None = None,
    host: str = "127.0.0.1",
    port: int = 0,
    submissions_dir: str | None = None,
    *,
    hosted: bool = False,
    auth_db: str | None = None,
    users_dir: str | None = None,
    allow_registration: bool = True,
    secure_cookies: bool = False,
    tls_cert: str | None = None,
    tls_key: str | None = None,
    allow_insecure_bind: bool = False,
) -> CoverHTTPServer:
    if not hosted and not db_path:
        db_path = "cover.db"
    if not hosted and not allow_insecure_bind and not is_loopback_host(host):
        raise ValueError(
            "refusing to expose the no-auth local web UI on a non-loopback host; "
            "use hosted mode with auth/TLS, or explicitly opt in with --allow-insecure-bind"
        )
    tls_context: ssl.SSLContext | None = None
    if tls_cert or tls_key:
        if not tls_cert or not tls_key:
            raise ValueError("both tls_cert and tls_key are required for TLS")
        tls_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls_context.minimum_version = ssl.TLSVersion.TLSv1_2
        tls_context.load_cert_chain(certfile=tls_cert, keyfile=tls_key)
    return CoverHTTPServer(
        (host, port),
        db_path,
        submissions_dir=submissions_dir,
        hosted=hosted,
        auth_db=auth_db,
        users_dir=users_dir,
        allow_registration=allow_registration,
        secure_cookies=secure_cookies,
        tls_context=tls_context,
    )


def serve(
    db_path: str | None = None,
    host: str = "127.0.0.1",
    port: int = 8765,
    *,
    hosted: bool = False,
    auth_db: str | None = None,
    users_dir: str | None = None,
    allow_registration: bool = True,
    secure_cookies: bool = False,
    tls_cert: str | None = None,
    tls_key: str | None = None,
    allow_insecure_bind: bool = False,
) -> None:
    srv = make_server(
        db_path,
        host,
        port,
        hosted=hosted,
        auth_db=auth_db,
        users_dir=users_dir,
        allow_registration=allow_registration,
        secure_cookies=secure_cookies,
        tls_cert=tls_cert,
        tls_key=tls_key,
        allow_insecure_bind=allow_insecure_bind,
    )
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
