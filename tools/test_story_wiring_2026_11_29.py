"""Owner 2026-11-29: the stats-v1 board takes each fixture's market from the story its combined data tells.
These tests pin the wiring: apply_to_analysis, the story-strength fixture ranking and the data-integrity guards."""
import os

import pytest

from tools import hfpts_engine_v6 as E
from tools import hfpts_slips_stats as SS
from tools import hfpts_story_market as M
from tools.test_story_market_2026_11_29 import _ctx, _rows


def _leg(line, odds=1.5, p=0.6, side="O", story="GOALS"):
    return {"fam": "Goals O/U", "key": f"18|{side}|{line}", "selection": f"{'Over' if side == 'O' else 'Under'} {line:g} Goals",
            "odds": odds, "p_stats": p, "eventId": "e1", "story": story, "book_as": {"market_name": "Over/Under"}}


def _an(legs):
    return {"legs": legs, "chosen": {"key": "old", "story": "GOALS"}, "no_bet_reason": None}


def test_the_story_pick_replaces_the_old_line_pick_and_keeps_it_for_audit():
    ctx = _ctx(3.1, 0.8, league_o25=0.55, home="Home", away="Away")
    an = _an([_leg(0.5), _leg(1.5), _leg(2.5), _leg(3.5)])
    M.apply_to_analysis({"home": "Home", "away": "Away"}, an, lambda e: ctx, lambda l: True)
    assert an["chosen"]["story"] == "GOALS" and an["chosen"]["story_name"] == "GOALS_HIGH"
    assert an["chosen"]["key"] == "18|O|3.5" or an["chosen"]["key"] == "18|O|2.5"       # never Over 0.5 or Over 1.5
    assert an["chosen_old"]["key"] == "old"
    assert an["chosen"]["chosen_by"].startswith("story-market: GOALS_HIGH")
    assert an["chosen"]["story_strength"] > 0 and an["story_legs"][0] is an["chosen"]


def test_a_fixture_with_no_marketable_story_is_no_bet_with_a_reason_never_padded():
    ctx = _ctx(1.2, 1.1, league_o25=0.45)      # 2.3 goals: no goals story; no other data
    an = _an([_leg(2.5)])
    M.apply_to_analysis({"home": "H", "away": "A"}, an, lambda e: ctx, lambda l: True)
    assert an["chosen"] is None and an["no_bet_reason"].startswith("story:")


def test_only_live_stories_can_be_the_chosen_leg():
    ctx = _ctx(3.1, 0.8, league_o25=0.55)
    an = _an([_leg(2.5), _leg(3.5)])
    M.apply_to_analysis({"home": "H", "away": "A"}, an, lambda e: ctx, lambda l: True, live={"BTTS"})
    assert an["chosen"] is None and an["story_legs"]            # the goals leg is still offered to its own slip


def test_unusable_legs_are_never_matched():
    ctx = _ctx(3.1, 0.8, league_o25=0.55)
    an = _an([_leg(2.5)])
    M.apply_to_analysis({"home": "H", "away": "A"}, an, lambda e: ctx, lambda l: False)
    assert an["story_legs"] == [] and an["chosen"] == an["chosen_old"]


def test_rank_key_orders_fixtures_by_story_strength_not_by_safety():
    safe = {"eventId": "a", "key": "k", "p_stats": 0.95, "story_strength": 0.10}
    strong = {"eventId": "b", "key": "k", "p_stats": 0.50, "story_strength": 1.80}
    assert sorted([safe, strong], key=SS.rank_key)[0]["eventId"] == "b"
    assert sorted([dict(safe, story_strength=None), dict(strong, story_strength=None)], key=SS.rank_key)[0]["eventId"] == "a"


def test_enabled_flag_and_rollback(monkeypatch):
    monkeypatch.delenv("ORACLE_STORY_MARKET", raising=False)
    assert M.enabled()
    monkeypatch.setenv("ORACLE_STORY_MARKET", "off")
    assert not M.enabled()


@pytest.mark.parametrize("odds,ok", [(1.01, True), (1.06, True), (5.0, True), (5.01, False), (1.0, False), (None, False)])
def test_data_integrity_guards_only(odds, ok):
    band = {"leg_odds_min": 1.01, "leg_odds_max": 5.0}
    leg = {"p_stats": 0.3, "odds": odds, "book_as": {"market_name": "Over/Under"}}      # 30% chance: no chance floor applies
    assert E._story_usable(leg, band, {}) is ok


