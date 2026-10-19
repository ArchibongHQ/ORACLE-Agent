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
    # p is P(win | no push): a refund scales both outcomes by (1 - push).
    p, odds, push = 0.60, 1.9, 0.20
    assert S.ev(p, push, odds) == pytest.approx(p * (1 - push) * odds + push - 1)
    assert S.ev(p, push, odds) == pytest.approx((1 - push) * S.ev(p, 0.0, odds))


def test_push_growth_and_ev_are_hand_computed():
    # p_sel 0.6, odds 1.8, push 0.2: p_win = 0.48, p_loss = 0.32.
    # EV = 0.48*0.8 - 0.32 = 0.064 (== 0.6*0.8*1.8 + 0.2 - 1).
    # Kelly = (0.48*0.8 - 0.32)/0.8 = 0.08 -> f = min(0.05, 0.25*0.08) = 0.02.
    # G = 0.48*ln(1.016) + 0.32*ln(0.98) = 0.0076192 - 0.0064649 = 0.0011543.
    p, odds, push = 0.60, 1.80, 0.20
    assert S.ev(p, push, odds) == pytest.approx(0.064, abs=1e-12)
    assert S.kelly(p, push, odds) == pytest.approx(0.08, abs=1e-12)
    assert S.stake_fraction(p, push, odds) == pytest.approx(0.02, abs=1e-12)
    want = 0.48 * math.log(1.016) + 0.32 * math.log(0.98)
    assert S.growth(p, push, odds) == pytest.approx(want, abs=1e-12)
    assert S.growth(p, push, odds) == pytest.approx(0.0011543, abs=1e-6)
    # Same helper as directive_select's stake (push_aware_kelly on p(1-push)).
    from tools.oracle_engine.staking import push_aware_kelly
    assert S.kelly(p, push, odds) == pytest.approx(push_aware_kelly(p * (1 - push), push, odds))


def test_negative_push_ev_is_excluded():
    # p_sel 0.55, odds 1.8, push 0.2: EV = 0.8*(0.55*1.8 - 1) = -0.008 < 0.
    # (The old outright form gave 0.55*0.8 - 0.25 = +0.19 and G > 0.)
    rec = {"eventId": "e1", "dq": {"score": 0.9}, "labels": {}}
    c = _cand(p_vote=0.55, fair=0.55, odds=1.8, push=0.2)
    assert S.p_sel(c, approved=False) == pytest.approx(0.55)
    assert S.ev(0.55, 0.2, 1.8) == pytest.approx(-0.008, abs=1e-12)
    assert S.growth(0.55, 0.2, 1.8) <= 0
    assert S.fixture_key(rec, c, approved=False)[0] == 1
    assert S.best_fixture([c], rec, approved=False) is None
    assert S.slip_leg([c], rec, approved=False) is None


def test_celje_v_omonia_singles_by_growth_legs_by_p_sel():
    # Plan WS10: two passing candidates for one fixture (half lines, push 0).
    # U3.5: p_vote 0.828, fair 0.67, odds 1.42 -> p_sel = 0.67 + 0.5*0.158 = 0.749
    #   EV = 0.749*1.42 - 1 = 0.06358; kelly = 0.06358/0.42 = 0.15138
    #   f = 0.25*0.15138 = 0.037845; G = 0.749*ln(1.015895) + 0.251*ln(0.962155)
    #     = 0.011812 - 0.009683 = 0.002128
    # U4.5: p_vote 0.928, fair 0.87, odds 1.12 -> p_sel = 0.87 + 0.5*0.058 = 0.899
    #   EV = 0.899*1.12 - 1 = 0.00688; kelly = 0.00688/0.12 = 0.05733
    #   f = 0.014333; G = 0.899*ln(1.00172) + 0.101*ln(0.985667)
    #     = 0.001545 - 0.001458 = 0.0000868
    # Singles: max G -> U3.5. Accumulator leg: max p_sel with EV >= 0 -> U4.5.
    rec = {"eventId": "celje-omonia", "dq": {"score": 0.9}, "labels": {}}
    u35 = _cand(mid="ou_u35", p_vote=0.828, fair=0.67, odds=1.42)
    u45 = _cand(mid="ou_u45", p_vote=0.928, fair=0.87, odds=1.12)
    assert S.p_sel(u35, approved=False) == pytest.approx(0.749)
    assert S.p_sel(u45, approved=False) == pytest.approx(0.899)
    assert S.ev(0.749, 0.0, 1.42) == pytest.approx(0.06358, abs=1e-9)
    assert S.ev(0.899, 0.0, 1.12) == pytest.approx(0.00688, abs=1e-9)
    assert S.growth(0.749, 0.0, 1.42) == pytest.approx(0.002128, abs=2e-6)
    assert S.growth(0.899, 0.0, 1.12) == pytest.approx(0.0000868, abs=2e-7)
    for order in ([u35, u45], [u45, u35]):
        assert S.best_fixture(order, rec, approved=False) is u35
        assert S.slip_leg(order, rec, approved=False) is u45


