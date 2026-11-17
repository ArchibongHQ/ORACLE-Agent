"""v7 Phase 2: goal-market rules (half results, handicaps, odd/even, exact goals, correct score, HT/FT, combos)."""
from __future__ import annotations

import pytest

from tools.settlement import book_as_grade as B
from tools.settlement import grading


def mr(h, a, h1, a1, **kw):
    return grading.MatchResult(home_goals=h, away_goals=a, home_goals_ht=h1, away_goals_ht=a1, **kw)


def ba(mn, sel, sp=""):
    return {"market_name": mn, "specifier": sp, "selection_desc": sel}


def out(b, r):
    g, why = B.grade_book_as(b, r, 1.9)
    return (g.outcome if g else None), why


R = mr(3, 1, 1, 1, corners=(6, 5), corners_1h=(3, 2))        # 1H 1-1, 2H 2-0

CASES = [
    (ba("1st Half - 1X2", "Draw"), R, "win"), (ba("2nd Half - 1X2", "Home"), R, "win"), (ba("2nd Half - 1X2", "Away"), R, "loss"),
    (ba("1st Half - Draw No Bet", "Home"), R, "push"), (ba("2nd Half - Draw No Bet", "Home"), R, "win"),
    (ba("1st Half - Handicap", "Home (-0.5)", "hcp=-0.5"), R, "loss"), (ba("2nd Half - Handicap", "Home (-1.5)", "hcp=-1.5"), R, "win"),
    (ba("2nd Half - Handicap", "Away (+1.5)", "hcp=1.5"), R, "loss"),
    (ba("Handicap", "Away (0:1)", "hcp=0:1"), R, "loss"),          # 3-way: away gets +1 -> 3 v 2 home wins
    (ba("Handicap", "Home (0:2)", "hcp=0:2"), R, "loss"),          # 3 v 3 -> draw
    (ba("Handicap", "Draw (0:2)", "hcp=0:2"), R, "win"),
    (ba("1st Half - Handicap", "Draw (0:1)", "hcp=0:1"), R, "loss"),  # 1-2
    (ba("Odd/Even", "Even"), R, "win"), (ba("1st Half - Odd/Even", "Odd"), R, "loss"), (ba("Home Team Odd/Even", "Odd"), R, "win"),
    (ba("2nd Half Away Total Odd/Even", "Even"), R, "win"), (ba("HT Home Total Odd/Even", "Odd"), R, "win"),
    (ba("Odd/Even Corners", "Odd"), R, "win"), (ba("1st Half - Odd/Even Corners", "Even"), R, "loss"),
    (ba("Exact Goals", "4", "variant=sr:exact_goals:6+"), R, "win"), (ba("Exact Goals", "3"), R, "loss"),
    (ba("Home Team Exact Goals", "3+"), R, "win"), (ba("1st Half - Exact Goals", "2", "variant=x"), R, "win"),
    (ba("2nd Half - Exact Goals", "2+"), R, "win"), (ba("Goal Range", "4-6"), R, "win"), (ba("Goal Range", "2-3"), R, "loss"),
    (ba("Multigoals", "1-4"), R, "win"), (ba("Home Team Multigoals", "4+"), R, "loss"), (ba("1st Half - Multigoals", "1-2"), R, "win"),
    (ba("Goal Bounds - 1st Half", "0-2"), R, "win"), (ba("Goal Bounds - 1st Half", "1-3+"), R, "win"),
    (ba("Excluded Goals - Home", "3+"), R, "loss"), (ba("Excluded Goals - Away", "0"), R, "win"),
    (ba("Correct Score", "3:1"), R, "win"), (ba("Correct Score", "1:3"), R, "loss"), (ba("1st Half - Correct Score", "1:1"), R, "win"),
    (ba("2nd Half - Correct Score", "2:0"), R, "win"), (ba("Halftime/fulltime correct score", "1:1 3:1"), R, "win"),
    (ba("Halftime/Fulltime", "Draw/Home"), R, "win"), (ba("Halftime/Fulltime", "Home/Home"), R, "loss"),
    (ba("Winning Margin", "Home by 2"), R, "win"), (ba("Winning Margin", "Home by 3+"), R, "loss"), (ba("Winning Margin", "Draw"), R, "loss"),
    (ba("Which Team To Score", "Both teams"), R, "win"), (ba("Which Team To Score", "None"), R, "loss"),
    (ba("HT Home to Win to Nil Yes/No", "Yes"), R, "loss"), (ba("2nd Half Home to Win to Nil Y/N", "Yes"), R, "win"),
    (ba("2nd Half - Away Clean Sheet", "Yes"), R, "loss"), (ba("1st Half - Home Clean Sheet", "No"), R, "win"),
    (ba("Home Highest Scoring Half", "2nd half"), R, "win"), (ba("Away Highest Scoring Half", "Equal"), R, "loss"),
    (ba("1st/2nd Half GG/NG", "Yes/No"), R, "win"), (ba("GG in Both Halves Yes/No", "Yes"), R, "loss"),
    (ba("Both Halves Over 0.5", "Yes"), R, "win"),
    (ba("1st Half - 1X2 & GG/NG", "Draw & yes"), R, "win"), (ba("2nd Half - 1X2 & Total", "Home & Over 1.5", "total=1.5"), R, "win"),
    (ba("1st Half - DC & GG/NG", "Home/Draw & Yes"), R, "win"), (ba("DC & 1st Half Both Teams Score", "Home/Draw & Yes"), R, "win"),
    (ba("DC & 2nd Half Both Teams Score", "Home/Draw & Yes"), R, "loss"),
    (ba("HT DC and Over/Under", "Home/Draw & Under 2.5", "total=2.5"), R, "win"),
    (ba("Halftime/Fulltime & Total", "Draw/Home & Over 3.5", "total=3.5"), R, "win"),
    (ba("HT/FT & 1st Half Total", "Draw/Home & Under 2.5", "total=2.5"), R, "win"),
]


@pytest.mark.parametrize("b,r,want", CASES)
def test_goal_rules(b, r, want):
    assert out(b, r) == (want, None)


def test_half_markets_need_the_half_time_score():
    got, why = out(ba("1st Half - 1X2", "Draw"), mr(2, 1, None, None))
    assert got is None and "half-time" in why


def test_corner_odd_even_needs_the_corner_count():
    got, why = out(ba("Odd/Even Corners", "Odd"), mr(2, 1, 1, 0))
    assert got is None and "corner" in why


def test_unsure_meanings_stay_unsettleable():
    for mn in ("GG/NG 2+", "No Draw Both Teams To Score Y/N", "1st H Res Or Match Res", "Home Or Any Clean Sheet"):
        got, why = out(ba(mn, "Yes"), R)
        assert got is None and why


def test_full_time_two_way_handicap_is_unchanged():
    assert out(ba("Handicap", "Home (-1.5)", "hcp=-1.5"), R) == ("win", None)
