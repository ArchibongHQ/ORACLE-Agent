"""[2026-10-05] Python-engine parity owner items (A, D, C).

A. ``build_fixture`` read the 1X2 market BY LIST POSITION (``outcomes[0..2]`` as
   home/draw/away). A feed that lists the outcomes in another order silently
   swapped home and away in ``fair1x2`` -- which O3 (``fair_away``), the
   manual-method tag and the pivot strength anchor all read.
D. ``_method_tag_for`` read H2H rows as ``homeGoals``/``hg`` and the form string
   from a top-level ``ev["form"]``. The sidecar carries ``home_goals`` /
   ``home_team`` and ``stats.form.<side>.last5``, so every fixture classified with
   an EMPTY H2H record and no form: the H2H half of GOALS-RICH
   (``overs_rate >= 0.7 and env >= 2.4``) -- the only route by which a derby's
   20%-deflated environment can still be GOALS-RICH below raw env 3.375 -- could
   never fire, and O2's exemption was reachable only by the env route.
C. The Python slate carried no ``divergenceReport``, so validation-harness V-DIV
   SKIPped on every Python board.
"""
from __future__ import annotations

from datetime import datetime

import pytest

from .candidates import _h2h_record, _method_tag_for, build_fixture
from .core import devig_shin
from .manual_method_layer import H2HRecord

NOW = datetime(2026, 10, 4, 9, 0)


def _event(x12_outcomes):
    return {
        "eventId": "sr:match:9",
        "home": "Alpha FC",
        "away": "Beta FC",
        "league": "U19 Northern League",
        "kickoff_utc": "2026-10-05T14:00:00Z",
        "odds": {"allMarkets": [
            {"id": "16", "name": "Handicap", "specifier": "hcp=0.5",
             "outcomes": [{"id": "1714", "desc": "Home (+0.5)", "odds": "1.90"},
                          {"id": "1715", "desc": "Away (-0.5)", "odds": "1.90"}]},
            {"id": "1", "name": "1X2", "specifier": None, "outcomes": x12_outcomes},
        ]},
        "stats": {},
    }


def _analysis():
    return {
        "candidates": [{"marketId": "16", "specifier": "hcp=0.5", "marketName": "Handicap",
                        "selection": "Away (-0.5)", "bookOdds": "1.90"}],
        "model": {"res": [0.20, 0.25, 0.55],
                  "ft": {(0, 0): 0.05, (1, 0): 0.10, (0, 1): 0.15, (1, 1): 0.10, (2, 1): 0.10,
                         (1, 2): 0.20, (2, 0): 0.10, (0, 2): 0.20},
                  "o25": 0.5, "hasRealXg": False, "mu": 2.6, "lh": 1.2, "la": 1.4},
    }


H, D, A = ("1", "Home", "4.20"), ("2", "Draw", "3.60"), ("3", "Away", "1.80")


def _outs(*rows):
    return [{"id": i, "desc": d, "odds": o} for i, d, o in rows]


# ── A: 1X2 read by outcome label/id, not by list position ──────────────────────

def _fair_away(outcomes) -> float:
    rows = build_fixture(_event(outcomes), _analysis(), now=NOW)["candidates"]
    ah = [r for r in rows if r["market_type"] == "ah_away_minus05"]
    assert ah
    return ah[0]["flags"]["fair_away"]


def test_fair1x2_is_independent_of_outcome_order():
    expected = devig_shin([4.20, 3.60, 1.80])[2]
    assert _fair_away(_outs(H, D, A)) == pytest.approx(expected)
    # Away first, then Home, then Draw: the positional read took 4.20 (home) as away.
    assert _fair_away(_outs(A, H, D)) == pytest.approx(expected)
    assert _fair_away(_outs(D, A, H)) == pytest.approx(expected)


def test_fair1x2_reads_1x2_shorthand_and_team_names():
    expected = devig_shin([4.20, 3.60, 1.80])[2]
    short = [("a", "2", "1.80"), ("b", "1", "4.20"), ("c", "X", "3.60")]
    assert _fair_away(_outs(*short)) == pytest.approx(expected)
    named = [("x", "Beta FC", "1.80"), ("y", "draw", "3.60"), ("z", "Alpha FC", "4.20")]
    assert _fair_away(_outs(*named)) == pytest.approx(expected)


