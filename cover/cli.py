"""COVER command line interface."""
from __future__ import annotations

import json
import os
import sys
from datetime import date
from pathlib import Path

import click

from . import __version__
from .catalog import (
    add_catalog_entry,
    correct_line_item_category,
    import_catalog,
    list_catalog,
    list_corrections,
    normalize_product,
)
from .claims import create_claim, list_claims, record_claim_outcome
from .corrections import correct_policy_version, override_deadline
from .deadlines import add_delivery_event, compute_deadlines_for_order
from .entitlements import add_entitlement, evaluate_entitlements, list_entitlements
from .evaluation.harness import run_evaluation
from .ingestion.gmail_api import GmailAPIClient, GmailAPIError, ingest_gmail, run_oauth_loopback
from .ingestion.imap import ImapError, ingest_imap
from .ingestion.pipeline import ingest_directory, ingest_file, ingest_mbox
from .ingestion.sandbox import UnsafeDocumentError
from .merchants import (
    coverage_summary,
    list_merchants,
    list_requests,
    mark_all_requests_seen,
    mark_request_seen,
    request_merchant,
)
from .monitor.semantic import MonitorError, check_policy_source, list_policy_events, review_policy_event, run_watchlist
from .orders import add_purchase_from_dict, attach_serial, set_fulfilment, set_policy_tag
from .paths import default_catalog_path, default_eval_corpus, default_pack_path
from .plan_parser import add_entitlement_from_document, confirm_entitlement
from .policies import (
    PolicyError,
    get_policy_version,
    import_policy_pack,
    list_policy_versions,
    tag_vocabulary,
    validate_policy_pack,
)
from .policy_portal import (
    PolicySubmissionError,
    default_submissions_dir,
    list_submissions,
    review_submission,
    submit_pack,
)
from .reminders import (
    JsonlFileSink,
    SmtpSender,
    TelegramSender,
    WhatsAppSender,
    build_ics,
    list_reminders,
    process_due,
    schedule_reminders,
)
from .serial_lookup import verify_line_item_serial
from .auth import AuthError, AuthStore, hosted_user_dir
from .store import Store
from .sync import SyncError, export_sync_bundle, import_sync_bundle, read_sync_bundle, sync_lease, write_sync_bundle
from .util import harden_private_file, pretty_json

try:  # Windows consoles may default to cp1252; COVER prints arrows/dashes.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
except Exception:  # pragma: no cover
    pass


def _as_of(value: str | None) -> str:
    return value or date.today().isoformat()


def _get_store(ctx: click.Context) -> Store:
    return Store(ctx.obj["db"])


def _out_json(obj) -> None:
    click.echo(json.dumps(obj, indent=2, default=str))


def _print_deadline(d: dict) -> None:
    due = d.get("due_date") or "-"
    click.echo(
        f"{d['id']:<16} {d['kind']:<11} {due:<10} {d['status']:<18} {str(d.get('raw_name') or '')[:30]:<30} {d.get('policy_version_id') or '-'}"
    )


@click.group(context_settings={"help_option_names": ["-h", "--help"]})
@click.version_option(__version__, prog_name="COVER")
@click.option("--db", envvar="COVER_DB", default="cover.db", show_default=True, help="SQLite database path")
@click.pass_context
def cli(ctx: click.Context, db: str) -> None:
    """COVER - Coverage Obligations, Versioned Evidence & Reminders."""
    ctx.ensure_object(dict)
    ctx.obj["db"] = db


# ---------------------------------------------------------------------------
# init / status
# ---------------------------------------------------------------------------
@cli.command()
@click.option("--pack", "pack_path", type=click.Path(exists=True, dir_okay=False), default=None, help="Policy pack YAML to import")
@click.pass_context
def init(ctx: click.Context, pack_path: str | None) -> None:
    """Initialise the database and optionally import a policy pack."""
    store = _get_store(ctx)
    if pack_path is None and default_pack_path().exists():
        pack_path = str(default_pack_path())
    inserted = []
    if pack_path:
        try:
            inserted = import_policy_pack(store, pack_path)
        except PolicyError as exc:
            raise click.ClickException(f"policy pack error: {exc}") from exc
    click.echo(f"COVER database ready at {store.path} (schema v{store.schema_version()})")
    if pack_path:
        skipped = store.scalar("SELECT COUNT(*) FROM policy_versions") - len(inserted)
        click.echo(f"Imported {len(inserted)} policy versions from {pack_path} ({skipped} already present)")
        catalog_path = Path(pack_path).resolve().parent.parent / "catalog" / "products.yaml"
        if not catalog_path.exists():
            catalog_path = default_catalog_path()
        if catalog_path.exists():
            cat_inserted = import_catalog(store, str(catalog_path))
            click.echo(f"Imported {len(cat_inserted)} catalogue entries from {catalog_path}")
    else:
        click.echo("No policy pack imported (pass --pack <yaml>).")
    store.close()


@cli.command()
@click.pass_context
def status(ctx: click.Context) -> None:
    """Show counts for the current database."""
    store = _get_store(ctx)
    info = {
        "db": store.path,
        "schema_version": store.schema_version(),
        "orders": store.scalar("SELECT COUNT(*) FROM orders"),
        "line_items": store.scalar("SELECT COUNT(*) FROM line_items"),
        "current_deadlines": store.scalar("SELECT COUNT(*) FROM current_deadlines"),
        "policy_versions": store.scalar("SELECT COUNT(*) FROM policy_versions"),
        "open_reviews": store.scalar("SELECT COUNT(*) FROM review_items WHERE state='open'"),
        "pending_policy_events": store.scalar("SELECT COUNT(*) FROM policy_change_events WHERE review_state='pending'"),
        "reminders_pending": store.scalar("SELECT COUNT(*) FROM reminders WHERE state='pending'"),
        "claims": store.scalar("SELECT COUNT(*) FROM claims"),
    }
    _out_json(info)
    store.close()


# ---------------------------------------------------------------------------
# purchase
# ---------------------------------------------------------------------------
@cli.group()
def purchase() -> None:
    """Add, list and inspect purchases (orders + line items)."""


@purchase.command("add")
@click.option("--json", "json_file", required=True, help="JSON file describing the purchase, or - for stdin")
@click.option("--as-of", default=None, help="Evaluation date YYYY-MM-DD (default today)")
@click.pass_context
def purchase_add(ctx: click.Context, json_file: str, as_of: str | None) -> None:
    """Add a purchase from JSON and derive deadlines from the policy pack."""
    store = _get_store(ctx)
    try:
        raw = sys.stdin.read() if json_file == "-" else Path(json_file).read_text(encoding="utf-8")
        payload = json.loads(raw)
        result = add_purchase_from_dict(store, payload, actor="cli")
        dl = compute_deadlines_for_order(store, result["order"]["id"], as_of=_as_of(as_of), actor="cli")
    except Exception as exc:  # noqa: BLE001
        store.close()
        raise click.ClickException(str(exc)) from exc
    order = result["order"]
    click.echo(f"order {order['id']} ({order['merchant']} / {order.get('order_ref') or '-'}) items={len(result['line_items'])}")
    for li in result["line_items"]:
        click.echo(f"  line_item {li['id']}  {li['raw_name']}  category={li.get('category') or 'unknown'}")
    for d in dl["deadlines"]:
        _print_deadline(d)
    for issue in dl["issues"]:
        click.echo(f"  FLAGGED: {issue['reason']} (line_item {issue['line_item_id']})")
    store.close()


@purchase.command("list")
@click.pass_context
def purchase_list(ctx: click.Context) -> None:
    """List orders with item and deadline counts."""
    store = _get_store(ctx)
    rows = store.all(
        "SELECT o.*, (SELECT COUNT(*) FROM line_items li WHERE li.order_id=o.id) AS items, "
        "(SELECT COUNT(*) FROM current_deadlines cd WHERE cd.order_id=o.id) AS deadlines "
        "FROM orders o ORDER BY o.created_at"
    )
    for o in rows:
        click.echo(f"{o['id']:<16} {o['merchant']:<10} {str(o.get('order_ref') or '-'):<28} ordered={o.get('ordered_at') or '-':<10} items={o['items']} deadlines={o['deadlines']}")
    if not rows:
        click.echo("no purchases yet")
    store.close()


@purchase.command("show")
@click.argument("order")
@click.pass_context
def purchase_show(ctx: click.Context, order: str) -> None:
    """Show an order, its line items, deliveries and current deadlines (by id or order ref)."""
    store = _get_store(ctx)
    o = store.get_order(order) or store.one("SELECT * FROM orders WHERE order_ref=?", (order,))
    if not o:
        store.close()
        raise click.ClickException(f"order not found: {order}")
    data = {
        "order": o,
        "line_items": store.line_items(o["id"]),
        "delivery_events": store.all("SELECT * FROM delivery_events WHERE order_id=? ORDER BY delivered_at", (o["id"],)),
        "deadlines": store.current_deadlines(order_id=o["id"]),
        "documents": store.all("SELECT id, filename, kind, sha256 FROM documents WHERE order_id=?", (o["id"],)),
    }
    _out_json(data)
    store.close()


@purchase.command("attach-serial")
@click.argument("line_item_id")
@click.argument("serial")
@click.pass_context
def purchase_attach_serial(ctx: click.Context, line_item_id: str, serial: str) -> None:
    """Attach a serial/IMEI to a line item (provenance chain for warranty)."""
    store = _get_store(ctx)
    try:
        li = attach_serial(store, line_item_id, serial, actor="cli")
    except ValueError as exc:
        store.close()
        raise click.ClickException(str(exc)) from exc
    click.echo(f"serial attached to {li['id']}: {li['serial']}")
    store.close()


