"""Redact secrets embedded in merchant HTML before archiving evidence.

Merchant pages routinely embed third-party credentials in their HTML/JS (for example a
Google Maps JS API key in a `<script src="https://maps.googleapis.com/maps/api/js?key=...">`
tag). Evidence snapshots are committed to a public repository, so raw HTML must never be
stored with live keys. Both ``fetch_policy_evidence.py`` and ``capture_policy_dom.py``
run :func:`redact_text` before writing any snapshot/fixture.

Returned replacement values are deterministic placeholders (``REDACTED_SECRET_...``) so
the surrounding page structure/citation text stays intact.
"""
from __future__ import annotations

import re

REDACTED = "REDACTED_SECRET"

# Ordered (name, pattern). Keep patterns specific enough to avoid corrupting policy text.
_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("GOOGLE_API_KEY", re.compile(r"AIza[0-9A-Za-z_\-]{20,}")),
    ("GOOGLE_OAUTH_TOKEN", re.compile(r"ya29\.[0-9A-Za-z_\-]{20,}")),
    ("AWS_ACCESS_KEY", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("GITHUB_TOKEN", re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}")),
    ("SLACK_TOKEN", re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}")),
    ("STRIPE_KEY", re.compile(r"sk_(?:live|test)_[0-9A-Za-z]{16,}")),
    (
        "PRIVATE_KEY",
        re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
    ),
]

# Query-string secrets (common in embedded script URLs). Already-redacted placeholders
# are left alone so a Google key isn't double-tagged.
_QUERY_PARAM = re.compile(
    r"(?i)([?&](?:key|api_key|apikey|access_token|token|secret)=)([^&\"'\s<>\\]+)"
)


def redact_text(text: str) -> tuple[str, dict[str, int]]:
    """Return (redacted_text, counts_by_kind). Deterministic and idempotent."""
    counts: dict[str, int] = {}

    def _replace(kind: str):
        def repl(_m: re.Match[str]) -> str:
            counts[kind] = counts.get(kind, 0) + 1
            return f"{REDACTED}_{kind}"

        return repl

    for kind, pat in _PATTERNS:
        text = pat.sub(_replace(kind), text)

    def _qrepl(m: re.Match[str]) -> str:
        if m.group(2).startswith(REDACTED):
            return m.group(0)
        counts["QUERY_PARAM"] = counts.get("QUERY_PARAM", 0) + 1
        return m.group(1) + f"{REDACTED}_QUERY_PARAM"

    text = _QUERY_PARAM.sub(_qrepl, text)
    return text, counts


def redact_bytes(data: bytes) -> tuple[bytes, dict[str, int]]:
    """Redact a UTF-8 HTML byte payload; returns (bytes, counts)."""
    text, counts = redact_text(data.decode("utf-8", errors="replace"))
    if not counts:
        return data, counts
    return text.encode("utf-8", errors="replace"), counts
