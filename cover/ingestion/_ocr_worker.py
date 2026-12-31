"""Isolated OCR worker subprocess: reads argv <image_path>, prints one JSON line."""
from __future__ import annotations

import json
import os
import sys


def main() -> int:
    if len(sys.argv) < 2:
        print(json.dumps({"ok": False, "error": "usage: _ocr_worker <image_path>"}))
        return 2
    try:
        from cover.ingestion.ocr import run_ocr_engine

        res = run_ocr_engine(sys.argv[1], os.environ.get("COVER_OCR_ENGINE", "auto"))
        print(json.dumps({"ok": True, **res}))
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"ok": False, "error": str(exc), "error_type": type(exc).__name__}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
