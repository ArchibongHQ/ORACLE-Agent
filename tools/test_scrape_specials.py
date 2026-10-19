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


def test_parse_real_gismo_values_shape():
    """The live `match_details` doc stores `{"values": {id: {name, value}}}`.

    The first D draft read `corners.total` and returned None on every real doc,
    so specialsRecent never populated even with a fully warmed cache.
    """
    real = {"_doc": "details", "_matchid": 1, "teams": {"home": "H", "away": "A"},
            "values": {
                "124": {"name": "Corner kicks", "value": {"home": 5, "away": 6}},
                "40": {"name": "Yellow cards", "value": {"home": 1, "away": 2}},
                "45": {"name": "Yellow/red cards", "value": {"home": 0, "away": 1}},
                "50": {"name": "Red cards", "value": {"home": 0, "away": 0}},
                "123": {"name": "Offsides", "value": {"home": 0, "away": 3}},
                "129": {"name": "Fouls", "value": {"home": 13, "away": 10}},
                "125": {"name": "Shots on target", "value": {"home": 4, "away": 2}},
                "goalattempts": {"name": "Goal attempts", "value": {"home": 6, "away": 7}},
            }}
    c = SF._parse_match_details_counts(real)
    assert c["corners"] == (5, 6)
    assert c["cards"] == (1, 3)       # yellow + (red + yellow/red)
    assert c["yellow"] == (1, 2)
    assert c["offsides"] == (0, 3)
    assert c["fouls"] == (13, 10)
    assert c["sot"] == (4, 2)
    assert c["shots"] == (6, 7)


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


# ── cost bounds (audit P1): attempt cap + per-run uncached-fetch budget ───────

def _lastx_n(n, base=3000):
    return {"team": {"_id": 1, "uid": 11},
            "matches": [{"_id": base + i, "teams": {"home": {"_id": 1}, "away": {"_id": 2}}}
                        for i in range(n)]}


def test_empty_match_details_never_fan_out_past_ten_attempts():
    calls = []

    def empty(mid):
        calls.append(mid)
        return None

    assert SF._build_specials_recent(_lastx_n(30), fetch=empty) is None
    assert calls == [str(3000 + i) for i in range(10)]  # the 10 most recent only


def _budget_env(monkeypatch, tmp_path, budget):
    monkeypatch.setattr(SF, "_MATCH_DETAILS_DIR", tmp_path)
    monkeypatch.setattr(SF, "_SPECIALS_FETCHES", 0)
    monkeypatch.setattr(SF.time, "sleep", lambda _s: None)
    monkeypatch.setenv("ORACLE_SPECIALS_FETCH_BUDGET", str(budget))
    fetched = []

    def fake_gismo(q):
        fetched.append(q)
        return _doc()

    monkeypatch.setattr(SF, "_gismo_doc", fake_gismo)
    return fetched


def test_uncached_fetch_budget_caps_network_calls(monkeypatch, tmp_path):
    fetched = _budget_env(monkeypatch, tmp_path, 4)
    out = SF._build_specials_recent(_lastx_n(10, 4000))
    assert len(fetched) == 4 and out["n"] == 4
    # Budget spent: further uncached matches are skipped, no network call.
    assert SF._build_specials_recent(_lastx_n(10, 5000)) is None
    assert len(fetched) == 4


def test_cached_reads_never_spend_the_budget(monkeypatch, tmp_path):
    fetched = _budget_env(monkeypatch, tmp_path, 3)
    SF._build_specials_recent(_lastx_n(3, 6000))  # spends the whole budget of 3
    assert len(fetched) == 3
    out = SF._build_specials_recent(_lastx_n(3, 6000))  # all cached now
    assert len(fetched) == 3 and out["n"] == 3


def test_zero_budget_is_unbounded(monkeypatch, tmp_path):
    fetched = _budget_env(monkeypatch, tmp_path, 0)
    SF._build_specials_recent(_lastx_n(10, 7000))
    assert len(fetched) == 10 and SF._specials_fetch_budget() == float("inf")


def test_empty_doc_is_not_cached_and_tmp_names_are_unique(monkeypatch, tmp_path):
    monkeypatch.setattr(SF, "_MATCH_DETAILS_DIR", tmp_path)
    monkeypatch.setattr(SF.time, "sleep", lambda _s: None)
    monkeypatch.setattr(SF, "_gismo_doc", lambda q: {})
    assert SF._fetch_match_details("8001") is None
    assert not list(tmp_path.iterdir())  # nothing cached for an empty/unparseable doc
    monkeypatch.setattr(SF, "_gismo_doc", lambda q: {"_doc": "exception"})
    assert SF._fetch_match_details("8001") is None and not list(tmp_path.iterdir())
    monkeypatch.setattr(SF, "_gismo_doc", lambda q: _doc())
    assert SF._fetch_match_details("8001") is not None
    assert [p.name for p in tmp_path.iterdir()] == ["8001.json"]  # tmp renamed away
    names = []
    real_replace = SF.os.replace
    monkeypatch.setattr(SF.os, "replace", lambda a, b: (names.append(Path(a).name), real_replace(a, b)))
    SF._write_match_details_cache("8002", _doc())
    SF._write_match_details_cache("8002", _doc())
    assert len(names) == 2 and names[0] != names[1]