# ---------------------------------------------------------------------------
# ingest
# ---------------------------------------------------------------------------
@cli.command()
@click.argument("paths", nargs=-1, required=True, type=click.Path(exists=True))
@click.option("--as-of", default=None)
@click.option("--llm-fallback", is_flag=True, help="If deterministic parsing fails, try configured LLM fallback (validated, always reviewed)")
@click.option("--json", "as_json", is_flag=True, help="Print machine-readable JSON")
@click.pass_context
def ingest(ctx: click.Context, paths: tuple[str, ...], as_of: str | None, llm_fallback: bool, as_json: bool) -> None:
    """Ingest .eml/.pdf files, receipt images (.png/.jpg/.jpeg/.webp via OCR), or directories of them."""
    store = _get_store(ctx)
    results = []
    for p in paths:
        try:
            if os.path.isdir(p):
                results.extend(ingest_directory(store, p, actor="cli", as_of=as_of, llm_fallback=llm_fallback))
            else:
                results.append(ingest_file(store, p, actor="cli", as_of=as_of, llm_fallback=llm_fallback))
        except (UnsafeDocumentError, ValueError) as exc:
            results.append({"filename": os.path.basename(p), "status": "rejected", "error": str(exc), "issues": [str(exc)]})
    if as_json:
        _out_json(results)
    else:
        for r in results:
            flags = f" issues={','.join(r.get('issues') or [])}" if r.get("issues") else ""
            click.echo(
                f"{str(r.get('filename') or '-'):<40} {r.get('status'):<12} order={str(r.get('order_id') or '-')[:16]:<16} "
                f"items+{len(r.get('line_items_created') or [])} ent+{len(r.get('entitlements_created') or [])} "
                f"docs+{len(r.get('documents_added') or [])} deadlines+{len(r.get('deadlines_created') or [])}{flags}"
            )
    store.close()


@cli.command("ingest-mailbox")
@click.argument("mbox_path", type=click.Path(exists=True, dir_okay=False))
@click.option("--as-of", default=None)
@click.option("--limit", type=int, default=None, help="Process at most N messages (for very large archives)")
@click.option("--llm-fallback", is_flag=True, help="If deterministic parsing fails, try configured LLM fallback")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def ingest_mailbox(ctx: click.Context, mbox_path: str, as_of: str | None, limit: int | None, llm_fallback: bool, as_json: bool) -> None:
    """Ingest an mbox mailbox archive (e.g. Gmail Takeout export) offline."""
    store = _get_store(ctx)
    try:
        results = ingest_mbox(store, mbox_path, actor="cli", as_of=as_of, limit=limit, llm_fallback=llm_fallback)
    except ValueError as exc:
        store.close()
        raise click.ClickException(str(exc)) from exc
    if as_json:
        _out_json(results)
    else:
        counts: dict[str, int] = {}
        for r in results:
            counts[r["status"]] = counts.get(r["status"], 0) + 1
        summary = {
            "messages": len(results),
            "statuses": counts,
            "line_items_created": sum(len(r.get("line_items_created") or []) for r in results),
            "entitlements_created": sum(len(r.get("entitlements_created") or []) for r in results),
            "documents_added": sum(len(r.get("documents_added") or []) for r in results),
            "deadlines_created": sum(len(r.get("deadlines_created") or []) for r in results),
            "review_items": sum(len(r.get("review_item_ids") or []) for r in results),
        }
        click.echo(f"mailbox {mbox_path}: messages={summary['messages']} statuses={summary['statuses']}")
        click.echo(
            f"created: line_items={summary['line_items_created']} entitlements={summary['entitlements_created']} documents={summary['documents_added']} "
            f"deadlines={summary['deadlines_created']} review_items={summary['review_items']}"
        )
        for r in results:
            if r["status"] in ("needs_review", "rejected"):
                click.echo(f"  FLAG {r.get('filename')}: {r.get('status')} issues={r.get('issues')}")
    store.close()


@cli.command("ingest-imap")
@click.option("--host", required=True, envvar="COVER_IMAP_HOST", help="IMAP server, e.g. imap.gmail.com")
@click.option("--port", default=993, type=int, show_default=True)
@click.option("--user", "username", required=True, envvar="COVER_IMAP_USER", help="IMAP username / email")
@click.option("--password-env", default="COVER_IMAP_PASSWORD", show_default=True, help="Name of the environment variable holding the app password")
@click.option("--mailbox", default="INBOX", show_default=True)
@click.option("--search", default="ALL", show_default=True, help="IMAP search criteria, e.g. 'UNSEEN' or 'SINCE 01-Dec-2026'")
@click.option("--limit", default=50, type=int, show_default=True, help="Fetch at most the N newest matching messages")
@click.option("--as-of", default=None)
@click.option("--no-ssl", is_flag=True, help="Use plain IMAP (local test servers only)")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def ingest_imap_cmd(ctx: click.Context, host: str, port: int, username: str, password_env: str, mailbox: str, search: str, limit: int, as_of: str | None, no_ssl: bool, as_json: bool) -> None:
    """Ingest matching emails directly from an IMAP mailbox (read-only; password from env var)."""
    password = os.environ.get(password_env, "")
    if not password:
        raise click.ClickException(f"set environment variable {password_env} to the mailbox app password")
    store = _get_store(ctx)
    try:
        res = ingest_imap(store, host=host, username=username, password=password, port=port, mailbox=mailbox, search=search, limit=limit, use_ssl=not no_ssl, actor="cli-imap", as_of=as_of)
    except ImapError as exc:
        store.close()
        raise click.ClickException(str(exc)) from exc
    if as_json:
        _out_json(res)
    else:
        click.echo(f"imap {username}@{host} [{mailbox}] search={res['search']!r}: matched={res['matched_ids']} fetched={res['fetched']} statuses={res['statuses']}")
        click.echo(
            f"created: line_items={res['line_items_created']} entitlements={res['entitlements_created']} documents={res['documents_added']} "
            f"deadlines={res['deadlines_created']} review_items={res['review_items']}"
        )
        for r in res["results"]:
            if r["status"] in ("needs_review", "rejected"):
                click.echo(f"  FLAG {r.get('filename')}: {r.get('status')} issues={r.get('issues')}")
    store.close()


# ---------------------------------------------------------------------------
# Gmail API OAuth / ingest (P4-03)
# ---------------------------------------------------------------------------
@cli.command("gmail-auth")
@click.option("--client-id", envvar="COVER_GMAIL_CLIENT_ID", required=True)
@click.option("--client-secret", envvar="COVER_GMAIL_CLIENT_SECRET", required=True)
@click.option("--port", type=int, default=8767, show_default=True)
@click.option("--token-file", default=None, help="Local token JSON path (default gmail_token.json, gitignored)")
@click.option("--no-browser", is_flag=True, help="Do not auto-open browser; copy the printed URL manually")
@click.option("--timeout", type=int, default=180, show_default=True)
def gmail_auth(client_id: str, client_secret: str, port: int, token_file: str | None, no_browser: bool, timeout: int) -> None:
    """Run local Gmail OAuth loopback flow and save refresh token (read-only scope)."""
    try:
        res = run_oauth_loopback(client_id, client_secret, port=port, token_file=token_file, open_browser=not no_browser, timeout_seconds=timeout)
    except GmailAPIError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Gmail OAuth complete; token saved to {res['token_file']}")
    click.echo("Read-only scope: gmail.readonly. Never commit the token file.")


@cli.command("ingest-gmail")
@click.option("--query", default="", help="Gmail search query (e.g. 'from:amazon.in has:attachment')")
@click.option("--limit", type=int, default=10, show_default=True)
@click.option("--as-of", default=None)
@click.option("--token-file", default=None, help="Local token JSON path (default gmail_token.json)")
@click.option("--llm-fallback", is_flag=True, help="Optional validated LLM fallback when deterministic parsing misses fields")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def ingest_gmail_cmd(ctx: click.Context, query: str, limit: int, as_of: str | None, token_file: str | None, llm_fallback: bool, as_json: bool) -> None:
    """Fetch matching Gmail messages via Gmail API (read-only) and ingest like .eml."""
    store = _get_store(ctx)
    try:
        client = GmailAPIClient(token_file=token_file)
        results = ingest_gmail(store, client, query=query, limit=limit, actor="cli-gmail", as_of=as_of, llm_fallback=llm_fallback)
    except GmailAPIError as exc:
        store.close()
        raise click.ClickException(str(exc)) from exc
    counts: dict[str, int] = {}
    for r in results:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    summary = {
        "fetched": len(results),
        "statuses": counts,
        "line_items_created": sum(len(r.get("line_items_created") or []) for r in results),
        "entitlements_created": sum(len(r.get("entitlements_created") or []) for r in results),
        "documents_added": sum(len(r.get("documents_added") or []) for r in results),
        "deadlines_created": sum(len(r.get("deadlines_created") or []) for r in results),
        "review_items": sum(len(r.get("review_item_ids") or []) for r in results),
        "results": results,
    }
    if as_json:
        _out_json(summary)
    else:
        click.echo(f"gmail query={query!r}: fetched={summary['fetched']} statuses={summary['statuses']}")
        click.echo(
            f"created: line_items={summary['line_items_created']} entitlements={summary['entitlements_created']} documents={summary['documents_added']} "
            f"deadlines={summary['deadlines_created']} review_items={summary['review_items']}"
        )
        for r in results:
            if r["status"] in ("needs_review", "rejected"):
                click.echo(f"  FLAG {r.get('filename')}: {r.get('status')} issues={r.get('issues')}")
    store.close()


# ---------------------------------------------------------------------------
# deadline
# ---------------------------------------------------------------------------
@cli.group()
def deadline() -> None:
    """Inspect, override and recompute deadlines."""


@deadline.command("list")
@click.option("--order", "order_id", default=None, help="Filter by order id")
@click.option("--all", "show_all", is_flag=True, help="Also list open deadline review items")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def deadline_list(ctx: click.Context, order_id: str | None, show_all: bool, as_json: bool) -> None:
    """List current deadlines."""
    store = _get_store(ctx)
    rows = store.current_deadlines(order_id=order_id)
    if as_json:
        _out_json(rows)
    else:
        click.echo(f"{'id':<16} {'kind':<11} {'due':<10} {'status':<18} {'product':<30} policy")
        for d in rows:
            _print_deadline(d)
        if not rows:
            click.echo("no deadlines")
        if show_all:
            for r in store.open_reviews("deadline"):
                click.echo(f"REVIEW {r['id']} {r['reason']} entity={r['entity_id']} payload={r['payload']}")
    store.close()