def test_fair1x2_falls_back_to_outcome_ids_when_descs_are_unreadable():
    expected = devig_shin([4.20, 3.60, 1.80])[2]
    rows = [("3", "?", "1.80"), ("1", "?", "4.20"), ("2", "?", "3.60")]
    assert _fair_away(_outs(*rows)) == pytest.approx(expected)


def test_fair1x2_is_none_when_a_side_is_unidentifiable():
    """Two outcomes resolving to the same side is not a 1X2 we can de-vig."""
    rows = [("9", "Home", "1.80"), ("8", "Home", "4.20"), ("7", "Draw", "3.60")]
    assert _fair_away(_outs(*rows)) is None


# ── D: the manual-method inputs the sidecar actually carries ───────────────────

def _h2h_rows():
    # Sidecar spelling. Fixture is Alpha (home) v Beta (away); meetings mix venues.
    return [
        {"home_team": "Alpha FC", "away_team": "Beta FC", "home_goals": 3, "away_goals": 1},
        {"home_team": "Beta FC", "away_team": "Alpha FC", "home_goals": 2, "away_goals": 2},
        {"home_team": "Beta FC", "away_team": "Alpha FC", "home_goals": 0, "away_goals": 3},
        {"home_team": "Alpha FC", "away_team": "Beta FC", "home_goals": 1, "away_goals": 2},
        {"home_team": "Alpha FC", "away_team": "Beta FC", "home_goals": 4, "away_goals": 0},
    ]


def test_h2h_record_reads_the_sidecar_spelling_and_orients_by_team():
    ev = {"home": "Alpha FC", "away": "Beta FC", "stats": {"h2h": {"matches": _h2h_rows()}}}
    rec = _h2h_record(ev)
    # Alpha won 3-1 (home), 3-0 (away), 4-0 (home); drew 2-2; lost 1-2. All five > 2.5.
    assert rec == H2HRecord(home_wins=3, draws=1, away_wins=1, overs=5, sample=5)


def test_h2h_record_still_reads_camelcase():
    rows = [{"homeTeam": "Alpha FC", "awayTeam": "Beta FC", "homeGoals": 2, "awayGoals": 1}]
    ev = {"home": "Alpha FC", "away": "Beta FC", "stats": {"h2h": {"matches": rows}}}
    assert _h2h_record(ev) == H2HRecord(home_wins=1, draws=0, away_wins=0, overs=1, sample=1)


def test_h2h_overs_count_even_when_sides_do_not_resolve():
    """TS h2hSideRecord: sample/overs count every scored meeting; only the W/D/L
    split needs the team names to resolve."""
    rows = [{"home_team": "Gamma", "away_team": "Delta", "home_goals": 2, "away_goals": 2}]
    ev = {"home": "Alpha FC", "away": "Beta FC", "stats": {"h2h": {"matches": rows}}}
    assert _h2h_record(ev) == H2HRecord(home_wins=0, draws=0, away_wins=0, overs=1, sample=1)


def _derby_goals_event(h2h_rows):
    """A rivalry pair (O2 high-stakes) with raw env 3.1: deflated 2.48, which is
    GOALS-RICH only through the H2H route (overs_rate >= 0.7 and env >= 2.4)."""
    return {
        "home": "Celtic", "away": "Rangers",
        "stats": {"goals": {"home": {"avg_scored": 1.6, "avg_conceded": 1.5},
                            "away": {"avg_scored": 1.6, "avg_conceded": 1.5}},
                  "h2h": {"matches": h2h_rows},
                  "form": {"home": {"last5": "WWDLW"}, "away": {"last5": "WLDWW"}}},
    }


def test_o2_goals_rich_exemption_is_reachable_through_h2h_overs():
    rows = [{"home_team": "Celtic", "away_team": "Rangers", "home_goals": 3, "away_goals": 2}] * 4 + \
           [{"home_team": "Rangers", "away_team": "Celtic", "home_goals": 1, "away_goals": 0}]
    ev = _derby_goals_event(rows)
    high = {"high_stakes": True, "reason": "rivalry pair"}
    assert _method_tag_for(ev, [0.4, 0.3, 0.3], high) == "GOALS-RICH"


