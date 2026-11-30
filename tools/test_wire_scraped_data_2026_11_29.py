"""Owner 2026-11-29: "Ensure all fixtures data as acquired during scraped are wired in to the engine during analysis
and considered."

Each test pins one scraped block the story-to-market selector (tools/hfpts_story_market) now reads: it moves the
output in the expected direction, and a fixture without that block gives exactly the old output.

Run: python -m pytest tools/test_wire_scraped_data_2026_11_29.py -q -p no:cacheprovider
"""
from tools import football_data_features as FDF
from tools import hfpts_story_market as M
from tools import stats_sidecar_features as F
from tools.test_story_market_2026_11_29 import _ctx

TABLES = ({"Premier League|m.oliver": {"shrunkRate": 4.6, "n": 90}, "Premier League|a.taylor": {"shrunkRate": 3.4}},
          {"Premier League": 3.7})


def _ev(**stats):
    return {"eventId": "sr:match:1", "home": "Home", "away": "Away", "leagueId": "sr:tournament:17", "stats": stats}


def _story(stories, name):
    return next((s for s in stories if s[0] == name), None)


def _same(a, b):
    keys = ("mu_home", "mu_away", "mu_total", "s1", "corners_mu", "corners_min", "p_home", "p_draw")
    return all(a[k] == b[k] for k in keys)


# ------------------------------------------------------------------ gap 1: injuries / suspensions
def test_injuries_move_expected_goals_through_the_capped_availability_factors():
    ctx = _ctx(1.6, 1.2)
    base = M.central(ctx, _ev())
    ev = _ev(availability={"home": {"missing_usual_starters": 0}, "away": {"missing_usual_starters": 4,
                                                                         "missing_top_scorer": True}})
    c = M.central(ctx, ev)
    assert c["mu_home"] > base["mu_home"] and c["mu_away"] < base["mu_away"]
    assert 0.90 <= c["mu_away"] / base["mu_away"] <= 1.10            # inside the engine clamp
    assert any("Availability" in a for a in c["adjustments"])
    assert "Adjusted for" in M.key_data(c, c["blk"])


def test_no_availability_block_is_identical_to_the_old_estimate():
    ctx = _ctx(1.6, 1.2)
    assert _same(M.central(ctx, _ev()), M.central(ctx))
    assert M.central(ctx, _ev())["adjustments"] == []


# ------------------------------------------------------------------ gap 3: referee
def test_referee_is_read_from_stats_conditions_and_flipped_to_first_surname():
    ev = _ev(conditions={"referee": {"name": "Oliver, Michael", "id": 65702}})
    assert F.referee_of(ev) == {"name": "Michael Oliver", "id": 65702, "cardsRate": None}
    assert F.referee_of(dict(ev, referee={"name": "John Brooks", "cardsRate": 3.9}))["name"] == "John Brooks"
    assert F.referee_of(_ev()) == {}


def test_referee_factor_comes_from_the_lake_table_and_is_clamped():
    ev = _ev(conditions={"referee": {"name": "Oliver, Michael"}})
    rf = FDF.event_referee_factor(ev, TABLES)
    assert rf["ref_src"] == "empirical" and rf["factor"] == FDF.REF_FACTOR_CLAMP[1]    # 4.6 / 3.7 = 1.24 -> 1.15
    lenient = FDF.event_referee_factor(_ev(conditions={"referee": {"name": "Taylor, Anthony"}}), TABLES)
    assert lenient["factor"] < 1.0
    other_league = dict(ev, leagueId="sr:tournament:999")
    assert FDF.event_referee_factor(other_league, TABLES)["factor"] == 1.0
    assert FDF.event_referee_factor(_ev(), TABLES) == {"referee": None, "factor": 1.0, "ref_src": "none"}


def test_sidecar_row_carries_the_conditions_referee():
    from tools.test_stats_sidecar_features import NOW, event
    e = event()
    e["stats"]["conditions"] = {"referee": {"name": "Oliver, Michael"}}
    row = F.sidecar_row(e, None, NOW)
    assert row["referee"]["referee"] == "Michael Oliver"
    assert F.sidecar_row(event(), None, NOW)["referee"]["factor"] == 1.0


# ------------------------------------------------------------------ gap 4: cards story
def _cards_stats(yellow=2.8, red=0.1, n=8):
    side = {"n": n, "for": {"yellow": yellow, "red": red, "cards": yellow + red},
            "against": {"yellow": yellow, "red": red, "cards": yellow + red}}
    return {"specialsRecent": {"home": side, "away": side}, "league": {"yellow_avg": 4.0, "red_avg": 0.15}}


BOOKINGS = [{"fam": "cards", "selection": f"Bookings - Over/Under {s} {L}", "key": f"139|{s}|{L}", "odds": 1.8}
            for L in (3.5, 4.5, 5.5, 6.5) for s in ("Over", "Under")]


