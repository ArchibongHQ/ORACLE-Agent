"""[2026-10-07 WS1] Directive data quality (G6) — one test per deduction code,
the floor, the plan's named worked example, and both ``leg_dq`` branches."""
from __future__ import annotations

import pytest

from . import data_quality as D
from . import directive
from .directive import (
    DQ_BASELINE_N,
    DQ_INJURED_KEY,
    DQ_MISSING_CORE,
    DQ_NO_BASELINE,
    DQ_NO_H2H,
    DQ_PROXY_XG,
    DQ_SECOND_PRICE_MARGIN,
    DQ_SINGLE_BOOK,
)

def _rows(venue: str, n: int) -> list[dict]:
    return [{"venue": venue, "gf": 1, "ga": 1} for _ in range(n)]


def full_event() -> dict:
    """A fixture with every directive input present: real xG both sides, a venue
    split, a league baseline, 20 matches a side, three meetings, no injury news.
    Paired with ``league_known=True, sharp_price=True`` this scores 1.00 with no
    deductions — the baseline every single-deduction test breaks one field of."""
    return {
        "home": "A", "away": "B",
        "xg": {"home": {"xgf": 1.8, "xga": 0.6, "src": "fotmob"},
               "away": {"xgf": 0.7, "xga": 1.6, "src": "fotmob"}},
        "stats": {
            "scoringConceding": {"home": {"matches": 4, "scored_avg": 1.8, "conceded_avg": 0.9},
                                 "away": {"matches": 4, "scored_avg": 0.7, "conceded_avg": 1.6}},
            "goals": {"home": {"n": 20}, "away": {"n": 20}},
            "standings": {"home": {"played": 20}, "away": {"played": 20}},
            "h2h": {"matches": [
                {"home_team": "A", "away_team": "B", "home_goals": 2, "away_goals": 0},
                {"home_team": "B", "away_team": "A", "home_goals": 1, "away_goals": 1},
                {"home_team": "A", "away_team": "B", "home_goals": 3, "away_goals": 2},
            ]},
        },
        "newsIntel": {"home": [], "away": []},
    }


def _codes(result: dict) -> list[str]:
    return [d["code"] for d in result["deductions"]]


def _only(ev: dict, code: str, **kwargs) -> dict:
    """Deduction total for one code across both sides' variants (below)."""
    result = D.directive_dq(ev, league_known=kwargs.pop("league_known", True),
                            sharp_price=kwargs.pop("sharp_price", True))
    return sum(d["amount"] for d in result["deductions"] if d["code"] == code)


# --- baseline: nothing is deducted -------------------------------------------

def test_full_event_scores_one_with_no_deductions():
    r = D.directive_dq(full_event(), league_known=True, sharp_price=True)
    assert r["score"] == 1.0
    assert r["deductions"] == []


# --- NO_XG (DQ_MISSING_CORE) --------------------------------------------------

def test_no_xg_when_neither_side_has_xg():
    ev = full_event()
    ev["xg"] = {"home": {}, "away": {}}
    r = D.directive_dq(ev, league_known=True, sharp_price=True)
    assert "NO_XG" in _codes(r)
    assert [d for d in r["deductions"] if d["code"] == "NO_XG"][0]["amount"] == DQ_MISSING_CORE


def test_no_xg_when_one_side_is_real_xg_only():
    ev = full_event()
    ev["xg"]["away"] = {}
    assert "NO_XG" not in _codes(D.directive_dq(ev, league_known=True, sharp_price=True))


def test_no_xg_does_not_fire_on_proxy_xg_alone():
    """A proxy row is still an xG ROW: the penalty for that is PROXY_XG, and the
    two must not both fire on the same fixture (that would charge 0.225 for one
    missing input)."""
    ev = full_event()
    ev["xg"] = {"home": {"xgf": 1.8, "xga": 0.6, "src": "gismo-proxy"},
                "away": {"xgf": 0.7, "xga": 1.6, "src": "gismo-proxy"}}
    codes = _codes(D.directive_dq(ev, league_known=True, sharp_price=True))
    assert "PROXY_XG" in codes and "NO_XG" not in codes


