"""SQLite storage, migrations and append-only audit/review helpers.

Design notes
------------
* SQLite (stdlib ``sqlite3``) is deliberate: local-first single-writer mode needs
  zero ops, one file, backup = copy. Repository code isolates SQL so a Postgres
  adapter can be added for hosted mode later (see docs/DESIGN_QA.md Q20 Round 1).
* Deadline rows, audit rows and correction records are append-only. "Current"
  deadline is derived via the ``current_deadlines`` view (max version_seq per
  line_item + kind) — rows are never UPDATEd or DELETEd by application logic.
"""
from __future__ import annotations

import os
import re
import sqlite3
from contextlib import contextmanager
from typing import Any, Iterable

from .util import canonical_json, harden_private_dir, harden_private_file, new_id, utcnow

SCHEMA_V1 = r"""
CREATE TABLE orders (
    id TEXT PRIMARY KEY,
    merchant TEXT NOT NULL,
    order_ref TEXT,
    invoice_no TEXT,
    currency TEXT NOT NULL DEFAULT 'INR',
    ordered_at TEXT,
    total_cents INTEGER,
    status TEXT NOT NULL DEFAULT 'active',
    created_at TEXT NOT NULL,
    UNIQUE (merchant, order_ref)
);

CREATE TABLE line_items (
    id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    position INTEGER NOT NULL DEFAULT 0,
    raw_name TEXT NOT NULL,
    product_name TEXT NOT NULL,
    model TEXT,
    sku TEXT,
    gtin TEXT,
    category TEXT,
    category_raw TEXT,
    seller_type TEXT,
    promo_tag TEXT,
    region TEXT,
    quantity INTEGER NOT NULL DEFAULT 1,
    unit_price_cents INTEGER,
    currency TEXT,
    serial TEXT,
    match_method TEXT,
    match_confidence REAL,
    needs_review INTEGER NOT NULL DEFAULT 0,
    review_reasons TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE delivery_events (
    id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    line_item_id TEXT REFERENCES line_items(id) ON DELETE CASCADE,
    delivered_at TEXT NOT NULL,
    source TEXT NOT NULL,
    evidence TEXT,
    confirmed INTEGER NOT NULL DEFAULT 0,
    note TEXT,
    recorded_at TEXT NOT NULL
);

CREATE TABLE documents (
    id TEXT PRIMARY KEY,
    order_id TEXT REFERENCES orders(id) ON DELETE SET NULL,
    sha256 TEXT NOT NULL UNIQUE,
    filename TEXT,
    kind TEXT NOT NULL,
    source TEXT,
    stored_path TEXT,
    size_bytes INTEGER,
    received_at TEXT NOT NULL
);

CREATE TABLE policy_versions (
    id TEXT PRIMARY KEY,
    policy_key TEXT NOT NULL,
    version INTEGER NOT NULL,
    merchant TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '*',
    seller_type TEXT NOT NULL DEFAULT '*',
    channel TEXT NOT NULL DEFAULT '*',
    region TEXT NOT NULL DEFAULT '*',
    promo_tag TEXT,
    precedence INTEGER NOT NULL DEFAULT 50,
    return_days INTEGER,
    return_type TEXT,
    replacement_days INTEGER,
    warranty_months INTEGER,
    start_anchor TEXT NOT NULL DEFAULT 'delivery_date',
    effective_from TEXT NOT NULL,
    effective_to TEXT,
    source_url TEXT,
    citation TEXT,
    snapshot_sha256 TEXT,
    snapshot_path TEXT,
    verified_on TEXT,
    ttl_days INTEGER NOT NULL DEFAULT 90,
    created_at TEXT NOT NULL,
    created_by TEXT NOT NULL DEFAULT 'system',
    change_reason TEXT,
    supersedes_version_id TEXT,
    UNIQUE (policy_key, version)
);

CREATE TABLE entitlements (
    id TEXT PRIMARY KEY,
    line_item_id TEXT NOT NULL REFERENCES line_items(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    provider TEXT,
    term_months INTEGER,
    start_anchor TEXT NOT NULL DEFAULT 'purchase',
    concurrent INTEGER NOT NULL DEFAULT 1,
    incident_scope TEXT,
    exclusions TEXT,
    clause TEXT,
    source TEXT,
    document_path TEXT,
    deductible_cents INTEGER NOT NULL DEFAULT 0,
    needs_review INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE deadline_versions (
    id TEXT PRIMARY KEY,
    line_item_id TEXT NOT NULL REFERENCES line_items(id) ON DELETE CASCADE,
    order_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    due_date TEXT,
    status TEXT NOT NULL,
    policy_version_id TEXT,
    evidence_strength TEXT NOT NULL DEFAULT 'POLICY_SNAPSHOT_AT_PURCHASE',
    confidence REAL,
    basis TEXT NOT NULL DEFAULT 'policy',
    rule_trace TEXT NOT NULL,
    computed_at TEXT NOT NULL,
    version_seq INTEGER NOT NULL,
    supersedes_id TEXT,
    correction_id TEXT,
    notice TEXT,
    UNIQUE (line_item_id, kind, version_seq)
);

CREATE TABLE correction_events (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    kind TEXT NOT NULL,
    policy_version_id TEXT,
    replacement_policy_version_id TEXT,
    reason TEXT NOT NULL,
    evidence TEXT,
    approved_by TEXT,
    state TEXT NOT NULL DEFAULT 'draft',
    applied_at TEXT,
    summary TEXT
);

CREATE TABLE policy_change_events (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    policy_key TEXT NOT NULL,
    base_version_id TEXT NOT NULL,
    classification TEXT NOT NULL,
    changes TEXT NOT NULL,
    new_source TEXT,
    new_snapshot_sha256 TEXT,
    new_snapshot_path TEXT,
    new_citation TEXT,
    proposed_effective_from TEXT,
    review_state TEXT NOT NULL DEFAULT 'pending',
    reviewed_at TEXT,
    reviewer TEXT,
    new_version_id TEXT,
    note TEXT
);

CREATE TABLE review_items (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    kind TEXT NOT NULL,
    entity_type TEXT,
    entity_id TEXT,
    reason TEXT NOT NULL,
    payload TEXT,
    state TEXT NOT NULL DEFAULT 'open',
    resolved_at TEXT,
    resolution TEXT
);

CREATE TABLE reminders (
    id TEXT PRIMARY KEY,
    deadline_version_id TEXT NOT NULL REFERENCES deadline_versions(id) ON DELETE CASCADE,
    line_item_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    reminder_type TEXT NOT NULL,
    channel TEXT NOT NULL DEFAULT 'email',
    due_at TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 0,
    lease_owner TEXT,
    lease_until TEXT,
    idempotency_key TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    sent_at TEXT,
    last_error TEXT
);

CREATE TABLE reminder_sends (
    id TEXT PRIMARY KEY,
    reminder_id TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    channel TEXT NOT NULL,
    message_id TEXT,
    sent_at TEXT NOT NULL,
    attempt INTEGER NOT NULL,
    worker TEXT
);

CREATE TABLE claims (
    id TEXT PRIMARY KEY,
    line_item_id TEXT NOT NULL,
    entitlement_id TEXT,
    incident_type TEXT NOT NULL,
    incident_month INTEGER,
    description TEXT,
    recommended_order TEXT,
    eligibility TEXT,
    packet_path TEXT,
    manifest_path TEXT,
    state TEXT NOT NULL DEFAULT 'draft',
    refusal_reason TEXT,
    appeal_path TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE audit_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    entity_type TEXT,
    entity_id TEXT,
    details TEXT
);

CREATE VIEW current_deadlines AS
SELECT dv.*
FROM deadline_versions dv
WHERE dv.version_seq = (
    SELECT MAX(d2.version_seq)
    FROM deadline_versions d2
    WHERE d2.line_item_id = dv.line_item_id AND d2.kind = dv.kind
);
"""

