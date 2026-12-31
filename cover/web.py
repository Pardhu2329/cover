"""Minimal stdlib HTTP UI for COVER (dashboard, review queue, policies, audit, override).

Kept intentionally dependency-light (http.server + Jinja2). It is a local/reference
UI: no authentication is built in - do not expose it to untrusted networks.
"""
from __future__ import annotations

import json
import os
import re
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlparse

from jinja2 import Environment, FileSystemLoader, select_autoescape

from .corrections import override_deadline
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
from .util import loads, pretty_json

TEMPLATE_DIR = Path(__file__).resolve().parent / "templates"
_env = Environment(loader=FileSystemLoader(str(TEMPLATE_DIR)), autoescape=select_autoescape(["html", "xml"]))


def _today(as_of: Any = None) -> date:
    if as_of is None:
        return date.today()
    return date.fromisoformat(str(as_of)[:10])


def _base_ctx(store: Store, active: str = "") -> dict[str, Any]:
    summary = coverage_summary(store)
    return {
        "nav_open_reviews": store.scalar("SELECT COUNT(*) FROM review_items WHERE state='open'") or 0,
        "nav_waiting_requests": summary["waiting_requests"],
        "nav_unseen_added": summary["unseen_added"],
        "added_notifications": unseen_added_requests(store),
        "active_nav": active,
    }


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
        **_base_ctx(store, "dashboard"),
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
    verified = list_merchants(store, status="verified")
    pending = list_merchants(store, status="pending")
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
    server_version = "COVER/0.1"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: Any) -> None:  # quiet by default
        return

    def _send_html(self, html: str, status: int = 200) -> None:
        data = html.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_text(self, text: str, status: int = 200) -> None:
        data = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _redirect(self, location: str) -> None:
        self.send_response(303)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        store = Store(self.server.db_path)  # type: ignore[attr-defined]
        try:
            parsed = urlparse(self.path)
            path = parsed.path.rstrip("/") or "/"
            qs = parse_qs(parsed.query)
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
                self._send_html(render_contribute(store, submissions_dir=getattr(self.server, "submissions_dir", None), notice=notice))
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
            self._send_text(f"internal error: {type(exc).__name__}: {exc}", 500)
        finally:
            store.close()

    def do_POST(self) -> None:  # noqa: N802
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            length = 0
        raw = self.rfile.read(min(length, 1_000_000)).decode("utf-8", errors="replace") if length else ""
        form = parse_qs(raw)
        path = urlparse(self.path).path.rstrip("/")
        store = Store(self.server.db_path)  # type: ignore[attr-defined]
        try:
            if path == "/merchants/request":
                name = (form.get("name") or [""])[0]
                website = (form.get("website") or [""])[0]
                note = (form.get("note") or [""])[0]
                try:
                    res = request_merchant(store, name, display_name=name, website=website, note=note, actor="web-ui")
                except ValueError as exc:
                    return self._send_text(f"request rejected: {exc}", 400)
                if res["already_verified"]:
                    slug = res["merchant"]["slug"]
                    return self._redirect(f"/merchants?notice=already_verified&merchant={quote(slug)}")
                rid = res["request"]["id"]
                return self._redirect(f"/requests/{rid}")
            if path == "/requests/notify/dismiss":
                mark_all_requests_seen(store, actor="web-ui")
                return self._redirect("/")
            m = re.fullmatch(r"/requests/([^/]+)/dismiss", path)
            if m:
                rid = unquote(m.group(1))
                req = get_request(store, rid)
                if not req:
                    return self._send_text("request not found", 404)
                mark_request_seen(store, rid, actor="web-ui")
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
                try:
                    new_row = override_deadline(store, line_item_id, kind, due, reason, evidence=evidence, actor="web-ui")
                except ValueError as exc:
                    return self._send_text(f"override rejected: {exc}", 400)
                return self._redirect(f"/deadlines/{did}")
            m = re.fullmatch(r"/reviews/([^/]+)/resolve", path)
            if m:
                rid = unquote(m.group(1))
                note = (form.get("note") or ["resolved via web UI"])[0]
                store.resolve_review(rid, note)
                store.audit("web-ui", "review.resolved", "review_item", rid, {"note": note})
                return self._redirect("/reviews")
            m = re.fullmatch(r"/contribute/([^/]+)/(approve|reject)", path)
            if m:
                sid, action = unquote(m.group(1)), m.group(2)
                reviewer = (form.get("reviewer") or ["web-reviewer"])[0] or "web-reviewer"
                note = (form.get("note") or [None])[0] or None
                try:
                    review_submission(
                        sid,
                        approve=(action == "approve"),
                        reviewer=reviewer,
                        note=note,
                        submissions_dir=getattr(self.server, "submissions_dir", None),
                        store=store if action == "approve" else None,
                        actor="web-ui",
                    )
                except PolicySubmissionError as exc:
                    return self._send_text(f"submission review rejected: {exc}", 400)
                return self._redirect(f"/contribute?notice={action}d")
            m = re.fullmatch(r"/policy/events/([^/]+)/(approve|reject)", path)
            if m:
                eid, action = unquote(m.group(1)), m.group(2)
                eff = (form.get("effective_from") or [None])[0] or None
                try:
                    review_policy_event(store, eid, approve=(action == "approve"), effective_from=eff, reviewer="web-ui")
                except MonitorError as exc:
                    return self._send_text(f"policy review rejected: {exc}", 400)
                return self._redirect("/reviews")
            self._send_text("not found", 404)
        except Exception as exc:  # noqa: BLE001
            self._send_text(f"internal error: {type(exc).__name__}: {exc}", 500)
        finally:
            store.close()


class CoverHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, server_address: tuple[str, int], db_path: str, submissions_dir: str | None = None):
        self.db_path = db_path
        self.submissions_dir = submissions_dir or default_submissions_dir()
        super().__init__(server_address, CoverRequestHandler)


def make_server(db_path: str, host: str = "127.0.0.1", port: int = 0, submissions_dir: str | None = None) -> CoverHTTPServer:
    return CoverHTTPServer((host, port), db_path, submissions_dir=submissions_dir)


def serve(db_path: str, host: str = "127.0.0.1", port: int = 8765) -> None:
    srv = make_server(db_path, host, port)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
