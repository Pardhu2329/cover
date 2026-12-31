"""P4-11 Docker-sandboxed PDF worker tests (fake subprocess + optional live Docker)."""
from __future__ import annotations

import json
import shutil
import subprocess

import pymupdf
import pytest

from cover.ingestion.sandbox import UnsafeDocumentError, extract_pdf_bytes


def _sample_pdf(text: str = "Invoice ORDER 404-1234567-1234567 Total 499") -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    data = doc.tobytes()
    doc.close()
    return data


def test_docker_command_hardening_and_parsing(monkeypatch):
    calls = []

    class FakeProc:
        returncode = 0
        stdout = json.dumps({"ok": True, "pages": ["hello"], "page_count": 1})
        stderr = ""

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return FakeProc()

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr(shutil, "which", lambda exe: "docker" if exe == "docker" else None)
    res = extract_pdf_bytes(_sample_pdf(), filename="inv.pdf", sandbox_mode="docker")
    assert res["sandbox"] == "docker" and res["pages"] == ["hello"] and res["page_count"] == 1
    cmd, kwargs = calls[0]
    assert cmd[:2] == ["docker", "run"]
    joined = " ".join(cmd)
    for flag in ("--network none", "--read-only", "--cap-drop ALL", "--security-opt no-new-privileges", "--pids-limit 64", "--memory 256m"):
        assert flag in joined
    assert "/work:ro" in joined and "--entrypoint python" in joined
    assert "cover.ingestion._pdf_worker" in cmd and "/work/input.pdf" in cmd
    assert kwargs["timeout"] >= 20


def test_docker_failures_raise_not_fallback(monkeypatch):
    class BadProc:
        returncode = 125
        stdout = ""
        stderr = "docker error"

    monkeypatch.setattr(subprocess, "run", lambda *a, **k: BadProc())
    monkeypatch.setattr(shutil, "which", lambda exe: "docker" if exe == "docker" else None)
    with pytest.raises(UnsafeDocumentError) as e:
        extract_pdf_bytes(_sample_pdf(), sandbox_mode="docker")
    assert "docker sandbox failed" in str(e.value)

    def timeout_run(*a, **k):
        raise subprocess.TimeoutExpired(cmd=["docker"], timeout=1)

    monkeypatch.setattr(subprocess, "run", timeout_run)
    with pytest.raises(UnsafeDocumentError) as e2:
        extract_pdf_bytes(_sample_pdf(), sandbox_mode="docker")
    assert "timed out" in str(e2.value)
    with pytest.raises(UnsafeDocumentError) as e3:
        extract_pdf_bytes(_sample_pdf(), sandbox_mode="bogus")
    assert "unknown sandbox mode" in str(e3.value)
    monkeypatch.setattr(shutil, "which", lambda exe: None)
    with pytest.raises(UnsafeDocumentError) as e4:
        extract_pdf_bytes(_sample_pdf(), sandbox_mode="docker")
    assert "docker CLI was not found" in str(e4.value)


def _docker_image_available() -> bool:
    if shutil.which("docker") is None:
        return False
    try:
        r = subprocess.run(["docker", "image", "inspect", "cover:v0.1.0"], capture_output=True, text=True, timeout=15)
        return r.returncode == 0
    except Exception:
        return False


@pytest.mark.skipif(not _docker_image_available(), reason="cover:v0.1.0 Docker image not available")
def test_docker_sandbox_live_pdf_extraction():
    res = extract_pdf_bytes(_sample_pdf(), filename="inv.pdf", sandbox_mode="docker")
    assert res["sandbox"] == "docker" and res["page_count"] == 1
    assert "Invoice ORDER 404-1234567-1234567" in res["pages"][0]