def test_calibration_needs_flag_and_fit(monkeypatch):
    c = _cand(p_vote=0.70, fair=0.50, c=0.60)
    anchored = 0.50 + 0.5 * (0.70 - 0.50)
    for flag in (False, True):
        monkeypatch.setitem(S.METHOD_PARAMS["benter"], "ev_gate_flip_approved", flag)
        for src in ("default", "outcomes"):
            S.configure(None, {"source": src})
            want = 0.60 if (flag and src == "outcomes") else anchored
            assert S.p_sel(c) == pytest.approx(want), (flag, src)
    S.configure(None)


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


def _flip_block(**over):
    blk = {"approved": True, "n": 1600, "logloss_gain": 0.01, "roi": 0.02,
           "dates": [f"2026-10-{d:02d}" for d in range(1, 15)],
           "data_window": {"start": "2026-10-01", "end": "2026-10-14"},
           "data_sha256": "abc123",
           "held_out": {"logloss_gain": 0.01, "roi": 0.02},
           "thresholds": {"min_days": 14, "min_rows": 1500, "min_logloss_gain": 0.0,
                          "min_roi": 0.0, "require_held_out": True, "require_hash": True,
                          "stay_on": False}}
    blk.update(over)
    return blk


def test_auto_flip_stays_shadow_without_a_backtest():
    S.configure(None)
    assert S.mode() == "shadow"
    S.configure({"selection_backtest": {"approved": False, "n": 500,
                                        "logloss_gain": 0.1, "roi": 0.2}})
    assert S.mode() == "shadow"
    S.configure({})


def test_auto_flip_turns_on_when_every_bar_is_met():
    S.configure({"selection_backtest": _flip_block()})
    assert S.mode() == "two_objective" and S.two_objective()
    S.configure({"selection_backtest": _flip_block(n=1499)})
    assert S.mode() == "shadow"
    S.configure({"selection_backtest": _flip_block(dates=[f"2026-10-{d:02d}" for d in range(1, 14)])})
    assert S.mode() == "shadow"
    S.configure({"selection_backtest": _flip_block(logloss_gain=-0.01)})
    assert S.mode() == "shadow"
    S.configure({"selection_backtest": _flip_block(roi=-0.01)})
    assert S.mode() == "shadow"
    S.configure({"selection_backtest": _flip_block(data_sha256="")})
    assert S.mode() == "shadow"
    S.configure({"selection_backtest": _flip_block(held_out={"logloss_gain": 0.01, "roi": -0.01})})
    assert S.mode() == "shadow"
    S.configure(None)


def test_reliability_reads_the_market_family_and_clips():
    S.configure({"market_reliability": {"cor_t_o": {"n": 200, "brier_skill": 0.1},
                                        "ou_u45": {"n": 200, "brier_skill": -0.8}}})
    assert S.reliability("cor_t_o95") == pytest.approx(1.0)   # clipped high
    assert S.reliability("ou_u45") == pytest.approx(0.5)      # clipped low
    assert S.reliability("btts_yes") == 1.0                   # no block
    S.configure(None)


def test_slip_leg_needs_ev_zero_or_better():
    rec = {"eventId": "e1", "dq": {"score": 0.9}}
    good = _cand(mid="ou_u45", p_vote=0.62, fair=0.55, odds=2.0)
    bad = _cand(mid="ou_o25", p_vote=0.45, fair=0.55, odds=1.5)
    leg = S.slip_leg([bad, good], rec)
    assert leg is good
    assert S.slip_leg([bad], rec) is None
