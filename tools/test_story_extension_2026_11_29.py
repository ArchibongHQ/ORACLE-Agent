"""Owner 2026-11-29: the markets his own pick lists use are story markets: Win Either Half, Double Chance, Draw No Bet,
"side or Over 2.5", Both Halves Under 1.5 No, first-half Excluded Goals, team totals and the handicap cover.
Row strings below are the real ones the pool prices (fam / selection)."""
import pytest

from tools import hfpts_story_market as M
from tools.test_story_market_2026_11_29 import _ctx


def _row(fam, selection, odds=1.5, key="k"):
    return {"fam": fam, "selection": selection, "odds": odds, "key": key, "p_stats": 0.6}


ROWS = [
    _row("Win Either Half", "Foo to Win Either Half - Yes", key="50|Yes"),
    _row("Win Either Half", "Bar to Win Either Half - Yes", key="51|Yes"),
    _row("DNB / No Bet", "Foo Draw No Bet", key="11|home"),
    _row("DNB / No Bet", "Bar Draw No Bet", key="11|away"),
    _row("Double Chance", "Foo or Bar (12)", key="10|12"),
    _row("Result/Goals Combos", "Foo or Over 2.5 - Yes", key="854|2.5|Yes"),
    _row("Result/Goals Combos", "Bar or Over 2.5 - Yes", key="858|2.5|Yes"),
    _row("Halves Specials", "Both Halves Under 1.5 - No", key="59|1.5|No"),
    _row("Halves Specials", "Both Halves Under 1.5 - Yes", key="59|1.5|Yes"),
    _row("Excluded Goals", "1H Total goals NOT 1", key="810002|1"),
    _row("Excluded Goals", "1H Total goals NOT 2", key="810002|2"),
    _row("Team Goals", "Foo Over 1.5 Goals", key="19|O|1.5"),
    _row("Team Goals", "Bar Under 1.5 Goals", key="20|U|1.5"),
    _row("Asian Handicap", "Foo +1.5", key="16|home|1.5"),
    _row("Asian Handicap", "Bar +1.5", key="16|away|1.5"),
    _row("Asian Handicap", "Bar +1", key="16|away|1"),
]


def _stories(lh, la, s1=0.45):
    ctx = _ctx(lh, la, home="Foo", away="Bar", s1=s1)
    c = M.central(ctx)
    return ctx, c, {n: (s, ev) for n, s, ev in M.stories_of(ctx, c)}


def _pick(story, ctx, c):
    row, why = M.match_market(story, c, ROWS, ctx)
    return row, why


def test_moderate_favourite_is_to_win_either_half_not_a_1x2():
    ctx, c, st = _stories(1.75, 0.95)             # expected difference +0.80: clear but not a runaway
    assert "HOME_WEH" in st and "HOME_DOMINANT" not in st
    row, why = _pick("HOME_WEH", ctx, c)
    assert row["selection"] == "Foo to Win Either Half - Yes", why


def test_low_draw_chance_is_a_double_chance_12_story():
    ctx, c, st = _stories(3.0, 0.45)
    assert c["p_draw"] <= M.NO_DRAW_P and "NO_DRAW" in st
    assert _pick("NO_DRAW", ctx, c)[0]["selection"] == "Foo or Bar (12)"


def test_a_favourite_with_draw_risk_is_a_draw_no_bet_story():
    ctx, c, st = _stories(1.5, 1.0)
    assert "HOME_DNB" in st and "AWAY_DNB" not in st
    assert _pick("HOME_DNB", ctx, c)[0]["selection"] == "Foo Draw No Bet"


def test_favourite_in_a_goal_fixture_is_the_side_or_over_2_5_combo():
    ctx, c, st = _stories(2.1, 1.0)
    assert "HOME_OR_OVER" in st
    assert _pick("HOME_OR_OVER", ctx, c)[0]["selection"] == "Foo or Over 2.5 - Yes"
    ctx2, c2, st2 = _stories(0.9, 2.0)
    assert "AWAY_OR_OVER" in st2
    assert _pick("AWAY_OR_OVER", ctx2, c2)[0]["selection"] == "Bar or Over 2.5 - Yes"


