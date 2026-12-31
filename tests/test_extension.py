"""P4-10 browser extension static validation tests."""
from __future__ import annotations

import json
from pathlib import Path

EXT = Path(__file__).resolve().parents[1] / "extension"


def test_extension_manifest_and_files_are_valid():
    manifest = json.loads((EXT / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["manifest_version"] == 3
    assert manifest["action"]["default_popup"] == "popup.html"
    assert set(manifest["permissions"]) == {"activeTab", "scripting", "downloads"}
    for name in ("popup.html", "popup.js", "README.md"):
        assert (EXT / name).is_file(), name
    html = (EXT / "popup.html").read_text(encoding="utf-8")
    assert "popup.js" in html and "Capture page as JSON" in html
    js = (EXT / "popup.js").read_text(encoding="utf-8")
    for token in (
        "chrome.tabs.query",
        "chrome.scripting.executeScript",
        "chrome.downloads.download",
        "cover.page_capture/v1",
        "policy_lines",
        "visible_text",
    ):
        assert token in js, token
    # Local-only guarantee: no network APIs in the capture script.
    for bad in ("fetch(", "XMLHttpRequest", "WebSocket", "navigator.sendBeacon"):
        assert bad not in js


def test_extension_readme_documents_redaction_workflow():
    text = (EXT / "README.md").read_text(encoding="utf-8")
    assert "Load unpacked" in text and "capture_policy_dom.py" in text
    assert "Do **not** commit raw captures" in text