def test_skip_reason_or_missing_model_blocks_a_leg():
    band = {"leg_odds_min": 1.01, "leg_odds_max": 5.0}
    assert not E._story_usable({"p_stats": None, "odds": 1.5}, band, {})
    assert not E._story_usable({"p_stats": 0.7, "odds": 1.5, "stats_skip_reason": "x"}, band, {})


def test_goal_lines_stay_on_the_owners_ladder():
    ctx = _ctx(3.4, 2.2, league_o25=0.6)                  # 5.6 expected goals: capped at Over 3.5, never Over 4.5
    rows = [{"fam": "Goals O/U", "key": f"18|O|{l}", "selection": f"Over {l:g} Goals", "odds": 2.0} for l in (0.5, 1.5, 3.5, 4.5, 5.5)]
    row, story, why = M.match_for_slip("GOALS_ONLY", ctx, rows)
    assert story == "GOALS_HIGH" and row["selection"] == "Over 3.5 Goals", why
    low = _ctx(0.6, 0.5)                                   # 1.1 expected goals: never Under 0.5 / Under 1.5
    urows = [{"fam": "Goals O/U", "key": f"18|U|{l}", "selection": f"Under {l:g} Goals", "odds": 1.4} for l in (0.5, 1.5, 2.5, 3.5)]
    row, story, why = M.match_for_slip("GOALS_ONLY", low, urows)
    assert story == "GOALS_LOW" and row["selection"] == "Under 2.5 Goals", why


def test_normalised_strengths_put_different_stories_on_one_scale():
    legs = [{"story_name": "GOALS_HIGH", "story_strength": s} for s in (0.1, 0.5, 1.0, 2.0, 5.0)]
    legs += [{"story_name": "CORNERS_HIGH", "story_strength": s} for s in (0.1, 0.2, 0.4, 0.6, 0.8)]
    legs += [{"story_name": "BTTS_NO", "story_strength": 0.3}]                    # too few peers: neutral 0.5
    M.normalise_strengths(legs)
    goals = [l["story_strength"] for l in legs if l["story_name"] == "GOALS_HIGH"]
    corners = [l["story_strength"] for l in legs if l["story_name"] == "CORNERS_HIGH"]
    assert goals == corners and goals == sorted(goals) and goals[-1] > goals[0]   # same percentile scale
    assert legs[-1]["story_strength"] == 0.5 and legs[0]["story_strength_raw"] == 0.1


def test_fixture_class_comes_from_the_competition():
    # owner 2026-12-01: the competition decides; a reserve side in a senior league is a senior fixture
    for ev, cls in (({"home": "Peru", "away": "Dominican Republic", "league": "Int. Friendly Games W"}, "women_senior"),
                    ({"home": "Peterborough United Lfc", "away": "Rugby Borough Women", "league": "FA Cup"}, "women_senior"),
                    ({"home": "Foo", "away": "Bar", "league": "U21 Elite League"}, "development"),
                    ({"home": "Real Madrid Castilla", "away": "Foo", "league": "Primera RFEF"}, "senior"),
                    ({"home": "Milan Futuro", "away": "Foo", "league": "Serie C"}, "senior"),
                    ({"home": "Hamburger SV II", "away": "Foo", "league": "Regionalliga"}, "senior"),
                    ({"home": "Bayern Munich", "away": "Dortmund", "league": "Bundesliga"}, "senior"),
                    ({"home": "Arsenal", "away": "Chelsea", "league": "Premier League"}, "senior")):
        assert M.classify_fixture(ev)[0] == cls, ev


def test_the_top_40_leg_must_clear_the_odds_floor_but_other_slips_keep_the_chosen_leg():
    ctx = _ctx(3.1, 0.8, league_o25=0.55)
    cheap = _leg(2.5, odds=1.05, p=0.9)
    pricey = _leg(3.5, odds=1.80, p=0.55)
    an = _an([cheap, pricey])
    M.apply_to_analysis({"home": "H", "away": "A"}, an, lambda e: ctx, lambda l: True, top_min_odds=1.19)
    assert an["chosen"] is not None
    assert an["best_leg"] is None or an["best_leg"]["odds"] >= 1.19
