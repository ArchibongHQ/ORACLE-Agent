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
