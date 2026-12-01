"""Owner decisions 2026-11-30: (2) AH_CUSHION lowered to 0.25 so a side backed by 0.25-0.35 goals can pivot;
(3) the pivot does not rest on the goal difference alone - below PIVOT_MIN_GD a combined side score (defence, form,
table, rotation, availability, Elo, head to head, ...) chooses the side, every factor shown on the pick and Board 2.

Run: python -m pytest tools/test_pivot_multifactor_2026_11_30.py -q -p no:cacheprovider
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import hfpts_story_board as SB
from tools import hfpts_story_market as M
from tools import render_story_board as R
from tools.test_story_market_2026_11_29 import _ctx

UNDER = {"fam": "Goals O/U", "key": "u35", "selection": "Under 3.5", "odds": 1.4, "p_stats": 0.7}
DNB = [{"fam": "DNB / No Bet", "key": "dnb|h", "selection": "Home Draw No Bet", "odds": 1.7, "p_stats": 0.55},
       {"fam": "DNB / No Bet", "key": "dnb|a", "selection": "Away Draw No Bet", "odds": 2.1, "p_stats": 0.45}]
AH = [{"fam": "Asian Handicap", "key": f"ah|{t}|{x}", "selection": f"{t} {x}", "odds": 1.9, "p_stats": 0.5}
      for t in ("Home", "Away") for x in ("+0.5", "-0.5")]


def _seen():
    return {"GOALS": dict(UNDER, story="GOALS", story_name="GOALS_LOW", story_strength=0.8, key_data={"x": "1"})}


def _side(pos, pts, gf, ga, v_gf, v_ga, last5, rot, venue):
    return {"pos": pos, "points": pts, "played": 10, "gf": gf, "ga": ga,
            "venue": {venue: {"gf": v_gf, "ga": v_ga, "played": 5, "points": pts // 2}}}, \
        {"last5": last5}, {"rotation_risk": rot}


def _event(home_good=True):
    """Home: 0.8 conceded per home game, WWWDW, 2.2 points a game; away: 1.6 conceded per away game, LLDLL, away rotating."""
    good = _side(2, 22, 18, 8, 9, 4, "WWWDW", False, "home")
    bad = _side(15, 9, 10, 17, 4, 8, "LLDLL", True, "away")
    h, a = (good, bad) if home_good else (_side(15, 9, 10, 17, 4, 8, "LLDLL", True, "home"),
                                         _side(2, 22, 18, 8, 9, 4, "WWWDW", False, "away"))
    st = {"standings": {"home": h[0], "away": a[0]}, "form": {"home": h[1], "away": a[1]},
          "congestion": {"home": h[2], "away": a[2]}}
    return {"eventId": "e1", "home": "Home", "away": "Away", "league": "L", "kickoff_utc": "2026-11-30T15:00:00Z",
            "stats": st}


def _pivot(ctx, ev, rows):
    c = M.central(ctx, ev)
    seen = _seen()
    M.apply_pivot(ev, seen, c, ctx, rows)
    return seen


# ------------------------------------------------------------------ (2) cushion
def test_cushion_lets_a_025_to_035_side_reach_its_zero_line():
    assert M.AH_CUSHION == M.PIVOT_MIN_GD == 0.25
    seen = _pivot(_ctx(1.30, 1.00), {"home": "Home", "away": "Away"}, DNB)      # gd +0.30, only DNB priced
    assert "GOALS" not in seen and seen["RESULT_HANDICAP"]["selection"] == "Home Draw No Bet"


def test_dnb_never_replaces_a_priced_minus_half_line_the_side_clears():
    seen = _pivot(_ctx(1.60, 0.80), {"home": "Home", "away": "Away"}, DNB + AH)  # gd +0.80: -0.5 clears by 0.30
    assert seen["RESULT_HANDICAP"]["selection"] == "Home -0.5"


# ------------------------------------------------------------------ (3) combined side score
def test_side_score_votes_from_the_combined_data_and_explains_it():
    ctx, ev = _ctx(1.10, 1.00), _event()
    ss = M.side_score(M.central(ctx, ev), ctx, ev)
    got = {x["factor"]: x["side"] for x in ss["factors"]}
    assert got == {"defence": "HOME", "attack": "HOME", "form": "HOME", "table": "HOME", "rotation": "HOME",
                   "goal models": "HOME"}
    assert ss["side"] == "HOME" and ss["net"] >= M.SIDE_MARGIN
    txt = M.side_text(ss, "Home", "Away")
    assert "Home better defence (0.8 v 1.6 conceded per game" in txt and "Away may rotate" in txt
    assert "Home won 4 of last 5" in txt


def test_missing_data_is_no_vote():
    ctx = _ctx(1.10, 1.00)
    ss = M.side_score(M.central(ctx, {"home": "Home", "away": "Away"}), ctx, {"home": "Home", "away": "Away"})
    assert [x["factor"] for x in ss["factors"]] == ["goal models"] and ss["net"] < M.SIDE_MARGIN


def test_no_clear_gd_pivots_on_the_combined_score_with_the_factors_shown():
    ctx, ev = _ctx(1.10, 1.00), _event()                       # gd +0.10: below PIVOT_MIN_GD
    seen = _pivot(ctx, ev, DNB + AH)
    assert "GOALS" not in seen
    got = seen["RESULT_HANDICAP"]
    # 0.10 + 0.30 (capped score adjustment) = 0.40: the 0 line (DNB) clears by 0.15, -0.5 does not
    assert got["selection"] == "Home Draw No Bet" and got["story_name"] == "HOME_AH" and got["pivot_from"] == "Under 3.5"
    assert "better defence" in got["key_data"]["Side backed"] and got["key_data"]["x"] == "1"
    assert "Home backed (combined score" in got["rationale"] and "Away may rotate" in got["rationale"]
    assert got["side_net"] >= M.SIDE_MARGIN and got["side_factors"]


def test_combined_score_can_back_the_side_the_gd_leans_against():
    ctx, ev = _ctx(1.10, 1.00), _event(home_good=False)        # gd +0.10 home, but every other factor backs Away
    got = _pivot(ctx, ev, DNB + AH)["RESULT_HANDICAP"]
    assert got["story_name"] == "AWAY_AH" and got["selection"] in ("Away +0.5", "Away Draw No Bet")


def test_combined_path_never_reaches_the_minus_half_line():
    assert M.PIVOT_MIN_GD + M.SIDE_GD_CAP < 0.5 + M.AH_CUSHION


def test_unclear_combined_score_keeps_the_under_with_the_reason_on_board2():
    ctx = _ctx(1.10, 1.00)
    ev = {"eventId": "e1", "home": "Home", "away": "Away", "league": "L", "kickoff_utc": "2026-11-30T15:00:00Z"}
    seen = _pivot(ctx, ev, DNB + AH)
    leg = seen["GOALS"]
    assert leg["selection"] == "Under 3.5" and "no clear side" in leg["pivot_note"] and "combined score" in leg["pivot_note"]
    assert "Side backed" in leg["key_data"]
    leg.update(rationale="r", caveats=[], story_label="Few goals")
    board = SB.build("2026-11-30", "2026-11-30T05:30:00Z", [ev], {"e1": {"chosen": leg, "story_legs": [leg]}}, {},
                     {"STATS_GOALS": [{"eventId": "e1", "key": "u35"}]}, "v")
    assert board["counts"]["pivot_kept"] == 1 and "combined score" in R.render(board)


def test_clear_gd_but_combined_data_strongly_against_pivots_to_the_side_the_other_data_backs():
    ctx, ev = _ctx(1.40, 1.00), _event(home_good=False)        # gd +0.40 home, every other factor backs Away
    got = _pivot(ctx, ev, DNB + AH)["RESULT_HANDICAP"]
    assert got["story_name"] == "AWAY_AH" and got["selection"] == "Away +0.5"
    assert "the other data backs Away" in got["chosen_by"] and "Away backed" in got["key_data"]["Side backed"]


def test_conflict_with_no_priced_protective_line_keeps_the_under_with_the_reason():
    ctx, ev = _ctx(1.40, 1.00), _event(home_good=False)
    leg = _pivot(ctx, ev, [r for r in DNB + AH if "+0.5" not in r["selection"] and "Draw No Bet" not in r["selection"]])["GOALS"]
    assert "no priced handicap line fits Away" in leg["pivot_note"]


def test_clear_gd_pivot_lists_the_supporting_factors():
    ctx, ev = _ctx(1.40, 1.00), _event()
    got = _pivot(ctx, ev, DNB + AH)["RESULT_HANDICAP"]
    assert got["selection"] == "Home Draw No Bet" and "Home backed" in got["key_data"]["Side backed"]
