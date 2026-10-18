"""§23.13 (2026-10-18.1, PR D WS9-E): one case per new grading rule.

Includes whole-line pushes and the fh_corners fix (1H corners grade on the 1H
count, never FT).
"""
from __future__ import annotations

from tools.settlement.grading import MatchResult, grade_leg, unsettled_reason

SPLIT = ((2, 0), (2, 0))  # HT 2-0 of FT 2-0... replaced per case via line=


def _r(**kw):
    base = dict(home_goals=2, away_goals=1, home_goals_ht=1, away_goals_ht=0,
                corners=(7, 3), corners_1h=(5, 1), cards=(3, 2), cards_1h=(1, 1),
                yellow=(3, 2), red=(0, 0), offsides=(1, 0), fouls=(12, 15),
                shots=(14, 11), sot=(6, 6), shots_on_target=(6, 6))
    base.update(kw)
    return MatchResult(**base)


def test_fh_corners_grades_1h_not_ft():
    # FT corners 7-3, 1H corners 5-1: 1H Over 4.5 wins on 6, loses on 10.
    assert grade_leg("fh_corners_over_4_5", _r(), line=4.5).outcome == "win"
    assert grade_leg("fh_corners_over_6_5", _r(), line=6.5).outcome == "loss"
    # old bug graded fh_ on the FT 10: Over 6.5 would have won.
    assert grade_leg("corners_over_6_5", _r(), line=6.5).outcome == "win"


def test_fh_corners_missing_1h_is_unsettleable():
    r = _r(corners_1h=None)
    assert grade_leg("fh_corners_over_4_5", r, line=4.5) is None
    assert "corners_1h" in str(unsettled_reason("fh_corners_over_4_5", r, 4.5)) or \
        unsettled_reason("fh_corners_over_4_5", r, 4.5) is not None


def test_fh_corner_handicap_grades_on_corners_1h():
    # 1H margin 4-2 = 2; FT margin 7-3 = 4. Line -2.5 must lose on 1H and
    # would win on FT — the old code read FT corners for a fh_ type.
    r = _r(corners_1h=(4, 2))
    assert grade_leg("fh_corner_handicap_home", r, line=-2.5).outcome == "loss"
    assert grade_leg("fh_corner_handicap_home", r, line=-1.5).outcome == "win"
    assert grade_leg("corner_handicap_home", r, line=-2.5).outcome == "win"
    assert grade_leg("fh_corner_handicap_home", _r(corners_1h=None), line=-1.5) is None


def test_corner_unders_and_whole_line_push():
    assert grade_leg("corners_under_10_5", _r(), line=10.5).outcome == "win"
    assert grade_leg("corners_under_9_5", _r(), line=9.5).outcome == "loss"
    assert grade_leg("corners_over_10_0", _r(), line=10.0).outcome == "push"


def test_wbh_hsh_team_both_halves():
    ht21 = ((2, 1), (0, 0))  # HT 2-1, FT 2-1: home won 1H, drew 2H
    assert grade_leg("wbh_home", _r(), line=ht21) is not None
    g = grade_leg("wbh_home", _r(home_goals=2, away_goals=1), line=((1, 0), (1, 1)))
    assert g.outcome == "loss"  # drew the 2H
    # The split is read off the result's HT score first (2026-10-18 audit), so
    # each case carries an HT consistent with its explicit split.
    g = grade_leg("wbh_home", _r(home_goals=3, away_goals=1, home_goals_ht=2, away_goals_ht=0),
                  line=((2, 0), (1, 1)))
    assert g.outcome == "loss"
    g = grade_leg("wbh_home", _r(home_goals=3, away_goals=0, home_goals_ht=2, away_goals_ht=0),
                  line=((2, 0), (1, 0)))
    assert g.outcome == "win"
    g = grade_leg("hsh_1h", _r(home_goals=3, away_goals=1, home_goals_ht=2, away_goals_ht=1),
                  line=((2, 1), (1, 0)))
    assert g.outcome == "win"
    g = grade_leg("hsh_equal", _r(home_goals=2, away_goals=0), line=((1, 0), (1, 0)))
    assert g.outcome == "win"
    g = grade_leg("team_scores_both_halves_home", _r(home_goals=2, away_goals=0), line=((1, 0), (1, 0)))
    assert g.outcome == "win"
    g = grade_leg("team_scores_both_halves_away", _r(home_goals=2, away_goals=0), line=((1, 0), (1, 0)))
    assert g.outcome == "loss"


def test_cs_wtn_wtts():
    assert grade_leg("cs_home", _r(home_goals=2, away_goals=0)).outcome == "win"
    assert grade_leg("cs_home", _r()).outcome == "loss"
    assert grade_leg("wtn_home", _r(home_goals=2, away_goals=0)).outcome == "win"
    assert grade_leg("wtn_home", _r()).outcome == "loss"  # won but conceded
    assert grade_leg("wtts_both", _r()).outcome == "win"
    assert grade_leg("wtts_home", _r()).outcome == "loss"  # both scored
    assert grade_leg("wtts_home", _r(home_goals=1, away_goals=0)).outcome == "win"


def test_cards_bookings_points_offsides_fouls():
    assert grade_leg("cards_over_4_5", _r(), line=4.5).outcome == "win"   # 5 cards
    assert grade_leg("cards_under_5_5", _r(), line=5.5).outcome == "win"
    assert grade_leg("cards_over_5_0", _r(), line=5.0).outcome == "push"  # whole line
    assert grade_leg("booking_points_over_45_5", _r(), line=45.5).outcome == "win"  # 50 pts
    assert grade_leg("offsides_over_0_5", _r(), line=0.5).outcome == "win"
    assert grade_leg("fouls_over_26_5", _r(), line=26.5).outcome == "win"  # 27 fouls
    assert grade_leg("fouls_under_27_5", _r(), line=27.5).outcome == "win"


