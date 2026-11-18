"""§23.13 (2026-10-18.1, PR D WS9-E): the recorded `match_details` counts must
reach `grading.MatchResult` and settle the new markets, and a supplied
first-half corner count must make `fh_corners_*` settleable.

Offline and synthetic: the recorded blob below is exactly the shape
`tools/fetch_results.py` writes and `settle_daily.read_recorded_results` reads.
The `MatchResult` is captured by subclassing it, so the assertion is about the
instance the REAL `settle_leg` path builds — not a second construction that
could drift from it.

Run: `python -m pytest tools/settlement/test_ws9_settlement.py -q`
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import settle_daily as sd  # noqa: E402
from tools.settlement import grading  # noqa: E402

#: FT 2-1 (HT 1-0), 7-3 corners (5-1 at the break), 3-2 cards (2-1 yellow,
#: 1-1 red) split 1-1 in the first half, 1-0 offsides, 12-15 fouls, 14-11
#: shots, 6-6 on target — the numbers `test_grading_ws9.py` grades.
RECORDED = {
    "header": {"source": "gismo-lastx", "recorded": True, "synthetic": False,
               "date": "2026-10-15"},
    "results": [{
        "event_id": "sr:match:111", "home": "H", "away": "A",
        "home_goals": 2, "away_goals": 1, "home_goals_ht": 1, "away_goals_ht": 0,
        "corners": {"home": 7, "away": 3},
        "cards": {"home": 3, "away": 2, "home_1h": 1, "away_1h": 1,
                  "yellow": {"home": 2, "away": 1}, "red": {"home": 1, "away": 1}},
        "offsides": {"home": 1, "away": 0},
        "fouls": {"home": 12, "away": 15},
        "shots": {"home": 14, "away": 11},
        "sot": {"home": 6, "away": 6},
        "corners_1h": {"home": 5, "away": 1},
    }],
}

#: The same document with nothing WS9-E added: an old recorded file.
OLD_RECORDED = {
    "results": [{"event_id": "sr:match:111", "home": "H", "away": "A",
                 "home_goals": 2, "away_goals": 1,
                 "corners": {"home": 7, "away": 3}}],
}

NO_QUOTE = sd.ClosingQuote(None, None, False, "no closing snapshot in this test")


def _leg(market_type: str, line=None, home: str = "H", away: str = "A") -> sd.Leg:
    return sd.Leg(
        fixture=f"{home} v {away}", home=home, away=away, market=market_type,
        market_type=market_type, odds=2.0, track=None, p_ship=None, q=None, ev=None,
        corr=None, league=None, league_family=None, kickoff_utc=None,
        event_id="sr:match:111", pivoted_from=None, shadow_under=False, line=line,
        stake_pct=None, on_board=True,
    )


def _match_result_from(monkeypatch, res: sd.FixtureResult) -> grading.MatchResult:
    """The `MatchResult` the real `settle_leg` path builds for `res`."""
    real = grading.MatchResult
    box: dict = {}

    class Capture(real):  # type: ignore[misc, valid-type]
        def __init__(self, **kw):
            box["instance"] = self
            box["kwargs"] = kw
            super().__init__(**kw)

    monkeypatch.setattr(grading, "MatchResult", Capture)
    sd.settle_leg(_leg("home"), res, NO_QUOTE)
    assert box, "settle_leg never built a MatchResult"
    return box["instance"]


def test_recorded_counts_reach_match_result(monkeypatch):
    res = sd.read_recorded_results(RECORDED)[0]
    mr = _match_result_from(monkeypatch, res)
    assert mr.cards == (3, 2)
    assert mr.cards_1h == (1, 1)
    assert mr.yellow == (2, 1)
    assert mr.red == (1, 1)
    assert mr.offsides == (1, 0)
    assert mr.fouls == (12, 15)
    assert mr.shots == (14, 11)
    assert mr.sot == (6, 6)
    assert mr.corners_1h == (5, 1)
    # ...and the path still carries the fields it already carried.
    assert mr.corners == (7, 3)


def test_every_new_market_settles_from_the_recorded_block():
    res = sd.read_recorded_results(RECORDED)[0]
    cases = [
        # bookings = yellow + 2 x red: (2 + 2, 1 + 2) = 7 (SportyBet rule, 2026-11-17)
        ("cards_over_6_5", 6.5, "win"),
        ("cards_under_7_5", 7.5, "win"),
        ("cards_over_7_0", 7.0, "push"),                 # whole line
        ("bookings_over_45_5", 45.5, "win"),             # 80 booking points
        ("booking_points_over_79_5", 79.5, "win"),
        ("offsides_over_0_5", 0.5, "win"),
        ("fouls_over_26_5", 26.5, "win"),
        ("fouls_under_27_5", 27.5, "win"),
        ("shots_over_24_5", 24.5, "win"),
        ("sot_over_11_5", 11.5, "win"),
        ("corners_1x2_home", None, "win"),
        ("sot_1x2_draw", None, "win"),
    ]
    for market_type, line, want in cases:
        got = sd.settle_leg(_leg(market_type, line), res, NO_QUOTE)
        assert got.outcome == want, f"{market_type} -> {got.outcome} (wanted {want}): {got.reason}"


def test_supplied_corners_1h_makes_fh_corners_settleable(monkeypatch):
    res = sd.read_recorded_results(RECORDED)[0]
    mr = _match_result_from(monkeypatch, res)
    assert grading.unsettled_reason("fh_corners_over_6_5", mr, 6.5) is None
    # 1H corners are 5-1 = 6, so Over 6.5 loses even though FT is 10.
    assert grading.grade_leg("fh_corners_over_6_5", mr, odds=2.0, line=6.5).outcome == "loss"
    assert grading.grade_leg("fh_corners_over_4_5", mr, odds=2.0, line=4.5).outcome == "win"
    # Without the 1H count the same market stays unsettleable (never the FT count).
    ft_only = grading.MatchResult(home_goals=2, away_goals=1, corners=(7, 3))
    assert grading.unsettled_reason("fh_corners_over_6_5", ft_only, 6.5) is not None
    assert grading.grade_leg("fh_corners_over_6_5", ft_only, odds=2.0, line=6.5) is None


def test_an_old_recorded_file_settles_exactly_as_before():
    res = sd.read_recorded_results(OLD_RECORDED)[0]
    assert (res.cards, res.offsides, res.fouls, res.shots, res.sot, res.corners_1h) == (None,) * 6
    # The new markets are unsettleable WITH a reason; the old ones are untouched.
    got = sd.settle_leg(_leg("cards_over_4_5", 4.5), res, NO_QUOTE)
    assert got.outcome is None and "cards" in got.reason
    assert sd.settle_leg(_leg("corners_over_6_5", 6.5), res, NO_QUOTE).outcome == "win"
    assert sd.settle_leg(_leg("home"), res, NO_QUOTE).outcome == "win"


def test_learning_rows_grade_shadow_specials_and_goal_grid():
    """The nightly learning loop must settle shadow rows, not just slip legs.

    `build_rows` used to build a `MatchResult` without the match_details counts,
    and the engine did not stamp a grader type on the goal-grid shadow ids, so
    every WS9 row was ungraded (n = 0 forever, promotion impossible).
    """
    from tools.settlement import learning

    base = dict(odds=2.0, fair=0.5, fair_prop=0.5, p_raw=0.6, p=0.6, push=0.0,
                ev=0.2, per_family={"Season": {"p_raw": 0.6, "p_debiased": 0.6,
                                              "vote": "green"}},
                applicable=["Season"], green=["Season"], opposing=[], selectable=True,
                restricted=False, side="Yes", cls="G", track="shadow")
    cands = [
        dict(base, market_id="cs_h", type_key="Clean Sheet - Home Yes",
             market_name="Home Team Clean Sheet", specifier="", selection_desc="Yes",
             book_as={"market_name": "Home Team Clean Sheet", "specifier": "",
                      "selection_desc": "Yes", "odds": 2.0},
             contract_market_type="clean_sheet_home"),
        dict(base, market_id="cards_ou_o35", type_key="Bookings - Over/Under Over 3.5",
             market_name="Bookings - Over/Under", specifier="total=3.5",
             selection_desc="Over 3.5", line=3.5, side="Over 3.5", cls="N",
             book_as={"market_name": "Bookings - Over/Under", "specifier": "total=3.5",
                      "selection_desc": "Over 3.5", "odds": 2.0},
             contract_market_type=None),
    ]
    method = {"METHOD_VERSION": "2026-10-18.1", "records": [{
        "eventId": "sr:match:111", "home": "H", "away": "A", "league": "L",
        "kickoff_utc": "2026-10-15T18:00:00Z", "status": "NO_BET",
        "candidates": cands, "pick": None, "labels": {}, "dq": {"score": 0.9},
    }]}
    rows, summary = learning.build_rows(method, "2026-10-15", recorded=RECORDED)
    got = {r["market_id"]: r for r in rows}
    assert got["cs_h"]["market_type"] == "clean_sheet_home"
    assert got["cs_h"]["outcome"] == 0              # away scored 1 in the 2-1 result
    assert got["cards_ou_o35"]["market_type"] == "cards_over_3_5"
    assert got["cards_ou_o35"]["outcome"] == 1      # 3+2 = 5 cards

    res = sd.read_recorded_results(RECORDED)[0]
    flipped = sd._orient_to_leg(res, _leg("home", home="A", away="H"))
    assert flipped.cards == (2, 3) and flipped.cards_1h == (1, 1)
    assert flipped.yellow == (1, 2) and flipped.red == (1, 1)
    assert flipped.offsides == (0, 1) and flipped.fouls == (15, 12)
    assert flipped.shots == (11, 14) and flipped.sot == (6, 6)
    assert flipped.corners_1h == (1, 5)
    assert flipped.matched_by.endswith("+swapped")
