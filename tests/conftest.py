from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cover.policies import import_policy_pack  # noqa: E402
from cover.store import Store  # noqa: E402

PACK = ROOT / "fixtures" / "policy_pack" / "core.yaml"
FIXTURES = ROOT / "fixtures"
AS_OF = "2026-12-30"


@pytest.fixture(autouse=True)
def _isolate_cover_env(monkeypatch):
    """Keep host shell COVER_* vars (SMTP/Telegram/IMAP live-smoke creds) out of tests."""
    for key in list(os.environ):
        if key.startswith("COVER_"):
            monkeypatch.delenv(key, raising=False)


@pytest.fixture
def store():
    s = Store(":memory:")
    import_policy_pack(s, str(PACK))
    yield s
    s.close()


@pytest.fixture
def empty_store():
    s = Store(":memory:")
    yield s
    s.close()
