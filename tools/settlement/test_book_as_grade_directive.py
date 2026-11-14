"""book_as_grade: the 2026-11-02 directive markets (Goal Bounds bands, Excluded Goals, 1X2 - 1UP, Next Goal)."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from tools.settlement import book_as_grade as B
from tools.settlement import grading


def mr(h, a, h1=None, a1=None, **extra):
    return grading.MatchResult(home_goals=h, away_goals=a, home_goals_ht=h1, away_goals_ht=a1)


def tl(h, a, h1=None, a1=None, **extra):
    """MatchResult-shaped record carrying the optional goal-timeline fields."""
    return SimpleNamespace(home_goals=h, away_goals=a, home_goals_ht=h1, away_goals_ht=a1, corners=None, **extra)


def ba(market, sel, spec=""):
    return {"market_name": market, "specifier": spec, "selection_desc": sel}


def out(b, r):
    g, why = B.grade_book_as(b, r, 1.5)
    return (g.outcome if g else None), why


@pytest.mark.parametrize("market,sel,h,a,want", [
    ("Goal Bounds", "3-5+", 2, 1, "win"), ("Goal Bounds", "3-5+", 1, 1, "loss"), ("Goal Bounds", "3-5+", 4, 1, "win"),
    ("Goal Bounds", "3-5+", 0, 0, "loss"), ("Goal Bounds", "3-5+", 6, 2, "win"),
    ("Goal Bounds", "2-5+", 1, 1, "win"), ("Goal Bounds", "2-5+", 1, 0, "loss"), ("Goal Bounds", "2-5+", 0, 0, "loss"),
    ("Goal Bounds - Home", "1-3+", 1, 0, "win"), ("Goal Bounds - Home", "1-3+", 0, 2, "loss"),
    ("Goal Bounds - Home", "1-3+", 5, 1, "win"), ("Goal Bounds - Away", "1-3+", 4, 1, "win"),
    ("Goal Bounds - Away", "1-3+", 2, 0, "loss"), ("Goal Bounds - Away", "1-3+", 0, 0, "loss"),
])
def test_goal_bounds_bands(market, sel, h, a, want):
    assert out(ba(market, sel), mr(h, a))[0] == want


@pytest.mark.parametrize("sel,h,a,want", [
    ("0", 0, 0, "loss"), ("0", 1, 0, "win"), ("0", 2, 2, "win"),
    ("1", 1, 0, "loss"), ("1", 0, 1, "loss"), ("1", 0, 0, "win"), ("1", 2, 2, "win"), ("1", 4, 1, "win"),
    ("5+", 2, 2, "win"), ("5+", 4, 1, "loss"), ("5+", 6, 0, "loss"),
])
def test_excluded_goals_uses_total_goals(sel, h, a, want):
    assert out(ba("Excluded Goals", sel), mr(h, a))[0] == want


def test_excluded_goals_needs_no_half_time_and_refuses_garbage():
    assert out(ba("Excluded Goals", "1"), mr(1, 0))[0] == "loss"
    assert out(ba("Excluded Goals", "x"), mr(1, 0))[0] is None


@pytest.mark.parametrize("sel,r,want", [
    ("Home", mr(2, 1), "win"),                    # won -> led at some point
    ("Away", mr(0, 1), "win"),
    ("Home", mr(1, 2, 1, 0), "win"),              # led at HT, lost
    ("Away", mr(2, 2, 0, 1), "win"),              # led at HT, drew
    ("Home", mr(0, 0, 0, 0), "loss"),             # nobody scored
    ("Home", mr(0, 2, 0, 1), "loss"),             # scored nothing: cannot have led
    ("Away", mr(3, 0), "loss"),
    ("Home", mr(1, 2, 0, 1), "loss"),             # 0-1 at HT, 2H 1-1 can only level it: never ahead (v6 0.2)
])
def test_1up_settleable(sel, r, want):
    assert out(ba("1X2 - 1UP", sel), r)[0] == want


@pytest.mark.parametrize("sel,r", [
    ("Home", mr(1, 1, 0, 0)),                     # may have led 1-0 in the 2nd half
    ("Home", mr(2, 3, 0, 1)),                     # trailed 0-1 at HT; 2H could run 2-0 first then 0-2 -> led, or not: unknown
    ("Away", mr(2, 2, 1, 1)),
    ("Home", mr(1, 1)),                           # no HT either
    ("Home", mr(2, 3)),
])
def test_1up_unsettleable_without_timeline(sel, r):
    g, why = out(ba("1X2 - 1UP", sel), r)
    assert g is None and why


def test_1up_uses_timeline_when_present():
    assert out(ba("1X2 - 1UP", "Home"), tl(1, 1, 0, 0, ever_led=(True, False)))[0] == "win"
    assert out(ba("1X2 - 1UP", "Away"), tl(1, 1, 0, 0, ever_led=(True, False)))[0] == "loss"
    assert out(ba("1X2 - 1UP", "Home"), tl(2, 3, 0, 1, ever_led=(False, True)))[0] == "loss"


@pytest.mark.parametrize("sel,r,want", [
    ("None", mr(0, 0), "win"), ("Home", mr(0, 0), "loss"), ("Away", mr(0, 0), "loss"),
    ("Home", mr(1, 0), "win"), ("Away", mr(1, 0), "loss"), ("None", mr(1, 0), "loss"),
    ("Away", mr(0, 3), "win"), ("Home", mr(0, 3), "loss"),
    ("None", mr(2, 2), "loss"), ("None", mr(4, 1), "loss"),
])
def test_next_goal_settleable(sel, r, want):
    assert out(ba("Next Goal", sel, "goalnr=1"), r)[0] == want


@pytest.mark.parametrize("sel", ["Home", "Away"])
@pytest.mark.parametrize("r", [mr(2, 2, 1, 1), mr(1, 1)])
def test_next_goal_unsettleable_when_both_scored_without_timeline(sel, r):
    g, why = out(ba("Next Goal", sel, "goalnr=1"), r)
    assert g is None and why


def test_next_goal_uses_first_goal_side_when_present():
    assert out(ba("Next Goal", "Home", "goalnr=1"), tl(2, 2, 1, 1, first_goal_side="home"))[0] == "win"
    assert out(ba("Next Goal", "Away", "goalnr=1"), tl(4, 1, 2, 0, first_goal_side="home"))[0] == "loss"
    assert out(ba("Next Goal", "Away", "goalnr=1"), tl(1, 1, first_goal_side="away"))[0] == "win"


def test_next_goal_other_goal_numbers_or_missing_specifier_refused():
    assert out(ba("Next Goal", "Home", "goalnr=2"), mr(2, 0))[0] is None
    assert out(ba("Next Goal", "Home", ""), mr(2, 0))[0] is None


@pytest.mark.parametrize("sel,h,a,h1,a1,want", [
    ("0", 2, 1, 0, 0, "loss"), ("0", 2, 1, 1, 0, "win"), ("1", 2, 1, 1, 0, "loss"), ("1", 2, 1, 2, 0, "win"),
    ("3+", 4, 1, 2, 1, "loss"), ("3+", 4, 1, 1, 1, "win"),
])
def test_first_half_excluded_goals_keeps_its_half_time_rule(sel, h, a, h1, a1, want):
    """Regression: 'Excluded Goals - 1st Half' (market 810002) is graded on first-half goals, not on the full-time total."""
    assert out(ba("Excluded Goals - 1st Half", sel), mr(h, a, h1, a1))[0] == want
    assert out(ba("Excluded Goals - 1st Half", sel), mr(h, a))[0] is None      # no half-time score: refused, never guessed


@pytest.mark.parametrize("sel,r,want", [
    ("Home", mr(2, 2, 1, 0), "win"),     # only home had scored by half time -> home scored first
    ("Away", mr(2, 2, 1, 0), "loss"),
    ("Away", mr(1, 3, 0, 2), "win"),
])
def test_next_goal_uses_half_time_when_only_one_side_had_scored(sel, r, want):
    assert out(ba("Next Goal", sel, "goalnr=1"), r)[0] == want


def test_next_goal_still_unsettleable_when_both_scored_by_half_time():
    assert out(ba("Next Goal", "Home", "goalnr=1"), mr(2, 2, 1, 1))[0] is None