SCHEMA_V2 = r"""
CREATE TABLE catalog_entries (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    sku TEXT,
    gtin TEXT,
    model TEXT,
    brand TEXT,
    aliases TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE product_corrections (
    id TEXT PRIMARY KEY,
    merchant TEXT NOT NULL DEFAULT '*',
    sku TEXT,
    raw_name_norm TEXT NOT NULL,
    product_name TEXT NOT NULL,
    category TEXT NOT NULL,
    model TEXT,
    corrected_by TEXT,
    created_at TEXT NOT NULL
);
"""

SCHEMA_V3 = r"""
ALTER TABLE line_items ADD COLUMN product_policy_tag TEXT;
ALTER TABLE policy_versions ADD COLUMN product_policy_tag TEXT NOT NULL DEFAULT '*';
"""

SCHEMA_V4 = r"""
CREATE TABLE merchant_registry (
    slug TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    tier INTEGER NOT NULL DEFAULT 2,
    category TEXT,
    website TEXT,
    note TEXT,
    sort_order INTEGER NOT NULL DEFAULT 100,
    created_at TEXT NOT NULL
);

CREATE TABLE merchant_requests (
    id TEXT PRIMARY KEY,
    merchant_slug TEXT NOT NULL,
    display_name TEXT NOT NULL,
    website TEXT,
    note TEXT,
    state TEXT NOT NULL DEFAULT 'waiting',
    requested_at TEXT NOT NULL,
    added_at TEXT,
    seen_at TEXT
);

CREATE INDEX idx_merchant_requests_slug ON merchant_requests(merchant_slug);
"""

