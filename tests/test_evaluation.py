"""Evaluation metrics + harness tests (Q5 calibration, Q6 gates, Q10-trailing counts)."""
from __future__ import annotations

import json
import shutil

import pytest

from cover.evaluation.harness import _gate_for, evaluate_corpus, render_markdown, run_evaluation
from cover.evaluation.metrics import GATES, IsotonicCalibrator, build_calibration_artifact, reliability_bins, wilson_lower_bound

from conftest import AS_OF, FIXTURES


def test_wilson_lower_bound_properties():
    assert wilson_lower_bound(0, 0) == 0.0
    assert wilson_lower_bound(0, 10) == 0.0
    assert wilson_lower_bound(10, 10) == pytest.approx(0.7225, abs=0.02)
    assert wilson_lower_bound(5, 10) == pytest.approx(0.2366, abs=0.02)
    # more samples with the same proportion → tighter (higher) lower bound
    assert wilson_lower_bound(90, 100) > wilson_lower_bound(9, 10)
    # always between 0 and phat
    for s, n in ((1, 3), (7, 9), (99, 100)):
        assert 0 <= wilson_lower_bound(s, n) <= s / n


def test_reliability_bins():
    pairs = [(0.96, True), (0.97, True), (0.96, False), (0.7, True), (0.3, False), (0.995, True)]
    bins = {b["low"]: b for b in reliability_bins(pairs)}
    b95 = bins[0.95]
    assert b95["n"] == 3 and b95["correct"] == 2
    assert b95["observed_accuracy"] == pytest.approx(0.6667, abs=1e-3)
    assert b95["mean_confidence"] == pytest.approx((0.96 + 0.97 + 0.96) / 3, abs=1e-3)
    assert b95["gap"] > 0  # overconfident in this bin
    assert bins[0.5]["n"] == 1 and bins[0.5]["observed_accuracy"] == 1.0
    assert bins[0.0]["n"] == 1 and bins[0.0]["observed_accuracy"] == 0.0
    assert bins[0.99]["n"] == 1 and bins[0.99]["observed_accuracy"] == 1.0


def test_isotonic_calibrator_monotonic_and_corrects_overconfidence():
    scores = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6]
    labels = [0, 0, 1, 0, 1, 1]
    cal = IsotonicCalibrator().fit(scores, labels)
    preds = [cal.predict(s) for s in scores]
    assert preds == sorted(preds)  # monotone non-decreasing
    assert cal.predict(0.1) == 0.0 and cal.predict(0.2) == 0.0
    assert cal.predict(0.3) == pytest.approx(0.5) and cal.predict(0.4) == pytest.approx(0.5)
    assert cal.predict(0.6) == 1.0
    # edge queries clamp to nearest block
    assert cal.predict(-1.0) == 0.0 and cal.predict(2.0) == 1.0
    with pytest.raises(RuntimeError):
        IsotonicCalibrator().predict(0.5)
    with pytest.raises(ValueError):
        IsotonicCalibrator().fit([0.1], [1, 0])


def test_calibration_artifact_flags_preview_vs_usable():
    small = build_calibration_artifact([(0.96, True)] * 10, corpus="tiny", as_of="2026-12-30")
    assert small["n"] == 10 and small["observed_accuracy"] == 1.0
    assert small["usable_for_auto_accept"] is False and small["min_n_for_auto_accept"] == GATES["field_min_n"]
    assert "Preview artifact" in small["note"]
    assert small["isotonic_blocks"] and small["isotonic_blocks"][0]["value"] == 1.0

    big = build_calibration_artifact([(0.96, True)] * 320, corpus="pilot", as_of="2026-12-30")
    assert big["n"] == 320 and big["usable_for_auto_accept"] is True
    assert "meets minimum" in big["note"]

    # Any silent error blocks usability even at sufficient n.
    with_silent = build_calibration_artifact([(0.96, True)] * 319, corpus="pilot", as_of="2026-12-30", silent_errors=1)
    assert with_silent["usable_for_auto_accept"] is False
    # Accuracy below the 99% bar blocks usability.
    low_acc = build_calibration_artifact([(0.96, True)] * 310 + [(0.96, False)] * 10, corpus="pilot", as_of="2026-12-30")
    assert low_acc["observed_accuracy"] == pytest.approx(310 / 320, abs=1e-3)
    assert low_acc["usable_for_auto_accept"] is False


def test_gate_helper():
    assert _gate_for(1.0, 0.99, 400, GATES["field_auto_precision_min"], GATES["field_min_n"]) == "pass"
    assert _gate_for(0.97, 0.95, 400, GATES["field_auto_precision_min"], GATES["field_min_n"]) == "below_gate"
    assert _gate_for(1.0, 0.99, 10, GATES["field_auto_precision_min"], GATES["field_min_n"]) == "insufficient_sample"
    assert _gate_for(None, 0.0, 0, 0.99, 300) == "insufficient_sample"


