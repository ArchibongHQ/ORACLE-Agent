"""§23.14 (2026-10-19.1, PR E WS10): the two-objective per-fixture choice.

The 10-15 audit: rank_R chose the biggest gap, not the best bet. With
`selection.mode = "two_objective"` the same fixture must pick the leg with the
higher expected log-growth, and the pick carries its `selection` block.
"""
from __future__ import annotations

import pytest

from tools.oracle_engine import directive_select as SEL
from tools.oracle_engine import selection_score as SS


def _cand(mid, groups, odds, p_vote=0.60, fair=0.50):
    return dict(market_id=mid, cat="Over/Under", side="Over 2.5",
                type_key=f"{mid} Over 2.5", cap_type=f"{mid}|total=2.5",
                market_name="Over/Under", specifier="total=2.5",
                selection_desc="Over 2.5", odds=odds, fair=fair, p_vote=p_vote, p=p_vote,
                edge=p_vote - fair, edge_vote=p_vote - fair, ev_pick=0.1, ev_gate=0.1,
                ev_gate_source="p_vote", gate_on="p_vote", floor_ok=True, selectable=True, restricted=False,
                sop_ok=True, team_gate_ok=True, direction_ok=True, track=None,
                analyst=None, group_share=1.0,
                groups={g: "green" for g in groups}, green_groups=list(groups),
                opposing_groups=[], group_n={g: (3 if len(groups) == 3 else 40) for g in groups},
                book_as=dict(market_name="Over/Under", specifier="total=2.5",
                             selection_desc="Over 2.5", odds=odds))


def _rec():
    return dict(eventId="e1", home="H", away="A", league="L",
                kickoff_utc="2026-10-19T18:00:00Z", labels={}, dq={"score": 0.9})


def _cands():
    # A: three thin green groups, short price (rank_R's favourite).
    # B: two deep green groups, better growth (the two-objective pick).
    return [_cand("ou_u45", ("SeasonTable", "Recent5", "H2H"), 1.90),
            _cand("ou_o25", ("SeasonTable", "Recent5"), 2.40)]


def test_shadow_mode_keeps_rank_r(monkeypatch):
    monkeypatch.setitem(SS._SEL, "mode", "shadow")
    got = SEL._choose_seven(_cands(), {}, {}, _rec())
    assert got["pick"]["market_id"] == "ou_u45"


def test_two_objective_picks_the_better_growth(monkeypatch):
    monkeypatch.setitem(SS._SEL, "mode", "two_objective")
    got = SEL._choose_seven(_cands(), {}, {}, _rec())
    assert got["pick"]["market_id"] == "ou_o25"
    sel = got["selection"]
    assert set(sel) >= {"mode", "p_sel", "support", "growth", "r_m"}
    assert sel["mode"] == "two_objective"
    assert sel["growth"] > 0


def test_a_candidate_with_no_growth_cannot_be_chosen(monkeypatch):
    monkeypatch.setitem(SS._SEL, "mode", "two_objective")
    bad = _cand("ou_u45", ("SeasonTable", "Recent5"), 1.20, p_vote=0.52)
    assert SEL._choose_seven([bad], {}, {}, _rec())["pick"] is None
