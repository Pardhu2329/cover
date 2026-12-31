"""Shared utilities: dates, ids, hashing, JSON."""
from __future__ import annotations

import calendar
import hashlib
import ipaddress
import json
import os
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any


def utcnow() -> str:
    """Current UTC timestamp as ISO-8601 string (seconds precision)."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def parse_date(value: Any) -> date:
    """Parse YYYY-MM-DD (or date/datetime) into a date."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        raise ValueError(f"not a date: {value!r}")
    return date.fromisoformat(value.strip()[:10])


def fmt_date(value: Any) -> str:
    return parse_date(value).isoformat()


def add_days(value: Any, days: int) -> date:
    return parse_date(value) + timedelta(days=int(days))


def add_months(value: Any, months: int) -> date:
    """Calendar month arithmetic with day clamping (31 Jan + 1 month = 28/29 Feb)."""
    d = parse_date(value)
    total = (d.year * 12 + (d.month - 1)) + int(months)
    year, month_index = divmod(total, 12)
    month = month_index + 1
    day = min(d.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def money_to_cents(value: Any) -> int | None:
    """Convert a rupee amount (int/float/str, commas allowed) to exact integer paise/cents.

    Uses Decimal so values like 19.99 never suffer binary-float rounding drift.
    Returns None for missing/invalid/non-finite input.
    """
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return None
    cleaned = str(value).replace(",", "").strip()
    if not cleaned:
        return None
    try:
        amount = Decimal(cleaned)
    except (InvalidOperation, ValueError):
        return None
    if not amount.is_finite():
        return None
    return int((amount * Decimal(100)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def canonical_json(obj: Any) -> str:
    """Deterministic JSON used for hashing, traces and storage."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)


def pretty_json(obj: Any) -> str:
    return json.dumps(obj, indent=2, sort_keys=True, default=str)


def loads(value: Any, default: Any = None) -> Any:
    if value is None or value == "":
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str | os.PathLike[str]) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def ensure_dir(path: str | os.PathLike[str]) -> str:
    os.makedirs(path, exist_ok=True)
    return str(path)


def harden_private_dir(path: str | os.PathLike[str]) -> str:
    """Create/keep a directory private to the current OS account (best effort on POSIX)."""
    os.makedirs(path, mode=0o700, exist_ok=True)
    if os.name != "nt":
        try:
            os.chmod(path, 0o700)
        except OSError:
            pass
    return str(path)


def is_loopback_host(host: str | None) -> bool:
    h = str(host or "").strip().strip("[]").lower()
    if h == "localhost":
        return True
    try:
        return ipaddress.ip_address(h).is_loopback
    except ValueError:
        return False


def harden_private_file(path: str | os.PathLike[str]) -> None:
    """Restrict a sensitive file to the current OS account (best effort on POSIX)."""
    if os.name != "nt":
        try:
            if os.path.exists(path):
                os.chmod(path, 0o600)
        except OSError:
            pass


def truncate(text: str | None, limit: int = 160) -> str:
    if not text:
        return ""
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def normalize_text(text: str | None) -> str:
    """Lowercase, collapse whitespace, drop common boilerplate punctuation noise."""
    if not text:
        return ""
    return " ".join(str(text).replace("\u00a0", " ").lower().split())