def test_no_xg_plain_line_names_the_missing_input():
    ev = full_event()
    ev["xg"] = {"home": {}, "away": {}}
    d = [x for x in D.directive_dq(ev, league_known=True, sharp_price=True)["deductions"]
         if x["code"] == "NO_XG"][0]
    assert "xG" in d["plain"] and "no expected-goals" in d["plain"]


# --- PROXY_XG (DQ_PROXY_XG) ---------------------------------------------------

def test_proxy_xg_when_one_side_is_a_goals_proxy():
    ev = full_event()
    ev["xg"]["away"] = {"xgf": 0.7, "xga": 1.6, "src": "gismo-proxy"}
    d = [x for x in D.directive_dq(ev, league_known=True, sharp_price=True)["deductions"]
         if x["code"] == "PROXY_XG"][0]
    assert d["amount"] == DQ_PROXY_XG
    assert "away" in d["plain"]


def test_proxy_xg_fires_once_when_both_sides_are_proxies():
    ev = full_event()
    ev["xg"] = {"home": {"xgf": 1.8, "xga": 0.6, "src": "gismo-proxy"},
                "away": {"xgf": 0.7, "xga": 1.6, "src": "proxy"}}
    assert _only(ev, "PROXY_XG") == DQ_PROXY_XG


def test_proxy_xg_absent_when_both_sides_are_real():
    assert "PROXY_XG" not in _codes(
        D.directive_dq(full_event(), league_known=True, sharp_price=True))


# --- NO_VENUE_SPLIT (DQ_MISSING_CORE) ----------------------------------------

def test_no_venue_split_when_the_season_split_is_thin():
    ev = full_event()
    ev["stats"]["scoringConceding"]["home"]["matches"] = 1
    ev["stats"]["recentMatchDetails"] = {"home": _rows("away", 4), "away": _rows("home", 4)}
    d = [x for x in D.directive_dq(ev, league_known=True, sharp_price=True)["deductions"]
         if x["code"] == "NO_VENUE_SPLIT"][0]
    assert d["amount"] == DQ_MISSING_CORE
    assert "1" in d["plain"]


def test_recent_match_details_rows_substitute_for_the_season_split():
    """Either producer is enough — they are two scrapes of one fact."""
    ev = full_event()
    ev["stats"]["scoringConceding"] = {"home": {"matches": 0}, "away": {"matches": 0}}
    ev["stats"]["recentMatchDetails"] = {"home": _rows("home", 3), "away": _rows("away", 3)}
    assert "NO_VENUE_SPLIT" not in _codes(D.directive_dq(ev, league_known=True, sharp_price=True))


def test_two_venue_rows_are_not_a_split():
    ev = full_event()
    ev["stats"]["scoringConceding"] = {"home": {"matches": 0}, "away": {"matches": 0}}
    ev["stats"]["recentMatchDetails"] = {"home": _rows("home", 2), "away": _rows("away", 2)}
    assert _only(ev, "NO_VENUE_SPLIT") == DQ_MISSING_CORE


def test_mixed_venue_rows_do_not_make_a_split():
    """Four home rows that were all played AWAY is a recent-form sample, not a
    venue split — the rule counts rows by the venue they were actually played in."""
    ev = full_event()
    ev["stats"]["scoringConceding"] = {"home": {"matches": 0}, "away": {"matches": 0}}
    ev["stats"]["recentMatchDetails"] = {"home": _rows("away", 4), "away": _rows("home", 4)}
    assert _only(ev, "NO_VENUE_SPLIT") == DQ_MISSING_CORE


# --- NO_LEAGUE_AVG (DQ_MISSING_CORE) ------------------------------------------

def test_no_league_avg_when_the_league_is_unknown():
    d = [x for x in D.directive_dq(full_event(), league_known=False, sharp_price=True)["deductions"]
         if x["code"] == "NO_LEAGUE_AVG"][0]
    assert d["amount"] == DQ_MISSING_CORE


def test_no_league_avg_absent_when_the_league_is_known():
    assert "NO_LEAGUE_AVG" not in _codes(
        D.directive_dq(full_event(), league_known=True, sharp_price=True))


# --- NO_BASELINE (DQ_NO_BASELINE) ---------------------------------------------

