"""Owner decisions 2026-11-30: D3 (pivot only with a clear side), D4 (lean picks off the Top 40 and the standing
slips), D5 (an Over far above the price's total is at most Medium).

Run: python -m pytest tools/test_d3_d5_2026_11_30.py -q -p no:cacheprovider
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import hfpts_slips_stats as SS
from tools import hfpts_story_market as M
from tools.test_story_market_2026_11_29 import _ctx

AH = [{"fam": "Asian Handicap", "key": f"ah|{t}|{x}", "selection": f"{t} {x}", "odds": 1.9, "p_stats": 0.5}
      for t in ("Home", "Away") for x in ("+0.5", "-0.5", "+1", "-1")]
UNDER = {"fam": "Goals O/U", "key": "u35", "selection": "Under 3.5", "odds": 1.4, "p_stats": 0.7}


def _seen():
    return {"GOALS": dict(UNDER, story="GOALS", story_name="GOALS_LOW", story_strength=0.8)}


# ------------------------------------------------------------------ D3
def test_pivot_needs_a_clear_side():
    ctx = _ctx(1.0, 0.9)                                       # gd +0.10: no clear side
    c = M.central(ctx)
    seen = _seen()
    M.apply_pivot({"home": "Home", "away": "Away"}, seen, c, ctx, AH)
    assert seen["GOALS"]["selection"] == "Under 3.5" and "no clear side" in seen["GOALS"]["pivot_note"]
    ctx = _ctx(1.25, 0.95)                                     # gd +0.30: the home side is backed
    c = M.central(ctx)
    seen = _seen()
    M.apply_pivot({"home": "Home", "away": "Away"}, seen, c, ctx, AH)
    assert "GOALS" not in seen and seen["RESULT_HANDICAP"]["story_name"] == "HOME_AH"
    assert M.PIVOT_MIN_GD == 0.25


def test_a_pivoted_lean_stays_a_lean():
    ctx = _ctx(1.25, 0.95)
    seen = {"BTTS": dict(UNDER, selection="BTTS - No", story="BTTS", story_name="LEAN_BTTS", story_strength=0.5,
                         lean=True)}
    M.apply_pivot({"home": "Home", "away": "Away"}, seen, M.central(ctx), ctx, AH)
    assert seen["RESULT_HANDICAP"]["lean"] is True


# ------------------------------------------------------------------ D4
def _leg(eid, lean=False, strength=0.9):
    return {"eventId": eid, "key": f"k{eid}", "story": "GOALS", "story_name": "LEAN_GOALS" if lean else "GOALS_HIGH",
            "story_strength": strength, "lean": lean or None, "odds": 1.8, "p_stats": 0.6, "p_stats_win": 0.6,
            "played_min": 10, "data_tier": 0}


def test_lean_picks_never_enter_the_top40_or_the_standing_slips():
    legs = [_leg("a"), _leg("b", lean=True, strength=0.99), _leg("c")]
    best, _ = SS.build_best(legs, ["GOALS"])
    assert [r["eventId"] for r in best] == ["a", "c"]
    pool = SS.standing_pool(legs)
    assert [r["eventId"] for r in pool] == ["a", "c"]
    assert [r["eventId"] for r in SS.build_top20(pool)[0]] == ["a", "c"]
    assert all(r["eventId"] != "b" for r in SS.build_target_odds(pool, "STATS_ODDS100")[0])


# ------------------------------------------------------------------ D5
def test_over_far_above_the_price_total_is_capped_at_medium():
    price = {"total": 2.6}
    over = {"story_name": "GOALS_HIGH", "selection": "Over 3 Goals"}
    assert M.over_capped({"price": price, "mu_total": 3.2}, over) is True
    assert M.over_capped({"price": price, "mu_total": 3.0}, over) is False      # within 0.5
    assert M.over_capped({"price": None, "mu_total": 4.0}, over) is False       # no price
    assert M.over_capped({"price": price, "mu_total": 3.5}, dict(over, selection="Under 3.5")) is False
    assert M.over_capped({"price": price, "mu_total": 3.5}, {"story_name": "HOME_DNB", "selection": "Over"}) is False
    legs = [{"story_name": "GOALS_HIGH", "story_strength": float(i), "over_capped": i == 9} for i in range(10)]
    M.normalise_strengths(legs)
    assert legs[9]["story_strength"] == M.OVER_CAP_STRENGTH and M.strength_band(legs[9]["story_strength"]) == "Medium"
    assert M.strength_band(legs[8]["story_strength"]) == "Strong"


def test_over_cap_fires_in_both_d1_states_through_apply_to_analysis():
    from tools.test_d1_price_blend_2026_11_30 import EVENT
    rows = [{"fam": "Goals O/U", "key": "o3", "selection": "Over 3", "odds": 1.9, "p_stats": 0.5}]
    for on, expect in ((False, True), (True, True)):
        M._BLEND_ON = on
        try:
            an = {"legs": rows, "chosen": None}
            M.apply_to_analysis(EVENT, an, lambda e: _ctx(2.6, 2.4), lambda l: True)   # 5.0 v the price's ~2.5
            assert an["chosen"]["key"] == "o3" and an["chosen"].get("over_capped") is expect
        finally:
            M._BLEND_ON = None
