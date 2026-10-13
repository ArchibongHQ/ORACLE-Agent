"""[2026-10-04] `grading.parse_ah_line` decodes the AH digit code through the
ladder TABLE, not `digits / 100`.

The old rule read every rung as `line x 100`: `ah_home_minus25` (the -2.25
QUARTER line) graded as -0.25, `ah_home_plus05` as +0.05, `ah_away_minus1` as
-0.01. The last two failed closed (not a settleable line); -2.25 -> -0.25 was a
silent wrong settlement. The table is the engine's own (`staking.AH_ABS_LINE_BY_DIGITS`
== TS `AH_ABS_LINE_BY_DIGITS`), asserted equal here rather than trusted.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from tools.settlement import grading  # noqa: E402
from tools.oracle_engine import staking  # noqa: E402


@pytest.mark.parametrize("mt, expected", [
    ("ah_home_minus025", (-0.25, "home")),
    ("ah_away_plus025", (0.25, "away")),
    ("ah_home_plus05", (0.5, "home")),
    ("ah_away_minus075", (-0.75, "away")),
    ("ah_away_minus1", (-1.0, "away")),
    ("ah_home_minus15", (-1.5, "home")),
    ("ah_home_plus2", (2.0, "home")),
    ("ah_home_minus25", (-2.25, "home")),    # the 2.25 quarter line, NOT -0.25 / -2.5
    ("ah_away_plus25", (2.25, "away")),
    ("ah_away_minus3", (-3.0, "away")),
    ("ah_home_minus35", (-3.5, "home")),
    ("ah_home_plus250", (2.5, "home")),    # the 2026-10-07 addition: 2.5, digit code "250"
    ("ah_away_minus250", (-2.5, "away")),
    ("ah_home", (0.0, "home")),
])
def test_parse_ah_line_uses_the_ladder_table(mt, expected):
    assert grading.parse_ah_line(mt) == expected


def test_unknown_ah_digits_are_refused_not_guessed():
    assert grading.parse_ah_line("ah_home_plus6") is None
    assert grading.parse_ah_line("ah_home_plus225") is None


def test_grading_table_is_the_engine_table():
    # Settlement grades a superset of the engine pivot range (settlement-only
    # 4.0/5.0 rungs for booked legs beyond the ±2.5 pivot ladder), so the engine
    # table must be contained in the grading table with identical values.
    for key, value in staking.AH_ABS_LINE_BY_DIGITS.items():
        assert grading.AH_ABS_LINE_BY_DIGITS[key] == value


def test_minus_2_25_settles_as_a_quarter_line():
    # Home wins 2-0 on -2.25: the -2.0 half pushes, the -2.5 half loses -> half-loss.
    # Under the old -0.25 reading the same result graded a full win.
    r = grading.MatchResult(home_goals=2, away_goals=0)
    g = grading.grade_leg("ah_home_minus25", r)
    assert g is not None and g.outcome == "half-loss"
    # Whole / half rungs are settleable again (they used to read as 0.01 / 0.05).
    assert grading.unsettled_reason("ah_home_plus05", r) is None
    assert grading.grade_leg("ah_away_minus1", r).outcome == "loss"
    assert grading.grade_leg("ah_home_minus2", r).outcome == "push"
