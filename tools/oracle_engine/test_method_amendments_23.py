"""[2026-10-15.1] METHOD_VERSION 2026-10-15.1 - allowed markets, seven slips, no price gates.

Plan sections: 2 (universe), 6 (SOP screens, direction rule, corners NB), 7
(eligibility, ranking key R, seven slips). Hand-built fixtures wherever
possible (small dict events / candidates); ONE module-scoped run of the whole
method over the frozen 2026-10-09 sidecar proves the slip-level invariants end
to end (exactly seven keys, Top39 == board, every leg eligible, windows...).

Plain English: this file is the contract for the new method - "only the 17
allowed market families are scored, no odds window, one pick-time floor, every
market has its own checklist, seven capped never-padded slips".
"""
from __future__ import annotations

import gzip
import json
import math
from datetime import datetime, timezone
from pathlib import Path

import pytest

from . import corners_slip as CS
from . import directive_select as D
from . import directive_slips as DS
from . import market_scorer as MS
from . import market_sop as SOP
from . import source_families as SF
from .directive import METHOD_PARAMS as P, METHOD_VERSION

ROOT = Path(__file__).resolve().parents[2]
FIX = ROOT / "docs" / "evidence" / "directive" / "2026-10-09"
EARLY = datetime(2026, 10, 9, 8, 0, tzinfo=timezone.utc)
DATE = "2026-10-09"

AM = P["allowed_markets"]
ALLOWED_IDS = list(AM["ids"])
ALLOWED_PREFIXES = tuple(AM.get("prefixes") or ())
CORNER_PREFIXES = tuple(AM["corner_prefixes"])
GOAL_IDS = set(AM["goal_ids"])
SEVEN = ["ELITE_BANKERS", "TOP39", "BTTS_GG", "GOALS_ONLY", "CORNERS_OVER", "MORNING_KO", "EVENING_KO",
         "HALVES", "DEFENCE", "RESULTS", "SPECIALS", "XG_BACKED"]
#: the thirteen slips deleted by plan 1C + the reference five (reference profile only)
OLD_KEYS = {"ELITE", "GOALS_RICH", "OVER15", "AH", "INSURANCE", "MORNING", "EVENING", "LONGSHOTS", "RANDOM",
            "GOALS_FAV", "DC12", "CORNERS", "BHU15_NO", "BANKERS", "GOALS", "GOALRICH", "ACCA39", "FULL"}


def _is_allowed_id(mid: str) -> bool:
    if not mid:
        return False
    if mid in set(ALLOWED_IDS) or mid.startswith(CORNER_PREFIXES):
        return True
    return any(mid.startswith(p) for p in ALLOWED_PREFIXES if p)


# ═════════════════════════════════════════════════════════════════════════════
# builders
# ═════════════════════════════════════════════════════════════════════════════
def _mk(name, spec, *pairs):
    """One feed market: ``_mk("Over/Under", "total=2.5", ("Over 2.5", 1.9), ("Under 2.5", 1.9))``."""
    return dict(name=name, specifier=spec,
                outcomes=[dict(desc=d, odds=str(o)) for d, o in pairs])


def _ou(line, over, under):
    ls = f"{line:g}"
    return _mk("Over/Under", f"total={ls}", (f"Over {ls}", over), (f"Under {ls}", under))


def _x12(h, d, a):
    return _mk("1X2", "", ("Home", h), ("Draw", d), ("Away", a))


_CATSIDE = {
    "ou_o15": ("Over/Under", "Over 1.5"), "ou_o2": ("Over/Under", "Over 2"), "ou_o25": ("Over/Under", "Over 2.5"),
    "ou_o3": ("Over/Under", "Over 3"), "ou_u35": ("Over/Under", "Under 3.5"), "ou_u45": ("Over/Under", "Under 4.5"),
    "tth_o05": ("Home O/U", "Over 0.5"), "tta_o05": ("Away O/U", "Over 0.5"),
    "tth_o15": ("Home O/U", "Over 1.5"), "tta_o15": ("Away O/U", "Over 1.5"),
    "orh25": ("Home Team Or Over", "Home or Over 2.5"), "ora25": ("Away Team Or Over", "Away or Over 2.5"),
    "bhu15_no": ("Both Halves Under 1.5", "No"), "btts_yes": ("GG/NG", "Yes"),
    "cor_t_o85": ("Corners - Over/Under", "Over 8.5"), "cor_h_o35": ("Home Team Total Corners", "Over 3.5"),
}


def _cand(mid="ou_o25", *, odds=1.80, fair=0.62, p_vote=0.72, groups=None, **extra):
    """A hand-built scored candidate carrying every field ``is_eligible`` /
    ``rank_R`` / the slip builder read. Default = STRONG (3 green groups, 0
    opposing), g = 0.10, p_vote 0.72."""
    groups = dict(groups if groups is not None else
                  {"SeasonTable": "green", "Recent5": "green", "H2H": "green"})
    green = [k for k, v in groups.items() if v == "green"]
    opp = [k for k, v in groups.items() if v == "opposing"]
    g = p_vote - fair
    cat, side = _CATSIDE.get(mid, ("Over/Under", "Over 2.5"))
    c = dict(market_id=mid, cat=cat, side=side, type_key=f"T-{mid}", cap_type=f"{cat}|{mid}", odds=odds,
             fair=fair, p=p_vote, p_vote=p_vote, edge=g, edge_vote=g, gate_on="p_vote", groups=groups,
             green_groups=green, opposing_groups=opp, group_share=len(green) / len(groups),
             restricted=False, selectable=True, floor_ok=True, sop_ok=True, direction_ok=True, team_gate_ok=True,
             book_as=dict(market_name=cat, specifier="", selection_desc=side, odds=odds))
    if mid.startswith(CORNER_PREFIXES):
        c.update(game_state_ok=True, cls="C")
        c.pop("team_gate_ok")
    c.update(extra)
    return c


def _rec(eid, cands, *, ko="2026-10-15T18:00:00Z", thin=False, cup=False, league="Test League", dq=None):
    return dict(eventId=eid, kickoff_utc=ko, league=league, home=f"{eid} H", away=f"{eid} A",
                labels=dict(thin=thin, cup=cup, senior=not thin, goal_rich=False), dq=dq, candidates=list(cands))


def _leg_ids(legs):
    return [x["eventId"] for x in legs]


# ═════════════════════════════════════════════════════════════════════════════
# 0. contract + version
# ═════════════════════════════════════════════════════════════════════════════
def test_version_and_live_switch():
    assert METHOD_VERSION == P["METHOD_VERSION"] == "2026-10-19.3"
    assert P["seven"] is True
    assert P["reference_profile"]["seven"] is False
    assert D._profile_cfg("normative")["seven"] is True
    assert D._profile_cfg("reference")["seven"] is False


def test_contract_seven_block_and_retired_keys_gone():
    assert list(P["slips"]["kinds"]) == SEVEN
    assert "slips7" not in P
    assert set(P["slips"]["max_legs"]) == set(SEVEN)
    assert P["slips"]["max_legs"]["ELITE_BANKERS"] == 15
    assert all(P["slips"]["max_legs"][k] == 39 for k in SEVEN[1:7])
    assert {k: P["slips"]["max_legs"][k] for k in SEVEN[7:]} == {
        "HALVES": 15, "DEFENCE": 15, "RESULTS": 12, "SPECIALS": 15, "XG_BACKED": 39}
    assert P["slips"]["goals"]["exclude_cup"] is True            # B5: cup off goal slips
    assert P["slips"]["btts_gg"]["exclude_cup"] is False
    for k in ("odds_min", "odds_max", "odds_min_goalrich_over", "goalrich_low_floor", "banker_odds_min",
              "banker_odds_max", "banker_p_min"):
        assert k not in P["gates"], k
    assert "odds_min" not in P["booking"] and "reprice_min_ratio" not in P["booking"]
    for k in ("restricted", "ah_ladder", "dc12", "rank19", "evidence_groups_extra"):
        assert k not in P, k
    assert "line" not in P["corners"] and "odds_min" not in P["corners"]["slip"]


def test_allowed_markets_are_the_activated_universe():
    assert len(ALLOWED_IDS) == 81
    assert {"ou_o15", "ou_o2", "ou_o25", "ou_o3", "ou_u35", "ou_u45", "tth_o05", "tta_o05",
            "tth_o15", "tta_o15", "orh25", "ora25", "bhu15_no", "btts_yes"} <= set(ALLOWED_IDS)
    assert {"dc_12", "x12_h", "x12_a", "dnb_h", "ou_u2", "ou_u3", "tth_u05",
            "orh25_no", "hsh_1h", "cs_1h_h"} <= set(ALLOWED_IDS)
    assert {"ah_h_", "ah_a_", "cards_ou_", "points_ou_", "cor_1h_hcp"} <= set(ALLOWED_PREFIXES)
    assert CORNER_PREFIXES == ("cor_t_o", "cor_h_o", "cor_a_o")
    assert AM["pick_odds_floor_exclusive"] == {"ou_o15": 1.25, "tth_o05": 1.25, "tta_o05": 1.25}
    assert "btts_yes" in ALLOWED_IDS and "btts_yes" not in GOAL_IDS
    assert set(AM["total_over_ids"]) == {"ou_o15", "ou_o2", "ou_o25", "ou_o3"}
    assert set(AM["total_under_ids"]) == {"ou_u35", "ou_u45"}
    cs = P["corners"]["slip"]
    assert cs["total_lines"] == [5.5, 6.5, 7.5, 8.5, 9.5, 10.5, 11.5, 12.5]
    assert cs["team_lines"] == [1.5, 2.5, 3.5, 4.5, 5.5, 6.5]


def test_reference_profile_keeps_its_odds_window_and_old_blocks():
    ref = P["reference_profile"]
    assert (ref["odds_min"], ref["odds_max"]) == (1.25, 3.2)
    assert ref["type_cap"] == 12 and ref["corners_line"] == 7.5
    for k in ("bankers", "restricted", "ah_ladder", "long_shots", "slips"):
        assert k in ref, k
    assert "ACCA39" not in P["slips"].get("kinds", [])


# ═════════════════════════════════════════════════════════════════════════════
# 1. universe: allowed ids only (+ btts_yes + corner lines), no AH / restricted live
# ═════════════════════════════════════════════════════════════════════════════
def test_live_universe_is_allowed_ids_plus_ah_in_canonical_order():
    rows = MS.universe({"odds": {"ahLadder": {"1": {"home": "2.0", "away": "1.8"}}, "allMarkets": []}},
                       reference=False)
    ids = [r["id"] for r in rows]
    live = [r for r in rows if MS.market_is_live(r["id"])]
    shadow = [r for r in rows if MS.market_track(r["id"]) == "shadow"]
    assert set(r["id"] for r in live) == set(ALLOWED_IDS) | {"ah_h_1", "ah_a_1"}
    assert len(live) == len(ALLOWED_IDS) + 2 and not shadow
    assert all(not r["restricted"] for r in rows if MS.market_is_live(r["id"]))
    assert any(r["cat"] == "Asian Handicap" for r in rows)
    assert any(i.startswith("ah_") for i in ids) and not any(i.startswith("cor75") for i in ids)
    # canonical order = the engine's row order (the last tie-break): fixed and deterministic
    assert [r["id"] for r in live][:4] == ["ou_o15", "ou_o2", "ou_o25", "ou_o3"]
    plain = [r["id"] for r in MS.universe({"odds": {"allMarkets": []}}, reference=False)]
    assert [i for i in ids if not i.startswith("ah_")] == plain


