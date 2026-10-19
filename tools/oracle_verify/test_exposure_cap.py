"""§23.14 (2026-10-19.1, PR E WS10): the verifier's fixture exposure cap.

Mirrors `tools/oracle_engine/test_exposure_cap.py` so the two engines cannot
disagree about which fixture is skipped.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

from tools.oracle_verify import selection_score as SSel
from tools.oracle_verify import slips7 as S7

P0 = json.loads((Path(__file__).resolve().parents[2] / "contract" / "method_params.json")
                .read_text(encoding="utf-8"))


def _P():
    p = copy.deepcopy(P0)
    p["selection"]["mode"] = "two_objective"
    return p


def _cand(mid="ou_o25", name="Over/Under", spec="total=2.5", sel="Over 2.5", odds=1.9):
    return dict(market_id=mid, cat=name, side=sel, type_key=f"{name} {sel}",
                cap_type=f"{name}|{spec}", odds=odds, fair=0.5, p=0.58, p_vote=0.58,
                edge=0.08, edge_vote=0.08, floor_ok=True, strong=True, supported=True,
                sop_ok=True, team_gate_ok=True, direction_ok=True,
                groups=[{"group": "SeasonTable", "members": ["Season"], "vote": "green"},
                        {"group": "Recent5", "members": ["Recent5"], "vote": "green"}],
                green_groups=["SeasonTable", "Recent5"], opposing_groups=[],
                applicable_groups=["SeasonTable", "Recent5"],
                group_n={"SeasonTable": 20, "Recent5": 20}, vg=2, va=2, vo=0,
                book_as=dict(market_name=name, specifier=spec, selection_desc=sel, odds=odds),
                order=0)


def _rec(eid, kickoff, extra=False):
    cands = [_cand()]
    if extra:
        cands.append(_cand(mid="btts_yes", name="GG/NG", spec="", sel="Yes", odds=2.2))
    for i, c in enumerate(cands):
        c["order"] = i
    return dict(eventId=eid, priority=1, dq={"score": 0.9},
                ev=dict(kickoff_utc=kickoff, league="L"), cands=cands)


def test_verifier_cap_and_priority_match_the_engine():
    P = _P()
    records = [_rec("e1", "2026-10-19T11:00:00Z", extra=True),
               _rec("e2", "2026-10-19T11:30:00Z")]
    slips, _meta = S7.build_seven(records, P)
    assert {leg["eventId"] for leg in slips["TOP39"]} == {"e1", "e2"}
    assert {leg["eventId"] for leg in slips["MORNING_KO"]} == {"e1", "e2"}
    # D1: GOALS_ONLY and BTTS_GG are exempt, so the cap cannot starve them.
    assert {leg["eventId"] for leg in slips["BTTS_GG"]} == {"e1"}   # e2 has no BTTS candidate
    used: dict = {}
    for kind, legs in slips.items():
        if SSel.is_cap_exempt(P, kind):
            continue
        for leg in legs:
            used[leg["eventId"]] = used.get(leg["eventId"], 0) + 1
    assert max(used.values()) <= 3


def test_verifier_shadow_mode_still_enforces_the_cap():
    """Owner decision 2026-10-19: the cap is live in shadow mode too."""
    P = _P()
    P["selection"]["mode"] = "shadow"
    slips, _meta = S7.build_seven([_rec("e1", "2026-10-19T11:00:00Z", extra=True)], P)
    # e1 is in TOP39 + MORNING_KO; BTTS_GG is exempt, so it still takes e1.
    assert {leg["eventId"] for leg in slips["TOP39"]} == {"e1"}
    assert [leg["eventId"] for leg in slips["MORNING_KO"]] == ["e1"]
    assert [leg["eventId"] for leg in slips["BTTS_GG"]] == ["e1"]
