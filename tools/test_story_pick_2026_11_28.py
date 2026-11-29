"""Owner 2026-11-28: "combined data analysed, mapped to a story and bet market, selecting the one that
reflects the data the most; no cap and guard rules should affect it".

Three behaviours are pinned here, each with the failure it prevents:

1. best_line(mode="edge") returns the line with the highest expected return (p_stats x odds - 1).
   The old rule returned the highest-probability line, which on any goals fixture is Over 0.5 - so a
   fixture the model expects to produce 3.2 goals was expressed as "Over 0.5", the one line that says
   nothing about the data. Ranking by delta_p instead of EV is not enough: delta_p is an absolute
   probability gap, so it still favours the shortest line (test_edge_mode_uses_expected_return_...).
2. story_of(combos=True) gives a combined market a story instead of "priced and logged only".
   The owner's own board contains "Away or Over 2.5" legs, which the engine could never pick.
3. gate_ok with gate_min_p 0 / gate_max_edge 1 lets a priced line through regardless of its chance
   or its distance above the fair price, including a leg with no fair price at all (player shots).
"""

from tools import hfpts_stats_story as S


def _leg(**kw):
    base = {"p_stats": 0.5, "p_fair": 0.5, "delta_p": 0.0, "story": "GOALS"}
    base.update(kw)
    return base


# ---------------------------------------------------------------- 1. line pick

def test_edge_mode_chooses_the_line_the_data_supports_not_the_shortest_line():
    # A 3.2-goal fixture: Over 0.5 is near-certain and Over 2.5 is the line the model actually backs.
    over05 = _leg(p_stats=0.94, p_fair=0.93, delta_p=0.01, odds=1.06)
    over25 = _leg(p_stats=0.58, p_fair=0.50, delta_p=0.08, odds=1.85)
    over35 = _leg(p_stats=0.44, p_fair=0.44, delta_p=0.00, odds=2.30)
    cands = [over05, over25, over35]
    assert S.best_line(cands, 0.03, "edge") is over25
    # The old rule is preserved and still returns the shortest line.
    assert S.best_line(cands, 0.03, "chance") is over05


def test_edge_mode_is_the_default_off_path_and_keeps_the_old_tie_window():
    a = _leg(p_stats=0.60, delta_p=0.02)
    b = _leg(p_stats=0.58, delta_p=0.05)
    # No mode argument = "chance": b is inside the 0.03 window, and has the larger delta_p.
    assert S.best_line([a, b], 0.03) is b
    # Outside the window the old rule ignores b entirely.
    c = _leg(p_stats=0.60, delta_p=0.02)
    d = _leg(p_stats=0.50, delta_p=0.09)
    assert S.best_line([c, d], 0.03) is c
    assert S.best_line([c, d], 0.03, "edge") is d


def test_edge_mode_never_prefers_a_leg_with_no_edge_number():
    no_dp = _leg(p_stats=0.70, delta_p=None)
    with_dp = _leg(p_stats=0.40, delta_p=0.01)
    assert S.best_line([no_dp, with_dp], 0.03, "edge") is with_dp


def test_edge_mode_uses_expected_return_not_the_absolute_gap():
    """The failure this prevents, taken from the 2026-11-28 slate.

    A 1.18 line with p 0.854 (fair 0.815) has the larger delta_p (3.9 points vs
    2.9) but returns -0.1% per stake. The 1.83 line with p 0.557 (fair 0.528)
    returns +2.0%. Ranking by delta_p picks the 1.18 line - the "board is all
    1.2x" complaint - so the ranking must be EV.
    """
    short = _leg(p_stats=0.854, p_fair=0.815, delta_p=0.039, odds=1.18)
    long_ = _leg(p_stats=0.557, p_fair=0.528, delta_p=0.029, odds=1.83)
    assert S.best_line([short, long_], 0.03, "edge") is long_
    # ranking by the raw gap is what produced the short board; kept as the counter-example
    assert max([short, long_], key=lambda c: c["delta_p"]) is short


def test_edge_mode_prefers_the_positive_return_line_over_a_negative_one():
    worse_short = _leg(p_stats=0.823, p_fair=0.780, delta_p=0.043, odds=1.20)   # EV -1.2%
    better_long = _leg(p_stats=0.676, p_fair=0.633, delta_p=0.043, odds=1.48)   # EV  0.0%
    assert S.best_line([worse_short, better_long], 0.03, "edge") is better_long


