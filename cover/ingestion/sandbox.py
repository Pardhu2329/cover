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
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from ..util import sha256_bytes

DOCKER_IMAGE_ENV = "COVER_SANDBOX_IMAGE"
DEFAULT_DOCKER_IMAGE = "cover:v0.1.0"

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


def _parse_worker_output(stdout: str) -> dict:
    try:
        payload = json.loads((stdout or "").strip().splitlines()[-1])
    except (ValueError, IndexError) as exc:
        raise UnsafeDocumentError("pdf worker returned invalid output") from exc
    if not payload.get("ok"):
        raise UnsafeDocumentError(str(payload.get("error") or "pdf parse failed"))
    return payload


def _extract_pdf_subprocess(data: bytes, filename: str | None = None) -> dict:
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
        payload = _parse_worker_output(proc.stdout or "")
        return {
            "pages": payload.get("pages", []),
            "page_count": int(payload.get("page_count", 0)),
            "sha256": digest,
            "filename": filename,
            "sandbox": "subprocess",
        }
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def _extract_pdf_docker(data: bytes, filename: str | None = None) -> dict:
    """Run the PDF worker inside a locked-down Docker container (P4-11).

    Hardening flags: no network, read-only root filesystem, all capabilities dropped,
    no-new-privileges, pids/memory/cpu limits, input mounted read-only at /work,
    isolated tmpfs for /tmp. The image must have COVER + PyMuPDF installed (default
    ``cover:v0.1.0`` via ``COVER_SANDBOX_IMAGE``).
    """
    validate_pdf_bytes(data)
    digest = sha256_bytes(data)
    if shutil.which("docker") is None:
        raise UnsafeDocumentError("docker sandbox requested but docker CLI was not found")
    image = os.environ.get(DOCKER_IMAGE_ENV) or DEFAULT_DOCKER_IMAGE
    tmpdir = tempfile.mkdtemp(prefix="cover_pdf_docker_")
    try:
        in_path = os.path.join(tmpdir, "input.pdf")
        with open(in_path, "wb") as fh:
            fh.write(data)
        cmd = [
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "--read-only",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--pids-limit",
            "64",
            "--memory",
            "256m",
            "--cpus",
            "1",
            "--tmpfs",
            "/tmp:rw,noexec,nosuid,size=16m",
            "-e",
            "PYTHONDONTWRITEBYTECODE=1",
            "-e",
            "PYTHONIOENCODING=utf-8",
            "-v",
            f"{tmpdir}:/work:ro",
            "--entrypoint",
            "python",
            image,
            "-m",
            "cover.ingestion._pdf_worker",
            "/work/input.pdf",
            str(MAX_PDF_PAGES),
        ]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=PARSE_TIMEOUT_SECONDS + 20,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise UnsafeDocumentError("pdf docker sandbox timed out") from exc
        if proc.returncode != 0:
            raise UnsafeDocumentError(f"pdf docker sandbox failed (exit {proc.returncode})")
        payload = _parse_worker_output(proc.stdout or "")
        return {
            "pages": payload.get("pages", []),
            "page_count": int(payload.get("page_count", 0)),
            "sha256": digest,
            "filename": filename,
            "sandbox": "docker",
        }
    finally:
        try:
            for name in os.listdir(tmpdir):
                try:
                    os.unlink(os.path.join(tmpdir, name))
                except OSError:
                    pass
            os.rmdir(tmpdir)
        except OSError:
            pass


def extract_pdf_bytes(data: bytes, filename: str | None = None, *, sandbox_mode: str | None = None) -> dict:
    """Validate PDF bytes and extract text via isolated worker.

    Default worker is a local subprocess with stripped env + timeout. Set
    ``COVER_SANDBOX_MODE=docker`` (or pass ``sandbox_mode="docker"``) to run the
    worker in a locked-down Docker container (P4-11) using ``COVER_SANDBOX_IMAGE``
    (default ``cover:v0.1.0``). Docker failures raise instead of silently falling
    back to the weaker subprocess mode.

    Returns {"pages": [text...], "page_count": n, "sha256": hex, "filename": ...,
    "sandbox": "subprocess"|"docker"}.
    """
    mode = (sandbox_mode or os.environ.get("COVER_SANDBOX_MODE") or "subprocess").strip().lower()
    if mode == "docker":
        return _extract_pdf_docker(data, filename=filename)
    if mode != "subprocess":
        raise UnsafeDocumentError(f"unknown sandbox mode: {mode}")
    return _extract_pdf_subprocess(data, filename=filename)


def extract_pdf_file(path: str) -> dict:
    p = Path(path)
    if not p.exists():
        raise UnsafeDocumentError(f"file not found: {path}")
    if p.stat().st_size > MAX_PDF_BYTES:
        raise UnsafeDocumentError(f"document too large: {p.stat().st_size} bytes > {MAX_PDF_BYTES}")
    with open(p, "rb") as fh:
        data = fh.read(MAX_PDF_BYTES + 1)
    return extract_pdf_bytes(data, filename=p.name)
