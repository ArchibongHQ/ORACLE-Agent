"""[2026-10-09 W8 / D8+D9] Grading for Both Halves (`bh_*`), match-level Goal Bounds
(`gb_match_*`) and the 2nd-half draw (`sh_draw`)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from tools.settlement.grading import MatchResult, grade_leg, unsettled_reason  # noqa: E402


def _r(ht, ft):
    return MatchResult(home_goals=ft[0], away_goals=ft[1], home_goals_ht=ht[0], away_goals_ht=ht[1])


# (HT score, FT score, 1H goals, 2H goals, "Both Halves Under 1.5 - Yes" wins?)
BH_UNDER15 = [
    ((0, 0), (0, 0), 0, 0, True),
    ((1, 0), (1, 1), 1, 1, True),     # exactly 1 in each half is still under 1.5
    ((0, 0), (1, 0), 0, 1, True),
    ((1, 1), (1, 1), 2, 0, False),    # 1H breaks the line, 2H is fine
    ((0, 0), (2, 1), 0, 3, False),    # 2H breaks the line
    ((1, 0), (3, 0), 1, 2, False),
]


@pytest.mark.parametrize("ht,ft,g1,g2,yes_wins", BH_UNDER15)
def test_bh_under15_yes_no(ht, ft, g1, g2, yes_wins):
    assert (sum(ht), sum(ft) - sum(ht)) == (g1, g2)          # the table is self-checking
    yes = grade_leg("bh_under15_yes", _r(ht, ft), odds=3.0)
    no = grade_leg("bh_under15_no", _r(ht, ft), odds=3.0)
    assert yes.outcome == ("win" if yes_wins else "loss")
    assert no.outcome == ("loss" if yes_wins else "win")     # "No" is the exact complement
    assert yes.pnl == (pytest.approx(2.0) if yes_wins else -1.0)


def test_bh_over05_needs_a_goal_in_each_half():
    assert grade_leg("bh_over05_yes", _r((1, 0), (1, 1))).outcome == "win"
    assert grade_leg("bh_over05_yes", _r((1, 0), (1, 0))).outcome == "loss"   # 2H scoreless
    assert grade_leg("bh_over05_no", _r((0, 0), (1, 0))).outcome == "win"


def test_bh_missing_ht_is_ungradable_not_zero():
    r = MatchResult(home_goals=1, away_goals=1)
    assert grade_leg("bh_under15_yes", r) is None
    assert "half-time score absent" in unsettled_reason("bh_under15_yes", r)


def test_bh_refuses_a_non_half_line():
    assert grade_leg("bh_under10_yes", _r((0, 0), (0, 0))) is None
    assert "not a half line" in unsettled_reason("bh_under10_yes", _r((0, 0), (0, 0)))


@pytest.mark.parametrize("ft,band3,band2", [
    ((0, 0), "loss", "loss"),
    ((1, 0), "loss", "loss"),      # 1 goal: neither band
    ((1, 1), "loss", "win"),       # 2 goals: only 2-5+ (Over 1.5)
    ((2, 1), "win", "win"),        # 3 goals: both (Over 2.5)
    ((4, 3), "win", "win"),        # 7 goals: bands are open-ended ("5+")
])
def test_goal_bounds_match_bands_settle_like_over_lines(ft, band3, band2):
    r = _r((0, 0), ft)
    assert grade_leg("gb_match_3_5", r).outcome == band3 == grade_leg("over25", r).outcome
    assert grade_leg("gb_match_2_5", r).outcome == band2 == grade_leg("over15", r).outcome


def test_goal_bounds_team_bands_unchanged_by_match_branch():
    assert grade_leg("gb_home_1_3", _r((0, 0), (2, 5))).outcome == "win"
    assert grade_leg("gb_away_1_3", _r((0, 0), (2, 0))).outcome == "loss"


@pytest.mark.parametrize("ht,ft,wins", [
    ((1, 0), (1, 0), True),     # 2H 0-0
    ((0, 0), (1, 1), True),     # 2H 1-1
    ((1, 1), (1, 2), False),    # 2H 0-1
    ((0, 1), (2, 1), False),    # 2H 2-0
])
def test_sh_draw_grades_on_second_half_goals_only(ht, ft, wins):
    assert grade_leg("sh_draw", _r(ht, ft)).outcome == ("win" if wins else "loss")


def test_sh_draw_missing_ht_is_ungradable():
    assert grade_leg("sh_draw", MatchResult(home_goals=1, away_goals=1)) is None