def test_cards_high_story_matches_the_bookings_over_line_it_clears():
    ctx = _ctx(1.4, 1.2)
    c = M.central(ctx, _ev(**_cards_stats()))
    assert abs(c["cards_mu"] - 2 * (2.8 + 0.2)) < 1e-9                # bookings: yellow 1, red 2
    st = _story(M.stories_of(ctx, c), "CARDS_HIGH")
    assert st is not None and st[1] > 0
    row, _why = M.match_market("CARDS_HIGH", c, BOOKINGS, ctx)
    assert row["selection"] == "Bookings - Over/Under Over 4.5"      # 6.0 - 0.6 margin = 5.4: clears 4.5, not 5.5
    assert not M.is_pivot_selection("CARDS_HIGH", row["selection"])   # 'Over/Under' in the market name is not an Under
    assert M.is_pivot_selection("CARDS_HIGH", "Bookings - Over/Under Under 4.5")
    assert M.ENGINE_STORY["CARDS_HIGH"] == "CARDS" and "CARDS_HIGH" in M.SLIP_STORIES["STATS_CARDS"]
    assert "Bookings per game" in M.key_data(c, c["blk"])


def test_referee_factor_raises_expected_bookings(monkeypatch):
    monkeypatch.setattr(FDF, "_REF_TABLES", [TABLES])
    ctx = _ctx(1.4, 1.2)
    plain = M.central(ctx, _ev(**_cards_stats(yellow=2.1)))
    strict = M.central(ctx, _ev(conditions={"referee": {"name": "Oliver, Michael"}}, **_cards_stats(yellow=2.1)))
    assert abs(strict["cards_mu"] / plain["cards_mu"] - FDF.REF_FACTOR_CLAMP[1]) < 1e-9
    assert _story(M.stories_of(ctx, plain), "CARDS_HIGH") is None    # 4.6 bookings: under the 4.8 bar
    assert _story(M.stories_of(ctx, strict), "CARDS_HIGH") is not None
    assert "cards x1.15" in M.key_data(strict, strict["blk"])["Referee"]


def test_cards_story_reaches_the_cards_slip_through_apply_to_analysis():
    ctx = _ctx(1.4, 1.2)
    an = {"legs": [dict(r, p_stats=0.6, p_fair=0.55) for r in BOOKINGS]}
    M.apply_to_analysis(_ev(**_cards_stats()), an, lambda e: ctx, lambda l: True, live=["CARDS"])
    assert an["chosen"]["story"] == "CARDS" and an["chosen"]["selection"].endswith("Over 4.5")
    assert "pivot_from" not in an["chosen"]


def test_no_bookings_data_tells_no_cards_story():
    ctx = _ctx(1.4, 1.2)
    c = M.central(ctx, _ev())
    assert c["cards_mu"] is None and _story(M.stories_of(ctx, c), "CARDS_HIGH") is None
    low = M.central(ctx, _ev(**_cards_stats(yellow=1.5, red=0.0)))
    assert _story(M.stories_of(ctx, low), "CARDS_HIGH") is None


# ------------------------------------------------------------------ gap 5: weather
def test_rain_and_wind_from_stats_conditions_damp_expected_goals():
    ctx = _ctx(1.8, 1.3)
    base = M.central(ctx, _ev(conditions={"precip_mm": 0.1, "wind_kmh": 14.0, "temp_c": 7.8}))
    wet = M.central(ctx, _ev(conditions={"precip_mm": 4.0, "wind_kmh": 35.0}))
    assert abs(wet["mu_total"] / base["mu_total"] - M.WEATHER_DAMP ** 2) < 1e-9
    assert "Weather" in M.key_data(wet, wet["blk"])
    assert any("bad weather" in x for x in M.caveats_of(wet, wet["blk"], _ev()))
    assert _same(base, M.central(ctx))                                # fair weather: unchanged


# ------------------------------------------------------------------ gap 6: corners
def test_specials_corners_replace_the_five_game_average_from_six_games():
    ctx = _ctx(1.5, 1.2)
    rc = {"recentCorners": {"home": 5.0, "away": 4.0}, "recentCornersAgainst": {"home": 4.0, "away": 5.0}}
    sp = {sd: {"n": 8, "for": {"corners": 7.0}, "against": {"corners": 5.0}} for sd in ("home", "away")}
    old = M.central(ctx, _ev(**rc))
    new = M.central(ctx, _ev(specialsRecent=sp, **rc))
    assert old["corners_mu"] == 9.0 and new["corners_mu"] == 12.0
    short = {sd: dict(v, n=5) for sd, v in sp.items()}
    assert M.central(ctx, _ev(specialsRecent=short, **rc))["corners_mu"] == 9.0


