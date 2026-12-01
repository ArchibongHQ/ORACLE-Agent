"""Board fact-check 2026-11-30: senior clubs with "Youth" in the name are kept, reserve sides with a club suffix,
a one-word "Nextgen" or a "2" suffix are marked as reserve teams. Owner 2026-12-01: a team marker alone no longer
makes the fixture non-senior; the competition decides (tools/test_fixture_class_2026_12_01.py)."""
from tools import hfpts_story_market as M
from tools.non_senior_rules import classify, is_non_senior_team


def _ev(home, away="SaiPa FC", league="Azadegan League"):
    return {"home": home, "away": away, "league": league}


def test_reserve_team_names_are_marked():
    for home in ("Foolad Khuzestan B FC", "AL Rayyan Nextgen", "FC Kolos Kovalivka 2", "RC Celta Fortuna",
                 "Real Madrid Castilla", "Jong Ajax", "Barcelona B", "Arsenal U21", "Mamelodi Sundowns Youth"):
        assert is_non_senior_team(home), home


def test_senior_club_names_are_not_marked():
    for home in ("Kabati Youth FC", "Fortuna Sittard", "Schalke 04", "Hannover 96", "Gor Mahia FC", "SaiPa FC"):
        assert not is_non_senior_team(home), home


def test_a_reserve_side_in_a_senior_league_is_senior():
    for home in ("Foolad Khuzestan B FC", "AL Rayyan Nextgen", "FC Kolos Kovalivka 2", "Jong Ajax"):
        assert classify(_ev(home)) == ("senior", None), home
        assert M.classify_fixture(_ev(home)) == ("senior", None), home


def test_league_markers_set_the_class():
    assert classify(_ev("A", "B", "Premier League Women"))[0] == "women_senior"
    assert classify(_ev("A", "B", "U19 Elite League"))[0] == "development"
