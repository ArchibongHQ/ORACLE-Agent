"""XG_BACKED ("xG backed") — the 2026-10-21 owner-requested display slip.

Plain English: the owner asked for one more slip on the HTML board, made up of
ONLY fixtures that actually have xG data. Three properties are pinned here:
  1. membership reads the fixture's own real-xG family (`families["xG(real)"]`
     `.applicable`), so a fixture without a genuine both-sides xG pair can never
     appear — no second opinion, no re-reading the sidecar;
  2. the slip is drawn/described on the board but NEVER booked (the card keeps
     exactly four booking codes), while staying exempt from the fixture
     exposure cap so it is never silently emptied by other slips;
  3. one leg per fixture, capped at 39, never padded — the house rules for
     every slip.
"""
from __future__ import annotations

from tools.oracle_engine import directive_slips as DS
from tools.oracle_engine import selection_score as SS
from tools.oracle_engine import source_families as SF
from tools.oracle_engine.directive import METHOD_PARAMS as P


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


def _rec(eid, families):
    return dict(eventId=eid, home=f"H{eid}", away=f"A{eid}", league="L",
                kickoff_utc="2026-10-21T18:00:00Z", labels={}, dq={"score": 0.9},
                status="PICK", candidates=[_cand()], pick=None, families=families)


def _fam(applicable: bool) -> dict:
    return {SF.XG: dict(applicable=applicable, lh=1.3, la=1.1, w=0.3, n=10,
                        reason_if_not=None)}


def test_only_fixtures_with_the_real_xg_family_qualify():
    backed = _rec("e1", _fam(True))
    naked = _rec("e2", _fam(False))
    assert DS.xg_backed(backed) is True
    assert DS.xg_backed(naked) is False
    legs = DS.build_slip("XG_BACKED", [backed, naked])
    assert [leg["eventId"] for leg in legs] == ["e1"]


def test_fixture_without_the_family_key_at_all_is_excluded():
    """No family row = the fixture was never analysed with xG (e.g. data gap)."""
    rec = _rec("e3", {})
    assert DS.xg_backed(rec) is False
    assert DS.build_slip("XG_BACKED", [rec]) == []


def test_record_flag_counts_every_acquisition_tier():
    """`xg_present` (from the raw event) wins over the real-xG-only family.

    A gismo-proxy / Google-AI pair is still xG data ON the fixture, which is what
    the owner asked the slip to show; `fam_xg` deliberately ignores those tiers.
    """
    rec = _rec("e6", _fam(False))
    assert DS.xg_backed(rec) is False          # family fallback: real xG only
    rec["xg_present"] = True
    assert DS.xg_backed(rec) is True
    assert [leg["eventId"] for leg in DS.build_slip("XG_BACKED", [rec])] == ["e6"]


def test_xg_pair_present_needs_both_sides_numeric():
    half = {"xg": {"home": {"xgf": 1.4, "xga": 1.1, "src": "understat"}}}
    full = {"xg": {"home": {"xgf": 1.4, "xga": 1.1, "src": "gismo-proxy"},
                   "away": {"xgf": 1.2, "xga": 1.3, "src": "gismo-proxy"}}}
    blank = {"xg": {"home": {"xgf": None, "xga": 1.1}, "away": {"xgf": 1.2, "xga": 1.3}}}
    assert SF.xg_pair_present(full) is True
    assert SF.xg_pair_present(half) is False
    assert SF.xg_pair_present(blank) is False
    assert SF.xg_pair_present({}) is False


def test_xg_backed_is_display_only_and_cap_exempt():
    assert "XG_BACKED" in P["slips"]["kinds"]
    assert P["slips"]["booked"]["XG_BACKED"] is False
    assert P["slips"]["max_legs"]["XG_BACKED"] == 39
    assert "XG_BACKED" in P["slips"]["cap_exempt"]
    assert SS.is_cap_exempt("XG_BACKED") is True
    assert SS.booked_by_default("XG_BACKED") is False


def test_one_leg_per_fixture_and_never_padded():
    rec = _rec("e4", _fam(True))
    rec["candidates"] = [_cand(), _cand(mid="btts_yes", name="GG/NG", spec="", sel="Yes", odds=2.2)]
    legs = DS.build_slip("XG_BACKED", [rec])
    assert len(legs) == 1


def test_slip_is_built_and_labelled_by_the_seven_builder():
    rec = _rec("e5", _fam(True))
    out = DS.build_seven([rec], "2026-10-21")
    assert "XG_BACKED" in out
    assert len(out["XG_BACKED"]) == 1
    meta = DS.slips_meta(out)["XG_BACKED"]
    assert meta["label"] == "xG backed"
    assert meta["booked"] is False
    assert meta["cap_exempt"] is True
    assert meta["n_legs"] == 1


def test_description_states_the_xg_rule():
    text = DS.DESCRIPTIONS["XG_BACKED"]
    assert "xG pair" in text
    assert "any tier" in text
    assert "never padded" in text
    assert "not booked" in text
