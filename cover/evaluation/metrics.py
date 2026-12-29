"""Statistical helpers for evaluation: Wilson bounds, reliability bins, isotonic calibration.

These implement the honesty mechanisms from docs/DESIGN_QA.md Round 2 Q5/Q6:
a displayed confidence is only meaningful if calibrated on held-out data, and
auto-accept gates use lower confidence bounds with minimum sample sizes.
"""
from __future__ import annotations

import bisect
import math
from typing import Any, Iterable, Sequence

from ..util import utcnow

DEFAULT_BIN_EDGES = (0.0, 0.5, 0.75, 0.85, 0.9, 0.95, 0.99, 1.0000001)

# Initial safety gates (Round 2 Q6). Synthetic corpora are far below min_n; the
# harness reports 'insufficient_sample' rather than pretending gates passed.
GATES: dict[str, dict] = {
    "field_auto_precision_min": 0.99,
    "field_min_n": 300,
    "policy_resolution_precision_min": 0.98,
    "policy_min_n": 200,
    "harmful_silent_error_max": 0.005,  # 0.5%
    "segment_unsafe_silent_upper_bound": 0.01,  # > 1% upper bound => disable auto-accept
}


def wilson_lower_bound(successes: int, n: int, z: float = 1.96) -> float:
    """Lower bound of the Wilson score interval for a binomial proportion."""
    if n <= 0:
        return 0.0
    phat = successes / n
    denom = 1.0 + z * z / n
    center = (phat + z * z / (2 * n)) / denom
    margin = z * math.sqrt((phat * (1 - phat) + z * z / (4 * n)) / n) / denom
    return max(0.0, center - margin)


def reliability_bins(
    pairs: Iterable[tuple[float, bool]], edges: Sequence[float] = DEFAULT_BIN_EDGES
) -> list[dict]:
    """Bin (raw_confidence, correct) pairs; returns observed accuracy per confidence band."""
    bins = [
        {"low": edges[i], "high": min(edges[i + 1], 1.0), "n": 0, "correct": 0, "conf_sum": 0.0}
        for i in range(len(edges) - 1)
    ]
    for conf, correct in pairs:
        if conf is None:
            continue
        c = max(0.0, min(1.0, float(conf)))
        idx = bisect.bisect_right(edges, c) - 1
        idx = max(0, min(idx, len(bins) - 1))
        b = bins[idx]
        b["n"] += 1
        b["correct"] += 1 if correct else 0
        b["conf_sum"] += c
    out = []
    for b in bins:
        if b["n"] == 0:
            continue
        out.append(
            {
                "low": round(b["low"], 4),
                "high": round(b["high"], 4),
                "n": b["n"],
                "correct": b["correct"],
                "observed_accuracy": round(b["correct"] / b["n"], 4),
                "mean_confidence": round(b["conf_sum"] / b["n"], 4),
                "gap": round(b["conf_sum"] / b["n"] - b["correct"] / b["n"], 4),
            }
        )
    return out


class IsotonicCalibrator:
    """Pool-Adjacent-Violators isotonic regression for probability calibration.

    Fit on a held-out calibration set: maps raw scores → monotone non-decreasing
    calibrated probabilities. ``predict`` returns the calibrated value for a raw
    score by locating the fitted block that covers it (nearest block at edges).
    """

    def __init__(self) -> None:
        self.blocks: list[dict] = []
        self._x_max: list[float] = []

    def fit(self, scores: Sequence[float], labels: Sequence[int | bool]) -> "IsotonicCalibrator":
        if len(scores) != len(labels):
            raise ValueError("scores and labels must have equal length")
        if not scores:
            self.blocks = []
            self._x_max = []
            return self
        order = sorted(range(len(scores)), key=lambda i: scores[i])
        blocks: list[dict] = []
        for i in order:
            x, y = float(scores[i]), float(bool(labels[i]))
            blocks.append({"x_min": x, "x_max": x, "sum": y, "count": 1, "value": y})
            while len(blocks) >= 2 and blocks[-2]["value"] > blocks[-1]["value"]:
                b = blocks.pop()
                a = blocks.pop()
                merged = {
                    "x_min": a["x_min"],
                    "x_max": b["x_max"],
                    "sum": a["sum"] + b["sum"],
                    "count": a["count"] + b["count"],
                }
                merged["value"] = merged["sum"] / merged["count"]
                blocks.append(merged)
        self.blocks = blocks
        self._x_max = [b["x_max"] for b in blocks]
        return self

    def predict(self, score: float) -> float:
        if not self.blocks:
            raise RuntimeError("calibrator is not fitted")
        s = float(score)
        idx = bisect.bisect_left(self._x_max, s)
        if idx >= len(self.blocks):
            idx = len(self.blocks) - 1
        return float(self.blocks[idx]["value"])

    def predict_many(self, scores: Iterable[float]) -> list[float]:
        return [self.predict(s) for s in scores]


def build_calibration_artifact(
    pairs: Iterable[tuple[float, bool]],
    *,
    corpus: str,
    as_of: str,
    min_n: int = GATES["field_min_n"],
    silent_errors: int = 0,
) -> dict[str, Any]:
    """Build a calibration artifact (bins + isotonic map) from held-out observations.

    ``usable_for_auto_accept`` only becomes True when there are at least ``min_n``
    observations, zero silent errors, and observed accuracy meets the 99% bar.
    Small/synthetic corpora therefore produce a clearly-marked preview artifact.
    """
    pairs = [(float(c), bool(ok)) for c, ok in pairs]
    bins = reliability_bins(pairs)
    blocks: list[dict[str, Any]] = []
    if pairs:
        cal = IsotonicCalibrator().fit([p[0] for p in pairs], [1 if p[1] else 0 for p in pairs])
        blocks = [{"x_min": b["x_min"], "x_max": b["x_max"], "value": round(b["value"], 4), "n": b["count"]} for b in cal.blocks]
    n = len(pairs)
    correct = sum(1 for _, ok in pairs if ok)
    observed = round(correct / n, 4) if n else None
    usable = bool(n >= min_n and silent_errors == 0 and observed is not None and observed >= 0.99)
    return {
        "schema": 1,
        "generated_at": utcnow(),
        "corpus": corpus,
        "as_of": as_of,
        "scope": "pooled field checks with raw confidence",
        "n": n,
        "correct": correct,
        "observed_accuracy": observed,
        "silent_errors": silent_errors,
        "min_n_for_auto_accept": min_n,
        "usable_for_auto_accept": usable,
        "bins": bins,
        "isotonic_blocks": blocks,
        "note": (
            "Preview artifact: not enough held-out observations and/or silent errors present; "
            "do not use for auto-accept. Collect a consented real holdout corpus and re-run `cover eval`."
            if not usable
            else "Artifact meets minimum size/accuracy criteria; feed into per-segment auto-accept routing."
        ),
    }
