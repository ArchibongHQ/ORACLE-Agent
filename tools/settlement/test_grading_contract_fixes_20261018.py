"""[2026-10-18 audit follow-up] count 1X2 sides, the ONE field per shots stat,
and booking points with a second-yellow dismissal (hand-computed)."""
from __future__ import annotations

from tools.settlement import directive as D
from tools.settlement.grading import MatchResult, grade_leg, unsettled_reason


def _mt(mid, side):
    return D.count_market_type({"market_id": mid, "line": 0.0, "side": side, "cls": "N"})


def test_count_1x2_home_away_draw_map_to_their_own_keys():
    assert _mt("cor_1x2_h", "Home") == "corners_1x2_home"
    assert _mt("cor_1x2_a", "Away") == "corners_1x2_away"
    assert _mt("cor_1x2_d", "Draw") == "corners_1x2_draw"      # was graded as _away
    assert _mt("cards_1x2_x", "X") == "cards_1x2_draw"
    assert _mt("offsides_1x2_h", "Home") == "offsides_1x2_home"
    assert _mt("cor_1h_1x2_d", "Draw") == "fh_corners_1x2_draw"


def test_count_1x2_unknown_side_is_unsettleable_never_away():
    assert _mt("cor_1x2_h", "") is None
    assert _mt("shots_1x2_a", "Over 1.5") is None


def test_draw_key_grades_the_tie_outcome():
    r = MatchResult(home_goals=1, away_goals=1, corners=(5, 5))
    assert grade_leg("corners_1x2_draw", r).outcome == "win"
    assert grade_leg("corners_1x2_away", r).outcome == "loss"


def _shots(**kw):
    base = dict(home_goals=1, away_goals=0)
    base.update(kw)
    return MatchResult(**base)


def test_shots_1x2_reads_total_shots_and_sot_1x2_reads_shots_on_target():
    # Home has MORE total shots (15-9) but FEWER on target (3-5).
    r = _shots(shots=(15, 9), sot=(3, 5))
    assert grade_leg("shots_1x2_home", r).outcome == "win"
    assert grade_leg("shots_1x2_away", r).outcome == "loss"
    assert grade_leg("sot_1x2_away", r).outcome == "win"
    assert grade_leg("sot_1x2_home", r).outcome == "loss"


def test_sot_falls_back_to_match_result_shots_on_target_only():
    r = _shots(shots_on_target=(2, 6))
    assert grade_leg("sot_1x2_away", r).outcome == "win"
    assert grade_leg("sot_over_7_5", r, line=7.5).outcome == "win"
    # total shots never borrow the SOT pair
    assert grade_leg("shots_1x2_home", r) is None
    assert "total-shots" in unsettled_reason("shots_over_7_5", r, 7.5)


def test_match_details_only_result_settles_shots_and_sot_totals():
    # The old guard demanded `shots_on_target` for both, so a result carrying
    # only the match_details pairs (`shots`, `sot`) was always unsettleable.
    r = _shots(shots=(14, 11), sot=(6, 6))
    assert unsettled_reason("shots_over_24_5", r, 24.5) is None
    assert grade_leg("shots_over_24_5", r, line=24.5).outcome == "win"      # 25
    assert grade_leg("sot_under_12_5", r, line=12.5).outcome == "win"       # 12
    assert grade_leg("sot_over_12_0", r, line=12.0).outcome == "push"
    assert "shots-on-target" in unsettled_reason("sot_over_1_5", _shots(shots=(1, 1)), 1.5)


def _cards(**kw):
    # sr:match 66887092: home 2 yellows; away 2 yellows + 1 yellow/red (a
    # second yellow). Parsed: yellow (2, 2), red (0, 1), cards (2, 3).
    base = dict(home_goals=1, away_goals=0, yellow=(2, 2), red=(0, 1), cards=(2, 3))
    base.update(kw)
    return MatchResult(**base)


def test_booking_points_second_yellow_is_35_for_that_player():
    r = _cards()
    # home 2*10 = 20; away 2*10 + 1*25 = 45 (10 for the other booked player +
    # 35 for the player sent off on two yellows); total 65.
    assert grade_leg("booking_points_over_64_5", r, line=64.5).outcome == "win"
    assert grade_leg("booking_points_under_65_5", r, line=65.5).outcome == "win"
    assert grade_leg("booking_points_over_65_0", r, line=65.0).outcome == "push"
    assert grade_leg("booking_points_away_over_44_5", r, line=44.5).outcome == "win"
    assert grade_leg("booking_points_home_under_20_5", r, line=20.5).outcome == "win"


def test_bookings_second_yellow_red_is_three():
    # [2026-11-17] SportyBet Bookings: yellow 1, red 2, the second yellow behind the red not counted.
    # home 2 yellows = 2; away 2 yellows + red = 2 + 2 = 4 (the sent-off player is 1 + 2 = 3); total 6.
    r = _cards()
    assert grade_leg("cards_over_5_5", r, line=5.5).outcome == "win"        # 6
    assert grade_leg("cards_under_6_5", r, line=6.5).outcome == "win"
    assert grade_leg("cards_away_over_3_5", r, line=3.5).outcome == "win"   # 4
    assert grade_leg("cards_1x2_away", r).outcome == "win"
    assert grade_leg("cards_over_5_5", _cards(yellow=None), line=5.5) is None   # no colour split: never guessed


def test_booking_points_need_the_colour_split():
    r = _cards(yellow=None)
    assert grade_leg("booking_points_over_64_5", r, line=64.5) is None
    assert "yellow/red" in unsettled_reason("booking_points_over_64_5", r, 64.5)
