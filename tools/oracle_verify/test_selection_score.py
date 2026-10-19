"""§23.14 (2026-10-19.1, PR E WS10): engine ⇄ verifier parity for the score.

Every arithmetic rule runs on the same inputs in both engines (D20). The
verifier reads the contract ``P``; the engine reads the same contract at import.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools.oracle_engine import directive_select as SEL
from tools.oracle_engine import selection_score as ES
from tools.oracle_verify import selection_score as VS

P = json.loads((Path(__file__).resolve().parents[2] / "contract" / "method_params.json")
               .read_text(encoding="utf-8"))


def _cand(**kw):
    base = dict(market_id="ou_u45", groups={"SeasonTable": "green", "Recent5": "green"},
                green_groups=["SeasonTable", "Recent5"], opposing_groups=[],
                applicable_groups=["SeasonTable", "Recent5"],
                group_n={"SeasonTable": 20, "Recent5": 20}, group_share=1.0,
                p_vote=0.62, p=0.62, fair=0.55, odds=1.9, push=0.0, c=0.60,
                edge=0.07, edge_vote=0.07, ev_pick=0.1, ev_gate=0.1, gate_on="p_vote")
    base.update(kw)
    return base


def test_weighted_support_and_support_gate_match():
    for c in (_cand(), _cand(groups={"SeasonTable": "green", "Recent5": "neutral"},
                             green_groups=["SeasonTable"]),
              _cand(groups={"SeasonTable": "green", "Recent5": "opposing"},
                    green_groups=["SeasonTable"], opposing_groups=["Recent5"]),
              _cand(groups={}, green_groups=[])):
        assert ES.weighted_support(c) == pytest.approx(VS.weighted_support(P, c), abs=1e-12)
        assert ES.support_ok(c) == VS.support_ok(P, c)


def test_p_sel_growth_and_ev_match():
    for p_vote, fair, odds, push in ((0.62, 0.55, 1.9, 0.0), (0.55, 0.5, 2.2, 0.15),
                                     (0.40, 0.5, 1.5, 0.0)):
        c = _cand(p_vote=p_vote, p=p_vote, fair=fair, odds=odds, push=push,
                  edge=p_vote - fair, edge_vote=p_vote - fair)
        assert ES.p_sel(c, False) == pytest.approx(VS.p_sel(P, c, False), abs=1e-12)
        assert ES.p_sel(c, True) == pytest.approx(VS.p_sel(P, c, True), abs=1e-12)
        assert ES.growth(ES.p_sel(c, False), push, odds) == pytest.approx(
            VS.growth(P, VS.p_sel(P, c, False), push, odds), abs=1e-12)
        assert ES.ev(ES.p_sel(c, False), push, odds) == pytest.approx(
            VS.ev(VS.p_sel(P, c, False), push, odds), abs=1e-12)


def test_rank_and_leg_keys_match_with_the_same_tail():
    rec = {"eventId": "e1", "labels": {"goal_rich": True}, "dq": {"score": 0.9}}
    vr = {"eventId": "e1", "priority": 2, "dq": {"score": 0.9}}
    for i, c in enumerate((_cand(), _cand(market_id="ou_o25", p_vote=0.58, odds=2.0))):
        c["order"] = i
        assert ES.fixture_key(rec, c, i) == VS.fixture_key(P, vr, c), c["market_id"]
        assert ES.slip_key(rec, c, i) == VS.slip_key(P, vr, c), c["market_id"]


def test_slip_leg_and_best_fixture_match():
    rec = {"eventId": "e1", "labels": {"goal_rich": True}, "dq": {"score": 0.9}}
    vr = {"eventId": "e1", "priority": 2, "dq": {"score": 0.9}}
    good, bad = _cand(market_id="ou_u45", p_vote=0.62), _cand(market_id="ou_o25", p_vote=0.40)
    bad["order"], good["order"] = 0, 1
    assert ES.slip_leg([bad, good], rec)["market_id"] == \
        VS.slip_leg(P, [bad, good], vr)["market_id"] == "ou_u45"
    assert ES.best_fixture([bad, good], rec)["market_id"] == \
        VS.best_fixture(P, [bad, good], vr)["market_id"] == "ou_u45"


def test_group_n_rule_matches():
    fams = {"Season": {"n": 12}, "Table": {"n": 30}, "Recent5": {"n": 7}}
    groups = {"SeasonTable": "green", "Recent5": "green"}
    assert SEL.group_n_for(fams, groups) == VS.group_n_for(P, fams, groups) == \
        {"SeasonTable": 12, "Recent5": 7}


def test_reliability_matches():
    state = {"market_reliability": {"ou_u45": {"n": 200, "brier_skill": -0.2},
                                    "ou_o25": {"n": 10, "brier_skill": 0.9}}}
    assert ES.reliability("ou_u45", state) == pytest.approx(0.8)
    assert ES.reliability("ou_o25", state) == pytest.approx(1.0)


def test_reliability_reads_a_corner_family_and_clips():
    # WP-2.3: a corner row (cor_t_o95) reads the cor_t_o family block; the
    # verifier and the engine must agree on the longest-prefix mapping.
    state = {"market_reliability": {"cor_t_o": {"n": 200, "brier_skill": -0.2},
                                    "btts_yes": {"n": 200, "brier_skill": 0.3}}}
    VS.configure(state)
    try:
        assert VS.reliability(P, "cor_t_o95") == pytest.approx(0.8)
        assert VS.reliability(P, "btts_yes") == pytest.approx(1.0)   # clipped high
        assert VS.reliability(P, "ou_u45") == 1.0                   # no block
    finally:
        VS.configure(None)
    assert ES.reliability("cor_t_o95", state) == pytest.approx(0.8)


def test_push_aware_score_matches_hand_values():
    # p_sel 0.6, push 0.2, odds 1.8: p_win 0.48, p_loss 0.32, EV 0.064,
    # Kelly 0.08 -> f 0.02, G = 0.48 ln(1.016) + 0.32 ln(0.98).
    import math
    want = 0.48 * math.log(1.016) + 0.32 * math.log(0.98)
    for p, push, odds in ((0.6, 0.2, 1.8), (0.55, 0.2, 1.8), (0.7, 0.1, 1.6), (0.5, 0.0, 2.1)):
        assert ES.kelly(p, push, odds) == pytest.approx(VS.kelly(p, push, odds), abs=1e-12)
        assert ES.growth(p, push, odds) == pytest.approx(VS.growth(P, p, push, odds), abs=1e-12)
        assert ES.ev(p, push, odds) == pytest.approx(VS.ev(p, push, odds), abs=1e-12)
        # The engine's own EV formula (directive_select ~1704).
        assert VS.ev(p, push, odds) == pytest.approx(p * (1 - push) * odds + push - 1, abs=1e-12)
    assert VS.growth(P, 0.6, 0.2, 1.8) == pytest.approx(want, abs=1e-12)
    assert VS.ev(0.55, 0.2, 1.8) < 0 and VS.growth(P, 0.55, 0.2, 1.8) <= 0


def test_celje_v_omonia_choice_matches():
    # U3.5 (p_sel 0.749 @ 1.42, G 0.002128) wins the single; U4.5
    # (p_sel 0.899 @ 1.12, EV 0.00688 >= 0) is the accumulator leg.
    rec = {"eventId": "e1", "labels": {}, "dq": {"score": 0.9}}
    vr = {"eventId": "e1", "priority": 0, "dq": {"score": 0.9}}
    u35 = _cand(market_id="ou_u35", p_vote=0.828, p=0.828, fair=0.67, odds=1.42, order=0)
    u45 = _cand(market_id="ou_u45", p_vote=0.928, p=0.928, fair=0.87, odds=1.12, order=1)
    ES.configure(None)
    VS.configure(None)
    assert ES.best_fixture([u35, u45], rec)["market_id"] ==         VS.best_fixture(P, [u35, u45], vr)["market_id"] == "ou_u35"
    assert ES.slip_leg([u35, u45], rec)["market_id"] ==         VS.slip_leg(P, [u35, u45], vr)["market_id"] == "ou_u45"


def test_calibration_gate_needs_flag_and_fit_in_both(monkeypatch):
    import copy
    c = _cand(p_vote=0.70, p=0.70, fair=0.50, c=0.60)
    anchored = 0.50 + ES._f(P["selection"].get("anchor_alpha"), 0.5) * 0.20
    n_min = P["benter"]["outcomes_min_n"]
    for flag in (False, True):
        monkeypatch.setitem(ES.METHOD_PARAMS["benter"], "ev_gate_flip_approved", flag)
        PV = copy.deepcopy(P)
        PV["benter"]["ev_gate_flip_approved"] = flag
        for n in (10, n_min):
            state = {"benter": {"alpha": 0.9, "beta": 0.4, "n": n}}
            ES.configure(state, SEL.benter_params(state))   # the directive_select call site
            VS.configure(state)
            want = 0.60 if (flag and n >= n_min) else anchored
            assert ES.p_sel(c) == pytest.approx(want), (flag, n)
            assert VS.p_sel(PV, c) == pytest.approx(want), (flag, n)
    ES.configure(None)
    VS.configure(None)