def test_o2_still_fires_on_the_same_derby_without_an_overs_history():
    rows = [{"home_team": "Celtic", "away_team": "Rangers", "home_goals": 1, "away_goals": 0}] * 5
    ev = _derby_goals_event(rows)
    high = {"high_stakes": True, "reason": "rivalry pair"}
    assert _method_tag_for(ev, [0.4, 0.3, 0.3], high) != "GOALS-RICH"


def test_method_tag_reads_form_from_stats():
    """Form moves strength_edge, so a lopsided form string must change a LEAN
    call on otherwise-neutral data (it was read from a key that never exists)."""
    ev = {"home": "A", "away": "B",
          "stats": {"form": {"home": {"last5": "WWWWW"}, "away": {"last5": "LLLLL"}}}}
    assert _method_tag_for(ev, [0.5, 0.25, 0.25], {"high_stakes": False}) == "STRONG-NONGOALS"


# ── C: the divergence report (TS divergenceReport.ts port) ─────────────────────

def _dc(home, mp, mf, league="Tercera Federacion, Group 7", market="Double Chance 1X", mt="dc_1x"):
    return {"home": home, "away": "Z", "league": league, "market": market, "marketType": mt,
            "modelProb": mp, "marketFair": mf}


def test_divergence_report_groups_ranks_and_tags_blind_spots():
    from .report import build_divergence_report
    rows = [_dc("A", 0.80, 0.60), _dc("B", 0.75, 0.62), _dc("C", 0.70, 0.66),  # 20, 13, 4 pp
            _dc("D", 0.50, 0.48, league="Tercera Federacion, Group 2"),          # same family, 2pp
            _dc("E", 0.55, None),                                                # skipped, not guessed
            _dc("F", 0.40, 0.70, league="Premier League", market="Over 2.5", mt="over25")]
    dv = build_divergence_report(rows, generated_at="2026-10-05T00:00:00Z")
    assert dv["candidatesExamined"] == 5 and dv["candidatesSkippedNoMarketFair"] == 1
    assert dv["marketGroups"] == 2
    top = dv["marketGroupsRanked"][0]
    assert top["group"] == ["DC", "Tercera Federacion", "Double Chance 1X"]
    assert top["n"] == 4 and top["fixtures"] == 4
    assert top["meanAbsEdgePp"] == pytest.approx((20 + 13 + 4 + 2) / 4)
    assert top["exploitability"] == pytest.approx(39.0)
    assert top["shareOver10pp"] == pytest.approx(0.5)
    # n=4 >= 3, share 0.5 >= 0.5, meanAbs 9.75 is NOT > 10 -> not a blind spot.
    assert dv["blindSpotCount"] == 0
    # The n=1 Over group has a 30pp edge but is one fixture's arithmetic, never a pattern.
    assert dv["marketGroupsRanked"][1]["meanAbsEdgePp"] == pytest.approx(30.0)
    assert dv["byMarketClass"][0]["key"] == "DC"
    assert dv["byFamilyMatrix"][0] == {"leagueFamily": "Tercera Federacion", "marketClass": "DC", "n": 4,
                                       "meanAbsEdgePp": pytest.approx(9.75), "exploitability": pytest.approx(39.0)}


def test_divergence_report_off_and_league_family_markers():
    from .report import build_divergence_report, league_family, market_class
    assert build_divergence_report([_dc("A", 0.8, 0.6)], generated_at="x", mode="off") is None
    assert league_family("2. Liga, Division B, Group 2") == "2. Liga"
    assert league_family("Regionalliga, Women") == "Regionalliga, Women"
    assert league_family(None) == "Unknown"
    assert market_class("sh_dc_1x", "2nd Half - Double Chance 1X") == "2H DC"
    assert market_class("match_result_draw", "Draw") == "1X2"
    assert market_class("weird", "nothing") == "Other"
    assert league_family("Foo,\u00a0Group 2") == "Foo"  # NBSP is \s, as in JS


def test_divergence_report_empty_market_type_stays_empty():
    """TS parity: ``(c.market ?? "").trim() || (c.marketType ?? "unknown")`` keeps
    an empty-string marketType as "", mapping only null/None to "unknown"."""
    from .report import build_divergence_report
    rows = [_dc("A", 0.80, 0.60, market="", mt=""),
            _dc("B", 0.75, 0.62, market="", mt=None)]
    dv = build_divergence_report(rows, generated_at="x")
    assert sorted(g["group"][2] for g in dv["marketGroupsRanked"]) == ["", "unknown"]
