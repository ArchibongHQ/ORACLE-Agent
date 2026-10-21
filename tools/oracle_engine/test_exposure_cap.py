"""§23.14 (2026-10-19.3, close-out WP-1): the fixture exposure cap + D1/D2.

Owner decision 2026-10-16: a fixture may appear in at most 3 booked slips,
filled in priority order. Owner decision 2026-10-19 (D1/D2): GOALS_ONLY,
BTTS_GG and CORNERS_OVER are EXEMPT from that cap (never counted, never
refused), and the fill order puts the three market slips before the themed
and kickoff slips. A slip that runs short is reported, never padded.
"""
from __future__ import annotations

from tools.oracle_engine import directive_slips as DS
from tools.oracle_engine import selection_score as SS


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


def _count_non_exempt(slips):
    used: dict[str, int] = {}
    for kind, legs in slips.items():
        if SS.is_cap_exempt(kind):
            continue
        for leg in legs:
            used[leg["eventId"]] = used.get(leg["eventId"], 0) + 1
    return used


def test_no_fixture_is_booked_in_more_than_three_non_exempt_slips():
    records = [_rec("e1", "2026-10-19T11:00:00Z", extra=True),
               _rec("e2", "2026-10-19T11:30:00Z"),
               _rec("e3", "2026-10-19T18:00:00Z"),
               _rec("e4", "2026-10-19T19:00:00Z")]
    slips = DS.build_seven(records, "2026-10-19")
    used = _count_non_exempt(slips)
    assert used and max(used.values()) <= 3, used
    assert all(len(slips[k]) > 0 for k in ("TOP39", "GOALS_ONLY", "MORNING_KO", "EVENING_KO"))


def test_exempt_slips_are_never_counted_or_refused():
    records = [_rec("e1", "2026-10-19T11:00:00Z", extra=True)]
    usage = {"e1": 3}
    # D1: a fixture already in 3 non-exempt slips is still eligible for each
    # exempt slip, and an exempt slip does not advance the counter.
    for kind in ("GOALS_ONLY", "BTTS_GG"):
        assert len(DS.build_slip(kind, records, "2026-10-19", usage=usage, cap=3)) == 1
    assert usage == {"e1": 3}
    # A non-exempt slip is refused and the counter is unchanged.
    assert DS.build_slip("TOP39", records, "2026-10-19", usage=usage, cap=3) == []
    assert usage == {"e1": 3}


def test_exempt_slips_take_every_qualifying_fixture():
    records = [_rec("e1", "2026-10-19T11:00:00Z", extra=True),
               _rec("e2", "2026-10-19T11:30:00Z", extra=True)]
    slips = DS.build_seven(records, "2026-10-19")
    # The 3-slip cap must not shrink a market slip (the 10-15 replay cut
    # GOALS_ONLY 28->9 and BTTS_GG 5->3 before D1).
    assert {leg["eventId"] for leg in slips["GOALS_ONLY"]} == {"e1", "e2"}
    assert {leg["eventId"] for leg in slips["BTTS_GG"]} == {"e1", "e2"}
    assert SS.is_cap_exempt("GOALS_ONLY") and SS.is_cap_exempt("BTTS_GG")
    assert not SS.is_cap_exempt("TOP39")


def test_fill_order_is_the_owner_order():
    # [2026-10-21 owner ruling] XG_BACKED ("xG backed", display-only) joins the
    # order after the three market slips: it is cap_exempt, so it can never
    # starve a booked slip of a fixture, and it must fill before the themed
    # slips that are waiting on market promotion.
    assert SS.fill_priority() == ["ELITE_BANKERS", "TOP39", "GOALS_ONLY", "BTTS_GG", "CORNERS_OVER",
                                  "XG_BACKED", "HALVES", "DEFENCE", "RESULTS", "SPECIALS",
                                  "MORNING_KO", "EVENING_KO"]


def test_a_short_slip_is_not_padded():
    records = [_rec("e1", "2026-10-19T11:00:00Z", extra=True)]
    slips = DS.build_seven(records, "2026-10-19")
    assert len(slips["TOP39"]) == 1
    assert len(slips["MORNING_KO"]) == 1     # second non-exempt slot
    assert len(slips["GOALS_ONLY"]) == 1     # D1: exempt, still booked
    assert len(slips["BTTS_GG"]) == 1        # D1: exempt, still booked
    assert len(slips["EVENING_KO"]) == 0


def test_build_slip_honours_an_explicit_usage_map():
    records = [_rec("e1", "2026-10-19T11:00:00Z")]
    usage = {"e1": 3}
    assert DS.build_slip("TOP39", records, "2026-10-19", usage=usage, cap=3) == []
    usage = {"e1": 2}
    assert len(DS.build_slip("TOP39", records, "2026-10-19", usage=usage, cap=3)) == 1
    assert usage == {"e1": 3}


def test_audit_counts_slips_not_legs_and_ignores_exempt_slips():
    # SPECIALS may hold 2 legs of one fixture: e1 sits in 3 non-exempt slips -> no violation.
    from tools.oracle_engine.directive_audit import fixture_cap_audit
    slips = {"TOP39": [{"eventId": "e1"}], "HALVES": [{"eventId": "e1"}],
             "SPECIALS": [{"eventId": "e1"}, {"eventId": "e1"}, {"eventId": "e2"}],
             "GOALS_ONLY": [{"eventId": "e1"}], "BTTS_GG": [{"eventId": "e1"}],
             "CORNERS_OVER": [{"eventId": "e1"}]}
    out = fixture_cap_audit(slips, 3)
    assert out == dict(cap=3, max=3, violations=[])
    slips["RESULTS"] = [{"eventId": "e1"}]
    out = fixture_cap_audit(slips, 3)
    assert out["max"] == 4 and out["violations"] == [dict(eventId="e1", slips=4)]


def test_themed_slips_book_by_default_after_the_20261021_ruling():
    """[2026-10-21 owner ruling - EVERY category books] HALVES / DEFENCE /
    RESULTS / SPECIALS are no longer display-only: the owner asked for every slip
    category that produced legs to be booked. The D3 flag survives as an
    emergency brake, so this asserts the CONTRACT's current choice rather than a
    hard-coded true: set a kind's `booked` to false by hand and it stops booking.

    The only kind that never books is the display-only one.
    """
    assert SS.booked_by_default("TOP39") is True
    for kind in ("HALVES", "DEFENCE", "RESULTS", "SPECIALS"):
        assert SS.booked_by_default(kind) is True
    # the one kind that never issues a code is the contract's display-only kind
    assert "XG_BACKED" in ((SS._SLIPS.get("display_only") or {}).get("kinds") or [])
