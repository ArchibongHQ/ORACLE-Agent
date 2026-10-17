"""§23.13 (2026-10-18.1, PR D WS9-A): match_details parsing + specialsRecent.

Offline only (injectable fetch; never hits gismo). Covers the D11 shapes:
per-match counts incl. 1H splits, the for/against averaging from the queried
team's point of view, the 10-match cap, and the never-fabricate rule.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import scrape_fixtures as SF


def _doc(home=(7, 3), h1=(5, 1), cards=(3, 2)):
    return {"corners": {"total": {"home": home[0], "away": home[1]},
                        "p1": {"home": h1[0], "away": h1[1]}},
            "cards": {"total": {"home": cards[0], "away": cards[1]},
                      "yellow": {"home": cards[0], "away": cards[1]}},
            "offsides": {"total": {"home": 1, "away": 0}},
            "fouls": {"total": {"home": 12, "away": 15}},
            "shots": {"total": {"home": 14, "away": 11}},
            "sot": {"total": {"home": 6, "away": 6}}}


def test_parse_counts_and_1h_splits():
    c = SF._parse_match_details_counts(_doc())
    assert c["corners"] == (7, 3)
    assert c["corners_1h"] == (5, 1)
    assert c["cards"] == (3, 2)
    assert c["offsides"] == (1, 0)
    assert c["fouls"] == (12, 15)
    assert c["shots"] == (14, 11)
    assert c["sot"] == (6, 6)


def test_parse_missing_never_zero_filled():
    assert SF._parse_match_details_counts({}) is None
    assert SF._parse_match_details_counts({"corners": {}}) is None
    c = SF._parse_match_details_counts({"corners": {"total": {"home": 7, "away": 3}}})
    assert c == {"corners": (7, 3)}


def _lastx(n=3, home=True):
    ms = []
    for i in range(n):
        ms.append({"_id": 1000 + i,
                   "teams": {"home": {"_id": 1, "uid": 11}, "away": {"_id": 2, "uid": 22}}})
    team = {"_id": 1, "uid": 11} if home else {"_id": 2, "uid": 22}
    return {"team": team, "matches": ms}


def test_builder_averages_for_against():
    docs = {str(1000 + i): _doc(home=(7, 3)) for i in range(3)}
    out = SF._build_specials_recent(_lastx(), fetch=docs.get)
    assert out["n"] == 3
    assert out["for"]["corners"] == 7.0      # queried team is home
    assert out["against"]["corners"] == 3.0
    out2 = SF._build_specials_recent(_lastx(home=False), fetch=docs.get)
    assert out2["for"]["corners"] == 3.0     # queried team is away
    assert out2["against"]["corners"] == 7.0


def test_builder_caps_at_ten_and_skips_bad():
    docs = {str(2000 + i): _doc() for i in range(12)}
    lastx = {"team": {"_id": 1, "uid": 11},
             "matches": [{"_id": 2000 + i, "teams": {"home": {"_id": 1}, "away": {"_id": 2}}} for i in range(12)]}
    out = SF._build_specials_recent(lastx, fetch=docs.get)
    assert out["n"] == 10
    assert SF._build_specials_recent(_lastx(), fetch=lambda _: None) is None
    assert SF._build_specials_recent({}, fetch=docs.get) is None
