"""Capture a browser-rendered merchant policy page and archive it as evidence.

Use this when scripted `requests` fetch hits a JS shell / 403 (e.g. Pai International,
Reliance Digital, DMart Ready, Croma, Myntra product pages). It drives system Chrome
or Edge through Playwright (headless), saves the rendered DOM + extracted text under
``verification/snapshots/``, upserts the entry in ``manifest.json`` and optionally
copies the HTML into ``fixtures/policy_snapshots/verified/`` for a policy pack.
Embedded third-party secrets in the page (e.g. Google Maps API keys) are redacted
with ``REDACTED_SECRET_*`` placeholders automatically via ``scripts/redaction.py``.

Requires the optional dev tool Playwright (``pip install playwright``); a system
Chrome/Edge is used, so no ``playwright install`` browser download is needed.

Examples
--------
    python scripts/capture_policy_dom.py --url https://www.croma.com/cancellation-and-return \\
        --slug croma_cancellation_return_rendered --merchant croma \\
        --label "Croma Cancellation & Return Policies (browser-rendered DOM)" \\
        --citation "within 48 hours of order delivery"

    python scripts/capture_policy_dom.py --url https://www.myntra.com/sarees \\
        --slug myntra_sample --merchant myntra --label "Myntra product page" \\
        --fixture myntra_product_sample.html --wait 6

Citation verification normalizes whitespace and searches the extracted text (scripts /
styles removed). Exit code 1 when the citation is not found or the page fails.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import shutil
import sys
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
from redaction import redact_text  # noqa: E402

SNAP_DIR = os.path.join(ROOT, "verification", "snapshots")
VERIFIED_DIR = os.path.join(ROOT, "fixtures", "policy_snapshots", "verified")
MANIFEST = os.path.join(SNAP_DIR, "manifest.json")
CHROME_CANDIDATES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
]
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
KEYWORDS = ("return", "replacement", "refund", "exchange", "days", "warranty")


def _clean_text(html: str) -> str:
    """Strip scripts/styles and return whitespace-collapsed visible-ish text lines."""
    # Reuse the exact cleaner used by fetch_policy_evidence.py when available.
    try:
        spec = importlib.util.spec_from_file_location(
            "fetch_policy_evidence", os.path.join(ROOT, "scripts", "fetch_policy_evidence.py")
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.clean_text(html)
    except Exception:
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(html, "html.parser")
        for tag in soup(["script", "style", "noscript", "svg"]):
            tag.decompose()
        lines = [" ".join(ln.split()) for ln in soup.get_text("\n").splitlines()]
        return "\n".join(ln for ln in lines if ln)


def _find_chrome(explicit: str | None) -> str | None:
    if explicit:
        return explicit if os.path.exists(explicit) else None
    env = os.environ.get("COVER_CHROME_PATH")
    if env and os.path.exists(env):
        return env
    for p in CHROME_CANDIDATES:
        if os.path.exists(p):
            return p
    return None


def capture(url: str, *, chrome: str | None = None, wait: float = 5.0) -> tuple[str, str, str | None, int | None, dict[str, int]]:
    """Return (final_url, sanitized_html, title, http_status, redaction_counts). Raises RuntimeError on failure.

    Secrets embedded by the merchant page (e.g. Google Maps JS API keys in script
    URLs) are redacted before returning/saving so evidence snapshots never commit
    live credentials.
    """
    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:  # pragma: no cover - optional dev dependency
        raise RuntimeError(
            "Playwright is required for rendered capture: pip install playwright "
            "(system Chrome/Edge is used; no `playwright install` needed)"
        ) from exc
    path = _find_chrome(chrome)
    if not path:
        raise RuntimeError(
            "No Chrome/Edge binary found. Pass --chrome PATH or set COVER_CHROME_PATH."
        )
    with sync_playwright() as p:
        browser = p.chromium.launch(
            executable_path=path,
            headless=True,
            args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
        )
        ctx = browser.new_context(user_agent=UA, locale="en-IN", viewport={"width": 1366, "height": 900})
        page = ctx.new_page()
        try:
            resp = page.goto(url, wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(int(wait * 1000))
            html = page.content()
            html, redactions = redact_text(html)
            title = page.title()
            final_url = page.url
            status = resp.status if resp is not None else None
            return final_url, html, title, status, redactions
        finally:
            page.close()
            browser.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Archive a browser-rendered policy page as evidence.")
    parser.add_argument("--url", required=True, help="Page URL to capture")
    parser.add_argument("--slug", required=True, help="Snapshot slug, e.g. myntra_product_saree_rendered")
    parser.add_argument("--merchant", required=True, help="Merchant slug, e.g. myntra / croma")
    parser.add_argument("--label", default=None, help="Human label stored in manifest")
    parser.add_argument("--fixture", default=None, help="Copy HTML to fixtures/policy_snapshots/verified/<name>")
    parser.add_argument("--citation", default=None, help="Verbatim citation that must appear in extracted text")
    parser.add_argument("--wait", type=float, default=5.0, help="Extra seconds to wait after DOM load (default 5)")
    parser.add_argument("--chrome", default=None, help="Path to Chrome/Edge executable")
    parser.add_argument("--dry-run", action="store_true", help="Capture and check only; write nothing")
    parser.add_argument("--note", default=None, help="Optional manifest note")
    args = parser.parse_args(argv)

    try:
        final_url, html, title, status, redactions = capture(args.url, chrome=args.chrome, wait=args.wait)
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    raw = html.encode("utf-8")
    if redactions:
        print(f"secrets_redacted={redactions} (embedded page secrets replaced with REDACTED_SECRET_* placeholders)")
    text = _clean_text(html)
    lines = text.splitlines()
    keyword_lines = sum(
        1 for ln in lines if any(k in ln.lower() for k in KEYWORDS) and 12 < len(ln) < 700
    )
    norm = " ".join(text.split())
    citation_ok = True
    if args.citation:
        citation_ok = " ".join(args.citation.split()) in norm
    print(f"captured: {final_url}")
    print(f"title: {title!r} status={status} bytes={len(raw)} lines={len(lines)} keyword_lines={keyword_lines}")
    print(f"sha256: {hashlib.sha256(raw).hexdigest()}")
    if args.citation:
        print(f"citation_present={citation_ok}")
        if not citation_ok:
            print("ERROR: citation not found verbatim in extracted text — check wording/snapshot", file=sys.stderr)
            print("citation:", args.citation, file=sys.stderr)
    if args.dry_run:
        print("dry-run: no files written")
        return 0 if citation_ok else 1

    os.makedirs(SNAP_DIR, exist_ok=True)
    html_path = os.path.join(SNAP_DIR, f"{args.slug}.html")
    txt_path = os.path.join(SNAP_DIR, f"{args.slug}.txt")
    with open(html_path, "w", encoding="utf-8") as fh:
        fh.write(html)
    with open(txt_path, "w", encoding="utf-8") as fh:
        fh.write(text + "\n")

    note = args.note or (
        "Browser-rendered DOM (headless Chrome/Playwright); scripted requests fetch may return a JS shell "
        "or be blocked. Evidence only — quote verbatim from this snapshot. Secrets embedded in the page are redacted."
    )
    if redactions:
        note += f" Redacted embedded page secrets: {redactions}."
    entry = {
        "slug": args.slug,
        "url": args.url,
        "merchant": args.merchant,
        "label": args.label or args.slug,
        "http_status": status,
        "bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "title": title,
        "text_lines": len(lines),
        "keyword_lines": keyword_lines,
        "note": note,
        "rendered_html": f"verification/snapshots/{args.slug}.html",
        "text": f"verification/snapshots/{args.slug}.txt",
    }
    if os.path.exists(MANIFEST):
        with open(MANIFEST, "r", encoding="utf-8") as fh:
            manifest = json.load(fh)
    else:
        manifest = {"note": "Public policy pages archived as review evidence only; not a verified policy pack.", "snapshots": []}
    manifest["snapshots"] = [s for s in manifest.get("snapshots", []) if s.get("slug") != args.slug]
    manifest["snapshots"].append(entry)
    manifest["fetched_at"] = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    with open(MANIFEST, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2, ensure_ascii=False)
    print(f"manifest updated: {MANIFEST} ({len(manifest['snapshots'])} snapshots)")

    if args.fixture:
        os.makedirs(VERIFIED_DIR, exist_ok=True)
        dest = os.path.join(VERIFIED_DIR, os.path.basename(args.fixture))
        shutil.copyfile(html_path, dest)
        print(f"fixture copied: {dest}")
    print("next: add a rule to fixtures/policy_pack/verified_public.yaml (snapshot_path: ../policy_snapshots/verified/<fixture>),")
    print("      add the RENDERED entry in scripts/fetch_policy_evidence.py, then run `cover policy validate ...`")
    return 0 if citation_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
