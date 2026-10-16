"""[2026-10-14] Season-minimum gate; 2026-10-15.2 (§23.10, D1): the Season /
Table group votes only from played >= 5 (normative and reference), but a thin
or missing table no longer excludes the fixture live (``season_required`` false).

Normative analyses from played>=1 (owner decision: MD1 league-phases and cup
groups gated out despite full Recent5 + table rows); the reference profile pins
5 so the 2026-10-09 replay stays bit-for-bit.
"""
from datetime import datetime, timezone

from . import directive_select as D
from . import source_families as SF


def _rows(n=4):
    return [{"venue": "home", "gf": 2, "ga": 1, "htGf": 1, "htGa": 0,
             "date": "2026-10-01"} for _ in range(n)]


def _event():
    return {
        "home": "Feyenoord", "away": "Como 1907", "league": "UEFA Champions League",
        "stats": {
            "standings": {
                "home": {"pos": 33, "points": 0, "played": 1, "gf": 1, "ga": 5},
                "away": {"pos": 6, "points": 3, "played": 1, "gf": 4, "ga": 1},
            },
            "recentMatchDetails": {"home": _rows(), "away": _rows()},
            "form": {"home": {"last5": "WWWLW"}, "away": {"last5": "DLWWW"}},
        },
    }


NOW = datetime(2026, 10, 14, 9, tzinfo=timezone.utc)


def test_normative_season_not_applicable_at_played_1():
    # §23.10 (D1): played 1 < 5 -> Season + Table not applicable; Recent5 still there.
    fams, why = SF.build_families(_event(), 1.4, NOW)
    assert SF.SEASON not in fams and SF.TABLE not in fams and SF.RECENT in fams
    assert why[SF.SEASON] == "played < 5 or standings missing"


def test_reference_pin_still_gates_played_1():
    fams, why = SF.build_families(_event(), 1.4, NOW, season_min=5)
    assert SF.SEASON not in fams and SF.TABLE not in fams
    assert why[SF.SEASON] == "played < 5 or standings missing"


def test_profile_cfg_season_min():
    assert D._profile_cfg("normative")["season_min"] == 5           # §23.10 (D1)
    assert D._profile_cfg("reference")["season_min"] == 5
    assert D._profile_cfg("normative")["season_required"] is False
    assert D._profile_cfg("reference")["season_required"] is True


def test_knockout_cup_without_table_says_so():
    ev = {"home": "Gainare Tottori", "away": "Cerezo Osaka", "league": "J.League Cup",
          "statscoverage": {"leaguetable": True, "standings_status": "tables_empty"},
          "stats": {"recentMatchDetails": {"home": _rows(), "away": _rows()}}}
    fams, why = SF.build_families(ev, 1.4, NOW)
    assert SF.SEASON not in fams
    assert why[SF.SEASON] == "cup has no league table (knockout format)"


def test_cup_without_status_keeps_generic_reason():
    ev = {"home": "Gainare Tottori", "away": "Cerezo Osaka", "league": "J.League Cup",
          "stats": {"recentMatchDetails": {"home": _rows(), "away": _rows()}}}
    _, why = SF.build_families(ev, 1.4, NOW)
    assert why[SF.SEASON] == "played < 5 or standings missing"     # §23.10 (D1)