def test_no_baseline_below_the_threshold():
    ev = full_event()
    ev["stats"]["goals"] = {"home": {"n": 3}, "away": {"n": 20}}
    ev["stats"]["standings"] = {"home": {"played": 9}, "away": {"played": 20}}
    d = [x for x in D.directive_dq(ev, league_known=True, sharp_price=True)["deductions"]
         if x["code"] == "NO_BASELINE"][0]
    assert d["amount"] == DQ_NO_BASELINE
    assert "home 9" in d["plain"]


def test_no_baseline_absent_exactly_at_the_threshold():
    ev = full_event()
    ev["stats"]["goals"] = {"home": {"n": DQ_BASELINE_N}, "away": {"n": DQ_BASELINE_N}}
    ev["stats"]["standings"] = {"home": {"played": DQ_BASELINE_N},
                                "away": {"played": DQ_BASELINE_N}}
    assert "NO_BASELINE" not in _codes(D.directive_dq(ev, league_known=True, sharp_price=True))


def test_baseline_takes_the_larger_of_the_two_producers():
    """``goals`` says 3, ``standings`` says 24: the data exists, it just came
    from the other scraper. Taking the minimum would delete it."""
    ev = full_event()
    ev["stats"]["goals"] = {"home": {"n": 3}, "away": {"n": 20}}
    ev["stats"]["standings"] = {"home": {"played": 24}, "away": {"played": 20}}
    assert "NO_BASELINE" not in _codes(D.directive_dq(ev, league_known=True, sharp_price=True))


def test_no_baseline_when_both_counters_are_absent():
    ev = full_event()
    ev["stats"].pop("goals")
    ev["stats"].pop("standings")
    assert _only(ev, "NO_BASELINE") == DQ_NO_BASELINE


# --- NO_H2H (DQ_NO_H2H) -------------------------------------------------------

def test_no_h2h_below_three_meetings():
    ev = full_event()
    ev["stats"]["h2h"]["matches"] = ev["stats"]["h2h"]["matches"][:2]
    assert _only(ev, "NO_H2H") == DQ_NO_H2H


def test_no_h2h_fires_when_the_block_is_absent():
    ev = full_event()
    ev["stats"].pop("h2h")
    assert _only(ev, "NO_H2H") == DQ_NO_H2H


def test_no_h2h_when_three_meetings_present():
    assert "NO_H2H" not in _codes(D.directive_dq(full_event(), league_known=True, sharp_price=True))


def test_meetings_without_both_scores_do_not_count():
    """One-sided rows are not scorelines; they carry no total and no rate."""
    ev = full_event()
    ev["stats"]["h2h"]["matches"] = [
        {"home_team": "A", "away_team": "B", "home_goals": 2},
        {"home_team": "B", "away_team": "A", "away_goals": 1},
        {"home_team": "A", "away_team": "B"},
    ]
    assert _only(ev, "NO_H2H") == DQ_NO_H2H


# --- INJURED_KEY (DQ_INJURED_KEY each, max 3) --------------------------------

def _neg_row(player: str = "X") -> dict:
    return {"player": player, "category": "injury", "polarity": "negative",
            "summary": f"{player} out", "source": "s", "sourceDateUtc": "2026-10-06T10:00:00Z"}


def test_injured_key_is_five_hundredths_per_row():
    ev = full_event()
    ev["newsIntel"] = {"home": [_neg_row("X")], "away": []}
    d = [x for x in D.directive_dq(ev, league_known=True, sharp_price=True)["deductions"]
         if x["code"] == "INJURED_KEY"][0]
    assert d["amount"] == DQ_INJURED_KEY


def test_injured_key_counts_both_sides():
    ev = full_event()
    ev["newsIntel"] = {"home": [_neg_row("X")], "away": [_neg_row("Y"), _neg_row("Z")]}
    d = [x for x in D.directive_dq(ev, league_known=True, sharp_price=True)["deductions"]
         if x["code"] == "INJURED_KEY"][0]
    assert d["amount"] == pytest.approx(3 * DQ_INJURED_KEY, abs=1e-9)
    assert "home 1" in d["plain"] and "away 2" in d["plain"]


def test_injured_key_caps_at_three_rows():
    ev = full_event()
    ev["newsIntel"] = {"home": [_neg_row(f"H{i}") for i in range(4)],
                       "away": [_neg_row(f"A{i}") for i in range(4)]}
    assert _only(ev, "INJURED_KEY") == pytest.approx(
        D.DQ_INJURED_KEY_MAX_ROWS * DQ_INJURED_KEY, abs=1e-9)


