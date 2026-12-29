"""Read-only IMAP ingestion: fetch raw RFC822 messages and feed the normal pipeline.

No third-party dependency (stdlib ``imaplib``). Credentials are supplied via
environment variables (never stored); messages are treated exactly like .eml
files, so clustering, dedupe, attachments, review items and deadlines behave
identically. Use an app-specific password (e.g. Gmail) and a narrow ``search``
criteria string; nothing is marked read or deleted (SELECT is readonly).
"""
from __future__ import annotations

import imaplib
import ssl as ssl_module
from typing import Any, Callable

from ..store import Store
from .pipeline import ingest_eml_bytes

IMAP_TIMEOUT_SECONDS = 30


class ImapError(RuntimeError):
    """IMAP connection / authentication / protocol failure."""


def _default_factory(host: str, port: int, use_ssl: bool, timeout: int):
    if use_ssl:
        return imaplib.IMAP4_SSL(host, port, ssl_context=ssl_module.create_default_context(), timeout=timeout)
    return imaplib.IMAP4(host, port, timeout=timeout)


def fetch_imap_messages(
    *,
    host: str,
    username: str,
    password: str,
    port: int = 993,
    mailbox: str = "INBOX",
    search: str = "ALL",
    limit: int = 50,
    use_ssl: bool = True,
    timeout: int = IMAP_TIMEOUT_SECONDS,
    imap_factory: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Fetch up to ``limit`` newest messages matching ``search`` (raw bytes, oldest→newest)."""
    if not host or not username:
        raise ImapError("host and username are required")
    if not password:
        raise ImapError("IMAP password is required (set the environment variable, e.g. COVER_IMAP_PASSWORD)")
    if imap_factory is not None:
        conn = imap_factory(host, port, timeout=timeout)
    else:
        conn = _default_factory(host, port, use_ssl, timeout)
    try:
        try:
            conn.login(username, password)
        except Exception as exc:  # noqa: BLE001
            raise ImapError(f"IMAP login failed: {exc}") from exc
        typ, _ = conn.select(mailbox, readonly=True)
        if typ != "OK":
            raise ImapError(f"cannot select mailbox {mailbox!r}")
        criteria = (search or "ALL").split()
        typ, data = conn.search(None, *criteria)
        if typ != "OK":
            raise ImapError("IMAP search failed")
        raw_ids = (data[0] if data else b"") or b""
        if isinstance(raw_ids, str):
            raw_ids = raw_ids.encode("ascii", "ignore")
        ids = raw_ids.split()
        if limit and limit > 0:
            ids = ids[-limit:]
        messages: list[bytes] = []
        for mid in ids:
            typ, parts = conn.fetch(mid, "(RFC822)")
            if typ != "OK":
                continue
            raw = None
            for part in parts or []:
                if isinstance(part, tuple) and len(part) >= 2:
                    raw = part[1]
                    break
            if raw is None:
                continue
            if isinstance(raw, str):
                raw = raw.encode("utf-8", "replace")
            messages.append(bytes(raw))
        return {"messages": messages, "matched_ids": len(raw_ids.split()), "fetched_ids": len(ids), "mailbox": mailbox, "search": " ".join(criteria)}
    finally:
        try:
            conn.logout()
        except Exception:  # noqa: BLE001
            pass


def ingest_imap(
    store: Store,
    *,
    host: str,
    username: str,
    password: str,
    port: int = 993,
    mailbox: str = "INBOX",
    search: str = "ALL",
    limit: int = 50,
    use_ssl: bool = True,
    actor: str = "imap",
    as_of: Any = None,
    imap_factory: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    fetched = fetch_imap_messages(
        host=host, username=username, password=password, port=port, mailbox=mailbox, search=search, limit=limit, use_ssl=use_ssl, imap_factory=imap_factory
    )
    results: list[dict[str, Any]] = []
    for idx, raw in enumerate(fetched["messages"]):
        label = f"imap:{mailbox}#{idx + 1}"
        try:
            results.append(ingest_eml_bytes(store, raw, filename=label, actor=actor, as_of=as_of))
        except Exception as exc:  # noqa: BLE001 - one bad message must not abort the sync
            results.append({"status": "rejected", "filename": label, "error": str(exc), "issues": [str(exc)], "review_item_ids": []})
    statuses: dict[str, int] = {}
    for r in results:
        statuses[r["status"]] = statuses.get(r["status"], 0) + 1
    return {
        "mailbox": fetched["mailbox"],
        "search": fetched["search"],
        "matched_ids": fetched["matched_ids"],
        "fetched": len(fetched["messages"]),
        "statuses": statuses,
        "results": results,
        "line_items_created": sum(len(r.get("line_items_created") or []) for r in results),
        "entitlements_created": sum(len(r.get("entitlements_created") or []) for r in results),
        "documents_added": sum(len(r.get("documents_added") or []) for r in results),
        "deadlines_created": sum(len(r.get("deadlines_created") or []) for r in results),
        "review_items": sum(len(r.get("review_item_ids") or []) for r in results),
    }