def test_shots_sot_and_count_1x2_and_handicap():
    assert grade_leg("shots_over_24_5", _r(), line=24.5).outcome == "win"  # 25 shots
    assert grade_leg("sot_over_11_5", _r(), line=11.5).outcome == "win"    # 12 SOT
    assert grade_leg("corners_1x2_home", _r()).outcome == "win"
    assert grade_leg("corners_1x2_away", _r()).outcome == "loss"
    assert grade_leg("sot_1x2_draw", _r()).outcome == "win"  # 6-6
    assert grade_leg("corner_handicap_home", _r(), line=-3.5).outcome == "win"  # 7-3.5>3
    assert grade_leg("corner_handicap_home", _r(), line=-4.0).outcome == "push"


def test_fh_cards_grade_on_cards_1h_and_missing_counts():
    # 1H cards 1+1 = 2; FT cards 3+2 = 5. Over 2.5 must lose on the 1H count.
    assert grade_leg("fh_cards_over_2_5", _r(), line=2.5).outcome == "loss"
    assert grade_leg("fh_cards_over_1_5", _r(), line=1.5).outcome == "win"
    assert grade_leg("fh_cards_over_2_5", _r(cards_1h=None), line=2.5) is None
    assert "cards_1h" in str(unsettled_reason("fh_cards_over_2_5", _r(cards_1h=None), 2.5))
    r = _r(cards=None, yellow=None, red=None)
    assert grade_leg("cards_over_4_5", r, line=4.5) is None
    assert "cards" in unsettled_reason("cards_over_4_5", r, 4.5)


def test_hsh_tie_loses_the_1h_and_2h_legs_and_wins_equal():
    # 1H 1-0 (1 goal), 2H 1-0 (1 goal): a tied split. The book has an Equal
    # outcome, so the 1H/2H legs lose; they never push.
    split = ((1, 0), (1, 0))
    assert grade_leg("hsh_1h", _r(home_goals=2, away_goals=0), line=split).outcome == "loss"
    assert grade_leg("hsh_2h", _r(home_goals=2, away_goals=0), line=split).outcome == "loss"
    assert grade_leg("hsh_equal", _r(home_goals=2, away_goals=0), line=split).outcome == "win"


def test_count_market_type_maps_engine_ids_to_grader_rules():
    from tools.settlement import directive as D

    def mt(mid, line, side="Over 1.5"):
        return D.count_market_type({"market_id": mid, "line": line, "side": side, "cls": "N"})

    assert mt("cards_ou_o35", 3.5, "Over 3.5") == "cards_over_3_5"
    assert mt("cards_ou_u35", 3.5, "Under 3.5") == "cards_under_3_5"
    assert mt("cards_team_h_o15", 1.5) == "cards_home_over_1_5"
    assert mt("cards_1h_team_a_u05", 0.5, "Under 0.5") == "fh_cards_away_under_0_5"
    assert mt("offsides_ou_o35", 3.5, "Over 3.5") == "offsides_over_3_5"
    assert mt("fouls_team_h_u215", 21.5, "Under 21.5") == "fouls_home_under_21_5"
    assert mt("shots_ou_o225", 22.5, "Over 22.5") == "shots_over_22_5"
    assert mt("sot_ou_u85", 8.5, "Under 8.5") == "sot_under_8_5"
    assert mt("points_ou_o455", 45.5, "Over 45.5") == "booking_points_over_45_5"
    assert mt("cor_t_u85", 8.5, "Under 8.5") == "corners_under_8_5"
    assert mt("cor_1h_a_o25", 2.5) == "fh_corners_away_over_2_5"
    assert mt("cor_hcp_m05", -0.5, "Home -0.5") == "corner_handicap_home"
    assert mt("cor_1h_1x2_h", 0.0, "Home") == "fh_corners_1x2_home"
    assert mt("cor_1x2_a", 0.0, "Away") == "corners_1x2_away"
    assert mt("shots_1x2_h", 0.0, "Home") == "shots_1x2_home"
    assert mt("sot_1x2_a", 0.0, "Away") == "sot_1x2_away"
    assert mt("offsides_1x2_h", 0.0, "Home") == "offsides_1x2_home"
    assert D.count_market_type({"market_id": "ou_o25", "line": 2.5}) is None


def test_leg_spec_derives_count_types_and_the_signed_handicap_line():
    from tools.settlement import directive as D

    rec = {"eventId": "e1", "home": "H", "away": "A", "league": "L",
           "kickoff_utc": "2026-10-18T18:00:00Z", "labels": {}, "dq": {}}
    leg = D.leg_spec(rec, {"market_id": "cor_hcp_m05", "cls": "N", "line": -0.5,
                           "side": "Home -0.5", "type_key": "Corner Handicap Home -0.5",
                           "odds": 1.9}, None, {})
    assert leg["market_type"] == "corner_handicap_home" and leg["line"] == -0.5
    assert leg["grade_error"] is None
    leg = D.leg_spec(rec, {"market_id": "cards_1h_ou_o15", "cls": "N", "line": 1.5,
                           "side": "Over 1.5", "type_key": "1st Half Bookings Over 1.5",
                           "odds": 1.9}, None, {})
    assert leg["market_type"] == "fh_cards_over_1_5" and leg["line"] == 1.5
    assert leg["grade_error"] is None