def test_reference_universe_unchanged_and_still_full():
    ev = {"odds": {"ahLadder": {"1": {"home": "2.0", "away": "1.8"}, "-1": {"home": "1.8", "away": "2.0"}},
                   "allMarkets": []}}
    ids = {r["id"] for r in MS.universe(ev, reference=True)}
    assert {"dnb_h", "x12_h", "dc_12", "weh_h"} <= ids       # banned-today rows still in the frozen replay
    assert any(i.startswith("ah_") for i in ids)
    assert "btts_yes" not in ids


def _corner_ev(markets, rc=(6.0, 5.0), rca=(5.0, 6.0), cavg=(6.0, 5.0)):
    st = dict(recentCorners=dict(home=rc[0], away=rc[1]), recentCornersAgainst=dict(home=rca[0], away=rca[1]),
              recentGoals=dict(home=dict(n=5), away=dict(n=5)),
              possessionValue=dict(home=dict(corners_avg=cavg[0]), away=dict(corners_avg=cavg[1])),
              standings=dict(home=dict(played=8), away=dict(played=8)))
    return dict(eventId="sr:match:c", home="Fav FC", away="Dog FC", stats=st,
                kickoff_utc="2026-10-15T18:00:00Z", odds=dict(allMarkets=list(markets)))


def test_corner_candidates_cover_every_configured_line_and_need_both_prices():
    cs = P["corners"]["slip"]
    mk = []
    for L in cs["total_lines"]:
        mk.append(_mk("Corners - Over/Under", f"total={L:g}", (f"Over {L:g}", 1.9), (f"Under {L:g}", 1.9)))
    for L in cs["team_lines"]:
        mk.append(_mk("Home Team Total Corners", f"total={L:g}", (f"Over {L:g}", 1.9), (f"Under {L:g}", 1.9)))
        mk.append(_mk("Away Team Total Corners", f"total={L:g}", (f"Over {L:g}", 1.9), (f"Under {L:g}", 1.9)))
    # a line with only the Over priced is NOT a candidate
    mk.append(_mk("Corners - Over/Under", "total=13.5", ("Over 13.5", 2.0)))
    blk = CS.score_corners(_corner_ev(mk), "shin", None, None)
    ids = [c["market_id"] for c in blk["candidates"]]
    want_t = [f"cor_t_o{L:g}".replace(".", "") for L in cs["total_lines"]]
    want_h = [f"cor_h_o{L:g}".replace(".", "") for L in cs["team_lines"]]
    want_a = [f"cor_a_o{L:g}".replace(".", "") for L in cs["team_lines"]]
    assert ids == want_t + want_h + want_a                    # §20.4 canonical order
    assert "cor_t_o65" in ids and "cor_t_o125" in ids and "cor_h_o15" in ids and "cor_a_o65" in ids
    assert all(i.startswith(CORNER_PREFIXES) for i in ids)
    assert all(c["side"].startswith("Over ") for c in blk["candidates"])   # corner Unders never priced


def test_corner_ids_map_to_contract_types_that_exist():
    types = {m["type"] for m in json.loads((ROOT / "contract" / "market_types.json").read_text("utf-8"))["marketTypes"]}
    for mid, want in (("cor_t_o55", "corners_over_5_5"), ("cor_t_o125", "corners_over_12_5"),
                      ("cor_h_o15", "corners_home_over_1_5"), ("cor_a_o65", "corners_away_over_6_5"),
                      ("cor_t_o85", "corners_over_8_5")):
        got = D.contract_market_type(dict(market_id=mid, book_as={}))
        assert got == want and got in types, (mid, got)
    assert D.contract_market_type(dict(market_id="btts_yes", book_as={})) == "btts_yes" == "btts_yes"
    assert "btts_yes" in types


# ═════════════════════════════════════════════════════════════════════════════
# 2. no odds window; pick-time floor on the book_as (Goal Bounds twin) price
# ═════════════════════════════════════════════════════════════════════════════
def _fams_grids():
    fams = {SF.SEASON: dict(lh=1.6, la=1.2, w=0.5, rates={}), SF.RECENT: dict(lh=1.4, la=1.1, w=0.7)}
    grids = {k: MS.family_grids(v["lh"], v["la"], -0.1, 0.45) for k, v in fams.items()}
    return fams, grids


def _score(markets, *, reference=False):
    ev = {"eventId": "sr:match:s", "home": "Alpha FC", "away": "Beta United", "stats": {},
          "odds": {"allMarkets": list(markets)}}
    fams, grids = _fams_grids()
    return {c["market_id"]: c for c in MS.score_fixture(ev, fams, grids, reference=reference)}


def test_no_odds_window_live_extremes_are_scored_reference_drops_them():
    mk = [_ou(2.5, 4.50, 1.18),            # a 4.50 Over, far above the old 3.20 ceiling
          _ou(1.5, 1.04, 11.0),            # a 1.04 Over, far below the old 1.25 floor
          _ou(2, 1.95, 1.85)]              # in-window control
    live = _score(mk)
    assert {"ou_o25", "ou_o15", "ou_o2"} <= set(live)
    assert live["ou_o25"]["odds"] == 4.50 and live["ou_o15"]["odds"] == 1.04
    assert live["ou_o2"]["fair_method"] == "two_way"          # Asian Over 2: two-way (no-push) fair
    ref = _score(mk, reference=True)
    assert "ou_o25" not in ref and "ou_o15" not in ref and "ou_o2" in ref     # frozen 1.25-3.20 window


def test_odds_at_or_below_one_are_not_scored_live():
    live = _score([_ou(2.5, 1.0, 9.0)])
    assert "ou_o25" not in live


def test_every_live_candidate_carries_the_new_fields():
    c = _score([_ou(2.5, 1.9, 1.9)])["ou_o25"]
    for k in ("floor_ok", "sop_ok", "sop_reasons", "sop_detail"):
        assert k in c, k
    assert c["floor_ok"] is True and c["sop_ok"] is True      # no stats -> SOP is na -> pass-through


def _o15_markets(primary, gb=None):
    mk = [_ou(1.5, primary, 4.0)]
    if gb is not None:
        mk.append(_mk("Goal Bounds", "", ("2-5+", gb), ("0-1", 4.0)))
    return mk


def test_pick_floor_ou_o15_strictly_above_125_on_primary_price():
    assert _score(_o15_markets(1.25))["ou_o15"]["floor_ok"] is False      # exactly 1.25 = ineligible
    assert _score(_o15_markets(1.26))["ou_o15"]["floor_ok"] is True
    assert _score(_o15_markets(1.10))["ou_o15"]["floor_ok"] is False


def test_pick_floor_is_judged_on_the_goal_bounds_twin_price_the_book_as():
    # twin pays more -> the twin is booked, so ITS price is the one tested
    hi = _score(_o15_markets(1.20, gb=1.26))["ou_o15"]
    assert hi["book_as"]["market_name"] == "Goal Bounds" and hi["book_as"]["odds"] == 1.26
    assert hi["floor_ok"] is True                              # primary 1.20 alone would fail
    lo = _score(_o15_markets(1.20, gb=1.25))["ou_o15"]
    assert lo["book_as"]["odds"] == 1.25 and lo["floor_ok"] is False
    # twin pays less -> primary stays the book_as and decides
    keep = _score(_o15_markets(1.30, gb=1.20))["ou_o15"]
    assert keep["book_as"]["market_name"] == "Over/Under" and keep["floor_ok"] is True


def test_pick_floor_team_over05_and_unfloored_markets():
    mk = [_mk("Home O/U", "total=0.5", ("Over 0.5", 1.25), ("Under 0.5", 4.2)),
          _mk("Away O/U", "total=0.5", ("Over 0.5", 1.26), ("Under 0.5", 4.2)),
          _ou(2.5, 1.10, 6.0)]
    out = _score(mk)
    assert out["tth_o05"]["floor_ok"] is False and out["tta_o05"]["floor_ok"] is True
    assert out["ou_o25"]["floor_ok"] is True                   # no floor anywhere else
    gb = _score([_mk("Home O/U", "total=0.5", ("Over 0.5", 1.20), ("Under 0.5", 4.2)),
                 _mk("Goal Bounds - Home", "", ("1-3+", 1.27), ("0", 4.0))])["tth_o05"]
    assert gb["book_as"]["market_name"] == "Goal Bounds - Home" and gb["floor_ok"] is True


def test_floor_ok_false_makes_the_leg_ineligible_floor_true_eligible():
    assert D.is_eligible(_cand("ou_o15", odds=1.26, floor_ok=True), _rec("e", []))
    assert not D.is_eligible(_cand("ou_o15", odds=1.25, floor_ok=False), _rec("e", []))
    assert "PICK_FLOOR(<=1.25)" in D.why_rejected(_cand("ou_o15", floor_ok=False), banker=False)


def test_eligibility_has_no_odds_window_either_way():
    rec = _rec("e", [])
    assert D.is_eligible(_cand("ou_o25", odds=4.50), rec)
    assert D.is_eligible(_cand("ou_o25", odds=1.04), rec)
    assert not D.is_eligible(_cand("ou_o25", odds=1.0), rec)               # odds must exceed 1.0


# ═════════════════════════════════════════════════════════════════════════════
# 3. is_eligible (one definition, plan 7.1) and the R key (plan 7.3)
# ═════════════════════════════════════════════════════════════════════════════
def test_is_eligible_baseline_and_each_blocker():
    rec = _rec("e", [])
    assert D.is_eligible(_cand(), rec)
    # Owner activation 2026-10-21: DNB, Over 3.5 and AH are live/eligible.
    assert D.is_eligible(_cand("dnb_h"), rec)
    assert D.is_eligible(_cand("ou_o35"), rec)
    blockers = {
        # [2026-10-21] cards_1x2 / offsides_1x2 went live, so the two old
        # "not allowed" / "unbuilt count 1x2" blockers are gone; an id the contract
        # does not carry and a price at 1.0 or below still block.
        "id not allowed": _cand("nonsense_1"),
        "odds <= 1.0": _cand(odds=1.0),
        "restricted": _cand(restricted=True),
        "not selectable": _cand(selectable=False),
        "edge < 0.03": _cand(p_vote=0.64, fair=0.62),
        "veto gap > 0.15": _cand(p_vote=0.80, fair=0.62),
        "p_vote < 0.50": _cand(p_vote=0.49, fair=0.40),
        "opposing group": _cand(groups={"SeasonTable": "green", "Recent5": "green", "H2H": "opposing"}),
        "only one green of three": _cand(groups={"SeasonTable": "green", "Recent5": "neutral", "H2H": "neutral"}),
        "sop failed": _cand(sop_ok=False, sop_reasons=["EMPIRICAL"]),
        "team gate failed": _cand(team_gate_ok=False),
        "direction": _cand(direction_ok=False),
        "analyst veto": _cand(analyst={"action": "VETO", "reason": "x"}),
        "floor": _cand("ou_o15", floor_ok=False),
    }
    for why, c in blockers.items():
        assert not D.is_eligible(c, rec), why
    # KEEP / DOWNGRADE never block eligibility (DOWNGRADE is an Elite-only exclusion, B13)
    assert D.is_eligible(_cand(analyst={"action": "KEEP"}), rec)
    assert D.is_eligible(_cand(analyst={"action": "DOWNGRADE"}), rec)


def test_corner_eligibility_uses_game_state_and_selectable_not_the_goal_screens():
    rec = _rec("e", [])
    assert D.is_eligible(_cand("cor_t_o85"), rec)
    assert not D.is_eligible(_cand("cor_h_o35", game_state_ok=False), rec)
    assert not D.is_eligible(_cand("cor_t_o85", selectable=False), rec)
    # SOP / team-gate flags are goal-only: a stray failed flag on a corner leg is not read
    assert D.is_eligible(_cand("cor_t_o85", sop_ok=False), rec)