@deadline.command("show")
@click.argument("deadline_id")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def deadline_show(ctx: click.Context, deadline_id: str, as_json: bool) -> None:
    """Show a deadline version with rule trace, all versions and audit events."""
    store = _get_store(ctx)
    row = store.one("SELECT * FROM deadline_versions WHERE id=?", (deadline_id,))
    if not row and len(deadline_id) >= 6:
        row = store.one("SELECT * FROM deadline_versions WHERE id LIKE ? ORDER BY computed_at DESC LIMIT 1", (deadline_id + "%",))
    if not row:
        store.close()
        raise click.ClickException(f"deadline not found: {deadline_id}")
    versions = store.all("SELECT * FROM deadline_versions WHERE line_item_id=? AND kind=? ORDER BY version_seq", (row["line_item_id"], row["kind"]))
    audit = store.audit_list(limit=50)
    related_audit = [a for a in audit if a.get("entity_id") == row["id"] or row["id"] in (a.get("details") or "")]
    data = {"deadline": row, "rule_trace": json.loads(row["rule_trace"] or "{}"), "versions": versions, "audit": related_audit}
    if as_json:
        _out_json(data)
    else:
        click.echo(f"{row['kind']} due {row['due_date']} [{row['status']}] id={row['id']} version_seq={row['version_seq']} basis={row['basis']}")
        if row.get("notice"):
            click.echo(f"notice: {row['notice']}")
        click.echo("rule_trace:")
        click.echo(pretty_json(data["rule_trace"]))
        click.echo("versions:")
        for v in versions:
            click.echo(f"  seq={v['version_seq']} {v['due_date']} [{v['status']}] basis={v['basis']} id={v['id']} supersedes={v.get('supersedes_id') or '-'}")
        click.echo("audit:")
        for a in related_audit:
            click.echo(f"  {a['at']} {a['actor']} {a['action']} {a.get('details') or ''}")
    store.close()


@deadline.command("override")
@click.option("--line-item", "line_item_id", required=True)
@click.option("--kind", required=True, type=click.Choice(["RETURN", "REPLACEMENT", "WARRANTY"], case_sensitive=False))
@click.option("--due", "due_date", required=True, help="New due date YYYY-MM-DD")
@click.option("--reason", required=True)
@click.option("--evidence", default=None)
@click.pass_context
def deadline_override(ctx: click.Context, line_item_id: str, kind: str, due_date: str, reason: str, evidence: str | None) -> None:
    """Manually override a deadline (appends a new version; original row preserved)."""
    store = _get_store(ctx)
    try:
        row = override_deadline(store, line_item_id, kind.upper(), due_date, reason, evidence=evidence, actor="cli")
    except ValueError as exc:
        store.close()
        raise click.ClickException(str(exc)) from exc
    click.echo(f"overridden: {row['kind']} -> {row['due_date']} [{row['status']}] (id={row['id']}, seq={row['version_seq']}, supersedes={row['supersedes_id']})")
    store.close()


@deadline.command("recompute")
@click.argument("order_id")
@click.option("--as-of", default=None)
@click.pass_context
def deadline_recompute(ctx: click.Context, order_id: str, as_of: str | None) -> None:
    """Append fresh deadline versions for an order (old versions kept)."""
    store = _get_store(ctx)
    try:
        res = compute_deadlines_for_order(store, order_id, as_of=_as_of(as_of), recompute=True, actor="cli")
    except ValueError as exc:
        store.close()
        raise click.ClickException(str(exc)) from exc
    click.echo(f"created {len(res['created'])} new deadline versions; current:")
    for d in res["deadlines"]:
        _print_deadline(d)
    for issue in res["issues"]:
        click.echo(f"  FLAGGED: {issue['reason']}")
    store.close()


# ---------------------------------------------------------------------------
# policy
# ---------------------------------------------------------------------------
@cli.group()
def policy() -> None:
    """Import, inspect, monitor and correct versioned policies."""


@policy.command("import")
@click.argument("yaml_path", type=click.Path(exists=True, dir_okay=False))
@click.pass_context
def policy_import(ctx: click.Context, yaml_path: str) -> None:
    """Import a policy pack YAML (idempotent; existing versions skipped)."""
    store = _get_store(ctx)
    try:
        inserted = import_policy_pack(store, yaml_path)
    except PolicyError as exc:
        store.close()
        raise click.ClickException(str(exc)) from exc
    click.echo(f"imported {len(inserted)} policy versions")
    for r in inserted:
        click.echo(f"  {r['id']} effective {r['effective_from']} category={r['category']} precedence={r['precedence']}")
    store.close()


@policy.command("validate")
@click.argument("yaml_path", type=click.Path(exists=True, dir_okay=False))
@click.pass_context
def policy_validate(ctx: click.Context, yaml_path: str) -> None:
    """Validate a policy pack YAML before contributing/importing (schema, citations, snapshots, duplicates)."""
    res = validate_policy_pack(yaml_path)
    for w in res["warnings"]:
        click.echo(f"WARN: {w}")
    for e in res["errors"]:
        click.echo(f"ERROR: {e}")
    if res["ok"]:
        click.echo(f"OK: {res['versions']} versions across {res['policies']} policies ({len(res['warnings'])} warning(s))")
    else:
        click.echo(f"INVALID: {len(res['errors'])} error(s); {res['versions']} valid versions parsed")
        ctx.exit(1)


@policy.command("submit")
@click.argument("yaml_path", type=click.Path(exists=True, dir_okay=False))
@click.option("--submitted-by", default=None)
@click.option("--note", default=None)
@click.option("--json", "as_json", is_flag=True)
def policy_submit(yaml_path: str, submitted_by: str | None, note: str | None, as_json: bool) -> None:
    """Validate a policy pack and submit it to the community review queue (pending human review)."""
    try:
        meta = submit_pack(yaml_path, submitted_by=submitted_by, note=note)
    except PolicySubmissionError as exc:
        for e in exc.errors:
            click.echo(f"ERROR: {e}")
        for w in exc.warnings:
            click.echo(f"WARN: {w}")
        raise click.ClickException(str(exc)) from exc
    if as_json:
        click.echo(json.dumps(meta, ensure_ascii=False, indent=2))
    else:
        click.echo(f"submitted {meta['id']}: {meta['versions']} versions across {meta['policies']} policies (state={meta['state']})")


@policy.command("submissions")
@click.option("--state", default=None, help="pending_review | approved | rejected")
@click.option("--json", "as_json", is_flag=True)
def policy_submissions(state: str | None, as_json: bool) -> None:
    """List community policy-pack submissions awaiting/after review."""
    rows = list_submissions(state=state)
    if as_json:
        click.echo(json.dumps(rows, ensure_ascii=False, indent=2))
        return
    if not rows:
        click.echo("no policy submissions")
        return
    for m in rows:
        click.echo(f"{m['id']}  {m['state']:<15} {m.get('submitted_by') or '-':<16} {m['versions']} versions  {m.get('submitted_at', '')}")


@policy.command("review-submission")
@click.argument("submission_id")
@click.option("--approve", "approve", flag_value=True, default=None)
@click.option("--reject", "approve", flag_value=False)
@click.option("--reviewer", default="cli-reviewer")
@click.option("--note", default=None)
@click.option("--import-to-db", is_flag=True, help="On approval, import the validated pack into the selected DB")
@click.pass_context
def policy_review_submission(ctx: click.Context, submission_id: str, approve: bool | None, reviewer: str, note: str | None, import_to_db: bool) -> None:
    """Approve or reject a pending policy-pack submission (never auto-approved)."""
    if approve is None:
        raise click.UsageError("choose --approve or --reject")
    if approve is False and import_to_db:
        raise click.UsageError("--import-to-db only applies with --approve")
    store = _get_store(ctx) if import_to_db else None
    try:
        meta = review_submission(submission_id, approve=approve, reviewer=reviewer, note=note, store=store)
    except PolicySubmissionError as exc:
        if store:
            store.close()
        for e in exc.errors:
            click.echo(f"ERROR: {e}")
        raise click.ClickException(str(exc)) from exc
    if store:
        store.close()
    click.echo(f"submission {meta['id']} {meta['state']} by {meta['reviewer']}" + (f"; imported {meta['imported_versions']} version(s)" if meta.get("imported_versions") is not None else ""))


@policy.command("list")
@click.option("--merchant", default=None)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def policy_list(ctx: click.Context, merchant: str | None, as_json: bool) -> None:
    """List policy versions."""
    store = _get_store(ctx)
    rows = list_policy_versions(store, merchant=merchant)
    if as_json:
        _out_json(rows)
    else:
        for r in rows:
            click.echo(
                f"{r['id']:<40} eff={r['effective_from']}..{r.get('effective_to') or 'open':<10} cat={r['category']:<18} seller={r['seller_type']:<11} "
                f"ret={r.get('return_days')}/{r.get('return_type') or '-'} repl={r.get('replacement_days') or '-'} war={r.get('warranty_months') or '-'}m verified={r.get('verified_on')}"
            )
    store.close()


@policy.command("show")
@click.argument("version_id")
@click.pass_context
def policy_show(ctx: click.Context, version_id: str) -> None:
    """Show one policy version with citation and snapshot hash."""
    store = _get_store(ctx)
    row = get_policy_version(store, version_id)
    if not row:
        store.close()
        raise click.ClickException(f"policy version not found: {version_id}")
    _out_json(row)
    store.close()


@policy.command("check")
@click.argument("version_id")
@click.option("--new-source", required=True, help="Local HTML snapshot path or http(s) URL")
@click.option("--effective-from", default=None)
@click.pass_context
def policy_check(ctx: click.Context, version_id: str, new_source: str, effective_from: str | None) -> None:
    """Compare a policy version against a new page snapshot (semantic diff)."""
    store = _get_store(ctx)
    try:
        res = check_policy_source(store, version_id, new_source, effective_from=effective_from, actor="cli")
    except MonitorError as exc:
        store.close()
        raise click.ClickException(str(exc)) from exc
    click.echo(f"classification: {res['classification']}  event: {res.get('event_id') or '-'}  layout_changed: {res.get('layout_changed')}")
    for ch in res.get("changes") or []:
        click.echo(f"  change {ch['field']}: {ch['old']} -> {ch['new']}")
    if res.get("event"):
        click.echo(f"  pending event {res['event_id']} proposed_effective_from={res['event'].get('proposed_effective_from')} (review with: cover policy review {res['event_id']} --approve)")
    if res.get("classification") == "extraction_failure":
        click.echo(f"  extraction failed ({res.get('reason')}) -> review item {res.get('review_item_id')}, no change event created")
    store.close()


