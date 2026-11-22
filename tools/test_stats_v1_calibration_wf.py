"""Tests for tools/stats_v1_calibration_wf.py (diagnostic: reliability + walk-forward calibration)."""
import numpy as np

from tools import stats_v1_calibration_wf as W


def _rows(n_days=6, per_day=120, seed=1, informative=False):
    """Synthetic legs: outcomes drawn from p_fair; p_stats is the truth (informative) or an over-confident copy."""
    rng = np.random.default_rng(seed)
    rows = []
    for d in range(n_days):
        for _ in range(per_day):
            pf = float(rng.uniform(0.45, 0.8))
            truth = float(np.clip(pf + rng.normal(0, 0.1), 0.05, 0.95)) if informative else pf
            ps = truth if informative else float(min(0.97, pf + 0.15 + rng.normal(0, 0.05)))
            won = rng.random() < truth
            odds = round(1 / pf * 0.95, 2)
            rows.append({"date": f"2026-11-{d + 1:02d}", "story": "GOALS", "three_way": False, "p": ps, "p_fair": pf,
                         "p_push": 0.0, "p_win": ps, "odds": odds, "outcome": "win" if won else "loss",
                         "ret": odds - 1 if won else -1.0, "best": False})
    return rows


def test_reliability_bins_count_decided_only():
    rows = _rows(1, 50)
    rows.append(dict(rows[0], outcome="push", ret=0.0))
    rel = W.reliability(rows)
    assert sum(b["n"] for b in rel) == 50
    assert all(0 <= b["hit"] <= 1 for b in rel)


def test_unpriced_legs_count_in_reliability_but_not_in_the_walk_forward():
    rows = _rows(3, 100)
    for r in rows[::10]:
        r["p_fair"] = None
    assert sum(b["n"] for b in W.reliability(rows)) == 300
    s = W.summary(rows)
    assert s["n"] == 300 and s["n_unpriced"] == 30 and s["ll_market"] is not None
    scored, _, _ = W.walk_forward(rows, [], min_train=50, top_n=10)
    assert scored and all(r["p_fair"] is not None for r in scored)


def test_isotonic_arm_matches_the_production_clamp():
    p = np.array([0.1, 0.2, 0.8, 0.9] * 50)
    y = np.array([0, 0, 1, 1] * 50, float)
    q = W.fit_iso(p, y)(np.array([0.05, 0.95]), None)
    assert q.min() >= W.PROD_LO and q.max() <= W.PROD_HI


def test_walk_forward_fits_only_on_earlier_days(monkeypatch):
    rows = _rows(4, 100)
    seen = []
    real = W.fit_all

    def spy(train):
        seen.append(max(r["date"] for r in train))
        return real(train)
    monkeypatch.setattr(W, "fit_all", spy)
    _, per_day, _ = W.walk_forward(rows, [], min_train=100, top_n=10)
    assert [d["date"] for d in per_day] == ["2026-11-02", "2026-11-03", "2026-11-04"]
    assert all(s < d["date"] for s, d in zip(seen, per_day))


def test_blend_weight_goes_to_market_when_stats_add_nothing():
    rows = W.decided(_rows(1, 2000, informative=False))
    fn = W.fit_blend(np.array([r["p"] for r in rows]), np.array([r["p_fair"] for r in rows]),
                     np.array([r["outcome"] == "win" for r in rows], float))
    assert fn.w < 0.15


def test_blend_weight_goes_to_stats_when_stats_are_the_truth():
    rows = W.decided(_rows(1, 4000, informative=True, seed=3))
    fn = W.fit_blend(np.array([r["p"] for r in rows]), np.array([r["p_fair"] for r in rows]),
                     np.array([r["outcome"] == "win" for r in rows], float))
    assert fn.w > 0.7


def test_score_methods_market_diff_is_zero_and_raw_is_worse_when_overconfident():
    rows = _rows(6, 150)
    scored, per_day, _ = W.walk_forward(rows, [], min_train=150, top_n=20)
    res = W.score_methods(scored, per_day, n_boot=50)
    assert res["market"]["ll_minus_market"] == 0
    assert res["raw"]["ll_minus_market"] > 0
    assert set(W.METHODS) <= set(res)