SCHEMA_V5 = r"""
ALTER TABLE orders ADD COLUMN invoice_date TEXT;
"""

SCHEMA_V6 = r"""
ALTER TABLE line_items ADD COLUMN fulfilment TEXT;
ALTER TABLE policy_versions ADD COLUMN fulfilment TEXT NOT NULL DEFAULT '*';
"""

MIGRATIONS: list[tuple[int, str]] = [(1, SCHEMA_V1), (2, SCHEMA_V2), (3, SCHEMA_V3), (4, SCHEMA_V4), (5, SCHEMA_V5), (6, SCHEMA_V6)]


class Store:
    """Thin SQLite wrapper. Use ``tx()`` for multi-statement atomic writes."""

    def __init__(self, path: str = "cover.db"):
        self.path = str(path)
        if self.path != ":memory:":
            parent = os.path.dirname(os.path.abspath(self.path))
            os.makedirs(parent, exist_ok=True)
            self.document_dir: str | None = os.path.join(parent, "documents")
        else:
            self.document_dir = None
        self.conn = sqlite3.connect(self.path, isolation_level=None, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.execute("PRAGMA busy_timeout = 5000")
        if self.path != ":memory:":
            try:
                self.conn.execute("PRAGMA journal_mode = WAL")
            except sqlite3.DatabaseError:
                pass
        self.migrate()
        self._harden_db_files()

    def _harden_db_files(self) -> None:
        if self.path == ":memory:":
            return
        for suffix in ("", "-wal", "-shm"):
            harden_private_file(self.path + suffix)

    # -- migrations ---------------------------------------------------------
    def migrate(self) -> list[int]:
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
        )
        done = {r["version"] for r in self.conn.execute("SELECT version FROM schema_migrations")}
        applied: list[int] = []
        for version, sql in MIGRATIONS:
            if version in done:
                continue
            self.conn.executescript(sql)
            self.conn.execute(
                "INSERT INTO schema_migrations(version, applied_at) VALUES (?, ?)",
                (version, utcnow()),
            )
            applied.append(version)
        # Seed Tier-1/Tier-2 merchant registry (idempotent; table exists from v4).
        try:
            from .merchants import ensure_registry

            ensure_registry(self)
        except Exception:  # pragma: no cover - registry is additive; never block Store init
            pass
        return applied

    def schema_version(self) -> int:
        row = self.conn.execute("SELECT MAX(version) AS v FROM schema_migrations").fetchone()
        return int(row["v"] or 0)

    # -- query helpers ------------------------------------------------------
    def execute(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
        return self.conn.execute(sql, tuple(params))

    def executemany(self, sql: str, seq: Iterable[Iterable[Any]]) -> sqlite3.Cursor:
        return self.conn.executemany(sql, [tuple(p) for p in seq])

    def one(self, sql: str, params: Iterable[Any] = ()) -> dict[str, Any] | None:
        row = self.conn.execute(sql, tuple(params)).fetchone()
        return dict(row) if row is not None else None

    def all(self, sql: str, params: Iterable[Any] = ()) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn.execute(sql, tuple(params)).fetchall()]

    def scalar(self, sql: str, params: Iterable[Any] = ()) -> Any:
        row = self.conn.execute(sql, tuple(params)).fetchone()
        return row[0] if row is not None else None

    @contextmanager
    def tx(self):
        """Atomic write transaction. Do not nest (SQLite has no nested BEGIN)."""
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            yield self.conn
            self.conn.execute("COMMIT")
        except BaseException:
            try:
                self.conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise

    def close(self) -> None:
        try:
            self.conn.execute("PRAGMA wal_checkpoint(PASSIVE)")
        except sqlite3.Error:
            pass
        try:
            self.conn.close()
        except sqlite3.Error:
            pass
        self._harden_db_files()

    def archive_document(self, data: bytes, sha256: str, ext: str = ".pdf") -> str | None:
        """Persist original document bytes next to a file-backed DB (deduped by hash).

        Returns the archived path, or None for in-memory databases. Content is
        stored byte-for-byte so claim packets can append originals unchanged.
        Hash/extension are validated so callers cannot write outside the archive.
        """
        if not self.document_dir:
            return None
        if not isinstance(sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", sha256):
            raise ValueError("invalid document sha256")
        ext = str(ext or "").lower()
        if ext not in {".pdf", ".eml", ".png", ".jpg", ".jpeg", ".webp"}:
            raise ValueError("unsupported document extension")
        harden_private_dir(self.document_dir)
        root = os.path.realpath(self.document_dir)
        path = os.path.join(root, f"{sha256}{ext}")
        if not os.path.abspath(path).startswith(root + os.sep):
            raise ValueError("invalid archived document path")
        if os.path.islink(path):
            raise ValueError("unsafe archived document path (symlink)")
        if not os.path.exists(path):
            try:
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:
                pass
            else:
                with os.fdopen(fd, "wb") as fh:
                    fh.write(data)
        harden_private_file(path)
        return os.path.abspath(path)

    # -- audit / review -----------------------------------------------------
    def audit(
        self,
        actor: str,
        action: str,
        entity_type: str | None = None,
        entity_id: str | None = None,
        details: Any = None,
    ) -> int:
        cur = self.conn.execute(
            "INSERT INTO audit_events(at, actor, action, entity_type, entity_id, details) VALUES (?,?,?,?,?,?)",
            (
                utcnow(),
                actor,
                action,
                entity_type,
                entity_id,
                canonical_json(details) if details is not None else None,
            ),
        )
        return int(cur.lastrowid)

    def audit_list(self, entity_id: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        if entity_id:
            return self.all(
                "SELECT * FROM audit_events WHERE entity_id = ? ORDER BY id DESC LIMIT ?",
                (entity_id, limit),
            )
        return self.all("SELECT * FROM audit_events ORDER BY id DESC LIMIT ?", (limit,))

    def add_review(
        self,
        kind: str,
        reason: str,
        entity_type: str | None = None,
        entity_id: str | None = None,
        payload: Any = None,
    ) -> str:
        """Create (or return existing open) review item, deduped on kind+entity+reason."""
        existing = self.conn.execute(
            "SELECT id FROM review_items WHERE state='open' AND kind=? AND IFNULL(entity_id,'')=? AND reason=?",
            (kind, entity_id or "", reason),
        ).fetchone()
        if existing is not None:
            return str(existing["id"])
        rid = new_id("rev")
        self.conn.execute(
            "INSERT INTO review_items(id, created_at, kind, entity_type, entity_id, reason, payload, state) "
            "VALUES (?,?,?,?,?,?,?, 'open')",
            (
                rid,
                utcnow(),
                kind,
                entity_type,
                entity_id,
                reason,
                canonical_json(payload) if payload is not None else None,
            ),
        )
        return rid

    def resolve_review(self, review_id: str, resolution: str) -> None:
        self.conn.execute(
            "UPDATE review_items SET state='resolved', resolved_at=?, resolution=? WHERE id=? AND state='open'",
            (utcnow(), resolution, review_id),
        )

    def open_reviews(self, kind: str | None = None) -> list[dict[str, Any]]:
        if kind:
            return self.all("SELECT * FROM review_items WHERE state='open' AND kind=? ORDER BY created_at", (kind,))
        return self.all("SELECT * FROM review_items WHERE state='open' ORDER BY created_at")

    # -- convenience lookups ------------------------------------------------
    def get_order(self, order_id: str) -> dict[str, Any] | None:
        return self.one("SELECT * FROM orders WHERE id=?", (order_id,))

    def get_order_by_ref(self, merchant: str, order_ref: str) -> dict[str, Any] | None:
        return self.one("SELECT * FROM orders WHERE merchant=? AND order_ref=?", (merchant, order_ref))

    def get_line_item(self, line_item_id: str) -> dict[str, Any] | None:
        return self.one("SELECT * FROM line_items WHERE id=?", (line_item_id,))

    def line_items(self, order_id: str) -> list[dict[str, Any]]:
        return self.all("SELECT * FROM line_items WHERE order_id=? ORDER BY position, created_at", (order_id,))

    def get_deadline(self, deadline_id: str) -> dict[str, Any] | None:
        return self.one("SELECT * FROM deadline_versions WHERE id=?", (deadline_id,))

    def current_deadline(self, line_item_id: str, kind: str) -> dict[str, Any] | None:
        return self.one(
            "SELECT * FROM current_deadlines WHERE line_item_id=? AND kind=?", (line_item_id, kind)
        )

    def current_deadlines(self, order_id: str | None = None, line_item_id: str | None = None) -> list[dict[str, Any]]:
        sql = (
            "SELECT cd.*, li.raw_name, li.product_name, li.category, o.merchant, o.order_ref, o.ordered_at "
            "FROM current_deadlines cd "
            "JOIN line_items li ON li.id = cd.line_item_id "
            "JOIN orders o ON o.id = cd.order_id"
        )
        clauses, params = [], []
        if order_id:
            clauses.append("cd.order_id = ?")
            params.append(order_id)
        if line_item_id:
            clauses.append("cd.line_item_id = ?")
            params.append(line_item_id)
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY (cd.due_date IS NULL), cd.due_date, li.position"
        return self.all(sql, params)
