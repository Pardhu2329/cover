"""Copy repository fixtures into cover/_data/fixtures so wheels are self-contained.

Run from project root:  python scripts/sync_bundled_data.py
CI/tests verify the bundled copy matches the repository fixtures byte-for-byte.
"""
from __future__ import annotations

import os
import shutil

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "fixtures")
DST = os.path.join(ROOT, "cover", "_data", "fixtures")
SUBDIRS = ("policy_pack", "policy_snapshots", "emails", "catalog", "eval_corpus")


def main() -> None:
    if os.path.isdir(DST):
        shutil.rmtree(DST)
    os.makedirs(DST, exist_ok=True)
    for sub in SUBDIRS:
        src = os.path.join(SRC, sub)
        dst = os.path.join(DST, sub)
        shutil.copytree(src, dst)
        print(f"synced {sub}: {sum(len(files) for _, _, files in os.walk(dst))} files")
    init = os.path.join(ROOT, "cover", "_data", "__init__.py")
    with open(init, "w", encoding="utf-8") as fh:
        fh.write('"""Bundled demo fixtures for wheel installs (synced from /fixtures)."""\n')


if __name__ == "__main__":
    main()
