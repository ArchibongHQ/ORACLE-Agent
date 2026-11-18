"""v7 Phase 2: count markets (cards, shots, fouls, offsides, half corners, booking points) settle from their own counts,
and the registry agrees with the grader about what is gradeable."""
from __future__ import annotations

import pytest

from tools import market_registry as R
from tools.settlement import book_as_grade as B
from tools.settlement import grading


def mr(**kw):
    return grading.MatchResult(home_goals=1, away_goals=1, home_goals_ht=0, away_goals_ht=1, **kw)


def ba(mid, sel, spec):
    return {"market_name": R.COUNT_MARKETS[mid][0], "specifier": spec, "selection_desc": sel}


def out(b, r):
    g, why = B.grade_book_as(b, r, 1.9)
    return (g.outcome if g else None), why


@pytest.mark.parametrize("mid,sel,spec,res,want", [
    ("139", "Over 3.5", "total=3.5", mr(yellow=(2, 2), red=(0, 0)), "win"),
    ("139", "Under 4", "total=4", mr(yellow=(2, 2), red=(0, 0)), "push"),
    ("139", "Over 4.5", "total=4.5", mr(yellow=(2, 1), red=(1, 0)), "win"),          # a red is 2 bookings: 5
    ("900304", "Under 2.5", "total=2.5", mr(yellow=(1, 0), red=(1, 0)), "loss"),     # 1 + 2 = 3
    ("900304", "Over 2.5", "total=2.5", mr(yellow=(2, 5), red=(0, 0)), "loss"),
    ("900305", "Over 2.5", "total=2.5", mr(yellow=(2, 5), red=(0, 0)), "win"),
    ("152", "Over 0.5", "total=0.5", mr(yellow=(3, 3), red=(0, 0), cards_1h=(0, 0)), "loss"),  # 1H reads cards_1h, not FT
    ("900312", "Away +1.5", "hcp=-1.5", mr(yellow=(2, 1), red=(0, 0)), "win"),
    ("900312", "Home -1.5", "hcp=-1.5", mr(yellow=(3, 1), red=(0, 0)), "win"),
    ("138", "Over 25.5", "total=25.5", mr(yellow=(2, 0), red=(1, 0)), "win"),        # 45 pts
    ("900393", "Over 5.5", "total=5.5", mr(sot=(3, 3)), "win"),
    ("900547", "Under 2.5", "total=2.5", mr(sot=(1, 3)), "loss"),
    ("900394", "Over 22.5", "total=22.5", mr(shots=(10, 12)), "loss"),
    ("900342", "Over 22.5", "total=22.5", mr(fouls=(12, 12)), "win"),
    ("900545", "Over 10.5", "total=10.5", mr(fouls=(12, 10)), "loss"),
    ("900396", "Under 2.5", "total=2.5", mr(offsides=(1, 1)), "win"),
    ("900568", "Over 1.5", "total=1.5", mr(offsides=(2, 0)), "win"),
    ("177", "Over 3.5", "total=3.5", mr(corners=(8, 7), corners_1h=(2, 1)), "loss"),  # 1H reads corners_1h
    ("900302", "Over 0.5", "total=0.5", mr(corners_1h=(1, 0)), "win"),
    ("176", "Home (-1.5)", "hcp=-1.5", mr(corners_1h=(4, 2)), "win"),
])
def test_count_markets_grade_on_their_own_counts(mid, sel, spec, res, want):
    assert out(ba(mid, sel, spec), res) == (want, None)


@pytest.mark.parametrize("mid,sel,spec,res", [
    ("139", "Over 3.5", "total=3.5", mr()),                                       # no cards in the feed
    ("152", "Over 0.5", "total=0.5", mr(cards=(2, 2))),                           # FT cards must not stand in for 1H
    ("138", "Over 25.5", "total=25.5", mr(cards=(3, 3))),                         # booking points need the colour split
    ("900394", "Over 22.5", "total=22.5", mr(sot=(5, 5))),                        # SOT is not total shots
])
def test_missing_count_is_unsettleable_never_a_guess(mid, sel, spec, res):
    got, why = out(ba(mid, sel, spec), res)
    assert got is None and why


def test_every_count_market_has_a_rule():
    for mid, v in R.COUNT_MARKETS.items():
        sel = ("Home (-1.5)" if mid in ("165", "176") else "Home -1.5") if v[5] == "handicap" else "Over 2.5"
        spec = "hcp=-1.5" if v[5] == "handicap" else "total=2.5"
        assert B.has_rule({"market_name": v[0], "specifier": spec, "selection_desc": sel}), mid


def test_registry_classifies_player_and_order_markets_as_not_gradeable():
    assert R.classify("775", "Player Goals")["family"] == "player_prop"
    assert R.classify("8", "Next Goal", graded=False)["family"] == "goal_order"
    # 151 is gradeable since 2026-11-17 (first-half booking points when no red was shown)
    assert R.classify("151", "1st Half - Total Booking Points")["family"] == "booking_points"
    assert R.classify("139", "Bookings - Over/Under")["family"] == "cards"


def test_report_total_equals_distinct_market_ids():
    ev = [{"odds": {"allMarkets": [{"id": "139", "name": "x"}, {"id": "775", "name": "Player Goals"}]}},
          {"odds": {"allMarkets": [{"id": "139", "name": "x"}]}}]
    rep = R.registry_report(ev)
    assert rep["total"] == 2 and all(r["priced"] or r["skip_reason"] for r in rep["rows"])


def test_bookings_follow_sportybet_red_is_two():
    """SportyBet Bookings: yellow 1, red 2; the second yellow behind a red is not counted again (2026-11-17)."""
    # two-yellow sending-off: yellow (1, 0) (the first yellow only) + red (1, 0) -> 3 bookings, not 2
    assert out(ba("139", "Over 2.5", "total=2.5"), mr(yellow=(1, 0), red=(1, 0))) == ("win", None)
    # a colour-blind card total is never used
    assert out(ba("139", "Over 2.5", "total=2.5"), mr(cards=(3, 0)))[0] is None
    # first half: weighed only when no red was shown in the match
    assert out(ba("152", "Over 1.5", "total=1.5"), mr(yellow=(2, 1), red=(0, 0), cards_1h=(1, 1))) == ("win", None)
    g, why = out(ba("152", "Over 1.5", "total=1.5"), mr(yellow=(2, 1), red=(0, 1), cards_1h=(1, 1)))
    assert g is None and "no red card" in why
    assert grading.bookings_counts(mr(yellow=(2, 1), red=(1, 1))) == (4, 3)


def test_first_half_booking_points_only_when_no_red():
    """1st Half - Total Booking Points (151): the feed's first-half count has no colours, so it is graded only when
    no red was shown in the match (every first-half card was then a yellow worth 10)."""
    b = ba("151", "Over 25.5", "total=25.5")
    assert out(b, mr(yellow=(3, 2), red=(0, 0), cards_1h=(2, 1))) == ("win", None)      # 30 points
    assert out(b, mr(yellow=(3, 2), red=(0, 0), cards_1h=(1, 1)))[0] == "loss"          # 20 points
    g, why = out(b, mr(yellow=(3, 2), red=(1, 0), cards_1h=(2, 1)))
    assert g is None and "no red card" in why
    assert R.count_entry("1st Half - Total Booking Points")["half"] == "1h"
