"""P3-10: bundled data stays in sync with repo fixtures and resolves through paths."""
from __future__ import annotations

from cover import paths

from conftest import FIXTURES, ROOT


def test_bundled_fixtures_match_repo_fixtures_byte_for_byte():
    bundled = ROOT / "cover" / "_data" / "fixtures"
    repo_files = sorted(p.relative_to(FIXTURES) for p in FIXTURES.rglob("*") if p.is_file())
    bundled_files = sorted(p.relative_to(bundled) for p in bundled.rglob("*") if p.is_file())
    assert repo_files == bundled_files, "run `python scripts/sync_bundled_data.py` after changing fixtures"
    assert len(bundled_files) >= 27
    for rel in repo_files:
        assert (FIXTURES / rel).read_bytes() == (bundled / rel).read_bytes(), f"bundled fixture out of sync: {rel}"


def test_data_paths_resolve_repo_and_bundled(monkeypatch, tmp_path):
    p = paths.default_pack_path()
    assert p.exists() and p.name == "core.yaml"
    assert paths.default_catalog_path().exists()
    assert (paths.default_eval_corpus() / "manifest.json").exists()
    assert paths.default_watchlist_path().exists()
    # COVER_FIXTURES override points resolution at the bundled copy (wheel-like layout)
    bundled = ROOT / "cover" / "_data" / "fixtures"
    monkeypatch.setenv("COVER_FIXTURES", str(bundled))
    assert paths.fixtures_root() == bundled
    assert paths.default_pack_path() == bundled / "policy_pack" / "core.yaml"
    assert paths.default_catalog_path() == bundled / "catalog" / "products.yaml"
    assert (paths.default_eval_corpus() / "manifest.json").exists()


def test_demo_component_paths_resolve_outside_repo(tmp_path, monkeypatch):
    """Demo/eval code resolves data through paths (so a wheel install can run demos from any cwd)."""
    bundled = ROOT / "cover" / "_data" / "fixtures"
    monkeypatch.setenv("COVER_FIXTURES", str(bundled))
    monkeypatch.chdir(tmp_path)
    from cover import demo

    assert paths.default_pack_path().exists() and str(bundled) in str(paths.default_pack_path())
    snaps = paths.fixtures_root() / "policy_snapshots"
    assert (snaps / "amazon_in_audio_headphones_v2_changed.html").exists()
    lines = demo.run_kernel_demo()
    assert any("ALL CHECKS PASSED" in ln for ln in lines)
    lines2 = demo.run_policy_change_demo()
    assert any("ALL CHECKS PASSED" in ln for ln in lines2)
    lines3 = demo.run_crash_demo()
    assert any("ALL CHECKS PASSED" in ln for ln in lines3)
