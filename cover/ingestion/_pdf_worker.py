"""Isolated PDF text extraction worker (executed as a subprocess).

Reads argv: <path> <max_pages>. Writes one JSON object to stdout:
  {"ok": true, "pages": [...], "page_count": n}
  {"ok": false, "error": "..."}
"""
from __future__ import annotations

import json
import sys


def main() -> int:
    if len(sys.argv) < 3:
        print(json.dumps({"ok": False, "error": "usage: _pdf_worker <path> <max_pages>"}))
        return 2
    path = sys.argv[1]
    try:
        max_pages = int(sys.argv[2])
    except ValueError:
        max_pages = 20
    try:
        try:
            import pymupdf as fitz  # type: ignore
        except ImportError:  # pragma: no cover
            import fitz  # type: ignore
        doc = fitz.open(path)
        try:
            if doc.needs_pass:
                print(json.dumps({"ok": False, "error": "encrypted_pdf"}))
                return 0
            count = doc.page_count
            if count > max_pages:
                print(json.dumps({"ok": False, "error": f"too_many_pages:{count}"}))
                return 0
            pages = [doc.load_page(i).get_text("text") for i in range(count)]
            print(json.dumps({"ok": True, "pages": pages, "page_count": count}))
        finally:
            doc.close()
    except Exception as exc:  # noqa: BLE001 - worker reports all failures as data
        print(json.dumps({"ok": False, "error": f"parse_error:{type(exc).__name__}:{exc}"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