@policy.command("watch")
@click.option("--watchlist", "watchlist_path", required=True, type=click.Path(exists=True, dir_okay=False))
@click.option("--snapshot-dir", default=".cover_snapshots", show_default=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def policy_watch(ctx: click.Context, watchlist_path: str, snapshot_dir: str, as_json: bool) -> None:
    """Run all policy checks in a watchlist YAML (suitable for cron/Task Scheduler/CI)."""
    store = _get_store(ctx)
    results = run_watchlist(store, watchlist_path, actor="cli-watch", snapshot_dir=snapshot_dir)
    if as_json:
        _out_json(results)
    else:
        for r in results:
            extra = ""
            if r.get("event_id"):
                extra = f" event={r['event_id']} deduplicated={bool(r.get('deduplicated'))}"
            elif r.get("classification") == "fetch_failed":
                extra = f" error={r.get('error')} review_item={r.get('review_item_id')}"
            elif "layout_changed" in r:
                extra = f" layout_changed={r.get('layout_changed')}"
            click.echo(f"{r.get('version_id')} <- {r.get('source')} => {r['classification']}{extra}")
        click.echo(f"watchlist {watchlist_path}: {len(results)} checks")
    store.close()


@policy.command("events")
@click.option("--pending", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def policy_events(ctx: click.Context, pending: bool, as_json: bool) -> None:
    """List policy change events."""
    store = _get_store(ctx)
    rows = list_policy_events(store, state="pending" if pending else None)
    if as_json:
        _out_json(rows)
    else:
        for e in rows:
            click.echo(f"{e['id']} {e['classification']:<15} state={e['review_state']:<9} base={e['base_version_id']} proposed_eff={e.get('proposed_effective_from')} new_version={e.get('new_version_id') or '-'} changes={e['changes']}")
        if not rows:
            click.echo("no policy change events")
    store.close()


@policy.command("review")
@click.argument("event_id")
@click.option("--approve", "decision", flag_value="approve", default=None)
@click.option("--reject", "decision", flag_value="reject", default=None)
@click.option("--effective-from", default=None)
@click.option("--reviewer", default="cli-reviewer")
@click.pass_context
def policy_review(ctx: click.Context, event_id: str, decision: str | None, effective_from: str | None, reviewer: str) -> None:
    """Approve or reject a pending policy change event."""
    if decision not in ("approve", "reject"):
        raise click.UsageError("pass exactly one of --approve or --reject")
    store = _get_store(ctx)
    try:
        res = review_policy_event(store, event_id, approve=(decision == "approve"), effective_from=effective_from, reviewer=reviewer)
    except MonitorError as exc:
        store.close()
        raise click.ClickException(str(exc)) from exc
    ev = res["event"]
    click.echo(f"event {ev['id']} -> {ev['review_state']}")
    if res.get("new_version"):
        nv = res["new_version"]
        click.echo(f"new policy version {nv['id']} effective {nv['effective_from']} rules: return={nv.get('return_days')}/{nv.get('return_type')} replacement={nv.get('replacement_days')} warranty={nv.get('warranty_months')}m")
    click.echo("existing deadlines were not modified (pinned)")
    store.close()


@policy.command("correct")
@click.argument("version_id")
@click.option("--reason", required=True)
@click.option("--return-days", type=int, default=None)
@click.option("--return-type", type=click.Choice(["refund", "replacement_only", "none"]), default=None)
@click.option("--replacement-days", type=int, default=None)
@click.option("--warranty-months", type=int, default=None)
@click.option("--start-anchor", type=click.Choice(["delivery_date", "order_date"]), default=None)
@click.option("--citation", default=None)
@click.option("--source-url", default=None)
@click.option("--verified-on", default=None)
@click.option("--ttl-days", type=int, default=None)
@click.option("--apply", "apply_changes", is_flag=True, help="Apply after preview (default: dry run preview)")
@click.option("--as-of", default=None)
@click.pass_context
def policy_correct(ctx: click.Context, version_id: str, reason: str, return_days, return_type, replacement_days, warranty_months, start_anchor, citation, source_url, verified_on, ttl_days, apply_changes, as_of):
    """Preview or apply a retroactive correction to a mis-parsed policy version."""
    changes = {}
    for k, v in (
        ("return_days", return_days),
        ("return_type", return_type),
        ("replacement_days", replacement_days),
        ("warranty_months", warranty_months),
        ("start_anchor", start_anchor),
        ("citation", citation),
        ("source_url", source_url),
        ("verified_on", verified_on),
        ("ttl_days", ttl_days),
    ):
        if v is not None:
            changes[k] = v
    if not changes:
        raise click.UsageError("provide at least one corrected field")
    store = _get_store(ctx)
    try:
        res = correct_policy_version(store, version_id, changes, reason, actor="cli", apply=apply_changes, as_of=_as_of(as_of))
    except (ValueError, PolicyError) as exc:
        store.close()
        raise click.ClickException(str(exc)) from exc
    mode = "APPLIED" if res["applied"] else "DRY RUN (no writes)"
    click.echo(f"correction {mode}: bad_version={version_id} -> proposed {res['proposed_version']['id']}  counts={res['counts']}")
    for d in res["diffs"]:
        mark = "*" if d["changed"] else " "
        click.echo(f" {mark} {d['kind']:<10} {d['old_due_date']} [{d['old_status']}] -> {d['new_due_date']} [{d['new_status']}] reminders_sent={len(d['reminders_already_sent'])} line_item={d['line_item_id']}")
        if d["changed"]:
            click.echo(f"     notice: {d['notice']}")
    if not apply_changes:
        click.echo("re-run with --apply to write the corrected policy version + new deadline versions (old rows stay intact)")
    else:
        click.echo(f"correction_id={res['correction_id']} created_deadline_versions={len(res.get('created_deadlines') or [])}")
    store.close()


# ---------------------------------------------------------------------------
# entitlement
# ---------------------------------------------------------------------------
@cli.group()
def entitlement() -> None:
    """Record warranty/plan entitlements and evaluate incidents."""


@entitlement.command("add")
@click.option("--line-item", "line_item_id", required=True)
@click.option("--kind", required=True, type=click.Choice(["manufacturer", "seller", "extended", "adp", "paid_plan"]))
@click.option("--provider", required=True)
@click.option("--term-months", required=True, type=int)
@click.option("--start-anchor", type=click.Choice(["purchase", "after_base"]), default="purchase")
@click.option("--scope", default=None, help="Comma separated incident types (default depends on kind)")
@click.option("--exclusions", default=None, help="Comma separated excluded incident types")
@click.option("--clause", default=None)
@click.option("--document", "document_path", default=None, type=click.Path(exists=True, dir_okay=False))
@click.option("--deductible-cents", type=int, default=0)
@click.option("--needs-review", is_flag=True)
@click.pass_context
def entitlement_add(ctx, line_item_id, kind, provider, term_months, start_anchor, scope, exclusions, clause, document_path, deductible_cents, needs_review):
    """Add an entitlement for a line item."""
    store = _get_store(ctx)
    try:
        row = add_entitlement(
            store,
            line_item_id,
            kind,
            provider,
            term_months,
            start_anchor=start_anchor,
            incident_scope=[s.strip() for s in scope.split(",") if s.strip()] if scope else None,
            exclusions=[s.strip() for s in exclusions.split(",") if s.strip()] if exclusions else None,
            clause=clause,
            document_path=os.path.abspath(document_path) if document_path else None,
            deductible_cents=deductible_cents,
            needs_review=needs_review,
            actor="cli",
        )
    except ValueError as exc:
        store.close()
        raise click.ClickException(str(exc)) from exc
    click.echo(f"entitlement {row['id']} added: {row['kind']} / {row['provider']} / {row['term_months']}m from {row['start_anchor']}")
    store.close()


@entitlement.command("add-from-doc")
@click.option("--line-item", "line_item_id", required=True)
@click.option("--file", "doc_path", required=True, type=click.Path(exists=True, dir_okay=False), help="Warranty/protection-plan PDF or text file")
@click.option("--llm-fallback", is_flag=True, help="If heuristic parser misses kind/term, try configured LLM fallback (strict JSON, always draft)")
@click.pass_context
def entitlement_add_from_doc(ctx: click.Context, line_item_id: str, doc_path: str, llm_fallback: bool) -> None:
    """Parse a plan PDF/text into a DRAFT entitlement flagged for human confirmation."""
    store = _get_store(ctx)
    try:
        res = add_entitlement_from_document(store, line_item_id, source_path=doc_path, actor="cli", use_llm=llm_fallback)
    except (ValueError, UnsafeDocumentError) as exc:
        store.close()
        raise click.ClickException(str(exc)) from exc
    e, p = res["entitlement"], res["parsed"]
    click.echo(f"draft entitlement {e['id']} created (needs_review=True)")
    click.echo(f"  parsed: kind={p.get('kind')} term={p.get('term_months')}m provider={p.get('provider') or '-'} scope={p.get('scope')} exclusions={p.get('exclusions')} confidence={p.get('confidence')}")
    click.echo(f"  clause: {p.get('clause')}")
    if p.get("issues"):
        click.echo(f"  notes: {p.get('issues')}")
    if p.get("llm_fallback_error"):
        click.echo(f"  llm fallback: {p.get('llm_fallback_error')}")
    click.echo(f"  review item: {res['review_item_id']}")
    click.echo(f"  confirm or correct with: cover entitlement confirm {e['id']} [--kind ... --term-months ... --scope ... --exclusions ... --provider ... --clause ...]")
    store.close()


@entitlement.command("confirm")
@click.argument("entitlement_id")
@click.option("--kind", type=click.Choice(["manufacturer", "seller", "extended", "adp", "paid_plan"]), default=None)
@click.option("--term-months", type=int, default=None)
@click.option("--provider", default=None)
@click.option("--scope", default=None, help="Comma separated incident types to override")
@click.option("--exclusions", default=None, help="Comma separated excluded incident types to override")
@click.option("--clause", default=None)
@click.option("--start-anchor", type=click.Choice(["purchase", "after_base"]), default=None)
@click.pass_context
def entitlement_confirm(ctx: click.Context, entitlement_id: str, kind, term_months, provider, scope, exclusions, clause, start_anchor) -> None:
    """Confirm (and optionally correct) a drafted entitlement so it can be recommended."""
    store = _get_store(ctx)
    try:
        res = confirm_entitlement(
            store,
            entitlement_id,
            kind=kind,
            term_months=term_months,
            provider=provider,
            incident_scope=[s.strip() for s in scope.split(",") if s.strip()] if scope else None,
            exclusions=[s.strip() for s in exclusions.split(",") if s.strip()] if exclusions else None,
            clause=clause,
            start_anchor=start_anchor,
            actor="cli",
        )
    except ValueError as exc:
        store.close()
        raise click.ClickException(str(exc)) from exc
    e = res["entitlement"]
    click.echo(f"entitlement {e['id']} confirmed: needs_review=0 kind={e['kind']} term={e['term_months']}m provider={e.get('provider') or '-'}")
    if res["changes"]:
        click.echo(f"  corrected fields: {res['changes']}")
    click.echo("it can now be recommended by `cover entitlement check`")
    store.close()


@entitlement.command("list")
@click.option("--line-item", "line_item_id", required=True)
@click.pass_context
def entitlement_list(ctx: click.Context, line_item_id: str) -> None:
    store = _get_store(ctx)
    rows = list_entitlements(store, line_item_id)
    if not rows:
        click.echo("no entitlements")
    for r in rows:
        click.echo(f"{r['id']} {r['kind']:<12} {r['provider']} term={r['term_months']}m start={r['start_anchor']} scope={r['incident_scope']} exclusions={r['exclusions']} clause={r.get('clause')}")
    store.close()


@entitlement.command("check")
@click.option("--line-item", "line_item_id", required=True)
@click.option("--incident", "incident_type", required=True, type=click.Choice(["defect", "accidental", "liquid", "wear", "theft"]))
@click.option("--month", "incident_month", type=int, default=None)
@click.option("--date", "incident_date", default=None)
@click.pass_context
def entitlement_check(ctx, line_item_id, incident_type, incident_month, incident_date):
    """Evaluate an incident against overlapping entitlements."""
    store = _get_store(ctx)
    try:
        res = evaluate_entitlements(store, line_item_id, incident_type, incident_month=incident_month, incident_date=incident_date)
    except ValueError as exc:
        store.close()
        raise click.ClickException(str(exc)) from exc
    click.echo(f"incident {res['incident_type']} on {res['incident_date']} (purchased {res['purchase_date']})")
    for m in res["matrix"]:
        click.echo(f"  [{m['eligible']:>9}] {m['kind']:<12} {str(m['provider']):<18} window {m['window_start']} -> {m['window_end']}")
        for reason in m["reasons"]:
            click.echo(f"              - {reason}")
    click.echo(f"recommended claim order: {res['recommended_kinds'] or 'NONE'}")
    for note in res["notes"]:
        click.echo(f"note: {note}")
    store.close()


# ---------------------------------------------------------------------------
# reminder
# ---------------------------------------------------------------------------
@cli.group()
def reminder() -> None:
    """Schedule and send durable reminders (outbox worker)."""


@reminder.command("schedule")
@click.option("--now", default=None, help="Reference time ISO (default now)")
@click.option("--channel", default="email")
@click.pass_context
def reminder_schedule(ctx, now, channel):
    store = _get_store(ctx)
    created = schedule_reminders(store, now=now, channel=channel, actor="cli")
    click.echo(f"scheduled {len(created)} reminders")
    for r in created:
        click.echo(f"  {r['id']} {r['kind']} {r['reminder_type']} due_at={r['due_at']} key={r['idempotency_key']}")
    store.close()


@reminder.command("list")
@click.option("--state", default=None)
@click.pass_context
def reminder_list(ctx, state):
    store = _get_store(ctx)
    rows = list_reminders(store, state=state)
    for r in rows:
        click.echo(f"{r['id']:<16} {r['state']:<9} {r['kind']:<9} {r['reminder_type']:<4} due_at={r['due_at']} attempts={r['attempts']} {str(r.get('raw_name') or '')[:28]} key={r['idempotency_key']}")
    if not rows:
        click.echo("no reminders")
    store.close()


@reminder.command("run")
@click.option("--now", default=None, help="Reference time ISO (default now)")
@click.option("--sink", "sink_path", default="outbox.jsonl", show_default=True, help="JSONL file where outgoing reminders are recorded (ignored when --smtp-host is set)")
@click.option("--worker-id", default="cli-worker", show_default=True)
@click.option("--lease-seconds", type=int, default=300, show_default=True)
@click.option("--smtp-host", default=None, envvar="COVER_SMTP_HOST", help="Send via SMTP instead of the JSONL sink")
@click.option("--smtp-port", type=int, default=587, show_default=True)
@click.option("--smtp-user", default=None, envvar="COVER_SMTP_USER")
@click.option("--smtp-password", default=None, envvar="COVER_SMTP_PASSWORD")
@click.option("--smtp-from", default="cover@localhost", envvar="COVER_SMTP_FROM", show_default=True)
@click.option("--smtp-to", default=None, envvar="COVER_SMTP_TO", help="Comma-separated recipient(s); defaults to --smtp-from")
@click.option("--no-starttls", is_flag=True, help="Disable STARTTLS on the SMTP connection")
@click.option("--telegram-token-env", default=None, help="Name of env var holding a Telegram Bot API token (sends to Telegram)")
@click.option("--telegram-chat-id", default=None, envvar="COVER_TELEGRAM_CHAT_ID", help="Telegram chat id for delivery")
@click.option("--whatsapp-token-env", default=None, help="Name of env var holding a WhatsApp Cloud API access token")
@click.option("--whatsapp-phone-number-id", default=None, envvar="COVER_WHATSAPP_PHONE_NUMBER_ID", help="WhatsApp Cloud API phone number id")
@click.option("--whatsapp-to", default=None, envvar="COVER_WHATSAPP_TO", help="Recipient phone number in E.164 format (e.g. 9198xxxxxxx)")
@click.pass_context
def reminder_run(ctx, now, sink_path, worker_id, lease_seconds, smtp_host, smtp_port, smtp_user, smtp_password, smtp_from, smtp_to, no_starttls, telegram_token_env, telegram_chat_id, whatsapp_token_env, whatsapp_phone_number_id, whatsapp_to):
    store = _get_store(ctx)
    chosen = [name for name, on in (("--smtp-host", bool(smtp_host)), ("--telegram-token-env", bool(telegram_token_env)), ("--whatsapp-token-env", bool(whatsapp_token_env))) if on]
    if len(chosen) > 1:
        store.close()
        raise click.UsageError("choose one delivery channel: --smtp-host, --telegram-token-env or --whatsapp-token-env")
    if smtp_host:
        recipients = [s.strip() for s in (smtp_to or smtp_from).split(",") if s.strip()]
        sink = SmtpSender(smtp_host, port=smtp_port, username=smtp_user, password=smtp_password, sender=smtp_from, recipients=recipients, use_starttls=not no_starttls)
        sink_label = f"smtp://{smtp_host}:{smtp_port}"
    elif telegram_token_env:
        token = os.environ.get(telegram_token_env, "")
        if not token:
            store.close()
            raise click.ClickException(f"set environment variable {telegram_token_env} to the Telegram bot token")
        if not telegram_chat_id:
            store.close()
            raise click.ClickException("--telegram-chat-id (or COVER_TELEGRAM_CHAT_ID) is required with --telegram-token-env")
        sink = TelegramSender(token, telegram_chat_id)
        sink_label = f"telegram:chat {telegram_chat_id}"
    elif whatsapp_token_env:
        token = os.environ.get(whatsapp_token_env, "")
        if not token:
            store.close()
            raise click.ClickException(f"set environment variable {whatsapp_token_env} to the WhatsApp Cloud API access token")
        if not whatsapp_phone_number_id:
            store.close()
            raise click.ClickException("--whatsapp-phone-number-id (or COVER_WHATSAPP_PHONE_NUMBER_ID) is required with --whatsapp-token-env")
        if not whatsapp_to:
            store.close()
            raise click.ClickException("--whatsapp-to (or COVER_WHATSAPP_TO) is required with --whatsapp-token-env")
        sink = WhatsAppSender(token, whatsapp_phone_number_id, whatsapp_to)
        sink_label = f"whatsapp:to {whatsapp_to}"
    else:
        sink = JsonlFileSink(sink_path)
        sink_label = os.path.abspath(sink_path)
    res = process_due(store, sink, now=now, worker_id=worker_id, lease_seconds=lease_seconds, actor="cli")
    click.echo(f"worker {worker_id}: claims={res['claims']} sent={len(res['sent'])} failed={len(res['failed'])} sink={sink_label}")
    for s in res["sent"]:
        click.echo(f"  sent {s['kind']} {s['reminder_type']} idempotency_key={s['idempotency_key']} attempt={s['attempts']}")
    for f in res["failed"]:
        click.echo(f"  FAILED {f['reminder_id']}: {f['error']}")
    store.close()


@reminder.command("ics")
@click.option("--out", "out_path", default="cover_deadlines.ics", show_default=True)
@click.pass_context
def reminder_ics(ctx, out_path):
    """Export current deadlines as an RFC 5545 all-day calendar (.ics) with alarms."""
    store = _get_store(ctx)
    text = build_ics(store)
    with open(out_path, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)
    harden_private_file(out_path)
    n_events = text.count("BEGIN:VEVENT")
    click.echo(f"wrote {n_events} deadline events to {os.path.abspath(out_path)}")
    store.close()


# ---------------------------------------------------------------------------
# claim
# ---------------------------------------------------------------------------
@cli.group()
def claim() -> None:
    """Build claim evidence packets and record outcomes."""


@claim.command("create")
@click.option("--line-item", "line_item_id", required=True)
@click.option("--incident", "incident_type", required=True, type=click.Choice(["defect", "accidental", "liquid", "wear", "theft"]))
@click.option("--month", "incident_month", type=int, default=None)
@click.option("--date", "incident_date", default=None)
@click.option("--description", default=None)
@click.option("--out", "out_dir", default="claims", show_default=True)
@click.pass_context
def claim_create(ctx, line_item_id, incident_type, incident_month, incident_date, description, out_dir):
    store = _get_store(ctx)
    try:
        res = create_claim(store, line_item_id, incident_type, incident_month=incident_month, incident_date=incident_date, description=description, out_dir=out_dir, actor="cli")
    except ValueError as exc:
        store.close()
        raise click.ClickException(str(exc)) from exc
    m = res["manifest"]
    click.echo(f"claim {res['claim']['id']} created (draft)")
    click.echo(f"  selected: {m['selected_entitlement_kind']} / {m['selected_entitlement_clause']}")
    click.echo(f"  recommended order: {m['recommended_kinds']}")
    click.echo(f"  packet: {res['packet_path']} ({m['packet_pdf']['total_pages']} pages, sha256 {m['packet_pdf']['sha256'][:16]}...)")
    click.echo(f"  email draft: {res['email_path']}")
    click.echo(f"  manifest: {res['manifest_path']}")
    for note in res["eligibility"].get("notes") or []:
        click.echo(f"  note: {note}")
    store.close()


@claim.command("list")
@click.pass_context
def claim_list(ctx):
    store = _get_store(ctx)
    for c in list_claims(store):
        click.echo(f"{c['id']} state={c['state']:<9} incident={c['incident_type']} line_item={c['line_item_id']} packet={c.get('packet_path')}")
    if not list_claims(store):
        click.echo("no claims")
    store.close()


@claim.command("outcome")
@click.argument("claim_id")
@click.option("--outcome", required=True, type=click.Choice(["submitted", "approved", "refused", "unknown"]))
@click.option("--reason", default=None)
@click.pass_context
def claim_outcome(ctx, claim_id, outcome, reason):
    store = _get_store(ctx)
    try:
        row = record_claim_outcome(store, claim_id, outcome, reason=reason, actor="cli")
    except ValueError as exc:
        store.close()
        raise click.ClickException(str(exc)) from exc
    click.echo(f"claim {row['id']} -> {row['state']}")
    if row.get("appeal_path"):
        click.echo(f"appeal draft: {row['appeal_path']}")
    store.close()


# ---------------------------------------------------------------------------
# reviews / audit
# ---------------------------------------------------------------------------
@cli.command("reviews")
@click.option("--kind", default=None)
@click.pass_context
def reviews(ctx: click.Context, kind: str | None) -> None:
    """List open review items (abstentions needing human confirmation)."""
    store = _get_store(ctx)
    rows = store.open_reviews(kind)
    for r in rows:
        click.echo(f"{r['id']} [{r['kind']}] {r['reason']} entity={r.get('entity_type')}:{r.get('entity_id')} payload={r.get('payload')}")
    if not rows:
        click.echo("no open review items")
    store.close()


@cli.command("resolve-review")
@click.argument("review_id")
@click.option("--note", default="resolved via CLI")
@click.pass_context
def resolve_review(ctx: click.Context, review_id: str, note: str) -> None:
    store = _get_store(ctx)
    store.resolve_review(review_id, note)
    store.audit("cli", "review.resolved", "review_item", review_id, {"note": note})
    click.echo(f"review {review_id} resolved")
    store.close()


@cli.command()
@click.option("--entity", default=None)
@click.option("--limit", default=100, type=int)
@click.pass_context
def audit(ctx: click.Context, entity: str | None, limit: int) -> None:
    """Show the append-only audit trail."""
    store = _get_store(ctx)
    for a in store.audit_list(entity_id=entity, limit=limit):
        click.echo(f"#{a['id']:<5} {a['at']} {a['actor']:<12} {a['action']:<32} {a.get('entity_type') or '':<16} {a.get('entity_id') or '':<16} {a.get('details') or ''}")
    store.close()


# ---------------------------------------------------------------------------
# catalog / product normalization
# ---------------------------------------------------------------------------
@cli.group()
def catalog() -> None:
    """Manage the product catalogue (SKU/GTIN/model/name → canonical category)."""


@catalog.command("import")
@click.argument("yaml_path", type=click.Path(exists=True, dir_okay=False))
@click.pass_context
def catalog_import(ctx: click.Context, yaml_path: str) -> None:
    """Import a catalogue YAML (idempotent on SKU or exact name)."""
    store = _get_store(ctx)
    try:
        rows = import_catalog(store, yaml_path)
    except ValueError as exc:
        store.close()
        raise click.ClickException(str(exc)) from exc
    click.echo(f"imported {len(rows)} catalogue entries from {yaml_path}")
    for r in rows:
        click.echo(f"  {r['id']} {r['category']:<18} sku={r.get('sku') or '-':<16} {r['name']}")
    store.close()


@catalog.command("add")
@click.option("--name", required=True)
@click.option("--category", required=True)
@click.option("--sku", default=None)
@click.option("--gtin", default=None)
@click.option("--model", default=None)
@click.option("--brand", default=None)
@click.option("--aliases", default=None, help="Comma separated alternative names")
@click.pass_context
def catalog_add(ctx: click.Context, name: str, category: str, sku: str | None, gtin: str | None, model: str | None, brand: str | None, aliases: str | None) -> None:
    """Add one product to the catalogue."""
    store = _get_store(ctx)
    try:
        row = add_catalog_entry(store, name, category, sku=sku, gtin=gtin, model=model, brand=brand, aliases=[a.strip() for a in (aliases or "").split(",") if a.strip()], actor="cli")
    except ValueError as exc:
        store.close()
        raise click.ClickException(str(exc)) from exc
    click.echo(f"catalogue entry {row['id']}: {row['name']} -> {row['category']} (sku={row.get('sku') or '-'}, model={row.get('model') or '-'})")
    store.close()


@catalog.command("list")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def catalog_list(ctx: click.Context, as_json: bool) -> None:
    store = _get_store(ctx)
    rows = list_catalog(store)
    if as_json:
        _out_json(rows)
    else:
        for r in rows:
            click.echo(f"{r['id']:<16} {r['category']:<18} sku={str(r.get('sku') or '-'):<16} model={str(r.get('model') or '-'):<18} {r['name']}")
        if not rows:
            click.echo("catalogue is empty")
    store.close()


@cli.group()
def product() -> None:
    """Normalize products against the catalogue and record human corrections."""


@product.command("normalize")
@click.option("--name", required=True)
@click.option("--sku", default=None)
@click.option("--gtin", default=None)
@click.option("--merchant", default=None)
@click.pass_context
def product_normalize(ctx: click.Context, name: str, sku: str | None, gtin: str | None, merchant: str | None) -> None:
    """Show how a raw product name would be normalized (signals, confidence, flags)."""
    store = _get_store(ctx)
    result = normalize_product(name, sku=sku, gtin=gtin, merchant=merchant, store=store)
    _out_json(result)
    store.close()


@product.command("correct")
@click.option("--line-item", "line_item_id", required=True)
@click.option("--category", required=True)
@click.option("--product-name", default=None)
@click.option("--model", default=None)
@click.option("--as-of", default=None)
@click.pass_context
def product_correct(ctx: click.Context, line_item_id: str, category: str, product_name: str | None, model: str | None, as_of: str | None) -> None:
    """Correct a line item's product category/name, remember it, and recompute its deadlines."""
    store = _get_store(ctx)
    try:
        res = correct_line_item_category(store, line_item_id, category, product_name=product_name, model=model, as_of=_as_of(as_of), actor="cli")
    except ValueError as exc:
        store.close()
        raise click.ClickException(str(exc)) from exc
    li = res["line_item"]
    click.echo(f"corrected line item {li['id']}: category={li['category']} product_name={li['product_name']}")
    click.echo(f"remembered correction {res['correction']['id']} (merchant={res['correction']['merchant']}, sku={res['correction'].get('sku') or '-'})")
    for d in res["deadlines"]["deadlines"]:
        click.echo(f"  {d['kind']:<11} {d['due_date']} [{d['status']}] {d['policy_version_id'] or '-'} seq={d['version_seq']}")
    for issue in res["deadlines"]["issues"]:
        click.echo(f"  FLAGGED: {issue['reason']}")
    store.close()


@product.command("set-policy-tag")
@click.option("--line-item", "line_item_id", required=True)
@click.option("--tag", required=True, help="Product-page policy tag, e.g. amazon_replacement_7 / amazon_returnable_10 / flipkart_replacement_7")
@click.option("--as-of", default=None)
@click.pass_context
def product_set_policy_tag(ctx: click.Context, line_item_id: str, tag: str, as_of: str | None) -> None:
    """Set the product-display-page policy tag and recompute that line item's deadlines."""
    store = _get_store(ctx)
    try:
        res = set_policy_tag(store, line_item_id, tag, as_of=_as_of(as_of), actor="cli")
    except ValueError as exc:
        store.close()
        raise click.ClickException(str(exc)) from exc
    li = res["line_item"]
    click.echo(f"line item {li['id']} policy tag: {li.get('product_policy_tag')}")
    for d in res["deadlines"]["deadlines"]:
        click.echo(f"  {d['kind']:<11} {d['due_date']} [{d['status']}] {d['policy_version_id'] or '-'} seq={d['version_seq']}")
    for issue in res["deadlines"]["issues"]:
        click.echo(f"  FLAGGED: {issue['reason']}")
    store.close()


@product.command("set-fulfilment")
@click.option("--line-item", "line_item_id", required=True)
@click.option("--fulfilment", required=True, help="Fulfilment channel, e.g. amazon_fulfilled / seller_fulfilled / flipkart_fulfilled")
@click.option("--as-of", default=None)
@click.pass_context
def product_set_fulfilment(ctx: click.Context, line_item_id: str, fulfilment: str, as_of: str | None) -> None:
    """Set the fulfilment channel (Amazon/Flipkart fulfilment) and recompute deadlines."""
    store = _get_store(ctx)
    try:
        res = set_fulfilment(store, line_item_id, fulfilment, as_of=_as_of(as_of), actor="cli")
    except ValueError as exc:
        store.close()
        raise click.ClickException(str(exc)) from exc
    li = res["line_item"]
    click.echo(f"line item {li['id']} fulfilment: {li.get('fulfilment')}")
    for d in res["deadlines"]["deadlines"]:
        click.echo(f"  {d['kind']:<11} {d['due_date']} [{d['status']}] {d['policy_version_id'] or '-'} seq={d['version_seq']}")
    for issue in res["deadlines"]["issues"]:
        click.echo(f"  FLAGGED: {issue['reason']}")
    store.close()


@product.command("verify-serial")
@click.option("--line-item", "line_item_id", required=True)
@click.option("--serial", required=True)
@click.option("--provider", type=click.Choice(["checksum", "http"]), default="checksum", show_default=True)
@click.option("--model", default=None, help="Optional product model for provider cross-check")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def product_verify_serial(ctx: click.Context, line_item_id: str, serial: str, provider: str, model: str | None, as_json: bool) -> None:
    """Attach a serial/IMEI and run best-effort lookup (checksum offline or configured HTTP)."""
    store = _get_store(ctx)
    try:
        res = verify_line_item_serial(store, line_item_id, serial, provider=provider, model=model, actor="cli")
    except ValueError as exc:
        store.close()
        raise click.ClickException(str(exc)) from exc
    li, lk = res["line_item"], res["lookup"]
    if as_json:
        click.echo(json.dumps({"line_item_id": li["id"], "serial": li.get("serial"), "lookup": lk}, ensure_ascii=False, indent=2))
    else:
        click.echo(f"serial {li.get('serial')} attached to {li['id']}")
        click.echo(f"lookup: provider={lk['provider']} status={lk['status']} model={lk.get('model') or '-'}")
        if lk.get("reason"):
            click.echo(f"  reason: {lk['reason']}")
        if lk.get("note"):
            click.echo(f"  note: {lk['note']}")
        if lk.get("review_item_id"):
            click.echo(f"  review: {lk['review_item_id']}")
    store.close()


@product.command("corrections")
@click.pass_context
def product_corrections(ctx: click.Context) -> None:
    """List remembered product corrections."""
    store = _get_store(ctx)
    rows = list_corrections(store)
    for r in rows:
        click.echo(f"{r['id']} merchant={r['merchant']} sku={r.get('sku') or '-'} raw='{r['raw_name_norm']}' -> {r['product_name']} [{r['category']}]")
    if not rows:
        click.echo("no corrections recorded")
    store.close()


# ---------------------------------------------------------------------------
# eval / demo / web
# ---------------------------------------------------------------------------
@cli.command("tags")
@click.option("--merchant", default=None, help="Filter by merchant, e.g. amazon_in / flipkart / bigbasket / blinkit")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def tags_cmd(ctx: click.Context, merchant: str | None, as_json: bool) -> None:
    """List product-page policy tags usable with `cover product set-policy-tag` (from imported packs)."""
    store = _get_store(ctx)
    rows = tag_vocabulary(store, merchant)
    if as_json:
        _out_json(rows)
    else:
        if not rows:
            click.echo("no tagged policies loaded (import fixtures/policy_pack/verified_public.yaml)")
        current_merchant = None
        for r in rows:
            if r["merchant"] != current_merchant:
                current_merchant = r["merchant"]
                click.echo(f"[{current_merchant}]")
            rule = f"{r['return_days']}d {r['return_type'] or ''}".strip() if r["return_days"] is not None else "no return rule"
            click.echo(f"  {r['product_policy_tag']:<32} {rule:<24} {r['policy_version_id']}")
            click.echo(f"      \"{r['citation'][:150]}\"")
        click.echo(f"{len(rows)} tags across {len({r['merchant'] for r in rows})} merchant(s) — set one with: cover product set-policy-tag --line-item ID --tag TAG")
    store.close()


@cli.command("merchants")
@click.option("--tier", type=int, default=None, help="Filter by tier (1 or 2)")
@click.option("--status", type=click.Choice(["verified", "pending"]), default=None, help="Filter: verified coverage or policy pending")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def merchants_cmd(ctx: click.Context, tier: int | None, status: str | None, as_json: bool) -> None:
    """List registered Tier-1 + Tier-2 apps and their policy coverage status."""
    store = _get_store(ctx)
    rows = list_merchants(store, tier=tier, status=status)
    if as_json:
        _out_json(rows)
    else:
        if not rows:
            click.echo("no merchants match")
        current_tier = None
        for m in rows:
            if m["tier"] != current_tier:
                current_tier = m["tier"]
                click.echo(f"[Tier {current_tier}]")
            state = "VERIFIED" if m["verified"] else "PENDING "
            wait = f" waitlist={m['waiting_requests']}" if m["waiting_requests"] else ""
            click.echo(
                f"  {m['slug']:<18} {state}  rules={m['rule_count']:<2} tags={m['tag_count']:<2} "
                f"{m['name']} ({m['category'] or '-'}){wait}"
            )
        summary = coverage_summary(store)
        click.echo(
            f"{summary['verified_merchants']} verified, {summary['pending_merchants']} pending policy, "
            f"{summary['waiting_requests']} waiting request(s) — request with: cover request-website NAME"
        )
    store.close()


@cli.command("request-website")
@click.argument("name")
@click.option("--website", default=None, help="Website URL (optional)")
@click.option("--note", default=None, help="What you buy there (optional)")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def request_website_cmd(ctx: click.Context, name: str, website: str | None, note: str | None, as_json: bool) -> None:
    """Request coverage for a missing website/app and wait until its policy is added."""
    store = _get_store(ctx)
    try:
        res = request_merchant(store, name, display_name=name, website=website, note=note, actor="cli")
    except ValueError as exc:
        store.close()
        raise click.ClickException(str(exc)) from exc
    if as_json:
        _out_json(res)
    elif res["already_verified"]:
        click.echo(
            f"{res['merchant']['name']} already has verified policy coverage "
            f"({res['merchant']['rule_count']} rule(s), {res['merchant']['tag_count']} tag(s)) — no waitlist needed."
        )
    else:
        req = res["request"]
        state = "created" if res["created"] else "existing waiting request"
        click.echo(f"WAITING: {req['display_name']} — request {req['id']} ({state})")
        click.echo(f"  page: http://127.0.0.1:8765/requests/{req['id']} (run `cover web` to open)")
        click.echo(
            "  stays orange/red until a verified policy (product-page tags or merchant-wide rule) for this merchant "
            "is imported; then it turns green and a pop-up notification is shown."
        )
    store.close()


@cli.command("requests")
@click.option("--state", type=click.Choice(["waiting", "added"]), default=None, help="Filter by request state")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def requests_cmd(ctx: click.Context, state: str | None, as_json: bool) -> None:
    """List coverage waitlist requests (waiting = orange/red, added = green)."""
    store = _get_store(ctx)
    rows = list_requests(store, state=state)
    if as_json:
        _out_json(rows)
    else:
        if not rows:
            click.echo("no coverage requests yet — create one with: cover request-website NAME")
        for r in rows:
            label = "WAITING" if r["state"] == "waiting" else "ADDED  "
            when = r["requested_at"] if r["state"] == "waiting" else (r.get("added_at") or "")
            unseen = " (NEW — pop-up pending)" if r["state"] == "added" and not r.get("seen_at") else ""
            click.echo(f"  {r['id']:<14} {label}  {r['registered_name'] or r['display_name']}  {str(when)[:16]}{unseen}")
            click.echo(f"      page: /requests/{r['id']}")
    store.close()


@cli.command("requests-seen")
@click.argument("request_id", required=False)
@click.pass_context
def requests_seen_cmd(ctx: click.Context, request_id: str | None) -> None:
    """Dismiss added-website pop-up notification(s): one request ID, or all when omitted."""
    store = _get_store(ctx)
    if request_id:
        ok = mark_request_seen(store, request_id, actor="cli")
        if not ok:
            store.close()
            raise click.ClickException(f"no unseen added request with id {request_id}")
        click.echo(f"dismissed pop-up for {request_id}")
    else:
        n = mark_all_requests_seen(store, actor="cli")
        click.echo(f"dismissed {n} added-merchant notification(s)")
    store.close()


@cli.command("eval")
@click.option("--corpus", default=None, help="Labelled corpus directory (default: bundled demo eval corpus)")
@click.option("--out", "out_dir", default="reports", show_default=True)
@click.option("--as-of", default=None)
@click.option("--pack", "pack_path", default=None)
@click.pass_context
def eval_cmd(ctx: click.Context, corpus: str | None, out_dir: str, as_of: str | None, pack_path: str | None) -> None:
    """Run the evaluation harness on a labelled corpus and write reports."""
    if corpus is None:
        corpus = str(default_eval_corpus()) if default_eval_corpus().exists() else "fixtures/eval_corpus"
    try:
        report = run_evaluation(corpus, out_dir, as_of=as_of, pack_path=pack_path)
    except Exception as exc:  # noqa: BLE001
        raise click.ClickException(str(exc)) from exc
    s = report["summary"]
    click.echo(f"documents={s['total_documents']} auto_correct={s['auto_correct']} manual_intervention={s['manual_intervention']} silent_wrong={s['silent_wrong']}")
    click.echo(f"deadlines: total={report['deadlines']['total']} auto_correct={report['deadlines']['auto_correct']} flagged={report['deadlines']['flagged']} silent_wrong={report['deadlines']['silent_wrong']}")
    art = report["calibration"].get("artifact") or {}
    click.echo(f"calibration artifact: n={art.get('n')} usable_for_auto_accept={art.get('usable_for_auto_accept')} (min n={art.get('min_n_for_auto_accept')})")
    click.echo(f"report written: {os.path.abspath(os.path.join(out_dir, 'eval_report.md'))}, eval_report.json and calibration.json")
    click.echo("note: synthetic/small corpora report gate=insufficient_sample; see report for honest interpretation.")
    _ = ctx


@cli.command("demo")
@click.argument("which", type=click.Choice(["all", "kernel", "policy-change", "crash", "claim", "plan"]), default="all")
@click.option("--out", "out_dir", default="demo_output", show_default=True)
def demo_cmd(which: str, out_dir: str) -> None:
    """Run scripted acceptance demos (Q13, Q14, Q15, Q17, P4-08) on isolated databases."""
    from . import demo as demo_mod

    if which == "kernel":
        lines = demo_mod.run_kernel_demo()
    elif which == "policy-change":
        lines = demo_mod.run_policy_change_demo()
    elif which == "crash":
        lines = demo_mod.run_crash_demo()
    elif which == "claim":
        lines = demo_mod.run_claim_demo(os.path.join(out_dir, "claim"))
    elif which == "plan":
        lines = demo_mod.run_plan_doc_demo(os.path.join(out_dir, "plan_doc"))
    else:
        lines = demo_mod.run_all_demos(out_dir)
    for line in lines:
        click.echo(line)


@cli.command("web")
@click.option("--host", default="127.0.0.1", show_default=True)
@click.option("--port", default=8765, type=int, show_default=True)
@click.option("--hosted", is_flag=True, help="Multi-user hosted mode: login/register + per-user isolated SQLite DBs")
@click.option("--auth-db", default=None, envvar="COVER_AUTH_DB", help="Auth DB path in hosted mode (default cover_auth.db)")
@click.option("--users-dir", default=None, envvar="COVER_USERS_DIR", help="Per-user data directory in hosted mode (default cover_users; each account gets <users-dir>/<user-id>/cover.db + documents/)")
@click.option("--no-registration", is_flag=True, help="Disable self-registration in hosted mode")
@click.option("--tls-cert", default=None, envvar="COVER_TLS_CERT", type=click.Path(exists=True, dir_okay=False), help="TLS certificate PEM for HTTPS")
@click.option("--tls-key", default=None, envvar="COVER_TLS_KEY", type=click.Path(exists=True, dir_okay=False), help="TLS private key PEM for HTTPS")
@click.option("--secure-cookies", is_flag=True, help="Set Secure cookie flag (when TLS terminates at a reverse proxy)")
@click.option("--allow-insecure-bind", is_flag=True, help="Explicitly allow the no-auth local UI to bind a non-loopback address (e.g. inside a container); never expose publicly")
@click.pass_context
def web_cmd(ctx: click.Context, host: str, port: int, hosted: bool, auth_db: str | None, users_dir: str | None, no_registration: bool, tls_cert: str | None, tls_key: str | None, secure_cookies: bool, allow_insecure_bind: bool) -> None:
    """Serve the web UI (local single-user, or multi-user hosted mode with auth/TLS)."""
    from .web import is_loopback_host, serve

    db_path = os.path.abspath(ctx.obj["db"])
    scheme = "https" if (tls_cert and tls_key) else "http"
    if not hosted and not is_loopback_host(host) and not allow_insecure_bind:
        raise click.ClickException(
            "Refusing to bind the no-auth local web UI to a non-loopback host. "
            "Use --hosted (auth/TLS) or explicitly pass --allow-insecure-bind only for isolated container use."
        )
    if hosted:
        auth_path = os.path.abspath(auth_db) if auth_db else os.path.abspath("cover_auth.db")
        udir = os.path.abspath(users_dir) if users_dir else os.path.abspath("cover_users")
        click.echo(f"COVER hosted UI on {scheme}://{host}:{port} (auth db: {auth_path}; user DB dir: {udir}) - Ctrl+C to stop")
        if not (tls_cert and tls_key) and not secure_cookies:
            click.echo("NOTE: hosted mode is running plain HTTP. Put it behind a TLS reverse proxy (set --secure-cookies) or pass --tls-cert/--tls-key before exposing to untrusted networks.")
        serve(
            db_path,
            host=host,
            port=port,
            hosted=True,
            auth_db=auth_path,
            users_dir=udir,
            allow_registration=not no_registration,
            secure_cookies=secure_cookies,
            tls_cert=tls_cert,
            tls_key=tls_key,
        )
    else:
        click.echo(f"COVER web UI on {scheme}://{host}:{port} (db: {db_path}) - Ctrl+C to stop")
        serve(
            db_path,
            host=host,
            port=port,
            tls_cert=tls_cert,
            tls_key=tls_key,
            allow_insecure_bind=allow_insecure_bind,
        )


@cli.command("app")
@click.option("--db", "db_opt", default=None, type=click.Path(dir_okay=False), help="Local DB path (default: global --db or cover.db)")
@click.option("--port", default=8765, type=int, show_default=True, help="Loopback port (falls back to a free port if busy)")
@click.option("--browser", "browser_path", default=None, type=click.Path(exists=True, dir_okay=False), help="Edge/Chrome/Chromium executable for the standalone app window")
@click.option("--profile-dir", default=None, type=click.Path(file_okay=False), help="Isolated browser profile directory for the app window")
@click.option("--no-window", is_flag=True, help="Start only the loopback app server; do not open an app window")
@click.pass_context
def app_cmd(ctx: click.Context, db_opt: str | None, port: int, browser_path: str | None, profile_dir: str | None, no_window: bool) -> None:
    """Open COVER as a standalone desktop-style app window (no tabs/address bar)."""
    from .app import AppError, run_app

    db_path = os.path.abspath(db_opt or ctx.obj["db"])
    try:
        run_app(
            db_path=db_path,
            port=port,
            browser_path=browser_path,
            profile_dir=profile_dir,
            no_window=no_window,
        )
    except AppError as exc:
        raise click.ClickException(str(exc)) from exc
    except KeyboardInterrupt:
        pass


@cli.group()
def auth() -> None:
    """Hosted-mode user administration (auth DB)."""


@auth.command("create-user")
@click.option("--email", required=True)
@click.option("--password", default=None, help="Password (prompted hidden if omitted; min 8 chars)")
@click.option("--auth-db", default="cover_auth.db", envvar="COVER_AUTH_DB")
def auth_create_user(email: str, password: str | None, auth_db: str) -> None:
    if password is None:
        password = click.prompt("Password", hide_input=True, confirmation_prompt=True)
    store = AuthStore(auth_db)
    try:
        user = store.create_user(email, password)
    except AuthError as exc:
        store.close()
        raise click.ClickException(str(exc)) from exc
    store.close()
    click.echo(f"created user {user['id']} {user['email']}")


@auth.command("list-users")
@click.option("--auth-db", default="cover_auth.db", envvar="COVER_AUTH_DB")
def auth_list_users(auth_db: str) -> None:
    store = AuthStore(auth_db)
    rows = store.list_users()
    store.close()
    if not rows:
        click.echo("no users")
    for u in rows:
        click.echo(f"{u['id']}  {u['email']}  created={u['created_at']}")


@auth.command("delete-user")
@click.argument("email")
@click.option("--auth-db", default="cover_auth.db", envvar="COVER_AUTH_DB")
@click.option("--delete-db", is_flag=True, help="Also delete the user's per-user SQLite DB/documents if --users-dir given")
@click.option("--users-dir", default="cover_users", envvar="COVER_USERS_DIR")
def auth_delete_user(email: str, auth_db: str, delete_db: bool, users_dir: str) -> None:
    store = AuthStore(auth_db)
    em = email.strip().lower()
    row = next((u for u in store.list_users() if u["email"] == em), None)
    if row is None:
        store.close()
        raise click.ClickException("user not found")
    ok = store.delete_user(row["id"])
    store.close()
    if delete_db:
        import shutil

        # Per-user layout: <users_dir>/<user_id>/{cover.db, documents/}.
        try:
            user_dir = hosted_user_dir(users_dir, row["id"])
            if user_dir.is_dir():
                shutil.rmtree(user_dir, ignore_errors=True)
        except (AuthError, OSError):
            pass
        # Clean up any legacy flat-layout DB files for this user only.
        base = os.path.join(users_dir, f"{row['id']}.db")
        for path in (base, base + "-wal", base + "-shm"):
            try:
                if os.path.exists(path):
                    os.remove(path)
            except OSError:
                pass
    click.echo(f"deleted user {row['id']} {row['email']}" if ok else "user not found")


# ---------------------------------------------------------------------------
# Multi-device sync (P4-06)
# ---------------------------------------------------------------------------
@cli.group()
def sync() -> None:
    """Append-only fact export/import for multi-device sync (single-sender lease)."""


@sync.command("export")
@click.option("--out", "out_path", required=True, type=click.Path(dir_okay=False), help="Output bundle JSON path")
@click.option("--owner", default=None, help="Lease owner id (default hostname+pid)")
@click.option("--device-id", default=None, help="Device id stored in bundle")
@click.pass_context
def sync_export(ctx: click.Context, out_path: str, owner: str | None, device_id: str | None) -> None:
    """Export facts + previously imported events to a portable sync bundle."""
    store = _get_store(ctx)
    lease_owner = (owner or f"{os.environ.get('COMPUTERNAME') or 'device'}-{os.getpid()}").strip()
    try:
        with sync_lease(store, lease_owner):
            bundle = export_sync_bundle(store, device_id=device_id)
            path = write_sync_bundle(bundle, out_path)
    except SyncError as exc:
        store.close()
        raise click.ClickException(str(exc)) from exc
    store.close()
    click.echo(f"sync export: {len(bundle['events'])} events -> {os.path.abspath(path)} (device={bundle['device_id']})")


@sync.command("import")
@click.option("--in", "in_path", required=True, type=click.Path(exists=True, dir_okay=False), help="Bundle JSON path")
@click.option("--owner", default=None, help="Lease owner id (default hostname+pid)")
@click.option("--as-of", default=None, help="Reference date for deterministic deadline recompute")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def sync_import(ctx: click.Context, in_path: str, owner: str | None, as_of: str | None, as_json: bool) -> None:
    """Import a sync bundle idempotently; recompute deadlines for affected orders."""
    store = _get_store(ctx)
    lease_owner = (owner or f"{os.environ.get('COMPUTERNAME') or 'device'}-{os.getpid()}").strip()
    try:
        bundle = read_sync_bundle(in_path)
        with sync_lease(store, lease_owner):
            res = import_sync_bundle(store, bundle, actor="cli-sync", as_of=as_of)
    except SyncError as exc:
        store.close()
        raise click.ClickException(str(exc)) from exc
    store.close()
    if as_json:
        _out_json(res)
    else:
        click.echo(
            f"sync import: applied={res['events_applied']} skipped={res['events_skipped']} ignored={len(res['ignored'])} "
            f"orders+{res['orders_created']} items+{res['line_items_created']} updated={res['line_items_updated']} "
            f"deliveries+{res['deliveries_created']} entitlements+{res['entitlements_created']} overrides+{res['overrides_applied']} "
            f"deadlines+{res['deadlines_created']}"
        )


def main() -> None:
    cli()


if __name__ == "__main__":
    main()
