"""[2026-10-12] §19.8 — zero stake when the staking EV is negative.

Regression slices from the real 2026-10-12 board (.tmp/adhoc_20261012/engine/
method_2026-10-12.json): six STRONG picks were shipped with stakePct > 0 although
their §16.6 ``ev_gate`` (Benter c on p_val, at the booked odds) was below
``gates.ev_min``. The pick stays on the board; only its stake becomes 0.
"""
from __future__ import annotations

import pytest

from tools.oracle_engine import directive_select as D
from tools.oracle_engine.directive import METHOD_PARAMS

EV_MIN = METHOD_PARAMS["gates"]["ev_min"]

# eventId, cat, side, odds, p (= p_val), push, ev_gate, pivot, stake shipped on 10-12
REAL_1012 = [
    ("sr:match:72478614", "Over/Under", "Over 1.5", 1.35, 0.7417818944081798, 0.0, -0.012964109035689564,
     None, 0.20079392157753714),
    ("sr:match:73206504", "Asian Handicap", "Away (+0.5)", 1.82, 0.5171543450070739, 0.0, -0.07033231863661205,
     {"from_type_key": "Over/Under Under 3.5", "step": "a"}, 0.25),
    ("sr:match:73293982", "Asian Handicap", "Away (+1.5)", 1.34, 0.7245848042881924, 0.0, -0.03753404884994305,
     {"from_type_key": "Home O/U Under 2.5", "step": "a"}, 0.25),
    ("sr:match:72559134", "2nd Half - Double Chance", "Home or Draw", 1.32, 0.7135124210017764, 0.0,
     -0.06649357708589454, {"from_type_key": "Over/Under Under 3.5", "step": "b"}, 0.25),
    ("sr:match:73206512", "2nd Half - Double Chance", "Home or Draw", 1.37, 0.6852242317780878, 0.0,
     -0.06902548991026103, {"from_type_key": "Over/Under Under 3.5", "step": "b"}, 0.25),
    ("sr:match:75332852", "2nd Half - Double Chance", "Home or Draw", 1.37, 0.6809293849399256, 0.0,
     -0.07336681160419367, {"from_type_key": "Over/Under Under 3.5", "step": "b"}, 0.25),
]


def _rec(eid, cat, side, odds, p, push, ev_gate, pivot):
    pick = dict(cat=cat, side=side, odds=odds, p=p, push=push, ev_gate=ev_gate, pivot=pivot, fair=0.7, edge=0.05,
                ev=p * odds - 1, green=["Season", "Recent5", "xG(real)"], opposing=[], tier="STRONG",
                contract_market_type="x", type_key=f"{cat} {side}", applicable=["Season", "Recent5", "xG(real)"],
                rank={"key": [], "position": 1}, slips=[], book_as={"odds": odds})
    return dict(eventId=eid, pick=pick, dq={"score": 0.9}, kickoff_utc="2026-10-12T19:00:00Z",
                home="H", away="A", league="L")


@pytest.mark.parametrize("row", REAL_1012, ids=[r[0] for r in REAL_1012])
def test_negative_staking_ev_zeroes_the_stake(row):
    eid, cat, side, odds, p, push, evg, pivot, shipped = row
    assert evg < EV_MIN
    # Without the staking EV the old display stake is reproduced exactly (the 10-12 board).
    assert D.display_stake(p, push, odds, "value", pivot is not None) == pytest.approx(shipped)
    assert D.display_stake(p, push, odds, "value", pivot is not None, evg) == 0.0
    out = D._contract_row(_rec(eid, cat, side, odds, p, push, evg, pivot), "value")
    assert out["stake_pct"] == 0.0
    assert out["fixture_id"] == eid and out["odds"] == odds          # the pick itself is unchanged


@pytest.mark.parametrize("track", ["value", "banker"])
def test_non_negative_staking_ev_keeps_the_stake(track):
    eid, cat, side, odds, p, push, _, pivot, _ = REAL_1012[0]
    before = D.display_stake(p, push, odds, track, False)
    assert before > 0
    assert D.display_stake(p, push, odds, track, False, EV_MIN) == before             # boundary passes
    assert D.display_stake(p, push, odds, track, False, EV_MIN + 0.01) == before
    assert D.display_stake(p, push, odds, track, False, EV_MIN - 1e-9) == 0.0
    assert D._contract_row(_rec(eid, cat, side, odds, p, push, 0.01, None), track)["stake_pct"] == before


def test_reference_profile_has_no_ev_gate_so_stake_unchanged():
    # Reference profile: c / ev_gate are None (§13.1) -> the 2026-10-09 stake rule applies untouched.
    eid, cat, side, odds, p, push, _, pivot, shipped = REAL_1012[1]
    assert D._contract_row(_rec(eid, cat, side, odds, p, push, None, pivot), "value")["stake_pct"] == shipped