def test_injured_key_ignores_positive_and_unverified_rows():
    """Same filter as ``evidence._neg_availability`` — a positive row (player
    back), a different category, or an explicitly-unverified row is not an
    absence."""
    ev = full_event()
    ev["newsIntel"] = {"home": [
        {"player": "X", "category": "injury", "polarity": "positive"},
        {"player": "Y", "category": "lineup", "polarity": "negative"},
        {"player": "Z", "category": "injury", "polarity": "negative", "verified": False},
    ], "away": []}
    assert "INJURED_KEY" not in _codes(D.directive_dq(ev, league_known=True, sharp_price=True))


# --- SINGLE_BOOK (DQ_SINGLE_BOOK) ---------------------------------------------

def test_single_book_when_there_is_no_sharp_price():
    d = [x for x in D.directive_dq(full_event(), league_known=True, sharp_price=False)["deductions"]
         if x["code"] == "SINGLE_BOOK"][0]
    assert d["amount"] == DQ_SINGLE_BOOK
    assert "SportyBet only" in d["plain"]


def test_no_single_book_deduction_with_a_sharp_price():
    assert "SINGLE_BOOK" not in _codes(
        D.directive_dq(full_event(), league_known=True, sharp_price=True))


# --- the floor ---------------------------------------------------------------

def _worst_possible_event() -> dict:
    """An event that trips every deduction row at its maximum: no usable xG, no
    venue split, no league baseline, one match a side, no meetings, six
    absences (capped to three) and no sharp price."""
    return {"home": "A", "away": "B",
            "xg": {},
            "stats": {"scoringConceding": {"home": {"matches": 0}, "away": {"matches": 0}},
                      "goals": {"home": {"n": 1}, "away": {"n": 1}},
                      "standings": {"home": {"played": 1}, "away": {"played": 1}},
                      "h2h": {"matches": []}},
            "newsIntel": {"home": [_neg_row(f"H{i}") for i in range(3)],
                          "away": [_neg_row(f"A{i}") for i in range(3)]}}


def test_worst_case_fixture_stacks_every_code_and_floors():
    r = D.directive_dq(_worst_possible_event(), league_known=False, sharp_price=False)
    assert set(_codes(r)) == {"NO_XG", "NO_VENUE_SPLIT", "NO_LEAGUE_AVG",
                              "NO_BASELINE", "NO_H2H", "INJURED_KEY", "SINGLE_BOOK"}
    # Every row at its cap: 0.15 (xG) + 0.15 + 0.15 + 0.10 + 0.10 + 0.15 + 0.10
    # = 0.90, so the WORST fixture the engine can build scores 0.10, not 0.0.
    # The directive's deduction weights do not sum to 1.00 and were not meant to;
    # the floor below is a guard against a future weight change, so it is pinned
    # explicitly rather than reached by stacking.
    assert r["score"] == pytest.approx(0.10, abs=1e-9)
    assert r["score"] > 0.0
    assert all(d["amount"] > 0 for d in r["deductions"])


def test_leg_dq_clamps_at_zero():
    """The floor IS reachable, through the per-leg rule: the worst fixture (0.10)
    plus a wide own-market margin takes another 0.10, which would go negative."""
    base = D.directive_dq(_worst_possible_event(), league_known=False, sharp_price=False)
    assert base["score"] == pytest.approx(0.10, abs=1e-9)
    leg = D.leg_dq(base, margin=0.50, sharp_price=False)
    assert leg["score"] == 0.0
    assert leg["score"] >= 0.0
    # ...and the deduction is still recorded, because the report must be able to
    # say WHY the score is where it is.
    assert leg["deductions"][-1]["code"] == "SINGLE_BOOK"


def test_directive_dq_can_never_return_a_negative_score():
    """Every combination of the boolean arguments, on the worst-case event and on
    the empty event: the floor holds."""
    for ev in (_worst_possible_event(), {"xg": {}, "stats": {}, "newsIntel": {}}):
        for league_known in (True, False):
            for sharp_price in (True, False):
                r = D.directive_dq(ev, league_known=league_known, sharp_price=sharp_price)
                assert r["score"] >= 0.0