import pytest


@pytest.mark.xfail(strict=True, reason=(
    "TODO: no real captured match_details sample with a half split exists in the repo "
    "(tools/fixtures/gismo has none), so the real shape of first-half values is unknown "
    "and corners_1h / cards_1h are never produced from the real feed; 1H corner/card "
    "markets stay unsettleable. Capture one live match_details doc, save it under "
    "tools/fixtures/gismo/, then parse it and drop this xfail. Do NOT invent a shape."))
def test_real_feed_first_half_counts_todo():
    real = {"values": {"124": {"name": "Corner kicks", "value": {"home": 5, "away": 6}}}}
    c = SF._parse_match_details_counts(real)
    assert c and "corners_1h" in c


def test_real_shape_uncovered_match_zeros_are_dropped_not_kept():
    """Audit 2026-10-18: Sportradar serves zeros for matches it does not cover.

    A (0, 0) corners / fouls / shots / shots-on-target pair never happens in a covered
    match, so it must be dropped (not averaged into specialsRecent or graded as a real
    0). An all-zero document is 'not covered' and returns None. Cards and offsides can
    legitimately be 0-0 and are kept when the rest of the document is real.
    """
    uncovered = {"values": {
        "124": {"name": "Corner kicks", "value": {"home": 0, "away": 0}},
        "40": {"name": "Yellow cards", "value": {"home": 0, "away": 0}},
        "50": {"name": "Red cards", "value": {"home": 0, "away": 0}},
        "123": {"name": "Offsides", "value": {"home": 0, "away": 0}},
        "129": {"name": "Fouls", "value": {"home": 0, "away": 0}},
        "125": {"name": "Shots on target", "value": {"home": 0, "away": 0}},
    }}
    assert SF._parse_match_details_counts(uncovered) is None

    partly = {"values": {
        "124": {"name": "Corner kicks", "value": {"home": 0, "away": 0}},
        "40": {"name": "Yellow cards", "value": {"home": 2, "away": 1}},
        "50": {"name": "Red cards", "value": {"home": 0, "away": 0}},
        "123": {"name": "Offsides", "value": {"home": 0, "away": 0}},
        "129": {"name": "Fouls", "value": {"home": 11, "away": 9}},
    }}
    c = SF._parse_match_details_counts(partly)
    assert "corners" not in c            # 0-0 corners is a coverage artefact
    assert c["fouls"] == (11, 9)
    assert c["offsides"] == (0, 0)       # plausible in a covered match: kept
    assert c["cards"] == (2, 1)


def test_second_yellow_is_one_yellow_plus_one_red_and_35_points():
    """[2026-10-18 decision] Real numbers of sr:match 66887092 (Paranaense):
    match_timeline shows away yellows Pereira 22', Piquerez 35' and Pereira's
    yellow/red 43'; match_details reports type 40 = 2 (the 2nd yellow is NOT in
    it), 45 = 1, 50 = 0. Parsed: away yellow 2, away red 1 (the yellow/red is a
    dismissal), away cards 3, so booking points 2*10 + 1*25 = 45 = Piquerez 10 +
    Pereira 35 (capped at 35 per player, never 10 + 10 + 25 = 45 for him alone)."""
    real = {"values": {
        "40": {"name": "Yellow cards", "value": {"home": 2, "away": 2}},
        "45": {"name": "Yellow/red cards", "value": {"home": 0, "away": 1}},
        "50": {"name": "Red cards", "value": {"home": 0, "away": 0}},
    }}
    c = SF._parse_match_details_counts(real)
    assert c["yellow"] == (2, 2)
    assert c["red"] == (0, 1)
    assert c["cards"] == (2, 3)
    pts = tuple(10 * y + 25 * r for y, r in zip(c["yellow"], c["red"]))
    assert pts == (20, 45)


def test_straight_red_and_yellow_red_both_count_as_red():
    real = {"values": {
        "40": {"name": "Yellow cards", "value": {"home": 1, "away": 0}},
        "45": {"name": "Yellow/red cards", "value": {"home": 1, "away": 0}},
        "50": {"name": "Red cards", "value": {"home": 1, "away": 1}},
    }}
    c = SF._parse_match_details_counts(real)
    assert c["red"] == (2, 1)
    assert c["cards"] == (3, 1)