def test_empty_candidate_list_is_still_none_in_both_modes():
    assert S.best_line([], 0.03, "edge") is None
    assert S.best_line([], 0.03) is None


# ---------------------------------------------------------------- 2. combos

def test_a_combined_market_gets_a_story_when_combos_are_on():
    leg = {"book_as": {"market_name": "Away or Over 2.5", "selection_desc": "Yes"}, "mid": 11}
    story, why = S.story_of(leg, True)
    assert why is None
    assert story == "GOALS"


def test_a_combined_market_is_still_refused_by_default():
    leg = {"book_as": {"market_name": "Away or Over 2.5", "selection_desc": "Yes"}, "mid": 11}
    story, why = S.story_of(leg)
    assert story is None
    assert "never picked" in why


def test_combo_story_follows_the_goals_clause_then_btts_then_result():
    assert S._combo_story("Home or Over 3.5") == "GOALS"
    assert S._combo_story("Both Teams To Score or Over 2.5") == "GOALS"
    assert S._combo_story("Both Teams To Score & Home") == "BTTS"
    assert S._combo_story("Home Win or Draw") == "RESULT_HANDICAP"


def test_win_either_half_is_a_result_story_not_a_combo():
    leg = {"book_as": {"market_name": "Away Team to Win Either Half", "selection_desc": "Yes"}, "mid": 5}
    assert S.story_of(leg)[0] == "RESULT_HANDICAP"


# ---------------------------------------------------------------- 3. gate off

OPEN = {"gate_min_p": 0, "gate_max_edge": 1, "gate_floor_exempt_stories": []}
SHUT = {"gate_min_p": 0.60, "gate_max_edge": 0.15, "gate_floor_exempt_stories": []}


def test_open_gate_admits_a_long_price_line_the_old_floor_refused():
    leg = _leg(p_stats=0.44, p_fair=0.44, p_stats_raw=0.44, delta_p=0.0)
    assert S.gate_ok(leg, SHUT) is False      # 44% is below the old 60% floor
    assert S.gate_ok(leg, OPEN) is True


def test_open_gate_admits_a_big_model_edge_the_old_cap_refused():
    leg = _leg(p_stats=0.80, p_fair=0.55, p_stats_raw=0.80, delta_p=0.25)
    assert S.gate_ok(leg, SHUT) is False      # 25 points above fair is over the 15-point cap
    assert S.gate_ok(leg, OPEN) is True


def test_open_gate_admits_a_leg_with_no_fair_price():
    leg = _leg(p_stats=0.35, p_fair=None, p_stats_raw=0.35, delta_p=None)
    assert S.gate_ok(leg, SHUT) is False
    assert S.gate_ok(leg, OPEN) is True


def test_open_gate_still_refuses_a_leg_the_model_never_priced():
    # Not a guard: a leg with no model chance has nothing to select on.
    leg = _leg(p_stats=None, p_fair=0.5, delta_p=None)
    assert S.gate_ok(leg, OPEN) is False


# ---------------------------------------------------------------- 4. the band

def test_the_band_no_longer_refuses_the_owners_125_legs():
    band = {"leg_odds_min": 1.01, "leg_odds_max": 5.0, "cs_mids": ["551"], "cs_leg_odds_max": 15.0,
            "market_floors": {"goals_over_1_5": 1.01, "team_over_0_5": 1.01}}
    leg = {"mid": 11, "odds": 1.25, "story": "BTTS", "book_as": {"market_name": "Double Chance"}}
    assert S.in_band(leg, band) is True
    # The old floor is what refused them.
    old = dict(band, leg_odds_min=1.26)
    assert S.in_band(leg, old) is False


def test_the_band_still_refuses_an_unbookable_price():
    band = {"leg_odds_min": 1.01, "leg_odds_max": 5.0, "cs_mids": ["551"], "cs_leg_odds_max": 15.0}
    assert S.in_band({"mid": 11, "odds": 1.00, "book_as": {}}, band) is False
    assert S.in_band({"mid": 11, "odds": 12.0, "book_as": {}}, band) is False