def test_eval_corpus_end_to_end_counts():
    report = evaluate_corpus(FIXTURES / "eval_corpus", as_of=AS_OF)
    s = report["summary"]
    assert s["total_documents"] == 8
    assert s["auto_correct"] == 4
    assert s["flagged_correctly"] == 4
    assert s["flagged_unexpected"] == 0
    assert s["silent_wrong"] == 0
    assert s["manual_intervention"] == 4
    assert s["processed_correctly_or_flagged"] == 8
    by_file = {d["file"]: d for d in report["documents"]}
    assert by_file["h01_amazon_laptop.eml"]["bucket"] == "auto_correct"
    assert by_file["h04_myntra_fashion.eml"]["bucket"] == "flagged_correctly"
    assert "category_unknown" in by_file["h04_myntra_fashion.eml"]["review_reasons"]
    assert "unsupported_merchant" in by_file["h06_unknown_merchant.eml"]["review_reasons"]
    assert "no_line_items_extracted" in by_file["h07_amazon_shifted_layout.eml"]["review_reasons"]
    # Field metrics: no silent wrong; small sample ⇒ gates explicitly insufficient
    assert report["fields"]["order_id"]["silent_wrong"] == 0
    assert report["fields"]["line_items"]["silent_wrong"] == 0
    assert report["fields"]["line_items"]["auto_correct"] == 4
    assert all(st["gate"] == "insufficient_sample" for st in report["fields"].values())
    # Deadlines: 9 expected checks, 8 auto-correct, 1 flagged (Myntra general rule), 0 silent
    dl = report["deadlines"]
    assert dl["total"] == 9 and dl["auto_correct"] == 8 and dl["flagged"] == 1 and dl["silent_wrong"] == 0
    assert dl["gate"] == "insufficient_sample"
    # deadlines verified on auto docs (e.g. laptop RETURN 2026-12-14)
    h01 = by_file["h01_amazon_laptop.eml"]
    dls = {d["kind"]: d for d in h01["deadline_checks"]}
    assert dls["RETURN"]["actual"] == "2026-12-14" and dls["RETURN"]["matched"] is True
    assert dls["WARRANTY"]["actual"] == "2027-12-07"
    # calibration pairs exist and observed accuracies are 1.0 with high confidence
    assert report["calibration"]["pairs"] > 0
    for b in report["calibration"]["bins"]:
        assert b["observed_accuracy"] == 1.0
    art = report["calibration"]["artifact"]
    assert art["n"] == report["calibration"]["pairs"] and art["silent_errors"] == 0
    assert art["usable_for_auto_accept"] is False  # synthetic sample is far below min_n=300
    assert art["isotonic_blocks"]


def test_eval_report_files_and_markdown(tmp_path):
    report = run_evaluation(FIXTURES / "eval_corpus", tmp_path, as_of=AS_OF)
    md = (tmp_path / "eval_report.md").read_text(encoding="utf-8")
    js = json.loads((tmp_path / "eval_report.json").read_text(encoding="utf-8"))
    cal = json.loads((tmp_path / "calibration.json").read_text(encoding="utf-8"))
    assert js["summary"]["silent_wrong"] == 0
    assert cal["usable_for_auto_accept"] is False and cal["n"] == js["calibration"]["pairs"]
    assert "Calibration artifact:" in md and "usable_for_auto_accept: False" in md
    assert "Incorrect without warnings" in md
    assert "insufficient_sample" in md
    assert "What this run actually proves" in md
    assert render_markdown(report).startswith("# COVER Evaluation Report")


def test_silent_error_is_counted_when_not_flagged(tmp_path):
    """If an expected-auto document returns a wrong value with no flag, the harness must count silent_wrong."""
    corpus = tmp_path / "corpus"
    (corpus / "docs").mkdir(parents=True)
    shutil.copy(FIXTURES / "eval_corpus" / "docs" / "h01_amazon_laptop.eml", corpus / "docs" / "h01_amazon_laptop.eml")
    manifest = {
        "description": "adversarial manifest for silent-error accounting",
        "as_of": AS_OF,
        "documents": [
            {
                "file": "h01_amazon_laptop.eml",
                "expected": {
                    "outcome": "auto",
                    "merchant": "amazon_in",
                    "order_id": "WRONG-ORDER-ID",  # deliberately wrong expectation
                    "ordered_at": "2026-12-05",
                    "line_items": [{"name_contains": "MacBook Air", "sku": "B0B3C2FQ2P", "category": "laptops", "qty": 1, "price_cents": 8999000}],
                },
            }
        ],
    }
    (corpus / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    report = evaluate_corpus(corpus, as_of=AS_OF)
    s = report["summary"]
    assert s["silent_wrong"] == 1 and s["auto_correct"] == 0
    assert report["documents"][0]["bucket"] == "silent_wrong"
    assert report["fields"]["order_id"]["silent_wrong"] == 1
    assert report["fields"]["order_id"]["precision_auto"] == 0.0