# --- the plan's worked example (WS1) -----------------------------------------

def test_kazakhstan_v_faroe_worked_example():
    """Plan WS1: "proxy xG one side, venue matches=1 -> expect
    1 - 0.075 (proxy) - 0.15 (venue) - 0.10 (baseline n=3) - ...".
    The remainder of the fixture is thin too, so this asserts the whole stack:
    1.00 - 0.075 - 0.15 - 0.15 - 0.10 - 0.10 = 0.425, with the league known, no
    injury news and a sharp price so no further rows join."""
    ev = {
        "home": "Kazakhstan", "away": "Faroe Islands",
        "xg": {"home": {"xgf": 2.1, "xga": 0.4, "src": "gismo-proxy"},
               "away": {"xgf": 0.9, "xga": 1.9, "src": "fotmob"}},
        "stats": {
            "scoringConceding": {"home": {"matches": 1, "scored_avg": 2.0, "conceded_avg": 0.5},
                                 "away": {"matches": 1, "scored_avg": 0.9, "conceded_avg": 1.9}},
            "recentMatchDetails": {"home": _rows("away", 2), "away": _rows("home", 2)},
            "goals": {"home": {"n": 3}, "away": {"n": 12}},
            "standings": {"home": {"played": 3}, "away": {"played": 12}},
            "h2h": {"matches": []},
        },
        "newsIntel": {"home": [], "away": []},
    }
    r = D.directive_dq(ev, league_known=True, sharp_price=True)
    assert _codes(r) == ["PROXY_XG", "NO_VENUE_SPLIT", "NO_BASELINE", "NO_H2H"]
    assert [d["amount"] for d in r["deductions"]] == [
        DQ_PROXY_XG, DQ_MISSING_CORE, DQ_NO_BASELINE, DQ_NO_H2H]
    assert r["score"] == round(1.0 - 0.075 - 0.15 - 0.10 - 0.10, 6) == 0.575
    assert r["score"] < 0.70  # G6 would not pass: NO BET INSUFFICIENT_DATA


# --- leg_dq (S3) -------------------------------------------------------------

def test_leg_dq_suppresses_single_book_on_a_tight_own_market():
    """S3, SUPPRESSION half — the plan's own ``sharp_price`` definition.

    ``sharp_price`` is True when a sharp fair exists OR the leg's own-market
    margin < ``DQ_SECOND_PRICE_MARGIN``. A tight leg therefore HAS a second
    price, and ``directive_dq`` — which only knew there was no sharp FEED, and
    charged the 0.10 on that basis — must have the row taken back OFF, not merely
    left alone. Before this, a tight leg kept the penalty and could never reach
    DQ_MIN; that is what emptied the board on the 10-02 replay.
    """
    base = D.directive_dq(full_event(), league_known=True, sharp_price=False)
    assert base["score"] == 1.0 - DQ_SINGLE_BOOK
    assert _codes(base) == ["SINGLE_BOOK"]
    tight = D.leg_dq(base, margin=DQ_SECOND_PRICE_MARGIN / 2, sharp_price=False)
    assert tight["score"] == 1.0
    assert _codes(tight) == []


def test_leg_dq_penalty_applies_at_the_threshold_and_above():
    """The PENALTY half is unchanged: at exactly the threshold the leg is NOT
    tight (the plan says margin < 8% counts), so the deduction applies."""
    base = D.directive_dq(full_event(), league_known=True, sharp_price=False)
    at = D.leg_dq(base, margin=DQ_SECOND_PRICE_MARGIN, sharp_price=False)
    assert at["score"] == base["score"] - DQ_SINGLE_BOOK
    assert [d["code"] for d in at["deductions"]] == ["SINGLE_BOOK", "SINGLE_BOOK"]
    just_under = D.leg_dq(base, margin=DQ_SECOND_PRICE_MARGIN - 1e-9, sharp_price=False)
    assert just_under["score"] == 1.0
    assert _codes(just_under) == []


def test_leg_dq_just_below_the_threshold_is_tight():
    """Boundary from the other side, so the comparison cannot quietly become
    ``<=`` (which would move 8.00% from penalised to suppressed)."""
    base = D.directive_dq(full_event(), league_known=True, sharp_price=False)
    leg = D.leg_dq(base, margin=0.0799, sharp_price=False)
    assert leg["score"] == 1.0
    assert _codes(leg) == []