# ------------------------------------------------------------------ gap 7: head to head
def test_head_to_head_pulls_the_total_toward_the_meetings_average():
    meetings = [(3, 2), (4, 1), (2, 3), (3, 3), (4, 2)]        # 5.4 goals a meeting
    base = M.central(_ctx(1.3, 1.0))
    c = M.central(_ctx(1.3, 1.0, h2h=meetings))
    w = 5 / 25
    assert abs(c["mu_total"] - ((1 - w) * 2.3 + w * 5.4)) < 1e-9
    assert abs(c["mu_home"] / c["mu_away"] - 1.3) < 1e-9             # the split is kept
    assert c["mu_total"] > base["mu_total"]
    three = M.central(_ctx(1.3, 1.0, h2h=meetings[:3]))
    assert abs(three["mu_total"] - 2.3) < 1e-9                       # < 4 meetings: unchanged


# ------------------------------------------------------------------ gap 8: rotation
def test_rotation_risk_weakens_the_favourites_dominance_story():
    ctx = _ctx(2.6, 0.6)
    calm = M.stories_of(ctx, M.central(ctx, _ev(congestion={"home": {"rotation_risk": False}})))
    tired = M.stories_of(ctx, M.central(ctx, _ev(congestion={"home": {"rotation_risk": True}})))
    a, b = _story(calm, "HOME_DOMINANT"), _story(tired, "HOME_DOMINANT")
    assert abs(b[1] - round(a[1] * M.ROTATION_SCALE, 4)) < 1e-4
    away_tired = M.stories_of(ctx, M.central(ctx, _ev(congestion={"away": {"rotation_risk": True}})))
    assert _story(away_tired, "HOME_DOMINANT")[1] == a[1]           # only the favourite's rotation counts


# ------------------------------------------------------------------ gap 9: form direction
def test_form_direction_nudges_win_either_half_and_dnb():
    ctx = _ctx(1.7, 1.0)                                              # gd 0.70: win-either-half story
    flat = M.stories_of(ctx, M.central(ctx, _ev()))
    up = M.stories_of(ctx, M.central(ctx, _ev(positionHistory={"home": {"trend_last5": 4}, "away": {"trend_last5": -1}})))
    down = M.stories_of(ctx, M.central(ctx, _ev(form={"home": {"last5": "LLDLL"}, "away": {"last5": "WWWDW"}})))
    base = _story(flat, "HOME_WEH")[1]
    assert abs(_story(up, "HOME_WEH")[1] - (base + M.FORM_NUDGE)) < 1e-9
    assert abs(_story(down, "HOME_WEH")[1] - max(0.0, base - M.FORM_NUDGE)) < 1e-9
    assert any("Form direction" in e for e in _story(up, "HOME_WEH")[2])


# ------------------------------------------------------------------ first-half share
def test_first_half_share_needs_five_matches_and_is_clamped():
    ctx = _ctx(1.5, 1.2, s1=0.44)
    raw = {"home": {"goals_p1": 5, "goals_p2": 19, "matches": 10}, "away": {"goals_p1": 5, "goals_p2": 9, "matches": 10}}
    assert M.central(ctx, _ev(seasonHalves=raw))["s1"] == 0.33        # 0.26 from 10 matches: trimmed to the wide band
    mid = {sd: dict(v, matches=6) for sd, v in raw.items()}
    assert M.central(ctx, _ev(seasonHalves=mid))["s1"] == 0.40        # 5-7 matches: the E7 clamp
    few = {sd: dict(v, matches=3) for sd, v in raw.items()}
    assert M.central(ctx, _ev(seasonHalves=few))["s1"] == 0.44        # too few matches: the league share
    assert M.central(ctx, _ev())["s1"] == 0.44


def test_a_real_high_first_half_share_still_tells_the_early_goals_story():
    # Heart of Midlothian v Celtic, 2026-11-29: 45 first-half and 31 second-half goals in 10 + 10 matches (0.59)
    ctx = _ctx(1.6, 1.25, s1=0.45)
    hot = {"home": {"goals_p1": 22, "goals_p2": 15, "matches": 10}, "away": {"goals_p1": 23, "goals_p2": 16, "matches": 10}}
    c = M.central(ctx, _ev(seasonHalves=hot))
    assert abs(c["s1"] - 45 / 76) < 1e-9                              # n >= 8: the real share, unclamped
    assert _story(M.stories_of(ctx, c), "HALVES_HIGH") is not None    # 2.85 x 0.59 = 1.69 first-half goals
    few = {sd: dict(v, matches=4) for sd, v in hot.items()}
    assert M.central(ctx, _ev(seasonHalves=few))["s1"] == 0.45        # < 5 matches a side: the league share
    low = {"home": {"goals_p1": 2, "goals_p2": 9, "matches": 4}, "away": {"goals_p1": 2, "goals_p2": 4, "matches": 4}}
    assert M.central(ctx, _ev(seasonHalves=low))["s1"] == 0.45        # 0.24 from 4 matches a side: not used at all


def test_everything_missing_matches_the_old_selector_on_a_story_set():
    ctx = _ctx(2.0, 1.1, h2h=[(1, 0)], s1=0.45)
    assert [s[:2] for s in M.stories_of(ctx, M.central(ctx, _ev()))] == \
           [s[:2] for s in M.stories_of(ctx, M.central(ctx))]
