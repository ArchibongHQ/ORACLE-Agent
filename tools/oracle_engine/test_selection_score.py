"""§23.14 (2026-10-19.1, PR E WS10): the two-objective selection score.

Hand-computed growth maths plus the behaviours the 10-15 audit found: weighted
support replaces the raw green count, odds enter through G, and a candidate
with G <= 0 can never win.
"""
from __future__ import annotations

import math

import pytest

from tools.oracle_engine import selection_score as S


def _cand(mid="ou_u45", *, greens=("SeasonTable", "Recent5"), neutral=(), opp=(),
          n=10, p_vote=0.6, fair=0.55, odds=1.9, push=0.0, c=0.6):
    groups = {g: "green" for g in greens}
    groups.update({g: "neutral" for g in neutral})
    groups.update({g: "opposing" for g in opp})
    return dict(market_id=mid, groups=groups, green_groups=list(greens),
                opposing_groups=list(opp), group_n={g: n for g in groups},
                group_share=len(greens) / max(1, len(groups)),
                p_vote=p_vote, p=p_vote, fair=fair, odds=odds, push=push, c=c,
                edge=p_vote - fair, edge_vote=p_vote - fair, ev_pick=0.1,
                ev_gate=0.1, gate_on="p_vote")


def test_weighted_support_ignores_the_raw_green_count():
    three_thin = _cand(greens=("SeasonTable", "Recent5", "H2H"), n=3)
    two_deep = _cand(greens=("SeasonTable", "Recent5"), n=40)
    # Both are all-green, so both are full support: 3/3 no longer "beats" 2/2.
    assert S.weighted_support(three_thin) == pytest.approx(1.0)
    assert S.weighted_support(two_deep) == pytest.approx(1.0)
    # A neutral group costs more when its sample is deep (the thin neutral is
    # down-weighted, which is the whole point of n/(n+n_k)).
    thin_neutral = _cand(greens=("SeasonTable", "Recent5"), neutral=("H2H",), n=40)
    deep_neutral = _cand(greens=("SeasonTable", "Recent5"), neutral=("H2H",), n=40)
    thin_neutral["group_n"]["H2H"] = 3
    deep_neutral["group_n"]["H2H"] = 40
    assert S.weighted_support(thin_neutral) > S.weighted_support(deep_neutral)


def test_corners_and_goals_compete_on_equal_support():
    goals = _cand(mid="ou_u45", greens=("SeasonTable", "Recent5", "H2H"), n=20)
    corners = _cand(mid="cor_t_o95", greens=("Recent5", "SeasonTable"), n=20)
    assert S.weighted_support(corners) == pytest.approx(S.weighted_support(goals))
    assert S.support_ok(corners) and S.support_ok(goals)


def test_growth_is_hand_computed_and_beats_the_biggest_gap():
    p, odds = 0.60, 1.90
    f = min(0.05, 0.25 * S.kelly(p, 0.0, odds))
    want = p * math.log(1 + f * (odds - 1)) + (1 - p) * math.log(1 - f)
    assert S.growth(p, 0.0, odds) == pytest.approx(want, abs=1e-12)
    # Same p, worse price: lower growth. That is how odds enter the choice.
    assert S.growth(p, 0.0, 1.50) < S.growth(p, 0.0, 2.20)


def test_growth_excludes_a_candidate_with_no_edge():
    c = _cand(p_vote=0.30, fair=0.55, odds=1.20)
    assert S.growth(S.p_sel(c), c["push"], c["odds"]) <= 0
    rec = {"eventId": "e1", "dq": {"score": 0.9}, "labels": {}}
    key = S.fixture_key(rec, c)
    assert key[0] == 1              # non-viable sorts after every viable one


def test_push_is_not_a_loss_in_growth_or_ev():
    p, odds, push = 0.45, 1.9, 0.20
    no_push = S.growth(p, 0.0, odds)
    with_push = S.growth(p, push, odds)
    assert with_push > no_push
    assert S.ev(p, push, odds) == pytest.approx(p * (odds - 1) - (1 - p - push))


def test_r_m_reliability_scales_the_choice():
    rec = {"eventId": "e1", "dq": {"score": 0.9}, "labels": {}}
    a = _cand(mid="ou_u45", p_vote=0.62, fair=0.55, odds=1.9)
    b = _cand(mid="ou_o25", p_vote=0.60, fair=0.55, odds=2.0)
    state = {"market_reliability": {"ou_u45": {"n": 200, "brier_skill": -0.5},
                                    "ou_o25": {"n": 10, "brier_skill": 0.9}}}
    assert S.reliability(a["market_id"], state) == pytest.approx(0.5)
    assert S.reliability(b["market_id"], state) == pytest.approx(1.0)
    # The unreliable market is not scaled (n < 150); the reliable one is halved.
    assert S.fixture_key(rec, b, state=state)[1] < S.fixture_key(rec, a, state=state)[1]


def test_p_sel_is_market_anchored_until_the_owner_approves_c():
    c = _cand(p_vote=0.70, fair=0.50, c=0.60)
    assert S.p_sel(c, approved=False) == pytest.approx(0.50 + 0.5 * (0.70 - 0.50))
    assert S.p_sel(c, approved=True) == pytest.approx(0.60)


def test_tie_breaks_are_deterministic():
    rec = {"eventId": "e1", "dq": {"score": 0.9}, "labels": {}}
    a = _cand(mid="ou_u45")
    b = _cand(mid="ou_o25")
    assert S.fixture_key(rec, a, 1) == S.fixture_key(rec, a, 1)
    # Same score, different market id in the rank tail (canonical index).
    assert S.fixture_key(rec, a, 0) != S.fixture_key(rec, b, 1)


def test_auto_flip_stays_shadow_without_a_backtest():
    S.configure(None)
    assert S.mode() == "shadow"
    S.configure({"selection_backtest": {"approved": False, "n": 500,
                                        "logloss_gain": 0.1, "roi": 0.2}})
    assert S.mode() == "shadow"


def test_auto_flip_turns_on_when_every_threshold_is_met():
    S.configure({"selection_backtest": {"approved": True, "n": 150,
                                        "logloss_gain": 0.0, "roi": 0.0}})
    assert S.mode() == "two_objective" and S.two_objective()
    S.configure({"selection_backtest": {"approved": True, "n": 149,
                                        "logloss_gain": 0.1, "roi": 0.2}})
    assert S.mode() == "shadow"
    S.configure({"selection_backtest": {"approved": True, "n": 500,
                                        "logloss_gain": -0.01, "roi": 0.2}})
    assert S.mode() == "shadow"
    S.configure({"selection_backtest": {"approved": True, "n": 500,
                                        "logloss_gain": 0.1, "roi": -0.01}})
    assert S.mode() == "shadow"
    S.configure(None)


def test_slip_leg_needs_ev_zero_or_better():
    rec = {"eventId": "e1", "dq": {"score": 0.9}}
    good = _cand(mid="ou_u45", p_vote=0.62, fair=0.55, odds=2.0)
    bad = _cand(mid="ou_o25", p_vote=0.45, fair=0.55, odds=1.5)
    leg = S.slip_leg([bad, good], rec)
    assert leg is good
    assert S.slip_leg([bad], rec) is None
