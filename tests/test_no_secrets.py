"""Guard: no API keys/tokens/private keys committed in source, docs, fixtures or snapshots."""
from __future__ import annotations

import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Constructed so this test file does not match itself.
SECRET_PATTERNS: dict[str, str] = {
    "google_api_key": r"AI" r"za[0-9A-Za-z_\-]{20,}",
    "google_oauth_token": r"ya29\.[0-9A-Za-z_\-]{20,}",
    "aws_access_key": r"AKIA[0-9A-Z]{16}",
    "github_token": r"gh[pousr]_[A-Za-z0-9]{20,}",
    "slack_token": r"xox[baprs]-[A-Za-z0-9-]{10,}",
    "stripe_key": r"sk_(?:live|test)_[0-9A-Za-z]{16,}",
    "private_key": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
}

SKIP_DIRS = {
    ".git",
    "build",
    "dist",
    ".pytest_cache",
    "__pycache__",
    "cover.egg-info",
    "demo_output",
    "documents",
    ".cover_snapshots",
    ".venv",
    "venv",
}
SKIP_EXTS = {
    ".db",
    ".sqlite",
    ".pyc",
    ".whl",
    ".gz",
    ".zip",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".ico",
    ".pdf",
    ".woff",
    ".woff2",
    ".ttf",
}


def _redaction_module():
    spec = importlib.util.spec_from_file_location("redaction", ROOT / "scripts" / "redaction.py")
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def test_redaction_replaces_embedded_secrets_and_is_idempotent():
    red = _redaction_module()
    google_key = "AI" + "za" + "A" * 35
    html = (
        '<html><body>'
        f'<script src="https://maps.googleapis.com/maps/api/js?key={google_key}&amp;libraries=places"></script>'
        '<p>Easy 7 days returns and exchanges</p>'
        '</body></html>'
    )
    clean, counts = red.redact_text(html)
    assert google_key not in clean
    assert "REDACTED_SECRET_GOOGLE_API_KEY" in clean
    assert counts.get("GOOGLE_API_KEY") == 1
    assert "Easy 7 days returns and exchanges" in clean
    # Already-redacted content is left untouched (idempotent).
    clean2, counts2 = red.redact_text(clean)
    assert clean2 == clean and counts2 == {}
    # Query-param secrets unrelated to known providers are redacted too.
    clean3, counts3 = red.redact_text('<a href="https://x.test/api?token=abc123secretvalue&x=1">x</a>')
    assert "abc123secretvalue" not in clean3 and counts3.get("QUERY_PARAM") == 1


def test_no_committed_secrets_in_repo_files():
    hits: list[str] = []
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(ROOT)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        if path.suffix.lower() in SKIP_EXTS:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for name, pat in SECRET_PATTERNS.items():
            for m in re.finditer(pat, text):
                hits.append(f"{rel.as_posix()} ({name}: {m.group(0)[:6]}…{m.group(0)[-4:]})")
    assert not hits, "Potential secret(s) found in repository files:\n" + "\n".join(hits[:20])
