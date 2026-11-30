"""Board fact-check 2026-11-30: senior clubs with "Youth" in the name are kept, reserve sides with a club suffix,
a one-word "Nextgen" or a "2" suffix are dropped."""
from tools import hfpts_story_market as M
from tools.non_senior_rules import is_non_senior


def _ev(home, away="SaiPa FC", league="Azadegan League"):
    return {"home": home, "away": away, "league": league}


def test_reserve_sides_are_dropped():
    for home in ("Foolad Khuzestan B FC", "AL Rayyan Nextgen", "FC Kolos Kovalivka 2", "RC Celta Fortuna",
                 "Real Madrid Castilla", "Jong Ajax", "Barcelona B", "Arsenal U21", "Mamelodi Sundowns Youth"):
        assert is_non_senior(_ev(home)), home
        assert M.is_non_senior(_ev(home)), home


def test_senior_clubs_are_kept():
    for home in ("Kabati Youth FC", "Fortuna Sittard", "Schalke 04", "Hannover 96", "Gor Mahia FC", "SaiPa FC"):
        assert not is_non_senior(_ev(home)), home
        assert not M.is_non_senior(_ev(home)), home


def test_league_markers_still_drop():
    assert is_non_senior(_ev("A", "B", "Premier League Women"))
    assert is_non_senior(_ev("A", "B", "U19 Elite League"))
