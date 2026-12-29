"""Shared utilities: dates, ids, hashing, JSON."""
from __future__ import annotations

import calendar
import hashlib
import json
import os
import uuid
from datetime import date, datetime, timedelta, timezone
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
