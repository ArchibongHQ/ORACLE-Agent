"""WP1 (METHOD_VERSION 2026-10-13.1) settlement mirror tests - offline, synthetic.

The new WP1 markets (Total Over 0.5 `over05`, 1st Half Over 0.5 `fh_over05`, Under 3.5
`under35`, Under 4.5 `under45`, Goal Bounds `gb_home_2_5` / `gb_away_2_5` / `gb_match_1_5`)
grade through the existing rules, and the thirteenth slip BHU15_NO settles like any other
slip (known kind, label, verdict, panel row).

Run: `python -m pytest tools/settlement/test_directive_wp1.py -q`
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from tools import settle_daily as sd  # noqa: E402
from tools.settlement import directive, panel  # noqa: E402
from tools.settlement.test_directive_settlement import (  # noqa: E402
    cand, method, mirror_booking, rec, results)


def settle(m, res, **kw):
    return sd.settle_method(m, "2026-10-09", recorded=res, **kw)


WP1_GRADE_CASES = [
    # (type_key, contract, FT, HT, expected letter)
    ("Over 0.5", "over05", (1, 0), (0, 0), "W"),
    ("Over 0.5", "over05", (0, 0), (0, 0), "L"),
    ("1st Half Over 0.5", "fh_over05", (2, 1), (1, 0), "W"),   # grades the 1H window
    ("1st Half Over 0.5", "fh_over05", (2, 1), (0, 0), "L"),
    ("Under 3.5", "under35", (2, 1), (0, 0), "W"),
    ("Under 3.5", "under35", (2, 2), (0, 0), "L"),
    ("Under 4.5", "under45", (3, 1), (0, 0), "W"),
    ("Under 4.5", "under45", (3, 2), (0, 0), "L"),
    ("Goal Bounds Home 2-5", "gb_home_2_5", (2, 0), (0, 0), "W"),
    ("Goal Bounds Home 2-5", "gb_home_2_5", (1, 0), (0, 0), "L"),
    ("Goal Bounds Away 2-5", "gb_away_2_5", (0, 3), (0, 0), "W"),
    ("Goal Bounds Away 2-5", "gb_away_2_5", (0, 6), (0, 0), "W"),  # top band open-ended
    ("Goal Bounds Match 1-5", "gb_match_1_5", (2, 1), (0, 0), "W"),
    ("Goal Bounds Match 1-5", "gb_match_1_5", (0, 0), (0, 0), "L"),
]


@pytest.mark.parametrize("type_key,contract,ft,ht,expected", WP1_GRADE_CASES)
def test_wp1_market_type_grades_to_the_right_letter(type_key, contract, ft, ht, expected):
    m = method([rec(1, cand(type_key, contract, tier="STRONG"))])
    rep = settle(m, results((1, ft, ht)))
    (row,) = rep["rows"]
    assert row["result"] == expected, row
    assert row["unsettleable_reason"] is None


def test_fh_over05_without_a_half_time_score_is_unsettleable():
    m = method([rec(1, cand("1st Half Over 0.5", "fh_over05", tier="STRONG"))])
    (row,) = settle(m, results((1, (2, 1), None)))["rows"]
    assert row["result"] is None and "half-time" in row["unsettleable_reason"]


def test_bhu15_no_slip_settles_as_a_known_kind():
    bhu = cand("Both Halves Under 1.5 - No", "bh_under15_no", odds=1.6, tier="STRONG")
    m = method([rec(1, bhu)],
               {"BHU15_NO": [{"eventId": "sr:match:1", "type_key": bhu["type_key"],
                              "tier": "STRONG", "odds": 1.6}]})
    rep = settle(m, results((1, (2, 1), (1, 1))), booking=mirror_booking(m))  # 1H had 2: the No wins
    slip = next(s for s in rep["slips"] if s["kind"] == "BHU15_NO")
    assert slip["known_kind"] is True and slip["label"] == "Both Halves Under 1.5 No"
    assert slip["booked"] is True and slip["verdict"] == "won" and slip["legs"] == 1
    assert "Both Halves Under 1.5 No won" in rep["caption"]
    rows = [dict(r, date="2026-10-09") for r in rep["rows"]]
    kinds = [t["kind"] for t in panel.slip_table(rows)]
    assert "BHU15_NO" in kinds


def test_bhu15_no_slip_loses_on_a_held_half():
    bhu = cand("Both Halves Under 1.5 - No", "bh_under15_no", odds=1.6, tier="STRONG")
    m = method([rec(1, bhu)],
               {"BHU15_NO": [{"eventId": "sr:match:1", "type_key": bhu["type_key"],
                              "tier": "STRONG", "odds": 1.6}]})
    rep = settle(m, results((1, (1, 0), (0, 0))))  # held in both halves: the No loses
    assert next(s for s in rep["slips"] if s["kind"] == "BHU15_NO")["verdict"] == "lost"


def test_thirteenth_slip_is_ordered_after_corners():
    assert directive.ELEVEN_SLIP_KINDS[-2:] == ("CORNERS", "BHU15_NO")
    assert directive.SLIP_LABELS["BHU15_NO"] == "Both Halves Under 1.5 No"
    assert "BHU15_NO" in directive.METHOD_SLIP_KINDS
