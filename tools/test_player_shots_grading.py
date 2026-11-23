"""PR 3b: player shots (776) and shots on goal (777) grade from per-player counts; scorer/carded stay log-only.
No network: the fetcher's gismo and Google AI Mode callables are mocked."""
from __future__ import annotations

import json

import pytest

from tools import fetch_player_shots as F
from tools import market_registry as R
from tools.settlement import book_as_grade as B
from tools.settlement import grading

PLAYERS = {
    "Kevin De Bruyne": {"shots": 3, "sot": 1, "played": True},
    "Hakan Çalhanoğlu": {"shots": 4, "sot": 2, "played": True},
    "Bernardo Silva": {"shots": 1, "sot": 0, "played": True},
    "David Silva": {"shots": 0, "sot": 0, "played": True},
    "Leandro Trossard": {"shots": None, "sot": None, "played": None},
    "Hans Vanaken": {"shots": 0, "sot": 0, "played": False},
}


def mr(players=PLAYERS):
    return grading.MatchResult(home_goals=1, away_goals=0, player_shots=players)


def ba(mid, sel):
    return {"market_name": R.PLAYER_SHOTS[mid][0], "specifier": "variant=pre:playerprops:1:2", "selection_desc": sel}


def out(b, r):
    g, why = B.grade_book_as(b, r, 1.9)
    return (g.outcome if g else None), why


@pytest.mark.parametrize("mid,sel,want", [
    ("776", "De Bruyne, Kevin (Belgium) 3+", "win"),
    ("776", "De Bruyne, Kevin (Belgium) 4+", "loss"),
    ("777", "De Bruyne, Kevin (Belgium) 1+", "win"),
    ("777", "De Bruyne, Kevin (Belgium) 2+", "loss"),
    ("776", "Calhanoglu, Hakan (Turkiye) 4+", "win"),           # accents and case
    ("777", "Hakan Calhanoglu (Turkiye) 2+", "win"),            # 'First Surname' order
    ("776", "K. De Bruyne (Belgium) 3+", "win"),                # initial + surname
    ("776", "Silva, Bernardo (Portugal) 1+", "win"),
    ("776", "Silva, David (Spain) 1+", "loss"),
    ("776", "De Bruyne, Kevin (Belgium) Over 2.5", "win"),
    ("776", "De Bruyne, Kevin (Belgium) Under 2.5", "loss"),
    ("776", "Vanaken, Hans (Belgium) 2+", "push"),               # feed says he did not play: refund
])
def test_grades(mid, sel, want):
    got, why = out(ba(mid, sel), mr())
    assert got == want, why


@pytest.mark.parametrize("mid,sel,res", [
    ("776", "De Bruyne, Kevin (Belgium) 2+", grading.MatchResult(home_goals=1, away_goals=0)),   # no player feed
    ("776", "De Bruyne, Kevin (Belgium) 2+", mr({})),
    ("776", "Lukaku, Romelu (Belgium) 1+", mr()),                                                # not in feed
    ("776", "Silva (Portugal) 1+", mr()),                                                        # ambiguous surname
    ("776", "Trossard, Leandro (Belgium) 1+", mr()),                                             # count unknown
    ("776", "De Bruyne, Kevin (Belgium)", mr()),                                                 # unreadable selection
])
def test_missing_or_ambiguous_data_is_ungraded(mid, sel, res):
    got, why = out(ba(mid, sel), res)
    assert got is None and why


def test_shots_count_absent_but_sot_present_grades_only_sot():
    pl = {"Kevin De Bruyne": {"shots": None, "sot": 2, "played": True}}
    assert out(ba("776", "De Bruyne, Kevin (Belgium) 1+"), mr(pl))[0] is None
    assert out(ba("777", "De Bruyne, Kevin (Belgium) 2+"), mr(pl))[0] == "win"


def test_has_rule_true_for_player_shots_and_false_for_unreadable():
    assert B.has_rule(ba("776", "De Bruyne, Kevin (Belgium) 2+"))
    assert B.has_rule(ba("777", "Ozan Kabak (Turkey) 1+"))
    assert not B.has_rule(ba("776", "Draw"))
    assert not B.has_rule({"market_name": "Player SOT outside box", "specifier": "", "selection_desc": "Ozan Kabak (Turkey) 1+"})
    assert not B.has_rule({"market_name": "Player Goals", "specifier": "", "selection_desc": "Haaland, Erling (Norway) 1+"})


