"""§23.14 (2026-10-19.1, PR E WS10): the fixture exposure cap.

Owner decision 2026-10-16: a fixture may appear in at most 3 booked slips,
filled in priority order. A slip that runs short is reported, never padded.
"""
from __future__ import annotations

import pytest

from tools.oracle_engine import directive_slips as DS
from tools.oracle_engine import selection_score as SS


@pytest.fixture(autouse=True)
def _two_objective(monkeypatch):
    """The cap is part of the two-objective rollout (§23.14); shadow keeps the
    old board. Every test here exercises the switch-on behaviour."""
    monkeypatch.setitem(SS._SEL, "mode", "two_objective")


def _cand(mid="ou_o25", name="Over/Under", spec="total=2.5", sel="Over 2.5", odds=1.9):
    return dict(market_id=mid, cat=name, side=sel, type_key=f"{name} {sel}",
                cap_type=f"{name}|{spec}", market_name=name, specifier=spec,
                selection_desc=sel, odds=odds, fair=0.5, floor_ok=True,
                edge_vote=0.08, p_vote=0.58, p=0.58, edge=0.08, push=0.0,
                sop_ok=True, team_gate_ok=True, direction_ok=True,
                selectable=True, restricted=False, track=None, analyst=None,
                book_as=dict(market_name=name, specifier=spec, selection_desc=sel, odds=odds),
                groups={"SeasonTable": "green", "Recent5": "green"},
                green_groups=["SeasonTable", "Recent5"], opposing_groups=[],
                group_share=1.0, group_n={"SeasonTable": 20, "Recent5": 20},
                per_family={}, applicable=["SeasonTable", "Recent5"])


def _rec(eid, kickoff, extra=None):
    cands = [_cand()]
    if extra:
        cands.append(_cand(mid="btts_yes", name="GG/NG", spec="", sel="Yes", odds=2.2))
    return dict(eventId=eid, home=f"H{eid}", away=f"A{eid}", league="L",
                kickoff_utc=kickoff, labels={}, dq={"score": 0.9},
                status="PICK", candidates=cands, pick=None)


def test_no_fixture_is_booked_in_more_than_three_slips():
    records = [_rec("e1", "2026-10-19T11:00:00Z", extra=True),
               _rec("e2", "2026-10-19T11:30:00Z"),
               _rec("e3", "2026-10-19T18:00:00Z"),
               _rec("e4", "2026-10-19T19:00:00Z")]
    slips = DS.build_seven(records, "2026-10-19")
    used: dict[str, int] = {}
    for legs in slips.values():
        for leg in legs:
            used[leg["eventId"]] = used.get(leg["eventId"], 0) + 1
    assert used and max(used.values()) <= 3, used
    assert all(len(slips[k]) > 0 for k in ("TOP39", "GOALS_ONLY", "MORNING_KO", "EVENING_KO"))


def test_priority_order_skips_a_capped_fixture_and_takes_the_next_one():
    # e1 is in TOP39 + BTTS_GG + GOALS_ONLY (3) before MORNING_KO is filled, so
    # the morning slip must take e2 and leave e1 out.
    records = [_rec("e1", "2026-10-19T11:00:00Z", extra=True),
               _rec("e2", "2026-10-19T11:30:00Z")]
    slips = DS.build_seven(records, "2026-10-19")
    assert {leg["eventId"] for leg in slips["TOP39"]} == {"e1", "e2"}
    assert {leg["eventId"] for leg in slips["BTTS_GG"]} == {"e1"}
    assert {leg["eventId"] for leg in slips["GOALS_ONLY"]} == {"e1", "e2"}
    assert [leg["eventId"] for leg in slips["MORNING_KO"]] == ["e2"]


def test_a_short_slip_is_not_padded():
    records = [_rec("e1", "2026-10-19T11:00:00Z", extra=True)]
    slips = DS.build_seven(records, "2026-10-19")
    assert len(slips["MORNING_KO"]) == 0          # e1 is already in 3 slips
    assert len(slips["EVENING_KO"]) == 0
    assert len(slips["TOP39"]) == 1


def test_build_slip_honours_an_explicit_usage_map():
    records = [_rec("e1", "2026-10-19T11:00:00Z")]
    usage = {"e1": 3}
    assert DS.build_slip("TOP39", records, "2026-10-19", usage=usage, cap=3) == []
    usage = {"e1": 2}
    assert len(DS.build_slip("TOP39", records, "2026-10-19", usage=usage, cap=3)) == 1
    assert usage == {"e1": 3}
