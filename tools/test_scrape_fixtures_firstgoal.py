"""[2026-11-02] `fg` (first-goal flag) on rows of the lastx parsers.

Raw shape (live probe 2026-11-02): match["firstgoal"] is the venue string
"home" / "away" or null (null on every 0-0 and on ~8% of matches with goals).
"""
from __future__ import annotations

from tools.scrape_fixtures import (
    _parse_recent_match_details,
    _parse_recent_match_details_long,
)

ME = {"_id": 44, "uid": 8}


def _m(home_me: bool, h: int, a: int, **extra) -> dict:
    me = {"_id": 44, "uid": 8}
    opp = {"_id": 99, "uid": 77}
    m = {
        "teams": {"home": me if home_me else opp, "away": opp if home_me else me},
        "result": {"home": h, "away": a},
        "periods": {"ft": {"home": h, "away": a}},
        "corners": {"home": 5, "away": 3},
        "time": {"date": "01/11/26"},
    }
    m.update(extra)
    return m


def _doc(*matches) -> dict:
    return {"team": ME, "matches": list(matches)}


def test_fg_home_venue_scored_and_conceded():
    doc = _doc(_m(True, 2, 1, firstgoal="home"), _m(True, 0, 1, firstgoal="away"))
    rows = _parse_recent_match_details(doc)
    assert [r["fg"] for r in rows] == ["scored", "conceded"]


def test_fg_away_venue_scored_and_conceded():
    doc = _doc(_m(False, 1, 2, firstgoal="away"), _m(False, 1, 0, firstgoal="home"))
    rows = _parse_recent_match_details(doc)
    assert [r["fg"] for r in rows] == ["scored", "conceded"]


def test_fg_goalless_draw_is_none_string():
    rows = _parse_recent_match_details(_doc(_m(True, 0, 0, firstgoal=None)))
    assert rows[0]["fg"] == "none"


def test_fg_missing_or_unreadable_omits_key_with_goals():
    doc = _doc(
        _m(True, 1, 1),  # field absent
        _m(True, 1, 0, firstgoal=None),  # null with goals scored
        _m(True, 1, 0, firstgoal=7),  # unreadable
    )
    rows = _parse_recent_match_details(doc)
    assert len(rows) == 3
    assert all("fg" not in r for r in rows)
    assert all(r["venue"] == "home" and "gf" in r and "htGf" in r for r in rows)


def test_fg_long_rows():
    doc = _doc(
        *[_m(True, 1, 0, firstgoal="home") for _ in range(5)],
        _m(True, 2, 1, firstgoal="home"),
        _m(False, 1, 2, firstgoal="home"),
        _m(False, 0, 0),
        _m(True, 1, 0),
    )
    rows = _parse_recent_match_details_long(doc)
    assert [r.get("fg") for r in rows] == ["scored", "conceded", "none", None]
    assert "fg" not in rows[3]
    assert rows[0]["cf"] == 5.0 and rows[0]["ca"] == 3.0
