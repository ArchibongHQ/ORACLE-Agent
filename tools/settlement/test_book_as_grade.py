"""book_as_grade: settles HFPTS `sfpt_*` legs from the booked market text; agrees with the repo grader."""
from __future__ import annotations

import pytest

from tools.settlement import book_as_grade as B
from tools.settlement import grading


def mr(h, a, h1=None, a1=None, corners=None):
    return grading.MatchResult(home_goals=h, away_goals=a, home_goals_ht=h1, away_goals_ht=a1, corners=corners)


def ba(market, sel, spec=""):
    return {"market_name": market, "specifier": spec, "selection_desc": sel}


def out(b, r, odds=1.5):
    g, why = B.grade_book_as(b, r, odds)
    return (g.outcome if g else None), why


@pytest.mark.parametrize("b,r,want", [
    (ba("Over/Under", "Over 2.5", "total=2.5"), mr(2, 1), "win"),
    (ba("Over/Under", "Under 2.5", "total=2.5"), mr(2, 1), "loss"),
    (ba("Over/Under", "Over 3", "total=3"), mr(2, 1), "push"),
    (ba("Double Chance", "Home or Draw"), mr(0, 1), "loss"),
    (ba("Double Chance", "Draw or Away"), mr(1, 1), "win"),
    (ba("Draw No Bet", "Home"), mr(1, 1), "push"),
    (ba("GG/NG", "Yes"), mr(1, 1), "win"),
    (ba("Handicap", "Home (-1)", "hcp=-1"), mr(2, 1), "push"),
    (ba("Home Team Clean Sheet", "Yes"), mr(2, 0), "win"),
    (ba("Goal Bounds", "2-3", ""), mr(2, 1), "win"),
    (ba("1st Half - Over/Under", "Over 0.5", "total=0.5"), mr(1, 0, 1, 0), "win"),
    (ba("Home To Win Either Half", "Yes"), mr(1, 2, 1, 0), "win"),
    (ba("Corners - Over/Under", "Over 9.5", "total=9.5"), mr(1, 1, corners=(6, 5)), "win"),
])
def test_known_markets(b, r, want):
    assert out(b, r)[0] == want


def test_missing_counts_and_unknown_markets_are_refused_not_guessed():
    assert out(ba("1st Half - GG/NG", "Yes"), mr(1, 1))[0] is None            # no half-time score
    assert out(ba("Corners - Over/Under", "Over 9.5", "total=9.5"), mr(1, 1))[0] is None
    assert out(ba("Anytime Goalscorer", "Someone"), mr(1, 1))[0] is None
    assert B.grade_book_as(None, mr(1, 1))[0] is None
    assert B.grade_book_as({"market_name": "1X2", "selection_desc": "nonsense"}, mr(1, 1))[0] is None


def test_pnl_uses_odds():
    g, _ = B.grade_book_as(ba("GG/NG", "Yes"), mr(1, 1), 1.8)
    assert g.outcome == "win" and g.pnl == pytest.approx(0.8)


@pytest.mark.parametrize("h,a", [(0, 0), (1, 0), (0, 2), (2, 2), (3, 1), (1, 4)])
def test_agrees_with_repo_grader_on_goal_markets(h, a):
    r = mr(h, a, 0, 0)
    for line in (0.5, 1.5, 2.5, 3.5, 2.0):
        for side, word in (("over", "Over"), ("under", "Under")):
            mine, _ = out(ba("Over/Under", f"{word} {line:g}", f"total={line:g}"), r)
            assert mine == grading.grade_asian_total(h + a, line, side)
    for mkt, repo_type in (("Double Chance", None),):
        assert out(ba(mkt, "Home or Away"), r)[0] == grading.grade_leg("dc_12", r).outcome
