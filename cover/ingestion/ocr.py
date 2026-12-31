"""Sandboxed receipt-image OCR (P4-01).

Validates image bytes (size/header), runs OCR in an isolated subprocess with a
stripped environment and timeout (or injectable engine for tests), and returns
plain text + confidence. Default engine auto-detects ``paddleocr`` (PaddleOCR) or
``pytesseract`` + Tesseract CLI; if neither is installed the caller gets a clear
``OCRUnavailableError`` (and the pipeline records a review / rejects cleanly), never
fabricated text.

OCR text is treated as untrusted extraction input: it goes through the same
deterministic parsers and results are flagged for human review (``ocr_extraction_used``).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable

from ..util import sha256_bytes

MAX_IMAGE_BYTES = 10 * 1024 * 1024
OCR_TIMEOUT_SECONDS = 45
IMAGE_MAGIC = {
    b"\x89PNG\r\n\x1a\n": ".png",
    b"\xff\xd8\xff": ".jpg",
}


class OCRUnavailableError(ValueError):
    """Raised when no OCR engine is available/configured or OCR fails."""


def detect_image_ext(data: bytes) -> str:
    if not isinstance(data, (bytes, bytearray)):
        raise OCRUnavailableError("image is not bytes")
    if len(data) == 0:
        raise OCRUnavailableError("empty image")
    if len(data) > MAX_IMAGE_BYTES:
        raise OCRUnavailableError(f"image too large: {len(data)} bytes > {MAX_IMAGE_BYTES}")
    raw = bytes(data)
    for magic, ext in IMAGE_MAGIC.items():
        if raw.startswith(magic):
            return ext
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return ".webp"
    raise OCRUnavailableError("unsupported image format (expected PNG/JPEG/WEBP)")


def _paddleocr_engine(path: str) -> dict[str, Any]:
    try:
        from paddleocr import PaddleOCR  # type: ignore
    except Exception as exc:  # noqa: BLE001
        raise OCRUnavailableError("paddleocr is not installed (pip install '.[ocr-paddle]')") from exc
    try:
        ocr = PaddleOCR(use_angle_cls=True, lang="en", show_log=False)
        result = ocr.ocr(path)
    except Exception as exc:  # noqa: BLE001
        raise OCRUnavailableError(f"PaddleOCR failed: {type(exc).__name__}") from exc
    lines: list[str] = []
    confs: list[float] = []
    for page in result or []:
        if not page:
            continue
        for entry in page:
            try:
                text, conf = entry[1][0], float(entry[1][1])
            except Exception:  # noqa: BLE001
                continue
            if text and str(text).strip():
                lines.append(str(text).strip())
                confs.append(max(0.0, min(1.0, conf)))
    return {"text": "\n".join(lines), "confidence": round(sum(confs) / len(confs), 4) if confs else None, "engine": "paddleocr"}


def _tesseract_engine(path: str) -> dict[str, Any]:
    if shutil.which("tesseract") is None:
        raise OCRUnavailableError("tesseract binary is not installed (install Tesseract-OCR)")
    try:
        import pytesseract  # type: ignore
        from PIL import Image  # type: ignore
    except Exception as exc:  # noqa: BLE001
        raise OCRUnavailableError("pytesseract/Pillow not installed (pip install '.[ocr]')") from exc
    try:
        img = Image.open(path)
        text = pytesseract.image_to_string(img)
        data = pytesseract.image_to_data(img, output_type=pytesseract.Output.DICT)
    except Exception as exc:  # noqa: BLE001
        raise OCRUnavailableError(f"Tesseract OCR failed: {type(exc).__name__}") from exc
    confs = []
    for c in data.get("conf", []):
        try:
            val = float(c)
        except (TypeError, ValueError):
            continue
        if val >= 0:
            confs.append(val / 100.0)
    return {"text": text or "", "confidence": round(sum(confs) / len(confs), 4) if confs else None, "engine": "tesseract"}


def run_ocr_engine(image_path: str, engine: str = "auto") -> dict[str, Any]:
    """Run a local OCR engine on a validated image path (used by the subprocess worker)."""
    name = (engine or "auto").strip().lower()
    if name == "auto":
        # Prefer PaddleOCR only if importable; else Tesseract when CLI + bindings exist.
        try:
            import importlib.util

            if importlib.util.find_spec("paddleocr") is not None:
                return _paddleocr_engine(image_path)
        except Exception:  # noqa: BLE001
            pass
        if shutil.which("tesseract") is not None:
            return _tesseract_engine(image_path)
        raise OCRUnavailableError(
            "no OCR engine available: install PaddleOCR (pip install '.[ocr-paddle]') "
            "or Tesseract + pytesseract + Pillow (install Tesseract-OCR and pip install '.[ocr]')"
        )
    if name == "paddleocr":
        return _paddleocr_engine(image_path)
    if name in ("tesseract", "pytesseract"):
        return _tesseract_engine(image_path)
    raise OCRUnavailableError(f"unknown OCR engine: {engine}")


def _worker_env() -> dict[str, str]:
    env = {
        "PATH": os.environ.get("PATH", ""),
        "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
        "PYTHONIOENCODING": "utf-8",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    root = str(Path(__file__).resolve().parents[2])
    env["PYTHONPATH"] = root + (os.pathsep + os.environ["PYTHONPATH"] if os.environ.get("PYTHONPATH") else "")
    if os.environ.get("COVER_OCR_ENGINE"):
        env["COVER_OCR_ENGINE"] = os.environ["COVER_OCR_ENGINE"]
    return env


def extract_image_bytes(data: bytes, filename: str | None = None, *, engine: Callable[[str], dict[str, Any]] | None = None, timeout: int = OCR_TIMEOUT_SECONDS) -> dict[str, Any]:
    """Validate image bytes and extract text via OCR worker (subprocess unless engine injected)."""
    ext = detect_image_ext(data)
    digest = sha256_bytes(data)
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(prefix="cover_ocr_", suffix=ext, delete=False) as fh:
            fh.write(data)
            tmp_path = fh.name
        if engine is not None:
            payload = engine(tmp_path)
            if not isinstance(payload, dict) or not isinstance(payload.get("text"), str):
                raise OCRUnavailableError("OCR engine returned invalid output")
            return {
                "text": payload["text"],
                "confidence": payload.get("confidence"),
                "engine": payload.get("engine") or "injected",
                "sha256": digest,
                "filename": filename,
                "sandbox": "injected",
            }
        try:
            proc = subprocess.run(
                [sys.executable, "-m", "cover.ingestion._ocr_worker", tmp_path],
                capture_output=True,
                text=True,
                timeout=timeout,
                env=_worker_env(),
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise OCRUnavailableError(f"OCR timed out after {timeout}s") from exc
        if proc.returncode != 0:
            raise OCRUnavailableError(f"OCR worker failed (exit {proc.returncode})")
        try:
            out = json.loads((proc.stdout or "").strip().splitlines()[-1])
        except (ValueError, IndexError) as exc:
            raise OCRUnavailableError("OCR worker returned invalid output") from exc
        if not out.get("ok"):
            raise OCRUnavailableError(str(out.get("error") or "OCR failed"))
        return {
            "text": out.get("text") or "",
            "confidence": out.get("confidence"),
            "engine": out.get("engine") or "unknown",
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


def extract_image_file(path: str, *, engine: Callable[[str], dict[str, Any]] | None = None, timeout: int = OCR_TIMEOUT_SECONDS) -> dict[str, Any]:
    p = Path(path)
    if not p.exists():
        raise OCRUnavailableError(f"file not found: {path}")
    if p.stat().st_size > MAX_IMAGE_BYTES:
        raise OCRUnavailableError(f"image too large: {p.stat().st_size} bytes > {MAX_IMAGE_BYTES}")
    with open(p, "rb") as fh:
        data = fh.read(MAX_IMAGE_BYTES + 1)
    return extract_image_bytes(data, filename=p.name, engine=engine, timeout=timeout)
