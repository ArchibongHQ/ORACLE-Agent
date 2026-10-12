"""[2026-10-11 probe] Regression: `draw_or_over<N>` must be graded as "the match is drawn OR the total
clears N". Before the fix `_grade_full` chose the side with `"home" if startswith("home") else "away"`, so a
Draw-or-Over market was silently graded as Away-or-Over. That wrongly graded every `Draw Or Over X.5 - No`
candidate row the learning loop writes (found by re-grading all 2,737 candidates of 2026-10-11 with an
independent grader keyed on the booked selection: 10 of 10 Draw-Or-Over-No rows disagreed, 0 of ~2,600 others)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from tools.settlement import grading, learning  # noqa: E402
from tools.settlement.grading import MatchResult, grade_leg  # noqa: E402
from tools.settlement.test_learning_loop import _cand, _method  # noqa: E402


def _ft(h, a):
    return MatchResult(home_goals=h, away_goals=a)


# (score, draw_or_over25 wins?)  - the table is the definition of the market
DRAW_OR_OVER25 = [
    ((1, 1), True),    # drawn, total 2: the draw leg wins
    ((0, 0), True),    # goalless draw: still a draw
    ((2, 0), False),   # home win, total 2: neither leg
    ((0, 1), False),   # away win, total 1: neither leg (the old bug graded this like away_or_over25 -> loss, same)
    ((0, 2), False),   # away win, total 2: old bug graded this as a WIN (away won)
    ((3, 1), True),    # home win but total 4 > 2.5: the over leg wins
    ((2, 2), True),    # both legs
]


@pytest.mark.parametrize("score,wins", DRAW_OR_OVER25)
def test_draw_or_over25_is_a_draw_or_total_union(score, wins):
    g = grade_leg("draw_or_over25", _ft(*score), odds=2.0)
    assert g.outcome == ("win" if wins else "loss")


def test_old_bug_case_away_win_two_goals_is_not_a_draw_or_over_win():
    assert grade_leg("draw_or_over25", _ft(0, 2)).outcome == "loss"
    assert grade_leg("away_or_over25", _ft(0, 2)).outcome == "win"      # the away market is unchanged


def test_side_or_total_helper_accepts_draw():
    assert grading.grade_side_or_total(1, 1, "draw", 2.5) == "win"
    assert grading.grade_side_or_total(1, 0, "draw", 2.5) == "loss"
    assert grading.grade_side_or_total(1, 0, "home", 0.5) == "win"      # helper callers elsewhere unchanged


def test_learning_row_for_draw_or_over_no_uses_the_draw_leg():
    """`Draw Or Over 2.5 - No` ships no contract_market_type; the learning loop derives it from the
    engine market_id (`ord25_no`) and grades the Yes leg then flips it."""
    c = _cand("Draw Or Over Draw or Over 2.5 - No", "Draw Or Over X.5", "total=2.5", "No", 3.0, None)
    c.pop("contract_market_type")
    c["market_id"] = "ord25_no"
    m = _method()
    m["records"][0]["candidates"] = [c]
    drawn = {"results": [{"event_id": "sr:match:1", "home": "Alpha FC", "away": "Beta FC",
                          "home_goals": 1, "away_goals": 1, "home_goals_ht": 0, "away_goals_ht": 0}]}
    away_win = {"results": [{"event_id": "sr:match:1", "home": "Alpha FC", "away": "Beta FC",
                             "home_goals": 0, "away_goals": 2, "home_goals_ht": 0, "away_goals_ht": 1}]}
    for res, expected in ((drawn, 0), (away_win, 1)):        # drawn -> "Yes" wins -> "No" loses
        rows, _ = learning.build_rows(m, "2026-10-09", recorded=res)
        (row,) = [r for r in rows if r["eventId"] == "sr:match:1"]
        assert row["outcome"] == expected, (res["results"][0]["home_goals"], row)