def test_goal_rich_fixture_is_both_halves_under_1_5_no():
    ctx, c, st = _stories(2.0, 1.4)
    assert "BH_UNDER_NO" not in st                 # audit 2026-12-01: no half-time scores, no measured rate, no story
    ctx["r"] = {"home": [{"venue": "home", "gf": 2, "ga": 1, "htGf": 2, "htGa": 0}] * 8,
                "away": [{"venue": "away", "gf": 1, "ga": 2, "htGf": 0, "htGa": 0}] * 8}
    c = M.central(ctx)
    st = {n: (s, ev) for n, s, ev in M.stories_of(ctx, c)}
    assert "BH_UNDER_NO" in st
    assert _pick("BH_UNDER_NO", ctx, c)[0]["selection"] == "Both Halves Under 1.5 - No"


def test_a_very_goal_rich_first_half_excludes_one_goal():
    ctx, c, st = _stories(3.0, 2.2, s1=0.46)      # 5.2 goals, 2.4 first-half goals
    assert "EXCLUDED_1H_1" in st
    assert _pick("EXCLUDED_1H_1", ctx, c)[0]["selection"] == "1H Total goals NOT 1"
    quiet = _stories(1.2, 0.9)[2]
    assert not any(k.startswith("EXCLUDED_1H") for k in quiet)


def test_team_totals_follow_the_sides_own_expected_goals():
    ctx, c, st = _stories(2.2, 0.7)
    assert "HOME_TEAM_OVER" in st and "AWAY_TEAM_UNDER" in st
    assert _pick("HOME_TEAM_OVER", ctx, c)[0]["selection"] == "Foo Over 1.5 Goals"
    assert _pick("AWAY_TEAM_UNDER", ctx, c)[0]["selection"] == "Bar Under 1.5 Goals"


def test_the_underdog_cover_prefers_plus_one_then_plus_one_and_a_half():
    ctx, c, st = _stories(1.75, 0.95)
    assert "AWAY_COVER" in st
    assert _pick("AWAY_COVER", ctx, c)[0]["selection"] == "Bar +1"
    rows = [r for r in ROWS if r["selection"] != "Bar +1"]
    row, _ = M.match_market("AWAY_COVER", c, rows, ctx)
    assert row["selection"] == "Bar +1.5"


def test_every_new_story_maps_to_an_engine_family_and_a_slip():
    new = ["HOME_WEH", "AWAY_WEH", "HOME_DNB", "AWAY_DNB", "NO_DRAW", "HOME_COVER", "AWAY_COVER", "HOME_OR_OVER",
           "AWAY_OR_OVER", "BH_UNDER_NO", "EXCLUDED_1H_1", "EXCLUDED_1H_2", "HOME_TEAM_OVER", "AWAY_TEAM_OVER",
           "HOME_TEAM_UNDER", "AWAY_TEAM_UNDER"]
    allowed = set()
    for v in M.SLIP_STORIES.values():
        allowed |= set(v or ())
    for s in new:
        assert s in M.ENGINE_STORY and s in M.STORY_LABEL, s
        assert s in allowed or s in ("EXCLUDED_1H_2",), s


def test_missing_prices_report_why_instead_of_failing():
    ctx, c, st = _stories(1.75, 0.95)
    row, why = M.match_market("HOME_WEH", c, [], ctx)
    assert row is None and why


def test_rationale_is_plain_english_and_names_the_data():
    ctx, c, st = _stories(2.1, 1.0)
    row = dict(ROWS[5], p_fair=0.7, p_stats=0.74, odds=1.3)
    text = M.explain({"home": "Foo", "away": "Bar"}, ctx, c, "HOME_OR_OVER", row, st["HOME_OR_OVER"][1])
    assert "Foo v Bar" in text and "Foo or Over 2.5" in text and "74%" in text and "70%" in text
