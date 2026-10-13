"""WP5 goal-slip gates (normative-only): cup exclusion + Over 3.5 asymmetric gate.

Test-first for WP5; the reference profile stays byte-identical (see
test_reproduce_20261009.py, which must remain exact).
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from . import directive_select as D
from . import market_scorer as MS

REPO = Path(__file__).resolve().parents[2]
P = json.loads((REPO / "contract" / "method_params.json").read_text(encoding="utf-8"))


# ── (a) cup pattern ──────────────────────────────────────────────────────────
@pytest.mark.parametrize("league,expected", [
    ("Copa Santa Catarina", True),   # spec example: excluded
    ("FA Cup", True),
    ("League Cup", True),
    ("Copa do Brasil", True),
    ("Johnstone's Paint Trophy", True),
    ("Community Shield", True),
    ("CUP", True),                   # case-insensitive
    ("copa rey", True),
    ("Premier League", False),       # spec example: kept
    ("Bundesliga", False),
    ("Eredivisie", False),
    ("Eerste Divisie", False),
    ("LaLiga", False),
    ("", False),
    (None, False),
])
def test_cup_pattern_matrix(league, expected):
    assert MS.is_cup_fixture(league) is expected
    # params carry the normative pattern (same technique as the thin-league regex).
    assert "cup" in P["senior"]["cup_pattern"].lower()
    assert D.wp5_cup_excluded({"league": league}) is expected


@pytest.mark.parametrize("kind", ["OVER15", "GOALS_FAV", "GOALRICH", "GOALS", "GOALS_RICH"])
def test_cup_excluded_from_goal_slips_only(kind):
    rec = {"eventId": "e1", "league": "Copa Santa Catarina"}
    cand = {"market_id": "ou_o25"}
    assert D.goal_slip_exclusion(kind, rec, cand, events=[]) == D.CUP_FIXTURE == "CUP_FIXTURE"
    # still eligible elsewhere (non-goal slips) and non-cup leagues stay eligible.
    assert D.goal_slip_exclusion("ELITE", rec, cand, events=[]) is None
    assert D.goal_slip_exclusion(kind, {"eventId": "e1", "league": "Premier League"}, cand, events=[]) is None


# ── (b) Over 3.5 asymmetric gate ─────────────────────────────────────────────
LID = "sr:tournament: wp5-test"


def _standing(played, gf, ga):
    return {"played": played, "gf": gf, "ga": ga}


def _league_events():
    """Six-team leagueId group (attack A>B>C>D>E>F; defence A best, F worst)."""
    table = {
        "TeamA": (10, 30, 10),
        "TeamB": (10, 25, 12),
        "TeamC": (10, 20, 15),
        "TeamD": (10, 15, 20),
        "TeamE": (10, 10, 25),
        "TeamF": (10, 8, 35),
    }

    def ev(eid, home, away):
        ph, gh, ah = table[home]
        pa, ga_, aa = table[away]
        return {"eventId": eid, "home": home, "away": away, "league": "Test League",
                "leagueId": LID,
                "stats": {"standings": {"home": _standing(ph, gh, ah),
                                        "away": _standing(pa, ga_, aa)}}}
    return [ev("e1", "TeamA", "TeamF"), ev("e2", "TeamB", "TeamE"), ev("e3", "TeamC", "TeamD")]


def _find(events, eid):
    return next(e for e in events if e["eventId"] == eid)


def test_over35_top_vs_bottom_shipped():
    events = _league_events()
    ev = _find(events, "e1")  # TeamA (attack #1) hosts TeamF (defence #6, bottom-3)
    assert MS.over35_asymmetry_ok(ev, events) is True


def test_over35_giants_vs_giants_refused():
    events = _league_events()
    # TeamA (attack #1) hosts TeamB (defence #2: not bottom-3) -> refused.
    table = {"TeamA": (10, 30, 10), "TeamB": (10, 25, 12), "TeamC": (10, 20, 15),
             "TeamD": (10, 15, 20), "TeamE": (10, 10, 25), "TeamF": (10, 8, 35)}

    def ev(eid, home, away):
        ph, gh, ah = table[home]
        pa, ga_, aa = table[away]
        return {"eventId": eid, "home": home, "away": away, "league": "Test League",
                "leagueId": LID,
                "stats": {"standings": {"home": _standing(ph, gh, ah),
                                        "away": _standing(pa, ga_, aa)}}}
    giants = [ev("g1", "TeamA", "TeamB"), ev("g2", "TeamB", "TeamE"), ev("g3", "TeamC", "TeamD")]
    assert MS.over35_asymmetry_ok(_find(giants, "g1"), giants) is False


def test_over35_short_league_refused():
    ev = {"eventId": "s1", "home": "TeamA", "away": "TeamB", "league": "Tiny",
          "leagueId": "sr:tournament:tiny",
          "stats": {"standings": {"home": _standing(10, 30, 10), "away": _standing(10, 8, 35)}}}
    alone = [ev]
    assert MS.over35_asymmetry_ok(ev, alone) is False  # < 6 teams -> NO_ASYMMETRY


def test_over35_goal_slip_reason():
    events = _league_events()
    top = {"eventId": "e1", "league": "Test League"}
    blocked_rec = {"eventId": "g1", "league": "Test League"}
    giants = [dict(e, eventId=f"g{i+1}") for i, e in enumerate(events)]
    # rewrite g1 as giants-vs-giants: TeamA hosts TeamB.
    giants[0] = {"eventId": "g1", "home": "TeamA", "away": "TeamB", "league": "Test League",
                 "leagueId": LID,
                 "stats": {"standings": {"home": _standing(10, 30, 10),
                                         "away": _standing(10, 25, 12)}}}
    ou35 = {"market_id": "ou_o35"}
    other = {"market_id": "ou_o25"}
    # shipped (top-vs-bottom) -> no reason; only ou_o35 is gated, only on goal slips.
    assert D.goal_slip_exclusion("GOALS_RICH", top, ou35, events=events) is None
    assert D.goal_slip_exclusion("GOALS_RICH", top, other, events=events) is None
    assert D.goal_slip_exclusion("ELITE", blocked_rec, ou35, events=giants) is None
    # refused (giants-vs-giants) -> NO_ASYMMETRY on goal slips.
    assert D.goal_slip_exclusion("GOALS_RICH", blocked_rec, ou35, events=giants) == "NO_ASYMMETRY"
    assert D.goal_slip_exclusion("OVER15", blocked_rec, ou35, events=giants) == D.NO_ASYMMETRY
    # params carry the normative gate (enabled, display-only refusal).
    assert P["gates"]["over35_asymmetric"]["enabled"] is True


def test_verifier_mirrors_engine():
    from tools.oracle_verify import method as VM
    for league, want in [("Copa Santa Catarina", True), ("Premier League", False),
                         ("FA Cup", True), ("Bundesliga", False)]:
        assert VM.is_cup_fixture(league, P) is MS.is_cup_fixture(league) is want
    events = _league_events()
    assert VM.over35_asymmetry_ok(_find(events, "e1"), events, P) is True
