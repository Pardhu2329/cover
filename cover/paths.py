"""Data-path resolution: repository fixtures first, bundled package data as fallback.

When COVER is installed from a wheel there is no repository ``fixtures/`` folder.
The same demo policy pack, snapshots, catalogue and evaluation corpus are then
loaded from ``cover/_data/fixtures`` (kept in sync by scripts/sync_bundled_data.py).
"""
from __future__ import annotations

import os
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parent


def repo_root() -> Path:
    return PACKAGE_ROOT.parent


def fixtures_root() -> Path:
    env = os.environ.get("COVER_FIXTURES")
    if env:
        return Path(env)
    repo = repo_root() / "fixtures"
    if (repo / "policy_pack" / "core.yaml").exists():
        return repo
    bundled = PACKAGE_ROOT / "_data" / "fixtures"
    if (bundled / "policy_pack" / "core.yaml").exists():
        return bundled
    return repo


def default_pack_path() -> Path:
    return fixtures_root() / "policy_pack" / "core.yaml"


def verified_pack_path() -> Path:
    v = fixtures_root() / "policy_pack" / "verified_public.yaml"
    return v if v.exists() else default_pack_path()


def default_catalog_path() -> Path:
    return fixtures_root() / "catalog" / "products.yaml"


def default_eval_corpus() -> Path:
    return fixtures_root() / "eval_corpus"


def default_watchlist_path() -> Path:
    return fixtures_root() / "policy_pack" / "watchlist.example.yaml"


def is_bundled(path: str | os.PathLike[str]) -> bool:
    try:
        Path(path).resolve().relative_to((PACKAGE_ROOT / "_data").resolve())
        return True
    except ValueError:
        return False