def test_R_bigger_edge_beats_lower_odds():
    rec = _rec("e", [])
    short_price = _cand("ou_o15", odds=1.30, fair=0.66, p_vote=0.70)        # g = 0.04, short odds
    long_price = _cand("ou_o25", odds=2.10, fair=0.55, p_vote=0.64)         # g = 0.09, long odds
    assert D.rank_R(rec, long_price, 1) < D.rank_R(rec, short_price, 0)
    # odds appear in no live key: identical flags/edge/p -> identical key except the canonical index
    a, b = _cand("ou_o25", odds=1.40), _cand("ou_o3", odds=3.00)
    assert D.rank_R(rec, a, 3)[:-1] == D.rank_R(rec, b, 3)[:-1]
    # the pick of a fixture follows R, not odds
    cfg = D._profile_cfg("normative")
    ch = D.choose([short_price, long_price], cfg, rec["labels"], rec)
    assert ch["pick"] is long_price and ch["tier"] == "STRONG"


def test_R_order_flags_then_share_then_edge_then_p_then_canonical_index():
    rec = _rec("e", [])
    four = {"SeasonTable": "green", "Recent5": "green", "H2H": "green", "xG": "green"}
    three = {"SeasonTable": "green", "Recent5": "green", "H2H": "green"}
    more_flags = _cand("ou_o3", groups=four, p_vote=0.66, fair=0.62)        # g .04, 4 green
    bigger_edge = _cand("ou_o25", groups=three, p_vote=0.76, fair=0.62)     # g .14, 3 green
    assert D.rank_R(rec, more_flags, 1) < D.rank_R(rec, bigger_edge, 0)     # |green| leads
    p_hi = _cand("ou_o25", p_vote=0.74, fair=0.62)
    p_lo = _cand("ou_o3", p_vote=0.74, fair=0.62)
    p_lo["p_vote"] = 0.73                                                   # same g, lower p_vote
    assert D.rank_R(rec, p_hi, 5) < D.rank_R(rec, p_lo, 4)
    tie_a, tie_b = _cand("ou_o25"), _cand("ou_o3")
    assert D.rank_R(rec, tie_a, 0) < D.rank_R(rec, tie_b, 1)                # canonical index last


def test_R_strong_precedes_supported_even_against_a_bigger_edge():
    rec = _rec("e", [])
    strong = _cand("ou_o25", p_vote=0.67, fair=0.62)                        # STRONG, g .05
    # family-level SUPPORTED: 2 of 2 applicable families green, no groups key (3 would be STRONG)
    sup = _cand("ou_o3", p_vote=0.76, fair=0.62)
    for k in ("groups", "green_groups", "opposing_groups", "group_share"):
        sup.pop(k)
    sup.update(green=["Season", "Recent5"], applicable=["Season", "Recent5"], opposing=[], share=1.0)
    assert D.is_strong(strong) and not D.is_strong(sup) and D.is_supported(sup)
    assert D.is_eligible(sup, rec)
    assert D.rank_R(rec, strong, 1) < D.rank_R(rec, sup, 0)
    assert D.choose([sup, strong], D._profile_cfg("normative"), rec["labels"], rec)["pick"] is strong


def test_choose_no_bet_reasons_live_are_never_restricted_or_banker():
    cfg = D._profile_cfg("normative")
    rec = _rec("e", [])
    bad = _cand("ou_o25", sop_ok=False, sop_reasons=["CONSISTENCY"])
    ch = D.choose([bad], cfg, rec["labels"], rec)
    assert ch["pick"] is None and ch["reason"] == "NO_MARKET_PASSES" and ch["pivot"] is None
    assert "CONSISTENCY" in ch["closest"]["why_rejected"]
    assert not any(w.startswith("BANKER") for w in ch["closest"]["why_rejected"])
    assert D.choose([], cfg, rec["labels"], rec)["reason"] == "NO_MARKET_PASSES"
    veto = _cand("ou_o25", p_vote=0.85, fair=0.62)                          # |g| .23 > .15
    assert D.choose([veto], cfg, rec["labels"], rec)["reason"] == "DATA_DISAGREEMENT"


# ═════════════════════════════════════════════════════════════════════════════
# 4. SOP screens (plan 6.2): pass / fail / na per rule on hand-built rows
# ═════════════════════════════════════════════════════════════════════════════
def _r(gf, ga, venue="home", ht=None):
    row = dict(gf=gf, ga=ga, venue=venue)
    if ht is not None:
        row["htGf"], row["htGa"] = ht
    return row


def _rows(pairs, venue="home"):
    return [_r(f, a, venue) for f, a in pairs]