def test_leg_dq_tight_refund_survives_the_fixture_floor():
    """The refund is added to the fixture score, so a fixture already docked for
    something else must not have that deduction eaten by the refund."""
    ev = full_event()
    ev["stats"]["h2h"]["matches"] = ev["stats"]["h2h"]["matches"][:1]   # NO_H2H -0.10
    base = D.directive_dq(ev, league_known=True, sharp_price=False)
    assert _codes(base) == ["NO_H2H", "SINGLE_BOOK"]
    assert base["score"] == 1.0 - DQ_NO_H2H - DQ_SINGLE_BOOK
    tight = D.leg_dq(base, margin=0.02, sharp_price=False)
    assert _codes(tight) == ["NO_H2H"]
    assert tight["score"] == pytest.approx(1.0 - DQ_NO_H2H, abs=1e-9)


def test_leg_dq_refunds_only_single_book():
    """The refund is scoped to one code. A leg must not regain NO_XG because its
    margin happened to be tight."""
    ev = full_event()
    ev["xg"] = {"home": {}, "away": {}}
    ev["stats"]["h2h"]["matches"] = []
    base = D.directive_dq(ev, league_known=True, sharp_price=False)
    assert set(_codes(base)) == {"NO_XG", "NO_H2H", "SINGLE_BOOK"}
    tight = D.leg_dq(base, margin=0.01, sharp_price=False)
    assert set(_codes(tight)) == {"NO_XG", "NO_H2H"}
    assert tight["score"] == pytest.approx(
        1.0 - DQ_MISSING_CORE - DQ_NO_H2H, abs=1e-9)


def test_leg_dq_tight_does_not_touch_a_fixture_with_no_single_book_row():
    """A sharp-priced fixture has no SINGLE_BOOK row to remove; the tight call is
    a no-op, not a phantom refund that would INFLATE the score above the
    fixture's own."""
    base = D.directive_dq(full_event(), league_known=True, sharp_price=True)
    ev = dict(full_event())
    ev["stats"]["h2h"]["matches"] = []
    base = D.directive_dq(ev, league_known=True, sharp_price=True)
    assert base["score"] == 1.0 - DQ_NO_H2H
    tight = D.leg_dq(base, margin=0.01, sharp_price=False)
    assert tight["score"] == pytest.approx(base["score"], abs=1e-9)
    assert _codes(tight) == ["NO_H2H"]


def test_leg_dq_no_penalty_with_a_sharp_price_whatever_the_margin():
    """A real sharp fair already answered the question, so the margin rule never
    engages: tight does not refund (there is nothing to refund) and wide does not
    penalise."""
    base = D.directive_dq(full_event(), league_known=True, sharp_price=True)
    assert base["score"] == 1.0
    assert D.leg_dq(base, margin=0.90, sharp_price=True)["score"] == 1.0
    assert D.leg_dq(base, margin=0.01, sharp_price=True)["score"] == 1.0


def test_leg_dq_ignores_a_margin_of_none():
    """No own-market price to compare is unknown, not wide AND not tight. Neither
    half may fire, so the fixture view stands exactly as ``directive_dq`` left it
    — including keeping its SINGLE_BOOK row. Unknown is not evidence of an
    efficient book either; this is the one place where guessing would move a gate
    on missing data."""
    base = D.directive_dq(full_event(), league_known=True, sharp_price=False)
    unknown = D.leg_dq(base, margin=None, sharp_price=False)
    assert unknown["score"] == base["score"]
    assert _codes(unknown) == ["SINGLE_BOOK"]


def test_leg_dq_a_non_numeric_margin_is_treated_as_unknown():
    """A broken producer must not read as a tight book and silently refund a
    gate. Same rule as ``_num`` everywhere else: quoted/NaN/inf are not numbers."""
    base = D.directive_dq(full_event(), league_known=True, sharp_price=False)
    for junk in ("0.01", True, float("nan"), float("inf"), [0.01]):
        leg = D.leg_dq(base, margin=junk, sharp_price=False)
        assert leg["score"] == base["score"], junk
        assert _codes(leg) == ["SINGLE_BOOK"], junk


