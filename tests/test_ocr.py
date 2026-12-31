"""P4-01 sandboxed receipt-image OCR tests (fake engine + fake subprocess + pipeline)."""
from __future__ import annotations

import json

import pymupdf
import pytest

from cover.ingestion.ocr import OCRUnavailableError, detect_image_ext, extract_image_bytes, run_ocr_engine
from cover.ingestion.pipeline import ingest_image_bytes
from cover.policies import import_policy_pack
from cover.store import Store

from conftest import AS_OF, FIXTURES

PNG = b"\x89PNG\r\n\x1a\n" + b"fake-png-bytes-for-validation"


def test_image_validation_and_injected_engine():
    assert detect_image_ext(PNG) == ".png"
    assert detect_image_ext(b"\xff\xd8\xff\xe0jpegdata") == ".jpg"
    assert detect_image_ext(b"RIFF\x00\x00\x00\x00WEBPxxxx") == ".webp"
    with pytest.raises(OCRUnavailableError):
        detect_image_ext(b"GIF89a....")
    with pytest.raises(OCRUnavailableError):
        detect_image_ext(b"")
    with pytest.raises(OCRUnavailableError):
        detect_image_ext(b"\x89PNG\r\n\x1a\n" + b"x" * (10 * 1024 * 1024))
    out = extract_image_bytes(PNG, filename="r.png", engine=lambda p: {"text": "Order ID: X1", "confidence": 0.9, "engine": "fake"})
    assert out["text"] == "Order ID: X1" and out["engine"] == "fake" and out["sandbox"] == "injected" and out["confidence"] == 0.9


def test_subprocess_worker_path_and_unavailable_engine(monkeypatch):
    calls = []

    class Proc:
        returncode = 0
        stdout = json.dumps({"ok": True, "text": "hello receipt", "confidence": 0.87, "engine": "fake-cli"})
        stderr = ""

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return Proc()

    monkeypatch.setattr("subprocess.run", fake_run)
    out = extract_image_bytes(PNG, filename="r.png")
    assert out["text"] == "hello receipt" and out["engine"] == "fake-cli" and out["sandbox"] == "subprocess"
    cmd, kwargs = calls[0]
    assert cmd[1:3] == ["-m", "cover.ingestion._ocr_worker"]
    assert kwargs["timeout"] == 45 and "COVER_OCR_ENGINE" not in kwargs["env"]
    assert "PATH" in kwargs["env"] and "PYTHONPATH" in kwargs["env"]

    # worker error -> OCRUnavailableError
    class BadProc:
        returncode = 0
        stdout = json.dumps({"ok": False, "error": "no OCR engine available"})

    monkeypatch.setattr("subprocess.run", lambda *a, **k: BadProc())
    with pytest.raises(OCRUnavailableError) as e:
        extract_image_bytes(PNG)
    assert "no OCR engine available" in str(e.value)

    # unknown engine / unavailable auto engine
    with pytest.raises(OCRUnavailableError):
        run_ocr_engine("x.png", "unknown-engine")
    import importlib.util
    import shutil

    monkeypatch.setattr(importlib.util, "find_spec", lambda name: None)
    monkeypatch.setattr(shutil, "which", lambda exe: None)
    with pytest.raises(OCRUnavailableError) as e2:
        run_ocr_engine("x.png", "auto")
    assert "no OCR engine available" in str(e2.value)


def test_ingest_image_pipeline_ocr_review_and_archive():
    s = Store(":memory:")
    import_policy_pack(s, str(FIXTURES / "policy_pack" / "core.yaml"))
    text = (
        "Order ID: 404-1234567-1234567\n"
        "Order Date: 2026-12-05\n"
        "1. Sony WH-1000XM5 Wireless Headphones Qty: 1 Price: 24990\n"
        "Order Total: 24990\n"
    )

    def engine(path):
        return {"text": text, "confidence": 0.92, "engine": "fake-ocr"}

    res = ingest_image_bytes(s, PNG, filename="receipt.png", as_of=AS_OF, ocr_engine=engine)
    assert res["order_id"] and len(res["line_items_created"]) == 1
    assert res["status"] == "needs_review"
    assert any(r["reason"] == "ocr_extraction_used" for r in s.open_reviews("extraction"))
    doc = s.one("SELECT * FROM documents WHERE sha256 IS NOT NULL ORDER BY received_at DESC LIMIT 1")
    assert doc["kind"] == "receipt_image" and doc["source"] == "image_ocr"
    assert any(a["action"] == "ingestion.ocr.used" for a in s.audit_list())
    s.close()


def test_ingest_image_no_text_flags_review():
    s = Store(":memory:")
    import_policy_pack(s, str(FIXTURES / "policy_pack" / "core.yaml"))
    res = ingest_image_bytes(s, PNG, filename="blank.png", as_of=AS_OF, ocr_engine=lambda p: {"text": "   ", "confidence": None, "engine": "fake"})
    reasons = [r["reason"] for r in s.open_reviews("extraction")]
    assert "ocr_no_text" in reasons and "ocr_extraction_used" in reasons
    assert res["status"] == "needs_review"
    s.close()
