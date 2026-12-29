from __future__ import annotations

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