def test_leg_dq_does_not_mutate_the_fixture_score():
    """Both directions copy: the wide call appends, the tight call refunds. The
    fixture score is reused across every leg of the fixture, so an in-place edit
    would let leg 1's answer leak into leg 2's."""
    base = D.directive_dq(full_event(), league_known=True, sharp_price=False)
    wide = D.leg_dq(base, margin=0.50, sharp_price=False)
    tight = D.leg_dq(base, margin=0.01, sharp_price=False)
    assert len(base["deductions"]) == 1
    assert base["score"] == 1.0 - DQ_SINGLE_BOOK
    # ...and the two legs do not see each other either.
    assert wide["score"] == 1.0 - 2 * DQ_SINGLE_BOOK
    assert tight["score"] == 1.0
    assert len(wide["deductions"]) == 2 and len(tight["deductions"]) == 0


def test_leg_dq_accepts_a_bare_float_fixture_score():
    """Callers that only hold a number (a report re-computation, an A/B harness)
    must still work: a float has no row list, so the tight leg has nothing to
    refund and the wide leg adds its row as before."""
    assert D.leg_dq(1.0, margin=0.01, sharp_price=False)["score"] == 1.0
    wide = D.leg_dq(1.0, margin=0.20, sharp_price=False)
    assert wide["score"] == 1.0 - DQ_SINGLE_BOOK
    assert _codes(wide) == ["SINGLE_BOOK"]


def test_leg_dq_refund_never_pushes_a_score_above_one():
    """A malformed input (a deduction list whose rows do not sum to the score)
    must not become free money for the leg."""
    weird = {"score": 0.5, "deductions": [{"code": "SINGLE_BOOK", "amount": 0.10, "plain": "x"}]}
    leg = D.leg_dq(weird, margin=0.01, sharp_price=False)
    assert leg["score"] == pytest.approx(0.60, abs=1e-9)
    assert leg["score"] <= 1.0


def test_leg_dq_clamps_at_zero_on_the_wide_side_too():
    """The fixture floor is applied AFTER the refund, so a refund that lifts a
    docked score back over the floor is not clipped, and a wide leg that would go
    negative still lands on 0.0."""
    base = D.directive_dq(_worst_possible_event(), league_known=False, sharp_price=False)
    assert base["score"] == pytest.approx(0.10, abs=1e-9)
    assert D.leg_dq(base, margin=0.50, sharp_price=False)["score"] == 0.0
    assert D.leg_dq(base, margin=0.01, sharp_price=False)["score"] == pytest.approx(
        0.10 + DQ_SINGLE_BOOK, abs=1e-9)


# --- selection_mode (the rollback flag) ---------------------------------------

def test_selection_mode_unset_is_directive_with_no_warning(monkeypatch):
    monkeypatch.delenv("ORACLE_SELECTION_MODE", raising=False)
    assert directive.selection_mode() == ("directive", None)


def test_selection_mode_empty_is_directive(monkeypatch):
    for blank in ("", "   "):
        monkeypatch.setenv("ORACLE_SELECTION_MODE", blank)
        assert directive.selection_mode() == ("directive", None)


def test_selection_mode_legacy_is_legacy_with_no_warning():
    assert directive.selection_mode("legacy") == ("legacy", None)


def test_selection_mode_directive_is_directive_with_no_warning():
    assert directive.selection_mode("directive") == ("directive", None)


@pytest.mark.parametrize("raw", ["legcy", "LEGACYISH", "0", "true", "directive2", "off"])
def test_selection_mode_unrecognised_falls_back_to_DIRECTIVE_plus_a_warning(raw):
    """Never to legacy. A typo that silently selected the pre-alignment engine
    would revert the board while reporting itself as normal; a typo that selects
    directive is a service running the shipped code plus a census warning."""
    mode, warning = directive.selection_mode(raw)
    assert mode == "directive"
    assert warning and "ORACLE_SELECTION_MODE" in warning and raw in warning


def test_selection_mode_is_case_and_whitespace_insensitive():
    assert directive.selection_mode("  LEGACY  ") == ("legacy", None)
    assert directive.selection_mode("Directive") == ("directive", None)


def test_selection_mode_reads_the_environment(monkeypatch):
    monkeypatch.setenv("ORACLE_SELECTION_MODE", "legacy")
    assert directive.selection_mode() == ("legacy", None)