def test_registry_shots_gradeable_scorer_and_carded_not():
    for mid, name in (("776", "Player shots"), ("777", "Player shots on goal")):
        c = R.classify(mid, name)
        assert c["family"] == "player_shots" and c["gradeable"] and c["kind"] == "player_shots"
        assert c["hold"]                                    # graded, but never pooled until a story selects it
    for mid, name in (("775", "Player Goals"), ("800231", "Player SOT outside box"), ("1", "Anytime Goalscorer"),
                      ("2", "Player to be carded"), ("3", "Player assists")):
        c = R.classify(mid, name)
        assert c["family"] == "player_prop" and not c["gradeable"]


# ---------------------------------------------------------------- fetcher
GISMO = {"match": {"teams": {
    "home": {"players": {"1": {"name": "Lenglet, Clement", "stats": {"minutes": {"value": {"total": "90"}},
                                                                    "shots_on_goal": {"value": {"total": "2"}}}},
                         "2": {"name": "Bench, Joe", "stats": {"minutes": {"value": {"total": "0"}}}},
                         "3": {"name": "NoStats, Ann", "stats": {}}}},
    "away": {"players": {}}}}}
ANSWER = "Here you go:\n| Player | Shots | SOT |\n| Salah, Mohamed | 4 | 2 |\n**Nunez, Darwin** | 3 | 1\nNo one else shot."


def test_parsers():
    g = F.parse_gismo_players(GISMO)
    assert g == {"Lenglet, Clement": {"shots": None, "sot": 2, "played": True},
                 "Bench, Joe": {"shots": None, "sot": None, "played": False}}
    a = F.parse_aimode_answer(ANSWER)
    assert a == {"Salah, Mohamed": {"shots": 4, "sot": 2, "played": None},
                 "Nunez, Darwin": {"shots": 3, "sot": 1, "played": None}}
    assert F.parse_aimode_answer("| X | 1 | 5 |") == {} and F.parse_aimode_answer(None) == {}


def test_fetch_prefers_gismo_then_caches(tmp_path):
    calls = []

    def gismo(q):
        calls.append(q)
        return GISMO

    def no_ask(q):
        pytest.fail("AI Mode must not run when gismo answered")

    pl, why = F.fetch_player_shots("A", "B", "2026-11-20", "sr:match:123", root=tmp_path, gismo_doc=gismo, ask=no_ask)
    assert why == "gismo" and calls == ["stats_match_stats/123"] and "Lenglet, Clement" in pl
    assert (tmp_path / ".tmp" / "player_shots" / "2026-11-20" / "sr_match_123.json").exists()

    def miss(q):
        pytest.fail("cache miss")

    pl2, why2 = F.fetch_player_shots("A", "B", "2026-11-20", "sr:match:123", root=tmp_path, gismo_doc=miss, ask=miss)
    assert why2 == "cache" and pl2 == pl


def test_fetch_falls_back_to_ai_mode(tmp_path):
    asked = []
    pl, why = F.fetch_player_shots("A", "B", "2026-11-20", "sr:match:123", root=tmp_path,
                                   gismo_doc=lambda q: {"match": {}}, ask=lambda q: asked.append(q) or ANSWER)
    assert why == "google_ai_mode" and "Salah, Mohamed" in pl and "A vs B" in asked[0]
    assert json.loads(next((tmp_path / ".tmp").rglob("*.json")).read_text(encoding="utf-8"))["source"] == "google_ai_mode"


def test_fetch_fail_open_and_never_caches_failure(tmp_path):
    def boom(q):
        raise RuntimeError("captcha")

    pl, why = F.fetch_player_shots("A", "B", "2026-11-20", "sr:match:123", root=tmp_path, gismo_doc=boom, ask=boom)
    assert pl == {} and "gismo error" in why and "google_ai_mode error" in why
    pl, why = F.fetch_player_shots("A", "B", "2026-11-20", None, root=tmp_path, ask=lambda q: "no data")
    assert pl == {} and "no player shots" in why
    assert not list((tmp_path / ".tmp").rglob("*.json"))
