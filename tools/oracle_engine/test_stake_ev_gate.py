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


def _rec(eid, cat, side, odds, p, push, ev_gate, pivot, *, p_gate=None, ev_pick=None,
         ev_gate_source=None):
    pick = dict(cat=cat, side=side, odds=odds, p=p, push=push, ev_gate=ev_gate, pivot=pivot, fair=0.7, edge=0.05,
                ev=p * odds - 1, green=["Season", "Recent5", "xG(real)"], opposing=[], tier="STRONG",
                contract_market_type="x", type_key=f"{cat} {side}", applicable=["Season", "Recent5", "xG(real)"],
                rank={"key": [], "position": 1}, slips=[], book_as={"odds": odds})
    if p_gate is not None:                 # §23.11 (D1): the pick-gate probability
        pick["p_gate"] = p_gate
    if ev_pick is not None:                # §23.10 (D3): the pick-gate EV
        pick["ev_pick"] = ev_pick
        pick["ev_gate_source"] = ev_gate_source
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


# ── §23.11 (D1, 2026-10-16.1): the stake follows the pick gate ──────────────
# The 10-15 board fault: every leg passed the gate on p_vote (`ev_pick`), then had
# its stake zeroed on `ev_gate` (the EV on the calibrated c, negative under the
# interim shrink). Both the zero test and the Value Kelly now read the pick gate.

def test_negative_calibrated_ev_but_positive_pick_ev_keeps_the_stake():
    rec = _rec("sr:match:1", "Over/Under", "Over 2.5", 1.60, 0.62, 0.0, -0.03, None,
               p_gate=0.66, ev_pick=0.66 * 1.60 - 1, ev_gate_source="p_vote")
    assert rec["pick"]["ev_gate"] < EV_MIN <= rec["pick"]["ev_pick"]
    out = D._contract_row(rec, "value")
    assert 0.0 < out["stake_pct"] <= 2.0
    assert out["stake_pct"] == pytest.approx(
        D.display_stake(0.66, 0.0, 1.60, "value", False, 0.66 * 1.60 - 1))
    assert out["kelly_fraction"] == pytest.approx(D.push_aware_kelly(0.66, 0.0, 1.60))


def test_negative_pick_ev_zeroes_the_stake():
    rec = _rec("sr:match:2", "Over/Under", "Over 2.5", 1.60, 0.62, 0.0, -0.03, None,
               p_gate=0.60, ev_pick=-0.01, ev_gate_source="p_vote")
    assert D._contract_row(rec, "value")["stake_pct"] == 0.0


def test_pick_ev_boundary_and_tracks():
    """Banker 0.5 on a non-negative pick EV; pivot 0.25; Supported 0."""
    eid, cat, side, odds, p, push, _, _, _ = REAL_1012[0]
    rec = _rec(eid, cat, side, odds, p, push, -0.02, None, p_gate=p, ev_pick=0.0,
               ev_gate_source="p_vote")
    assert D._contract_row(rec, "banker")["stake_pct"] == 0.5
    assert D._contract_row(rec, "supported")["stake_pct"] == 0.0
    piv = _rec(eid, cat, side, odds, p, push, -0.02, {"from_type_key": "x", "step": "a"},
               p_gate=p, ev_pick=0.0, ev_gate_source="p_vote")
    assert D._contract_row(piv, "value")["stake_pct"] == 0.25
    neg = _rec(eid, cat, side, odds, p, push, -0.02, {"from_type_key": "x", "step": "a"},
               p_gate=p, ev_pick=-1e-9, ev_gate_source="p_vote")
    assert D._contract_row(neg, "value")["stake_pct"] == 0.0


def test_p_gate_absent_falls_back_to_p_val():
    """A method file written before 2026-10-16.1 (no p_gate / ev_pick) is unchanged."""
    eid, cat, side, odds, p, push, evg, pivot, shipped = REAL_1012[0]
    out = D._contract_row(_rec(eid, cat, side, odds, p, push, evg, pivot), "value")
    assert out["stake_pct"] == 0.0
    assert out["kelly_fraction"] == pytest.approx(D.push_aware_kelly(p, push, odds))