def _tot_rows(totals, venue="home"):
    """Rows whose gf+ga equals each total (gf = ceil, ga = floor)."""
    return [_r((t + 1) // 2, t // 2, venue) for t in totals]


def _uts(y, m, d):
    return datetime(y, m, d, tzinfo=timezone.utc).timestamp()


def _sev(home_rows, away_rows, *, h2h=None, standings=None):
    st = dict(recentMatchDetails=dict(home=home_rows, away=away_rows))
    if h2h is not None:
        st["h2h"] = dict(matches=h2h)
    if standings is not None:
        st["standings"] = standings
    return dict(eventId="sr:match:23", home="Alpha FC", away="Beta United", league="Test League",
                kickoff_utc="2026-10-15T18:00:00Z", stats=st, odds=dict(allMarkets=[]))


def _h2h(hg, ag, when=(2026, 9, 1), flip=False):
    m = dict(home_team="Beta United" if flip else "Alpha FC", away_team="Alpha FC" if flip else "Beta United",
             home_goals=hg, away_goals=ag)
    if when is not None:
        m["uts"] = _uts(*when)
    return m


NOW = datetime(2026, 10, 15, 12, 0, tzinfo=timezone.utc)      # the run clock the H2H window is anchored at


def _ec(ev, mid, now=NOW):
    return SOP.empirical_counts(ev, mid, now)


def _verdict(mid, ev, *, fair=0.5, p_raw=0.6, fairs=None, now=NOW):
    return SOP.screen({"market_id": mid, "fair": fair, "p_raw": p_raw}, ev, fairs, now)


def _rule(res, reason):
    return res["detail"]["verdicts"].get(reason)


# neutral long rows used where only a non-row rule is under test
_NEUTRAL = _tot_rows([3, 2, 4, 1, 3])


def test_sop_rule_over_low_pass_fail_na():
    ok = _sev(_rows([(2, 1), (1, 1), (3, 0), (1, 2), (2, 2)]), _rows([(1, 1), (0, 2), (2, 1), (0, 0), (1, 3)], "away"))
    assert _rule(_verdict("ou_o15", ok), "LOW_SCORING") == "pass"          # 5/5 and 3/5
    assert _rule(_verdict("ou_o2", ok), "LOW_SCORING") == "pass"
    weak_other = _sev(_rows([(2, 1)] * 5), _rows([(0, 1), (0, 2), (1, 1), (0, 0), (0, 3)], "away"))   # 5/5 and 1/5
    res = _verdict("ou_o15", weak_other)
    assert _rule(res, "LOW_SCORING") == "fail" and "LOW_SCORING" in res["reasons"] and res["ok"] is False
    no_strong = _sev(_rows([(1, 1), (1, 2), (1, 0), (0, 1), (0, 0)]), _rows([(1, 1), (1, 0), (1, 2), (0, 1), (0, 0)], "away"))
    assert _rule(_verdict("ou_o2", no_strong), "LOW_SCORING") == "fail"    # both 3/5 < 0.8
    short = _sev(_rows([(2, 1)] * 5), _rows([(1, 1)] * 3, "away"))
    assert _rule(_verdict("ou_o15", short), "LOW_SCORING") == "na"         # < 4 rows on one side


def test_sop_rule_match_over_consistency_pass_fail_na():
    ok = _sev(_rows([(2, 1), (1, 1), (3, 0), (1, 2), (2, 1)]), _rows([(1, 2), (2, 2), (1, 0), (0, 1), (1, 1)], "away"))
    assert _rule(_verdict("ou_o25", ok), "CONSISTENCY") == "pass"
    assert _rule(_verdict("ou_o3", ok), "CONSISTENCY") == "pass"
    cold_away = _sev(_rows([(2, 1)] * 5), _rows([(1, 1), (0, 2), (0, 1), (1, 1), (0, 0)], "away"))   # 2/5 scored
    assert _rule(_verdict("ou_o25", cold_away), "CONSISTENCY") == "fail"
    miser = _sev(_rows([(2, 0)] * 5), _rows([(2, 0)] * 5, "away"))          # both score, neither concedes
    res = _verdict("ou_o3", miser)
    assert _rule(res, "CONSISTENCY") == "fail" and "CONSISTENCY" in res["reasons"]
    assert _rule(_verdict("ou_o25", _sev(_NEUTRAL[:3], _NEUTRAL)), "CONSISTENCY") == "na"


def test_sop_rule_under_slump_pass_fail_na():
    stand = dict(home=dict(played=10, gf=20, ga=15), away=dict(played=10, gf=18, ga=17))   # 3.5 goals/game
    cold = _sev(_rows([(0, 1)] * 5), _rows([(1, 0)] * 5, "away"), standings=stand)          # recent 1.0 -> gap 2.5
    res = _verdict("ou_u35", cold)
    assert _rule(res, "SLUMP") == "fail" and "SLUMP" in res["reasons"]
    assert _rule(_verdict("ou_u45", cold), "SLUMP") == "fail"
    hot = _sev(_rows([(2, 2)] * 5), _rows([(2, 2)] * 5, "away"), standings=stand)           # recent 4.0 -> gap < 0
    assert _rule(_verdict("ou_u35", hot), "SLUMP") == "pass"
    assert _rule(_verdict("ou_u35", _sev(_NEUTRAL, _NEUTRAL)), "SLUMP") == "na"            # no standings
    assert _rule(_verdict("ou_u35", _sev(_NEUTRAL[:3], _NEUTRAL, standings=stand)), "SLUMP") == "na"


def test_sop_rule_team_over05_pass_fail_na_both_sides():
    h_ok = _rows([(1, 0), (2, 1), (1, 1), (0, 2), (3, 0)])                  # scored 4/5
    a_ok = _rows([(1, 1), (0, 0), (2, 1), (1, 2), (0, 0)], "away")          # kept 2 clean sheets
    ev = _sev(h_ok, a_ok)
    assert _rule(_verdict("tth_o05", ev), "TEAM_BLANKS") == "pass"
    h_cold = _rows([(1, 0), (0, 1), (0, 1), (2, 1), (1, 1)])                # scored 3/5 < 4
    res = _verdict("tth_o05", _sev(h_cold, a_ok))
    assert _rule(res, "TEAM_BLANKS") == "fail" and "TEAM_BLANKS" in res["reasons"]
    a_wall = _rows([(1, 0), (0, 0), (2, 0), (1, 2), (0, 1)], "away")        # 3 clean sheets > 2
    assert _rule(_verdict("tth_o05", _sev(h_ok, a_wall)), "TEAM_BLANKS") == "fail"
    # mirrored for the away side: backed = away rows scored, opponent = home rows' clean sheets
    a_scores = _rows([(1, 0), (2, 1), (1, 1), (0, 2), (3, 0)], "away")
    h_leaky = _rows([(1, 1), (0, 0), (2, 1), (1, 2), (0, 0)])
    assert _rule(_verdict("tta_o05", _sev(h_leaky, a_scores)), "TEAM_BLANKS") == "pass"
    assert _rule(_verdict("tta_o05", _sev(_rows([(1, 0), (0, 0), (2, 0), (1, 2), (0, 1)]), a_scores)), "TEAM_BLANKS") == "fail"
    assert _rule(_verdict("tta_o05", _sev(h_leaky[:3], a_scores)), "TEAM_BLANKS") == "na"


def test_sop_rule_home_over15_pass_fail_na():
    ok = _sev(_rows([(2, 0), (3, 1), (2, 2), (0, 1), (1, 0)]), _NEUTRAL)                # 3 home games with 2+
    assert _rule(_verdict("tth_o15", ok), "CONSISTENCY") == "pass"
    cold = _sev(_rows([(2, 0), (0, 1), (1, 2), (0, 1), (3, 0)]), _NEUTRAL)              # only 2
    assert _rule(_verdict("tth_o15", cold), "CONSISTENCY") == "fail"
    no_home = _sev(_rows([(2, 0)] * 5, "away"), _NEUTRAL)                               # no home-venue rows
    assert _rule(_verdict("tth_o15", no_home), "CONSISTENCY") == "na"
    assert _rule(_verdict("tth_o15", _sev(_NEUTRAL[:3], _NEUTRAL)), "CONSISTENCY") == "na"


def test_sop_rule_away_over15_is_form_only_no_edge_part():
    """AWAY_FORM = the form rule only (E4): the vote edge is enforced by team_gate_ok, not here."""
    good = _sev(_NEUTRAL, _rows([(2, 1), (2, 0), (3, 1), (0, 1), (1, 1)], "away"))      # 3 away games with 2+
    zero_edge = dict(fair=0.50, p_raw=0.50)                                            # p_raw - fair = 0
    assert _rule(_verdict("tta_o15", good, **zero_edge), "AWAY_FORM") == "pass"
    assert _rule(_verdict("tta_o15", good, fair=0.50, p_raw=0.40), "AWAY_FORM") == "pass"   # even negative edge
    bad = _sev(_NEUTRAL, _rows([(2, 1), (0, 0), (1, 1), (0, 1), (3, 1)], "away"))      # only 2
    res = _verdict("tta_o15", bad, fair=0.4, p_raw=0.9)
    assert _rule(res, "AWAY_FORM") == "fail" and "AWAY_FORM" in res["reasons"]
    assert _rule(_verdict("tta_o15", _sev(_NEUTRAL, _NEUTRAL[:3])), "AWAY_FORM") == "na"


def test_sop_rule_or_over_route_pass_fail_na():
    ev = _sev(_NEUTRAL, _NEUTRAL)
    f = lambda **k: dict(dict(home_1x2=0.45, away_1x2=0.25, over25=0.40), **k)          # noqa: E731
    assert _rule(_verdict("orh25", ev, fairs=f()), "ROUTE_WEAK") == "pass"             # side fair .45 >= .40
    assert _rule(_verdict("orh25", ev, fairs=f(home_1x2=0.30, over25=0.55)), "ROUTE_WEAK") == "pass"   # Over 2.5 route
    res = _verdict("orh25", ev, fairs=f(home_1x2=0.30, over25=0.45))
    assert _rule(res, "ROUTE_WEAK") == "fail" and "ROUTE_WEAK" in res["reasons"]
    assert _rule(_verdict("ora25", ev, fairs=f(away_1x2=0.41)), "ROUTE_WEAK") == "pass"
    assert _rule(_verdict("ora25", ev, fairs=f(away_1x2=0.25, over25=0.49)), "ROUTE_WEAK") == "fail"
    assert _rule(_verdict("orh25", ev, fairs=f(home_1x2=None)), "ROUTE_WEAK") == "na"
    assert _rule(_verdict("orh25", ev, fairs=None), "ROUTE_WEAK") == "na"


def test_sop_rule_btts_pass_fail_na():
    ok = _sev(_rows([(1, 1), (2, 1), (1, 2), (0, 1), (2, 2)]), _rows([(1, 1), (1, 2), (2, 1), (0, 1), (1, 0)], "away"))
    assert _rule(_verdict("btts_yes", ok), "BTTS_FORM") == "pass"
    leaky = _sev(_rows([(1, 1)] * 5), _rows([(1, 0), (1, 0), (1, 1), (1, 1), (1, 0)], "away"))   # concedes 2/5
    res = _verdict("btts_yes", leaky)
    assert _rule(res, "BTTS_FORM") == "fail" and "BTTS_FORM" in res["reasons"]
    blank = _sev(_rows([(0, 1)] * 5), _rows([(1, 1)] * 5, "away"))                                # home scores 0/5
    assert _rule(_verdict("btts_yes", blank), "BTTS_FORM") == "fail"
    assert _rule(_verdict("btts_yes", _sev(_NEUTRAL[:3], _NEUTRAL)), "BTTS_FORM") == "na"


def test_sop_corner_ids_and_unknown_ids_pass_through():
    ev = _sev(_NEUTRAL, _NEUTRAL)
    for mid in ("cor_t_o85", "cor_h_o35", "cor_a_o25", "dnb_h"):
        res = _verdict(mid, ev)
        assert res["ok"] is True and res["reasons"] == []


# ── the empirical rule: "does the real record clearly contradict the price?" ──
def _emp_ev():
    """ou_o25 fixture: home totals [4,3,1,0,3], away [2,3,3,5,1], H2H totals 3 and 1.

    Over 2.5 hits (T >= 3): home 4,3,3 = 3; away 3,3,5 = 3; H2H 3 = 1 -> 7 hits of n = 12.
    """
    return _sev(_tot_rows([4, 3, 1, 0, 3]), _tot_rows([2, 3, 3, 5, 1], "away"),
                h2h=[_h2h(2, 1), _h2h(0, 1, flip=True)])


def test_empirical_counts_by_hand_ou_o25():
    assert _ec(_emp_ev(), "ou_o25") == (7, 12, "ok")
    # Over 1.5 (T >= 2): home 4,3,3 (1 and 0 miss) = 3; away 2,3,3,5 = 4; H2H 3 yes, 1 no = 1 -> 8/12
    assert _ec(_emp_ev(), "ou_o15") == (8, 12, "ok")
    # Under 3.5 (T <= 3): home 3,1,0,3 = 4; away 2,3,3,1 = 4; H2H 3,1 = 2 -> 10/12
    assert _ec(_emp_ev(), "ou_u35") == (10, 12, "ok")
    # Under 4.5 (T <= 4): home all 5 = 5; away 2,3,3,1 = 4; H2H 2 -> 11/12
    assert _ec(_emp_ev(), "ou_u45") == (11, 12, "ok")


def test_empirical_threshold_boundary_emp_equals_hits_plus_k_fair_over_n_plus_k():
    # emp = (7 + 4 * fair) / (12 + 4); fail iff emp <= fair - 0.10  <=>  fair >= 0.71667
    ev = _emp_ev()
    res = _verdict("ou_o25", ev, fair=0.71)
    d = res["detail"]["EMPIRICAL"]
    assert (d["hits"], d["n"]) == (7, 12) and d["emp"] == pytest.approx((7 + 4 * 0.71) / 16)
    assert _rule(res, "EMPIRICAL") == "pass"
    res = _verdict("ou_o25", ev, fair=0.72)
    assert _rule(res, "EMPIRICAL") == "fail" and "EMPIRICAL" in res["reasons"] and res["ok"] is False
    assert res["detail"]["EMPIRICAL"]["emp"] == pytest.approx((7 + 4 * 0.72) / 16)
    assert _rule(_verdict("ou_o25", ev, fair=0.50), "EMPIRICAL") == "pass"


def test_empirical_na_when_short_data_or_too_few_rows():
    short = _sev(_tot_rows([4, 3, 1]), _tot_rows([2, 3, 3, 5, 1], "away"))
    assert _ec(short, "ou_o25") == (0, 0, "na-short")
    assert _rule(_verdict("ou_o25", short, fair=0.9), "EMPIRICAL") == "na"
    # Asian Over 2 with every row a refund (T == 2) leaves n = 1 < min_rows 6 -> na
    refunds = _sev(_tot_rows([2, 2, 2, 2, 2]), _tot_rows([2, 2, 2, 2, 1], "away"))
    assert _rule(_verdict("ou_o2", refunds, fair=0.9), "EMPIRICAL") == "na"


def test_empirical_asian_refund_rows_are_excluded_from_n():
    # Asian Over 2: hit T >= 3, rows with T == 2 are refunds and leave n entirely.
    ev = _sev(_tot_rows([2, 2, 3, 0, 4]), _tot_rows([2, 1, 3, 2, 5], "away"))
    assert _ec(ev, "ou_o2") == (4, 6, "ok")                 # 4 refund rows dropped; 4 hits of 6
    # the same rows as Over 2.5 keep every row in n
    assert _ec(ev, "ou_o25")[1] == 10
    # Asian Over 3: hit T >= 4, rows with T == 3 are refunds
    ev3 = _sev(_tot_rows([3, 3, 4, 1, 5]), _tot_rows([3, 0, 4, 2, 6], "away"))
    assert _ec(ev3, "ou_o3") == (4, 7, "ok")
    # H2H refund rows are excluded too
    ev2 = _sev(_tot_rows([3, 3, 4, 1, 5]), _tot_rows([4, 0, 4, 2, 6], "away"), h2h=[_h2h(1, 1), _h2h(2, 2)])
    # refunds dropped: away's T=2 row and the 1-1 meeting -> n = 5 + 4 + 1 = 10; hits (T>=3): 4 + 3 + the 2-2 = 8
    assert _ec(ev2, "ou_o2") == (8, 10, "ok")
    # push-conditional fair: the SOP reads c["fair"], which for the Asian rows is the two-way no-push Shin fair
    assert _score([_ou(2, 1.95, 1.85)])["ou_o2"]["fair_method"] == "two_way"


def test_empirical_team_totals_btts_bhu_and_or_over_hit_tests():
    # tth_o05: backed home rows gf > 0.5; opponent (away) rows ga > 0.5; H2H backed goals > 0.5
    ev = _sev(_rows([(1, 0), (0, 0), (2, 2), (0, 1), (3, 0)]),                       # home gf>0: 3
              _rows([(1, 1), (0, 0), (1, 0), (2, 3), (1, 1)], "away"),               # away ga>0: 3
              h2h=[_h2h(1, 0), _h2h(0, 2)])                                          # backed(home) goals 1, 0 -> 1
    assert _ec(ev, "tth_o05") == (7, 12, "ok")
    # tta_o15: away rows gf > 1.5 : only the 2-3 row -> 1 ; home rows ga > 1.5 : the 2-2 row -> 1 ; H2H away goals 2 -> 1
    assert _ec(ev, "tta_o15") == (3, 12, "ok")
    # btts_yes: every row of both teams + H2H with gf >= 1 and ga >= 1
    bt = _sev(_rows([(1, 1), (2, 1), (0, 1), (1, 0), (2, 2)]), _rows([(1, 1), (0, 0), (3, 1), (1, 2), (0, 2)], "away"),
              h2h=[_h2h(1, 1), _h2h(2, 0)])
    assert _ec(bt, "btts_yes") == (3 + 3 + 1, 12, "ok")    # home 3, away 3, H2H 1
    # bhu15_no: a row hits when the first half OR the second half had 2+ goals; rows without HT scores are excluded
    bh = _sev([_r(3, 1, ht=(2, 0)), _r(1, 1, ht=(1, 0)), _r(4, 0, ht=(1, 0)), _r(2, 2), _r(0, 0, ht=(0, 0))],
              [_r(2, 2, "away", ht=(1, 1)), _r(1, 0, "away", ht=(0, 0)), _r(3, 0, "away", ht=(0, 0)),
               _r(1, 1, "away", ht=(1, 1)), _r(2, 0, "away")])
    # home: 3-1 (HT 2-0: first half 2 -> hit), 1-1 (HT 1-0: 1 / 1 -> miss), 4-0 (HT 1-0: second 3 -> hit),
    #       2-2 no HT -> excluded, 0-0 miss  => 2 hits of 4
    # away: 2-2 (HT 1-1: 2 / 2 -> hit), 1-0 (HT 0-0: second 1 -> miss), 3-0 (HT 0-0: second 3 -> hit),
    #       1-1 (HT 1-1: 2 / 0 -> hit), 2-0 no HT -> excluded => 3 hits of 4
    assert _ec(bh, "bhu15_no") == (5, 8, "ok")
    # orh25: home rows hit when gf > ga or T >= 3; away rows hit when ga > gf or T >= 3
    oo = _sev(_rows([(2, 1), (0, 0), (1, 2), (1, 3), (0, 1)]), _rows([(0, 1), (1, 0), (1, 1), (3, 1), (1, 2)], "away"))
    # home: (2-1 win) y, (0-0) n, (1-2 loss, T 3) y, (1-3 T4) y, (0-1) n -> 3 ; away: 1-0... rows are (gf, ga) from
    # the away team's view: ga > gf means the HOME side of that match won? -> the rule uses the row's own gf/ga:
    # (0,1) y, (1,0) n, (1,1) n, (3,1) y(T4), (1,2) y(T3 and ga>gf) -> 3
    assert _ec(oo, "orh25") == (6, 10, "ok")
    # ora25 mirrors: away rows gf > ga or T>=3 ; home rows ga > gf or T>=3
    # away: (0,1) n, (1,0) y, (1,1) n, (3,1) y, (1,2) y(T3) -> 3 ; home: (2,1) T3 y, (0,0) n, (1,2) y, (1,3) y, (0,1) y -> 4
    assert _ec(oo, "ora25") == (7, 10, "ok")


def test_empirical_h2h_window_is_anchored_at_now_not_at_kickoff():
    old = _h2h(2, 1, when=(2020, 1, 1))
    base = dict(h2h=[old])
    ev = _sev(_tot_rows([3, 3, 3, 3, 3]), _tot_rows([3, 3, 3, 3, 3], "away"), **base)
    assert _ec(ev, "ou_o25", NOW) == (10, 10, "ok")                                   # 6.8 years before NOW: outside 6y
    assert _ec(ev, "ou_o25", datetime(2024, 1, 1, tzinfo=timezone.utc)) == (11, 11, "ok")   # 4 years before: inside


def test_empirical_h2h_window_skips_undated_and_out_of_window_meetings():
    base = _sev(_tot_rows([3, 3, 3, 3, 3]), _tot_rows([3, 3, 3, 3, 3], "away"))
    assert _ec(base, "ou_o25") == (10, 10, "ok")
    ev = _sev(_tot_rows([3, 3, 3, 3, 3]), _tot_rows([3, 3, 3, 3, 3], "away"),
              h2h=[_h2h(2, 1),                                     # Sep 2026, in window -> counted
                   _h2h(2, 1, when=None),                          # undated -> skipped
                   _h2h(2, 1, when=(2001, 1, 1)),                  # ~25 years old -> outside h2h_max_years
                   _h2h(2, 1, when=(2026, 8, 15), flip=True)])     # in window, other orientation -> counted
    assert _ec(ev, "ou_o25") == (12, 12, "ok")


def test_sop_screen_ok_is_the_absence_of_any_failed_rule_and_reasons_are_listed():
    # ou_o3 with a miser pair (CONSISTENCY fails) and a contradicted price (EMPIRICAL fails)
    ev = _sev(_rows([(2, 0)] * 5), _rows([(2, 0)] * 5, "away"))
    res = _verdict("ou_o3", ev, fair=0.9)
    assert res["ok"] is False and "CONSISTENCY" in res["reasons"]
    assert set(res["detail"]["verdicts"]) >= {"CONSISTENCY", "EMPIRICAL"}
    good = _verdict("ou_o25", _emp_ev(), fair=0.5)
    assert good["ok"] is True and good["reasons"] == []


def test_score_fixture_binds_the_sop_screen_to_the_candidate():
    ev = {"eventId": "sr:match:s", "home": "Alpha FC", "away": "Beta United", "league": "Test League",
          "kickoff_utc": "2026-10-15T18:00:00Z",
          "stats": _sev(_rows([(2, 0)] * 5), _rows([(2, 0)] * 5, "away"))["stats"],
          "odds": {"allMarkets": [_ou(3, 1.95, 1.85)]}}
    fams, grids = _fams_grids()
    c = {x["market_id"]: x for x in MS.score_fixture(ev, fams, grids, reference=False)}["ou_o3"]
    assert c["sop_ok"] is False and "CONSISTENCY" in c["sop_reasons"]
    assert isinstance(c["sop_detail"], dict) and "EMPIRICAL" in c["sop_detail"]
    assert not D.is_eligible({**_cand("ou_o3"), "sop_ok": c["sop_ok"], "sop_reasons": c["sop_reasons"]}, _rec("e", []))


# ═════════════════════════════════════════════════════════════════════════════
# 5. totals-direction rule (plan 6.3) and the analyst verdict rule
# ═════════════════════════════════════════════════════════════════════════════
def _dir_rec(cands, **kw):
    rec = _rec("e1", [], **kw)
    rec["_cands"] = cands
    return rec


def test_direction_rule_over_side_wins_when_it_ranks_higher():
    o = _cand("ou_o25", p_vote=0.74, fair=0.62)                 # g .12
    u = _cand("ou_u35", p_vote=0.67, fair=0.62)                 # g .05
    rec = _dir_rec([o, u])
    D.apply_direction_rule(rec)
    assert o.get("direction_ok", True) is True and u["direction_ok"] is False
    assert D.is_eligible(o, rec) and not D.is_eligible(u, rec)
    assert "DIRECTION" in D.why_rejected(u, banker=False)


def test_direction_rule_under_side_wins_when_it_ranks_higher():
    o = _cand("ou_o2", p_vote=0.67, fair=0.62)
    u = _cand("ou_u45", p_vote=0.74, fair=0.62)
    rec = _dir_rec([o, u])
    D.apply_direction_rule(rec)
    assert o["direction_ok"] is False and u.get("direction_ok", True) is True


def test_direction_rule_only_compares_eligible_candidates_and_all_total_ids():
    # the better Under is already ineligible (SOP), so it cannot knock the Over out
    o = _cand("ou_o25", p_vote=0.66, fair=0.62)
    u_bad = _cand("ou_u35", p_vote=0.76, fair=0.62, sop_ok=False)
    u_ok = _cand("ou_u45", p_vote=0.655, fair=0.62)             # g .035: eligible, but ranks below the Over (g .04)
    rec = _dir_rec([o, u_bad, u_ok])
    D.apply_direction_rule(rec)
    assert o.get("direction_ok", True) is True
    assert u_bad["direction_ok"] is False and u_ok["direction_ok"] is False   # whole losing side loses
    # a lone side is untouched; non-total markets are never touched
    only_o = _dir_rec([_cand("ou_o25"), _cand("btts_yes"), _cand("tth_o05")])
    D.apply_direction_rule(only_o)
    assert all(c.get("direction_ok", True) is True for c in only_o["_cands"])
    mixed = _dir_rec([_cand("ou_o25", p_vote=0.66, fair=0.62), _cand("ou_u35", p_vote=0.655, fair=0.62), _cand("btts_yes")])
    D.apply_direction_rule(mixed)
    assert mixed["_cands"][2].get("direction_ok", True) is True


def test_analyst_verdicts_are_stamped_by_event_and_type_key():
    c1, c2, c3 = _cand("ou_o25"), _cand("ou_o3"), _cand("btts_yes")
    rec = _rec("e1", [])
    rec["_cands"] = [c1, c2, c3]
    D.apply_analyst_verdicts([rec], {"e1|T-ou_o25": {"action": "VETO", "reason": "r"},
                                     "e1|T-ou_o3": {"action": "DOWNGRADE", "reason": "r"},
                                     "other|T-btts_yes": {"action": "VETO"}})
    assert c1["analyst"]["action"] == "VETO" and c2["analyst"]["action"] == "DOWNGRADE"
    assert not c3.get("analyst")                                  # no verdict = unreviewed = KEEP
    assert not D.is_eligible(c1, rec) and D.is_eligible(c2, rec) and D.is_eligible(c3, rec)


# ═════════════════════════════════════════════════════════════════════════════
# 6. corners: game-state flag, candidate mapping, negative binomial
# ═════════════════════════════════════════════════════════════════════════════
def _corner_markets(extra=()):
    return [_mk("Home Team Total Corners", "total=4.5", ("Over 4.5", 1.40), ("Under 4.5", 2.9)),
            _mk("Corners - Over/Under", "total=8.5", ("Over 8.5", 1.55), ("Under 8.5", 2.5)), *extra]


def test_corner_game_state_flag_favourite_team_line_ineligible_total_ok():
    fav = CS.score_corners(_corner_ev(_corner_markets([_x12(1.45, 5.2, 5.9)])), "shin", None, None)
    by = {c["market_id"]: c for c in fav["candidates"]}
    assert by["cor_h_o45"]["game_state_ok"] is False and by["cor_h_o45"]["game_state_reason"] == "GAME_STATE"
    assert by["cor_t_o85"]["game_state_ok"] is True            # totals are never game-state limited
    assert fav["fav_fair_home"] >= P["corners"]["fav_fair_max"] == 0.6


def test_corner_game_state_flag_underdog_ok_and_no_1x2_is_na():
    dog = CS.score_corners(_corner_ev(_corner_markets([_x12(5.9, 5.2, 1.45)])), "shin", None, None)
    assert {c["market_id"]: c["game_state_ok"] for c in dog["candidates"]} == {"cor_h_o45": True, "cor_t_o85": True}
    nobook = CS.score_corners(_corner_ev(_corner_markets()), "shin", None, None)
    assert all(c["game_state_ok"] is True for c in nobook["candidates"])
    away_mk = [_mk("Away Team Total Corners", "total=3.5", ("Over 3.5", 1.5), ("Under 3.5", 2.6)),
               _x12(5.9, 5.2, 1.45)]
    away = CS.score_corners(_corner_ev(away_mk), "shin", None, None)
    assert away["candidates"][0]["market_id"] == "cor_a_o35" and away["candidates"][0]["game_state_ok"] is False


def test_corner_qualifies_has_no_odds_clause():
    base = dict(green_groups=["Recent5", "SeasonTable"], opposing_groups=[], g=0.05)
    assert CS.why_not(dict(base, odds=1.01), True) is None and CS.why_not(dict(base, odds=9.0), True) is None
    assert CS.why_not(base, False) == "a"
    assert CS.why_not(dict(base, green_groups=["Recent5"]), True) == "c"
    assert CS.why_not(dict(base, g=0.02), True) == "d" and CS.why_not(dict(base, g=0.16), True) == "e"
    # K_c = (|green|, share, g, p_vote): odds are not part of it (A3)
    a = dict(green_groups=["R", "S"], group_share=1.0, g=0.09, p_vote=0.7, odds=1.3)
    b = dict(green_groups=["R", "S"], group_share=1.0, g=0.05, p_vote=0.7, odds=2.2)
    assert CS.k_c(a) > CS.k_c(b) and CS.k_c(a) == (2, 1.0, 0.09, 0.7)


def _mapped_corner(markets):
    ev = _corner_ev(markets)
    blk = CS.score_corners(ev, "shin", None, None)
    rec = dict(eventId=ev["eventId"], kickoff_utc=ev["kickoff_utc"], labels=dict(thin=False, cup=False, senior=True),
               league="Test League", corners=blk)
    return rec, blk, [D._corner_as_candidate(rec, cc, blk["eligible"]) for cc in blk["candidates"]]


def test_corner_candidate_passes_counts_strong_gate_flags_km_and_cand_record():
    rec, blk, mapped = _mapped_corner(_corner_markets())
    by = {m["market_id"]: m for m in mapped}
    m = by["cor_t_o85"]
    cc = next(c for c in blk["candidates"] if c["market_id"] == "cor_t_o85")
    assert cc["qualifies"] and len(cc["green_groups"]) == 2
    # counts: (green, applicable, opposing, share) at the evidence-group level
    assert D.counts(m) == (2, 2, 0, 1.0)
    gf = D.gate_flags(m)
    assert gf == dict(edge=True, veto=True, p=True, ev=True)
    assert D.is_strong(m) and not D.is_supported(m)
    assert D.k_m(m) == (2, 1.0, pytest.approx(cc["g"]), pytest.approx(cc["p_vote"]))
    assert D.is_eligible(m, rec)
    # general-candidate shape required by _cand_record / the board / the audit
    for k in ("market_id", "cat", "side", "type_key", "cap_type", "odds", "fair", "fair_prop", "fair_method", "p", "p_raw",
              "p_vote", "edge", "edge_vote", "gate_on", "push", "ev", "offset", "per_raw", "per_q3", "per", "groups",
              "green_groups", "opposing_groups", "applicable", "green", "opposing", "group_share", "book_as", "cls",
              "restricted", "selectable", "game_state_ok", "line", "subject"):
        assert k in m, k
    assert m["gate_on"] == "p_vote" and m["push"] == 0 and m["fair_method"] == "two_way" and m["restricted"] is False
    assert m["edge_vote"] == pytest.approx(cc["g"]) and m["cls"] == "C" and m["p"] == pytest.approx(cc["p"])
    assert set(m["per_raw"]) == set(m["per"]) == set(cc["per_group"]) == {"Recent5", "SeasonTable"}
    assert m["book_as"]["market_name"] == "Corners - Over/Under" and m["book_as"]["selection_desc"] == "Over 8.5"
    rc = D._cand_record(m)
    assert rc["market_id"] == "cor_t_o85" and rc["contract_market_type"] == "corners_over_8_5"
    assert rc["green_groups"] == m["green_groups"] and rc["group_share"] == 1.0
    assert set(rc["per_family"]) == {"Recent5", "SeasonTable"}
    hm = by["cor_h_o45"]
    assert D._cand_record(hm)["contract_market_type"] == "corners_home_over_4_5"
    assert hm["subject"] == "H" and hm["line"] == 4.5


def test_corner_candidate_joins_the_pool_and_ranks_by_R_not_odds():
    rec, blk, mapped = _mapped_corner(_corner_markets())
    rec["candidates"] = mapped
    # both lines are strong; the bigger edge leads regardless of the (lower) odds of the other
    best = min(mapped, key=lambda m: D.rank_R(rec, m, mapped.index(m)))
    assert best["edge_vote"] == max(m["edge_vote"] for m in mapped)
    sl = DS.build_slip("CORNERS_OVER", [rec])
    assert [x["market_id"] for x in sl] == [best["market_id"]]


def test_negative_binomial_over_probability_matches_the_hand_calculation():
    lam, phi, line = 10.0, 1.25, 8.5
    r, q = lam / (phi - 1), 1 / phi                              # r = 40 (integer), q = 0.8
    assert r == pytest.approx(40.0)
    pmf = lambda c: math.comb(c + 39, c) * q ** 40 * (1 - q) ** c               # noqa: E731
    want = 1 - sum(pmf(c) for c in range(0, 9))
    assert CS.nb_over(lam, line, phi) == pytest.approx(want, abs=1e-12)
    # mean r(1-q)/q = lam, variance r(1-q)/q^2 = phi * lam
    mean = sum(c * pmf(c) for c in range(400))
    var = sum((c - mean) ** 2 * pmf(c) for c in range(400))
    assert mean == pytest.approx(lam, abs=1e-9) and var == pytest.approx(phi * lam, abs=1e-8)
    # over-dispersion fattens both tails: below the mean the Over is LESS likely than Poisson, above it MORE
    assert CS.nb_over(10.0, 5.5, 1.2) < CS.pois_over(10.0, 5.5)
    assert CS.nb_over(10.0, 14.5, 1.2) > CS.pois_over(10.0, 14.5)
    # a non-integer r through lgamma agrees with a direct log-pmf summation
    lam2, phi2 = 5.5, 1.2
    r2, q2 = lam2 / (phi2 - 1), 1 / phi2
    want2 = 1 - sum(math.exp(math.lgamma(c + r2) - math.lgamma(r2) - math.lgamma(c + 1) + r2 * math.log(q2)
                             + c * math.log(1 - q2)) for c in range(0, 4))
    assert CS.nb_over(lam2, 3.5, phi2) == pytest.approx(want2, abs=1e-12)


@pytest.mark.parametrize("lam,line", [(4.0, 2.5), (6.0, 3.5), (10.0, 8.5), (11.0, 9.5), (13.5, 12.5)])
def test_phi_one_equals_poisson(lam, line):
    assert CS.nb_over(lam, line, 1.0) == pytest.approx(CS.pois_over(lam, line), abs=1e-15)
    assert CS.nb_over(lam, line, 1.0 + 1e-12) == pytest.approx(CS.pois_over(lam, line), abs=1e-15)
    assert CS.nb_over(lam, line, 0.9) == pytest.approx(CS.pois_over(lam, line), abs=1e-15)   # under-dispersion -> Poisson
    assert CS.nb_over(lam, line, 1.2) != pytest.approx(CS.pois_over(lam, line), abs=1e-6)


def test_score_corners_uses_the_negative_binomial_with_the_stamped_phi():
    blk = CS.score_corners(_corner_ev(_corner_markets()), "shin", None, None)
    phi = blk["phi"]
    assert 1.0 <= phi <= 2.0
    c = {x["market_id"]: x for x in blk["candidates"]}["cor_h_o45"]
    assert c["per_group"]["Recent5"]["p_raw"] == pytest.approx(CS.nb_over(6.0, 4.5, phi), abs=1e-15)
    assert c["per_group"]["Recent5"]["p_raw"] != pytest.approx(CS.pois_over(6.0, 4.5), abs=1e-6)
    t = {x["market_id"]: x for x in blk["candidates"]}["cor_t_o85"]
    assert t["per_group"]["SeasonTable"]["p_raw"] == pytest.approx(CS.nb_over(11.0, 8.5, phi), abs=1e-15)


def test_corner_phi_default_is_var_ratio_clamped(monkeypatch):
    slip = P["corners"]["slip"]
    assert slip["distribution"] == "negbin" and slip["var_ratio"] == 1.2 and slip["var_ratio_clamp"] == [1.0, 2.0]
    monkeypatch.setitem(slip, "var_ratio", 5.0)
    assert CS._phi() <= 2.0
    monkeypatch.setitem(slip, "var_ratio", 0.5)
    assert CS._phi() >= 1.0


# ═════════════════════════════════════════════════════════════════════════════
# 7. the seven slips on hand-built records (plan 7.5)
# ═════════════════════════════════════════════════════════════════════════════
def _elite_rec(i, **kw):
    return _rec(f"e{i:02d}", [_cand("ou_o25", p_vote=0.74 + i * 0.0005, fair=0.65)], **kw)


def test_build_seven_returns_exactly_the_seven_keys_and_none_of_the_old():
    out = DS.build_seven([_elite_rec(1)], DATE)
    assert list(out) == SEVEN and list(DS.KINDS) == SEVEN
    assert not (set(out) & OLD_KEYS)
    meta = DS.slips_meta(out)
    assert list(meta) == SEVEN
    assert [meta[k]["label"] for k in SEVEN] == ["Elite / Bankers", "Top best 39", "BTTS/GG", "Goals", "Corners",
                                                 "Morning kickoffs", "Evening kickoffs",
                                                 "Halves", "Defence", "Results", "Specials",
                                                 # [2026-10-21] display-only "xG backed" slip
                                                 # (owner ruling; never booked).
                                                 "xG backed"]
    assert meta["ELITE_BANKERS"]["max_legs"] == 15 and meta["TOP39"]["max_legs"] == 39
    assert meta["CORNERS_OVER"]["n_legs"] == 0 and meta["CORNERS_OVER"]["total_odds"] is None   # empty is valid


def test_elite_is_capped_at_fifteen_never_padded_and_top39_takes_the_rest():
    recs = [_elite_rec(i) for i in range(20)]
    out = DS.build_seven(recs, DATE)
    assert len(out["ELITE_BANKERS"]) == 15 and len(out["TOP39"]) == 20
    assert len(DS.build_slip("ELITE_BANKERS", recs[:7])) == 7          # fewer than the cap -> exactly that many
    # ranked by R: highest edge first
    gs = [x["g"] for x in out["ELITE_BANKERS"]]
    assert gs == sorted(gs, reverse=True)


def test_elite_excludes_thin_cup_and_downgraded_but_includes_unreviewed_and_keep():
    keep = _rec("keep", [_cand("ou_o25", analyst={"action": "KEEP", "reason": "ok"})])
    unreviewed = _rec("unrev", [_cand("ou_o25")])
    thin = _rec("thin", [_cand("ou_o25")], thin=True)
    cup = _rec("cup", [_cand("ou_o25")], cup=True)
    cup_by_name = _rec("cupname", [_cand("ou_o25")], league="FA Cup")
    down = _rec("down", [_cand("ou_o25", analyst={"action": "DOWNGRADE", "reason": "r"})])
    unavailable = _rec("unavail", [_cand("ou_o25", analyst={"action": None, "status": "unavailable"})])
    recs = [keep, unreviewed, thin, cup, cup_by_name, down, unavailable]
    out = DS.build_seven(recs, DATE)
    assert set(_leg_ids(out["ELITE_BANKERS"])) == {"keep", "unrev", "unavail"}
    assert set(_leg_ids(out["TOP39"])) == {"keep", "unrev", "thin", "cup", "cupname", "down", "unavail"}


def test_elite_bar_applicable_groups_all_green_p_vote_and_edge():
    g3 = {"SeasonTable": "green", "Recent5": "green", "H2H": "green"}
    cases = {
        "p_vote .69": _cand("ou_o25", p_vote=0.69, fair=0.62),
        "g .04": _cand("ou_o25", p_vote=0.74, fair=0.70),
        "3 groups, 2 green": _cand("ou_o25", groups={"SeasonTable": "green", "Recent5": "green", "H2H": "neutral"},
                                   p_vote=0.74, fair=0.65),
    }
    for why, c in cases.items():
        recs = [_rec("x", [c])]
        elig = D.is_eligible(c, recs[0])
        assert DS.build_slip("ELITE_BANKERS", recs) == [], why
        if why != "3 groups, 2 green":                           # still a normal eligible leg elsewhere
            assert elig and DS.build_slip("TOP39", recs), why
    two = _cand("ou_o25", groups={"SeasonTable": "green", "Recent5": "green"}, p_vote=0.75, fair=0.65)
    assert DS.build_slip("ELITE_BANKERS", [_rec("x", [two])])        # 2 of 2 applicable is enough (min_applicable 2)
    one = _cand("ou_o25", groups={"SeasonTable": "green"}, p_vote=0.75, fair=0.65)
    assert DS.build_slip("ELITE_BANKERS", [_rec("x", [one])]) == []   # only 1 applicable group


def test_top39_is_capped_and_equals_the_best_eligible_leg_per_fixture_by_R():
    recs = []
    for i in range(45):
        recs.append(_rec(f"t{i:02d}", [_cand("ou_o25", p_vote=0.66 + i * 0.001, fair=0.60, odds=1.5 + i * 0.01),
                                       _cand("ou_o3", p_vote=0.64, fair=0.60)]))
    top = DS.build_slip("TOP39", recs)
    assert len(top) == 39 and len(set(_leg_ids(top))) == 39
    assert all(x["market_id"] == "ou_o25" for x in top)             # best candidate per fixture by R
    keys = [D.rank_R(r, next(c for c in r["candidates"] if c["type_key"] == x["type_key"]), 0)[:5]
            for x in top for r in recs if r["eventId"] == x["eventId"]]
    assert keys == sorted(keys)
    short = DS.build_slip("TOP39", recs[:6])
    assert len(short) == 6                                           # no padding
    assert DS.build_slip("TOP39", [_rec("none", [_cand("ou_o25", sop_ok=False)])]) == []


def test_btts_slip_holds_only_btts_yes_and_includes_cup_fixtures():
    r1 = _rec("a", [_cand("ou_o25", p_vote=0.80, fair=0.68), _cand("btts_yes", p_vote=0.68, fair=0.62)])
    r2 = _rec("b", [_cand("ou_o25")])
    r3 = _rec("c", [_cand("btts_yes")], cup=True)
    sl = DS.build_slip("BTTS_GG", [r1, r2, r3])
    assert {(x["eventId"], x["market_id"]) for x in sl} == {("a", "btts_yes"), ("c", "btts_yes")}
    assert all(x["market_id"] == "btts_yes" for x in sl)
    assert "btts_yes" not in {x["market_id"] for x in DS.build_slip("GOALS_ONLY", [r1, r3])}


def test_goals_slip_holds_only_goal_ids_and_excludes_cup_fixtures():
    r1 = _rec("a", [_cand("btts_yes", p_vote=0.80, fair=0.68), _cand("tth_o15", p_vote=0.68, fair=0.62)])
    r2 = _rec("b", [_cand("cor_t_o85")])
    r3 = _rec("c", [_cand("ou_o25")], cup=True)
    r4 = _rec("d", [_cand("ou_u35")], league="Copa del Rey")
    r5 = _rec("e", [_cand("bhu15_no"), _cand("ora25", p_vote=0.66)])
    sl = DS.build_slip("GOALS_ONLY", [r1, r2, r3, r4, r5])
    assert {x["eventId"] for x in sl} == {"a", "e"}                  # corner-only, cup, cup-by-league all out
    assert all(x["market_id"] in GOAL_IDS for x in sl)
    assert {x["market_id"] for x in sl if x["eventId"] == "a"} == {"tth_o15"}          # BTTS is not a goal id
    # the same cup fixtures still reach Top39 (B5)
    assert {"c", "d"} <= set(_leg_ids(DS.build_slip("TOP39", [r3, r4])))


def test_corners_slip_holds_only_corner_overs():
    r1 = _rec("a", [_cand("ou_o25", p_vote=0.80, fair=0.68), _cand("cor_t_o85", p_vote=0.68, fair=0.62)])
    r2 = _rec("b", [_cand("cor_h_o35", game_state_ok=False)])         # game state blocks it
    r3 = _rec("c", [_cand("btts_yes")])
    sl = DS.build_slip("CORNERS_OVER", [r1, r2, r3])
    assert [(x["eventId"], x["market_id"]) for x in sl] == [("a", "cor_t_o85")]


@pytest.mark.parametrize("ko,morning,evening", [
    ("2026-10-15T13:59:00Z", True, False),        # last minute of the morning window
    ("2026-10-15T14:00:00Z", False, True),        # 14:00 is evening, not morning
    ("2026-10-15T09:59:00Z", False, False),       # before 10:00 is in neither time slip
    ("2026-10-15T10:00:00Z", True, False),        # 10:00 opens the morning window
    ("2026-10-15T23:30:00Z", False, True),
    ("2026-10-15T14:00:00+00:00", False, True),
])
def test_morning_and_evening_windows_are_utc_and_half_open(ko, morning, evening):
    r = _rec("k", [_cand("ou_o25")], ko=ko)
    assert bool(DS.build_slip("MORNING_KO", [r])) is morning
    assert bool(DS.build_slip("EVENING_KO", [r])) is evening
    assert DS.build_slip("TOP39", [r])                                # every kickoff still reaches the other slips


def test_unparseable_kickoff_is_in_neither_time_slip():
    r = _rec("k", [_cand("ou_o25")], ko="not-a-time")
    assert DS.build_slip("MORNING_KO", [r]) == [] and DS.build_slip("EVENING_KO", [r]) == []


def test_time_slips_are_not_padded_and_keep_one_leg_per_fixture():
    recs = [_rec("m1", [_cand("ou_o25"), _cand("ou_o3", p_vote=0.70)], ko="2026-10-15T11:00:00Z"),
            _rec("m2", [_cand("btts_yes")], ko="2026-10-15T13:59:00Z"),
            _rec("ev", [_cand("ou_o25")], ko="2026-10-15T19:45:00Z"),
            _rec("early", [_cand("ou_o25")], ko="2026-10-15T09:59:00Z")]
    out = DS.build_seven(recs, DATE)
    assert sorted(_leg_ids(out["MORNING_KO"])) == ["m1", "m2"] and len(out["MORNING_KO"]) == 2
    assert _leg_ids(out["EVENING_KO"]) == ["ev"]
    assert sorted(_leg_ids(out["TOP39"])) == ["early", "ev", "m1", "m2"]
    assert len({x["eventId"] for x in out["MORNING_KO"]}) == len(out["MORNING_KO"])
    assert {x["market_id"] for x in out["MORNING_KO"] if x["eventId"] == "m1"} == {"ou_o25"}   # best by R


def test_a_fixture_may_sit_in_up_to_three_slips_with_different_markets():
    # Owner cap 2026-10-19: at most 3 booked slips per fixture. No ELITE (p_vote
    # below its 0.70 bar) and a 09:00 kickoff (outside both KO windows) leaves
    # exactly TOP39 + GOALS_ONLY + BTTS_GG available for this fixture.
    r = _rec("x", [_cand("ou_o25", p_vote=0.66, fair=0.60), _cand("btts_yes", p_vote=0.66, fair=0.60)],
             ko="2026-10-15T09:00:00Z")
    out = DS.build_seven([r], DATE)
    assert out["TOP39"][0]["market_id"] == "ou_o25"
    assert out["GOALS_ONLY"][0]["market_id"] == "ou_o25"
    assert out["BTTS_GG"][0]["market_id"] == "btts_yes"
    assert sum(1 for legs in out.values() for leg in legs if leg["eventId"] == "x") == 3


def test_slip_legs_carry_the_analyst_verdict_and_booking_price():
    c = _cand("ou_o25", odds=2.34, analyst={"action": "KEEP", "reason": "why"})
    leg = DS.build_slip("TOP39", [_rec("x", [c])])[0]
    assert leg["odds"] == 2.34 and leg["book_as"]["odds"] == 2.34 and leg["analyst"]["action"] == "KEEP"
    assert leg["tier"] == "STRONG" and leg["market_id"] == "ou_o25"


# ═════════════════════════════════════════════════════════════════════════════
# 8. end to end on the frozen 2026-10-09 sidecar (ONE normative run, shared)
# ═════════════════════════════════════════════════════════════════════════════
def _events():
    with gzip.open(FIX / "sportybet_sidecar_2026-10-09.json.gz", "rt", encoding="utf-8") as fh:
        return json.load(fh)["events"]



#: §23.10 (2026-10-15.2, D3): the EV-on-c pick gate empties the frozen 10-09 slate under the
#: interim shrink (w = 0.15: c sits within a few points of fair, below the book margin). The
#: whole-run slip / audit / analyst invariants below therefore run on a learned state with the
#: shrink cap lifted (w = 1), where legs clear EV_gate >= 0 and the D3 gate stays ON.
W1_STATE = {"shrink": {k: {"w": 1.0, "se": 0.01, "n": P["shrink"]["outcomes_min_n"]} for k in P["shrink"]["classes"]}}


@pytest.fixture(scope="module")
def run():
    return D.run_method(_events(), EARLY, profile="normative", method_state=W1_STATE, date=DATE)


def _cands(run):
    return [(r, c) for r in run["records"] for c in r.get("candidates") or []]


def test_run_has_exactly_seven_slip_keys_and_the_seven_flag(run):
    assert list(run["slips"]) == SEVEN and not (set(run["slips"]) & OLD_KEYS)
    assert list(run["slips_meta"]) == SEVEN
    assert run["seven"] is True and run["method"]["seven"] is True
    assert run["METHOD_VERSION"] == "2026-10-19.3"
    assert run["allowed_markets"]["ids"] == ALLOWED_IDS


def test_run_universe_is_allowed_only_no_restricted_no_pivot(run):
    pairs = _cands(run)
    assert pairs, "the 10-09 sidecar must produce candidates"
    live = [c for _, c in pairs if c.get("track") != "shadow"]
    shadow = [c for _, c in pairs if c.get("track") == "shadow"]
    bad = {c["market_id"] for c in live if not _is_allowed_id(c["market_id"])}
    assert not bad, bad
    assert live, "the activated universe must produce live candidates"
    assert all(not MS.market_is_live(c["market_id"]) for c in shadow)
    assert not [c for c in live if c.get("restricted")]
    assert not [r for r in run["records"] if r.get("pick") and r["pick"].get("pivot")]
    reasons = {r["no_bet"]["reason"] for r in run["records"] if r.get("no_bet")}
    assert reasons <= {"BETTING_CLOSED", "INSUFFICIENT_DATA", "DATA_DISAGREEMENT", "NO_MARKET_PASSES",
                       "DATA_ENTITY_MISMATCH"}, reasons                    # §23.10 (D4)
    assert "RESTRICTED_NO_PIVOT" not in run["census"]["no_bet_reasons"]
    assert not any(w.startswith("BANKER") for r in run["records"] if r.get("no_bet") and r["no_bet"].get("closest_candidate")
                   for w in r["no_bet"]["closest_candidate"]["why_rejected"])


def test_run_scores_odds_outside_the_old_window(run):
    odds = [c["odds"] for _, c in _cands(run) if _is_allowed_id(c["market_id"])]
    assert any(o > 3.2 for o in odds), "an odds ceiling would have dropped these"
    assert any(o < 1.25 for o in odds), "an odds floor would have dropped these"


def test_run_legs_outside_the_old_odds_window_are_booked(run):
    legs = [x for ls in run["slips"].values() for x in ls]
    lo, hi = P["reference_profile"]["odds_min"], P["reference_profile"]["odds_max"]
    assert any(x["odds"] < lo or x["odds"] > hi for x in legs), "no leg left the old 1.25-3.20 window"


def test_run_every_candidate_carries_the_new_evidence_fields(run):
    for r, c in _cands(run):
        for k in ("floor_ok", "sop_ok", "sop_reasons", "sop_detail", "direction_ok", "game_state_ok", "analyst"):
            assert k in c, (c["market_id"], k)
        if c["market_id"].startswith(CORNER_PREFIXES):
            for k in ("c", "ev_gate", "ev_gate_applies", "line", "subject", "per_group"):
                assert k in c, (c["market_id"], k)
        assert c["floor_ok"] is not None


def test_run_pick_floor_holds_on_every_candidate_and_leg(run):
    floors = AM["pick_odds_floor_exclusive"]
    seen = 0
    for r, c in _cands(run):
        if c["market_id"] in floors:
            seen += 1
            assert c["floor_ok"] is (c["book_as"]["odds"] > floors[c["market_id"]]), (r["eventId"], c["market_id"])
    assert seen
    for legs in run["slips"].values():
        for x in legs:
            if x["market_id"] in floors:
                assert x["book_as"]["odds"] > floors[x["market_id"]]


def test_run_every_leg_is_eligible_and_sits_in_its_slips_rules(run):
    by = {r["eventId"]: r for r in run["records"]}
    for kind, legs in run["slips"].items():
        assert len(legs) <= P["slips"]["max_legs"][kind]
        assert len(set(_leg_ids(legs))) == len(legs)                 # one leg per fixture
        for x in legs:
            rec = by[x["eventId"]]
            c = next(c for c in rec["candidates"] if c["type_key"] == x["type_key"])
            assert D.is_eligible(c, rec), (kind, x["eventId"], x["type_key"])
            assert _is_allowed_id(x["market_id"])
            if kind == "BTTS_GG":
                assert x["market_id"] == "btts_yes"
            if kind == "GOALS_ONLY":
                assert x["market_id"] in GOAL_IDS and not rec["labels"]["cup"]
            if kind == "CORNERS_OVER":
                assert x["market_id"].startswith(CORNER_PREFIXES)
            if kind == "ELITE_BANKERS":
                assert not rec["labels"]["thin"] and not rec["labels"]["cup"]
                assert x["p_vote"] >= 0.70 and x["g"] >= 0.05 and not x["opposing_groups"]
                assert len(x["green_groups"]) == len(x["applicable_groups"]) >= 2
            if kind == "MORNING_KO":
                hm = x["kickoff_utc"][11:16]
                assert "10:00" <= hm < "14:00", hm
            if kind == "EVENING_KO":
                assert x["kickoff_utc"][11:16] >= "14:00"


def test_run_slips_are_sorted_by_R_and_never_padded(run):
    from . import selection_score as SS
    by = {r["eventId"]: r for r in run["records"]}
    for kind, legs in run["slips"].items():
        keys = []
        for x in legs:
            rec = by[x["eventId"]]
            idx = next(i for i, c in enumerate(rec["candidates"]) if c["type_key"] == x["type_key"])
            c = rec["candidates"][idx]
            # D1 (2026-10-19.3): a cap-exempt market slip ranks by p_sel x r_m;
            # the core slips stay on rank_R (TOP39 == board).
            # [2026-10-22 owner audit] XG_BACKED is a bet list, not an accumulator:
            # it ranks by expected value, then edge (directive_slips.xg_key).
            if kind == "XG_BACKED":
                keys.append((-float(c["ev"]), -float(c.get("p_sel") or 0.0), -float(c["edge"]),
                             str(c.get("market_id") or "")))
            else:
                keys.append(SS.slip_key(rec, c, idx) if SS.is_cap_exempt(kind) else D.rank_R(rec, c, idx))
        assert keys == sorted(keys), kind
    # no padding: a slip never holds a leg that the pool rules would not qualify
    top = run["slips"]["TOP39"]
    eligible_fixtures = {r["eventId"] for r in run["records"]
                         if any(D.is_eligible(c, r) for c in r["candidates"])}
    assert set(_leg_ids(top)) <= eligible_fixtures
    if len(eligible_fixtures) <= 39:
        assert set(_leg_ids(top)) == eligible_fixtures
    else:
        assert len(top) == 39


def test_run_top39_equals_the_board_and_each_fixtures_pick(run):
    assert run["board"] == run["slips"]["TOP39"]
    by = {r["eventId"]: r for r in run["records"]}
    for leg in run["board"]:
        pick = by[leg["eventId"]]["pick"]
        assert pick is not None and pick["type_key"] == leg["type_key"], leg["eventId"]
    assert [r["eventId"] for r in run["records"] if r["status"] == "PICK"]


def test_run_a_fixture_never_carries_both_a_total_over_and_a_total_under(run):
    over, under = set(AM["total_over_ids"]), set(AM["total_under_ids"])
    seen: dict[str, set] = {}
    for legs in run["slips"].values():
        for x in legs:
            seen.setdefault(x["eventId"], set()).add(x["market_id"])
    for eid, mids in seen.items():
        assert not (mids & over and mids & under), (eid, mids)
    for r in run["records"]:
        elig = {c["market_id"] for c in r.get("candidates") or [] if D.is_eligible(c, r)}
        assert not (elig & over and elig & under), (r["eventId"], elig)


def test_run_failed_sop_candidates_stay_scored_but_are_never_picked_or_slipped(run):
    failed = [(r, c) for r, c in _cands(run) if c["sop_ok"] is False]
    assert failed, "the 10-09 sidecar must contain SOP-refused candidates"
    legs = {(x["eventId"], x["type_key"]) for ls in run["slips"].values() for x in ls}
    for r, c in failed:
        assert c["sop_reasons"], (r["eventId"], c["market_id"])
        assert (r["eventId"], c["type_key"]) not in legs
        assert not (r.get("pick") and r["pick"]["type_key"] == c["type_key"])


# ── self-audit (directive_audit): clean engine output survives, board stays Top39 ──
def test_run_self_audit_is_clean_and_has_no_price_based_trim(run):
    import copy
    from . import directive_audit as DA
    res = copy.deepcopy(run)
    aud = DA.audit_method(res, _events(), "normative")
    assert aud["failed"] == [] and aud["slipTrims"] == [], aud["failed"][:3]
    assert res["slips"] == run["slips"] and res["board"] == res["slips"]["TOP39"]


def test_run_self_audit_trims_a_tampered_leg_and_keeps_board_equal_to_top39(run):
    import copy
    from . import directive_audit as DA
    res = copy.deepcopy(run)
    victim = res["slips"]["TOP39"][0]
    victim["p_vote"] = victim["p_vote"] + 0.01                       # no longer the candidate's number
    corner = next((x for x in res["slips"]["CORNERS_OVER"]), None)
    if corner is not None:
        corner["odds"] = corner["odds"] + 0.1                        # no longer the sidecar's price
    aud = DA.audit_method(res, _events(), "normative")
    trimmed = {(t["slip"], t["eventId"], t["check"]) for t in aud["slipTrims"]}
    assert ("TOP39", victim["eventId"], "LEG") in trimmed
    if corner is not None:
        assert ("CORNERS_OVER", corner["eventId"], "LEG") in trimmed
    assert res["board"] == res["slips"]["TOP39"]                     # E5: the board is always the Top39 slip
    assert len(res["slips"]["TOP39"]) == len(run["slips"]["TOP39"]) - 1
    assert (victim["eventId"], victim["type_key"]) not in {(x["eventId"], x["type_key"]) for x in res["board"]}


# ── analyst hook on the real run: VETO removes, DOWNGRADE only leaves Elite, outage passes through ──
@pytest.fixture(scope="module")
def sub_events():
    return _events()[:90]


@pytest.fixture(scope="module")
def sub_run(sub_events):
    return D.run_method(sub_events, EARLY, profile="normative", method_state=W1_STATE, date=DATE)


def test_run_analyst_veto_downgrade_and_outage(sub_run, sub_events):
    run = sub_run
    elite = run["slips"]["ELITE_BANKERS"]
    top = run["slips"]["TOP39"]
    assert top, "need at least one board leg"
    veto_leg = top[0]
    verdicts = {f"{veto_leg['eventId']}|{veto_leg['type_key']}": {"action": "VETO", "reason": "test"}}
    down_leg = elite[0] if elite else None
    if down_leg is not None and (down_leg["eventId"], down_leg["type_key"]) == (veto_leg["eventId"], veto_leg["type_key"]):
        down_leg = elite[1] if len(elite) > 1 else None
    if down_leg is not None:
        verdicts[f"{down_leg['eventId']}|{down_leg['type_key']}"] = {"action": "DOWNGRADE", "reason": "test"}
    res = D.run_method(sub_events, EARLY, profile="normative", method_state=W1_STATE, date=DATE,
                       review_fn=lambda prov: {"status": "ok", "reviewed": len(verdicts), "verdicts": verdicts})
    assert res["analyst"]["status"] == "ok" and set(res["analyst"]["verdicts"]) == set(verdicts)
    gone = (veto_leg["eventId"], veto_leg["type_key"])
    for kind, legs in res["slips"].items():
        assert gone not in {(x["eventId"], x["type_key"]) for x in legs}, kind
    assert res["board"] == res["slips"]["TOP39"]
    if down_leg is not None:
        key = (down_leg["eventId"], down_leg["type_key"])
        assert key not in {(x["eventId"], x["type_key"]) for x in res["slips"]["ELITE_BANKERS"]}
        assert key in {(x["eventId"], x["type_key"]) for x in res["slips"]["TOP39"]}   # DOWNGRADE never ranks
    # outage: the hook raising = unavailable = every leg counts as KEEP (identical to no review)
    def boom(prov):
        raise RuntimeError("analyst down")
    out = D.run_method(sub_events, EARLY, profile="normative", method_state=W1_STATE, date=DATE, review_fn=boom)
    assert out["analyst"]["status"] == "unavailable"
    assert out["slips"] == run["slips"] and out["board"] == run["board"]      # also proves determinism


def test_run_analyst_outage_reason_and_shortlist_reach_the_board(sub_events):
    """2026-10-18: Opus was 'unavailable' for three days and nothing said why. The reason
    and the shortlist size must survive into `analyst` so the report can print them."""
    why = "API Error 400 version 2.1.280 or newer is required"
    res = D.run_method(sub_events, EARLY, profile="normative", method_state=W1_STATE, date=DATE,
                       review_fn=lambda prov: {"status": "unavailable", "reviewed": 0, "shortlisted": 36,
                                               "reason": why, "verdicts": {}})
    assert res["analyst"]["status"] == "unavailable"
    assert res["analyst"]["reason"] == why and res["analyst"]["shortlisted"] == 36

    def boom(prov):
        raise RuntimeError("analyst down")
    out = D.run_method(sub_events, EARLY, profile="normative", method_state=W1_STATE, date=DATE, review_fn=boom)
    assert out["analyst"]["status"] == "unavailable" and "RuntimeError: analyst down" in out["analyst"]["reason"]


# ── reference profile: window and structure untouched ──
def test_reference_run_keeps_the_odds_window_and_has_no_seven_slips(sub_events):
    res = D.run_method(sub_events, datetime(2026, 10, 9, 14, 25, tzinfo=timezone.utc), profile="reference")
    lo, hi = P["reference_profile"]["odds_min"], P["reference_profile"]["odds_max"]
    odds = [c["odds"] for r in res["records"] for c in r.get("candidates") or []]
    assert odds and all(lo <= o <= hi for o in odds)
    assert not (set(res["slips"]) & set(SEVEN))
    assert not res.get("seven")
    assert any(c["cat"] == "Asian Handicap" for r in res["records"] for c in r.get("candidates") or [])


# ── params switches are honoured (E8) ──
def test_corners_distribution_switch_poisson_vs_negbin(monkeypatch):
    ev = _corner_ev(_corner_markets())
    nb = CS.score_corners(ev, "shin", None, None)
    assert nb["distribution"] == "negbin"
    monkeypatch.setitem(P["corners"]["slip"], "distribution", "poisson")
    po = CS.score_corners(ev, "shin", None, None)
    assert po["distribution"] == "poisson"
    c = {x["market_id"]: x for x in po["candidates"]}["cor_h_o45"]
    assert c["per_group"]["Recent5"]["p_raw"] == pytest.approx(CS.pois_over(6.0, 4.5), abs=1e-15)


def test_sop_direction_rule_switch_is_honoured(monkeypatch, sub_events):
    calls = []
    monkeypatch.setattr(D, "apply_direction_rule", lambda rec: calls.append(rec["eventId"]))
    D.run_method(sub_events[:12], EARLY, profile="normative", method_state=None, date=DATE)
    assert calls, "the direction rule must run when P.sop.direction_rule is true"
    calls.clear()
    monkeypatch.setitem(P["sop"], "direction_rule", False)
    D.run_method(sub_events[:12], EARLY, profile="normative", method_state=None, date=DATE)
    assert calls == []
