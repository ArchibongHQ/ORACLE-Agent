"""Close-out WP-3.7: a specials row must settle through the writeback path.

Issue: ``writeback.grade_row`` built its ``grading.MatchResult`` from the goals,
corners and shots-on-target only, so every cards / fouls / offsides / SOT / 1H
count row hit "count absent" even when ``match_details`` had supplied the
numbers. That left the SPECIALS slip with no settled evidence, so it could
never promote (D3).
"""
from __future__ import annotations

import pytest

from tools.settle_daily import FixtureResult
from tools.settlement import writeback as W


def _res(**kw):
    base = dict(event_id="e", home="H", away="A", home_goals=1, away_goals=0,
                source="test", matched_by="t")
    base.update(kw)
    return FixtureResult(**base)


def _grade(market_type, **kw):
    row = {"marketType": market_type, "odds": 1.9, "market": market_type}
    return W.grade_row(row, _res(**kw))


@pytest.mark.parametrize("market_type,kw,letter", [
    ("cards_over_4_5", dict(cards=(3, 2), yellow=(3, 2), red=(0, 0)), "W"),   # 5 > 4.5
    ("cards_under_4_5", dict(cards=(2, 1), yellow=(1, 1), red=(1, 0)), "W"),  # 1 + 2 + 1 = 4 < 4.5 (red = 2)
    ("offsides_over_9_5", dict(offsides=(6, 4)), "W"),    # 10 > 9.5
    ("fouls_over_21_5", dict(fouls=(10, 10)), "L"),        # 20 < 21.5
    ("shots_over_19_5", dict(shots=(10, 10)), "W"),
    ("sot_over_7_5", dict(sot=(4, 4)), "W"),
    ("fh_cards_over_1_5", dict(cards=(3, 2), yellow=(3, 2), red=(0, 0), cards_1h=(1, 1)), "W"),
    ("booking_points_over_45_5", dict(yellow=(3, 2), red=(0, 1)), "W"),  # 50 + 25
])
def test_every_specials_count_settles_through_writeback(market_type, kw, letter):
    upd = _grade(market_type, **kw)
    assert upd.get("unsettleable_reason") is None, upd
    assert upd["result"] == letter


def test_absent_counts_still_refuse_with_a_reason():
    upd = _grade("cards_over_4_5")
    assert upd["result"] is None
    assert "cards count absent" in (upd.get("unsettleable_reason") or "")
