"""Tests for tools/prior_features_wf.py: the acceptance bar rejects noise and accepts a truth-built feature."""
import numpy as np

from tools import prior_features_wf as W


def _synthetic(seed=1, days=20, per_day=150, effect=1.0):
    rng = np.random.default_rng(seed)
    rows, truth = [], []
    for d in range(days):
        for j in range(per_day):
            pb = rng.uniform(0.4, 0.85)
            z = rng.normal()
            p = 1 / (1 + np.exp(-(np.log(pb / (1 - pb)) + effect * z)))
            rows.append({"date": f"2026-11-{d + 1:02d}", "event": f"e{d}_{j // 2}", "p_blend": pb,
                         "y": float(rng.random() < p)})
            truth.append(z)
    return rows, np.array(truth)


def test_noise_feature_fails_bar():
    rows, _ = _synthetic()
    noise = np.random.default_rng(99).normal(size=len(rows))
    r = W.evaluate(rows, noise, n_sources=9, n_boot=500)
    assert r["pass"] is False
    assert r["lines"]["1_logloss"] is False


def test_truth_feature_passes_bar():
    # Fixed seed. In simulation the ECE line (not worse by > 0.5 pt) rejects about 2 in 5 genuinely informative
    # features: a sharper chance spreads legs over more claimed-chance bins, which raises the ECE noise floor
    # (reported to the owner in the PR 8 report). The log-loss, CI, halves and coverage lines pass on every seed.
    rows, truth = _synthetic(seed=3, days=30, per_day=250, effect=0.5)
    r = W.evaluate(rows, truth, n_sources=9, n_boot=500)
    assert r["pass"] is True, r["lines"]
    assert r["gain"] >= W.MIN_GAIN and r["ci"][0] > 0 and r["level"] == 0.99


def test_absent_feature_changes_nothing_and_low_coverage_fails():
    rows, truth = _synthetic()
    x = truth.copy()
    x[np.arange(len(x)) % 2 == 0] = np.nan          # every other leg absent
    x[[i for i, r in enumerate(rows) if int(r["event"].split("_")[1]) % 3]] = np.nan   # most fixtures absent
    r = W.evaluate(rows, x, n_sources=1, n_boot=200)
    assert r["absent_max_change"] < 1e-12
    assert r["coverage"] < W.MIN_COVERAGE and r["lines"]["4_coverage"] is False and r["pass"] is False


def test_too_few_legs_fails():
    rows, truth = _synthetic(days=6, per_day=100)
    r = W.evaluate(rows, truth, n_sources=1, n_boot=200)
    assert r["n"] < W.MIN_LEGS and r["lines"]["5_legs_l2"] is False and r["pass"] is False


def test_level_95_when_few_sources():
    rows, truth = _synthetic(days=8)
    assert W.evaluate(rows, truth, n_sources=3, n_boot=100)["level"] == 0.95
