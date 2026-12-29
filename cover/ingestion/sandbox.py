"""Sandboxed PDF validation + text extraction.

Security posture (docs/DESIGN_QA.md Round 2 Q10):
  * documents are untrusted input: size, header, page-count and active-content
    pre-scan checks reject dangerous / malformed PDFs before parsing;
  * actual parsing happens in an isolated subprocess with a wall-clock timeout,
    stripped environment and no network usage by the worker;
  * this is process isolation + hard limits, NOT an OS sandbox/container. That
    limitation is documented honestly in STATUS.md; production hardening would
    run the worker in a locked-down container/seccomp.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from ..util import sha256_bytes

MAX_PDF_BYTES = 5 * 1024 * 1024
MAX_PDF_PAGES = 20
PARSE_TIMEOUT_SECONDS = 15

# Active/embedded content markers that a plain invoice has no reason to contain.
FORBIDDEN_MARKERS = (
    b"/JavaScript",
    b"/JS",
    b"/OpenAction",
    b"/AA",
    b"/Launch",
    b"/EmbeddedFile",
    b"/XFA",
    b"/RichMedia",
    b"/AcroForm",
)


class UnsafeDocumentError(ValueError):
    """Raised when a document violates safety limits or contains active content."""


def validate_pdf_bytes(data: bytes, max_bytes: int = MAX_PDF_BYTES) -> None:
    if not isinstance(data, (bytes, bytearray)):
        raise UnsafeDocumentError("document is not bytes")
    if len(data) == 0:
        raise UnsafeDocumentError("empty document")
    if len(data) > max_bytes:
        raise UnsafeDocumentError(f"document too large: {len(data)} bytes > {max_bytes}")
    if not bytes(data[:5]).startswith(b"%PDF-"):
        raise UnsafeDocumentError("not a PDF (missing %PDF- header)")
    # Only inspect the header region + first chunk for markers to limit work;
    # embedded streams may be compressed, but these names usually appear in object dicts.
    head = bytes(data[: min(len(data), 512 * 1024)])
    for marker in FORBIDDEN_MARKERS:
        if marker in head:
            raise UnsafeDocumentError(f"active/embedded PDF feature rejected: {marker.decode('ascii', 'replace')}")


def _worker_env() -> dict[str, str]:
    env = {
        "PATH": os.environ.get("PATH", ""),
        "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
        "PYTHONIOENCODING": "utf-8",
    }
    # make `cover` importable in the subprocess even without installation
    root = str(Path(__file__).resolve().parents[2])
    env["PYTHONPATH"] = root + (os.pathsep + os.environ["PYTHONPATH"] if os.environ.get("PYTHONPATH") else "")
    return env


def extract_pdf_bytes(data: bytes, filename: str | None = None) -> dict:
    """Validate PDF bytes and extract text via isolated subprocess.

    Returns {"pages": [text...], "page_count": n, "sha256": hex, "filename": ...}.
    Raises UnsafeDocumentError on validation / worker failure.
    """
    validate_pdf_bytes(data)
    digest = sha256_bytes(data)
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(prefix="cover_pdf_", suffix=".pdf", delete=False) as fh:
            fh.write(data)
            tmp_path = fh.name
        try:
            proc = subprocess.run(
                [sys.executable, "-m", "cover.ingestion._pdf_worker", tmp_path, str(MAX_PDF_PAGES)],
                capture_output=True,
                text=True,
                timeout=PARSE_TIMEOUT_SECONDS,
                env=_worker_env(),
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise UnsafeDocumentError(f"pdf parsing timed out after {PARSE_TIMEOUT_SECONDS}s") from exc
        if proc.returncode != 0:
            raise UnsafeDocumentError(f"pdf worker failed (exit {proc.returncode})")
        try:
            payload = json.loads((proc.stdout or "").strip().splitlines()[-1])
        except (ValueError, IndexError) as exc:
            raise UnsafeDocumentError("pdf worker returned invalid output") from exc
        if not payload.get("ok"):
            raise UnsafeDocumentError(str(payload.get("error") or "pdf parse failed"))
        return {
            "pages": payload.get("pages", []),
            "page_count": int(payload.get("page_count", 0)),
            "sha256": digest,
            "filename": filename,
        }
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def extract_pdf_file(path: str) -> dict:
    p = Path(path)
    if not p.exists():
        raise UnsafeDocumentError(f"file not found: {path}")
    if p.stat().st_size > MAX_PDF_BYTES:
        raise UnsafeDocumentError(f"document too large: {p.stat().st_size} bytes > {MAX_PDF_BYTES}")
    with open(p, "rb") as fh:
        data = fh.read(MAX_PDF_BYTES + 1)
    return extract_pdf_bytes(data, filename=p.name)
