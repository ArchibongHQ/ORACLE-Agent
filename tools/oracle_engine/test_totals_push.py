"""Phase 3 (python-evidence-ports §3): whole/quarter TOTALS push handling.

Whole-line totals (over20/under20/...) refund in full; quarter-line totals
(over225/...) refund half the stake on the whole-line leg; half lines (x.5)
never push. EV/stake flow through the SAME canonical contract as AH/DNB:
``ev = (1 - p_push) * (p_ship*odds - 1)``, Value stake is quarter
push-aware Kelly on ``p_win = p_ship*(1 - p_push)``, capped at 2%.
"""
from __future__ import annotations

import pytest

from . import selection as S
from . import staking as K
from . import oracle_indep_model as M


def _cand(mt, p, odds, pp, ev=None, **kw) -> dict:
    d = {"fixture_id": "T", "market_type": mt, "label": f"T:{mt}",
         "odds": odds, "p_ship": p, "q_fair": 0.5,
         "ev_ship": (1 - pp) * (p * odds - 1) if ev is None else ev,
         "margin": 0.05, "c": 3, "x": 0, "dqs": 80, "is_under": False,
         "gate_reasons": [], "kickoff_utc": "2026-10-04T15:00:00Z",
         "p_push": pp}
    d.update(kw)
    return d


# --- capability -------------------------------------------------------------
WHOLE = ("over10", "under10", "over20", "under20", "over30", "under30",
         "over40", "under40")
QUARTER = ("over175", "under175", "over225", "under225", "over275",
           "under275", "over325", "under325")
HALF = ("over05", "under05", "over15", "under15", "over25", "under25",
        "over35", "under35", "over45", "under45")


@pytest.mark.parametrize("mt", WHOLE + QUARTER)
def test_whole_and_quarter_totals_are_push_capable(mt):
    assert K.is_push_capable_market(mt), mt


@pytest.mark.parametrize("mt", HALF)
def test_half_line_totals_never_push(mt):
    assert not K.is_push_capable_market(mt), mt
    assert S._p_push({"market_type": mt, "p_push": 0.2}) == 0.0
    assert K.push_prob_from_ev(mt, 0.6, 2.0, 0.1) == 0.0


def test_totals_line_of_decodes_the_contract_spelling():
    assert K.totals_line_of("over20") == 2.0
    assert K.totals_line_of("under10") == 1.0
    assert K.totals_line_of("over225") == 2.25
    assert K.totals_line_of("under175") == 1.75
    assert K.totals_line_of("over25") == 2.5
    assert K.totals_line_of("over05") == 0.5
    assert K.totals_line_of("dc_1x") is None
    assert K.totals_line_of("fh_over05") is None
    assert K.totals_line_of("team_home_over15") is None


def test_ah_logic_untouched():
    assert K.is_push_capable_market("ah_away_plus1")
    assert K.is_push_capable_market("ah_home_minus25")   # 2.25 quarter
    assert not K.is_push_capable_market("ah_home_minus35")  # 3.5 half


# --- EV ---------------------------------------------------------------------
def test_whole_line_over20_ev_exact_math():
    # p_ship 0.60 @ 2.00, push 0.15 -> (1-.15)*(.6*2-1) = .85*.20 = .17
    c = _cand("over20", 0.60, 2.00, 0.15)
    assert S.ship_ev(c) == pytest.approx(0.17)
    # a payload can never loosen the gate
    assert S.ship_ev(_cand("over20", 0.60, 2.00, 0.15, ev=0.30)) == pytest.approx(0.17)


def test_quarter_line_over225_ev_is_the_average_of_the_two_legs():
    """Over 2.25 = half stake on Over 2.0 + half on Over 2.5: its EV is the
    mean of the two legs' settlement EVs at the same odds."""
    g = M.build_grid({"lh": 1.45, "la": 1.05, "ht_share": 0.45}).ft
    odds = 2.00
    w_lo, p_lo = M.tot_ou(g, 2.0)[0], M.tot_ou(g, 2.0)[2]
    w_hi = M.tot_ou(g, 2.5)[0]  # half line: no push
    w_q, p_q = M.tot_ou(g, 2.25)[0], M.tot_ou(g, 2.25)[2]
    lose_q = max(0.0, 1.0 - w_q - p_q)
    p_ship_q = w_q / (w_q + lose_q)
    ev_legs = 0.5 * (w_lo * odds + p_lo - 1) + 0.5 * (w_hi * odds - 1)
    assert S.ship_ev(_cand("over225", p_ship_q, odds, p_q)) == pytest.approx(ev_legs)


def test_half_line_over25_ignores_push():
    c = _cand("over25", 0.60, 2.00, 0.20, ev=0.60 * 2.00 - 1)
    assert S.ship_ev(c) == pytest.approx(0.20)


# --- push recovery + stake ----------------------------------------------------
@pytest.mark.parametrize("mt,pp", [("over20", 0.15), ("under30", 0.10),
                                   ("over225", 0.07), ("under175", 0.12)])
def test_push_prob_from_ev_round_trip_on_totals(mt, pp):
    p, odds = 0.62, 1.95
    ev = (1 - pp) * (p * odds - 1)
    assert K.push_prob_from_ev(mt, p, odds, ev) == pytest.approx(pp)


def test_totals_value_stake_is_push_aware_and_capped_at_2pct():
    # high edge: quarter Kelly would be ~9% -> capped at the 2% ceiling
    assert K.stake_pct_v3("value", 0.70, 2.00, p_push=0.10) == 2.0
    # moderate edge: equals the push-aware Kelly formula, not full Kelly
    p, odds, pp = 0.62, 1.95, 0.15
    p_win = p * (1 - pp)
    expected = min(2.0, K.push_aware_kelly(p_win, pp, odds) * 0.25 * 100)
    assert K.stake_pct_v3("value", p, odds, p_push=pp) == pytest.approx(expected)
    assert expected < K.full_kelly(p, odds) * 0.25 * 100  # refund-aware < naive
    # -EV totals leg stakes nothing
    assert K.stake_pct_v3("value", 0.45, 2.00, p_push=0.20) == 0.0
