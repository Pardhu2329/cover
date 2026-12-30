"""Demo acceptance tests: kernel, policy change (Q13), crash matrix (Q14), claim workflow (Q15)."""
from __future__ import annotations

import json
import os

from cover.demo import run_claim_demo, run_crash_demo, run_kernel_demo, run_plan_doc_demo, run_policy_change_demo


def test_kernel_demo_all_checks_pass():
    lines = run_kernel_demo()
    assert any("ALL CHECKS PASSED" in ln for ln in lines)
    text = "\n".join(lines)
    for check in (
        "specific_category_policy",
        "per_line_item_rules",
        "abstain_missing_category",
        "redesign_no_event",
        "change_detected_reviewed_versioned",
        "existing_deadline_untouched",
        "new_purchase_uses_new_version",
        "correction_dry_run_preview",
        "correction_apply_preserves_history",
    ):
        assert f"CHECK {check}: PASS" in text
    assert "FAIL" not in text


def test_policy_change_demo_q13():
    lines = run_policy_change_demo()
    text = "\n".join(lines)
    assert "Policy change demo: ALL CHECKS PASSED" in text
    assert "FAIL" not in text
    for check in (
        "detected_pending_event",
        "old_untouched_after_detection",
        "no_version_yet",
        "reviewed_and_versioned",
        "existing_deadline_records_unchanged",
        "new_purchase_new_version",
        "mid_purchase_still_v2",
    ):
        assert f"CHECK {check}: PASS" in text
    assert "2027-02-13" in text and "2027-06-21" in text


def test_crash_demo_q14():
    lines = run_crash_demo()
    text = "\n".join(lines)
    assert "Crash demo: ALL CHECKS PASSED" in text
    # every stage reports lost=0 and all_sent True; only stage c has a duplicate
    for stage in ("a_before_claim", "b_after_claim", "c_after_send", "d_after_commit", "e_mid_batch"):
        assert stage in text
    lines_by_stage = {ln.split("|")[0].strip(): ln for ln in lines if "|" in ln and ln.split("|")[0].strip() in ("a_before_claim", "b_after_claim", "c_after_send", "d_after_commit", "e_mid_batch")}
    for stage, ln in lines_by_stage.items():
        cols = [c.strip() for c in ln.split("|")]
        assert cols[4] == "0", (stage, cols)  # lost
        assert cols[6] == "True", (stage, cols)  # all_sent
        if stage != "c_after_send":
            assert cols[5] == "{}", (stage, cols)
        else:
            assert cols[2] == "4" and ": 2}" in cols[5]


def test_plan_doc_demo_p4_08(tmp_path):
    out = tmp_path / "plan_demo"
    lines = run_plan_doc_demo(out)
    text = "\n".join(lines)
    assert "Plan-doc demo: COMPLETE" in text
    assert "kind=extended term=24m provider=CarePlus" in text
    assert "needs_review=1" in text
    assert "before confirm -> recommended=[]" in text
    assert "after confirm" in text and "recommended=['extended']" in text
    assert (out / "careplus_extended_warranty.pdf").exists()


def test_claim_demo_q15(tmp_path):
    out = tmp_path / "claim_demo"
    lines = run_claim_demo(out)
    text = "\n".join(lines)
    assert "Claim demo: COMPLETE" in text
    assert "recommended claim order: manufacturer > extended" in text
    assert "selected entitlement: manufacturer" in text
    assert "accidental drop at month 5 -> recommended: ['adp']" in text
    assert "refusal recorded -> appeal draft created" in text
    files = sorted(os.listdir(out))
    assert any(f.startswith("claim_clm_") and f.endswith(".pdf") for f in files)
    assert any(f.endswith("_email.txt") for f in files)
    assert any(f.endswith("_manifest.json") for f in files)
    assert any(f.startswith("appeal_clm_") and f.endswith(".txt") for f in files)
    manifest_file = next(f for f in files if f.endswith("_manifest.json"))
    manifest = json.load(open(out / manifest_file, encoding="utf-8"))
    assert manifest["selected_entitlement_kind"] == "manufacturer"
    assert manifest["recommended_kinds"] == ["manufacturer", "extended"]
    assert len(manifest["attached_files"]) == 2
    assert manifest["packet_pdf"]["total_pages"] == manifest["packet_pdf"]["cover_pages"] + 2
