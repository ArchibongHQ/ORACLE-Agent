"""Tests for tools/hfpts_flags.py on synthetic events (no files, no network)."""
import copy

import pytest

from tools import hfpts_flags as F


# ------------------------------------------------------------------ builders
def _rows(scores, venue_cycle=("home", "away"), start_day=1, month=10, ht=None):
    """Recent-match rows, most recent first. scores: [(gf, ga), ...]; ht: [(htGf, htGa), ...] or None."""
    out = []
    for i, (gf, ga) in enumerate(scores):
        h = ht[i] if ht else (min(gf, 1), min(ga, 0))
        out.append({"venue": venue_cycle[i % len(venue_cycle)], "gf": float(gf), "ga": float(ga),
                    "htGf": h[0], "htGa": h[1], "date": f"{28 - i - start_day + 1:02d}/{month:02d}/26"})
    return out


def _event(home_scores, away_scores, *, league="Premier League", home="Alpha FC", away="Beta United",
           over15=0.8, over25=0.5, played=10, h2h=None, with_long=None, corners=True, xg=(1.6, 1.2), **extra):
    ou = {"over05_pct": 0.95, "over15_pct": over15, "over25_pct": over25, "over35_pct": 0.25,
          "ht_over05_pct": 0.7, "ht_over15_pct": 0.3, "sh_over05_pct": 0.8, "sh_over15_pct": 0.45, "matches": played}
    sc = {"total": {"matches": played, "failed_to_score_rate": 0.2, "clean_sheet_rate": 0.3, "btts_rate": 0.55}}
    stats = {
        "form": {"home": {"name": "Alpha", "w": 3, "d": 1, "l": 1}, "away": {"name": "Beta", "w": 1, "d": 2, "l": 2}},
        "recentMatchDetails": {"home": _rows(home_scores), "away": _rows(away_scores)},
        "overunder": {"home": dict(ou), "away": dict(ou)},
        "scoringConceding": {"home": copy.deepcopy(sc), "away": copy.deepcopy(sc)},
        "standings": {"home": {"played": played, "w": 6, "d": 2, "l": 2, "points": 20, "diff": 8},
                      "away": {"played": played, "w": 2, "d": 3, "l": 5, "points": 9, "diff": -6}},
        "goals": {"home": {"avg_scored": 1.8, "avg_conceded": 1.0, "n": played},
                  "away": {"avg_scored": 1.1, "avg_conceded": 1.6, "n": played}},
        "recentGoals": {"home": {"scored_avg": 2.0, "conceded_avg": 1.0, "n": 5},
                        "away": {"scored_avg": 1.0, "conceded_avg": 1.8, "n": 5}},
        "league": {"matches": 120, "over": {"0.5": 0.93, "1.5": 0.76, "2.5": 0.52, "3.5": 0.29}, "btts_rate": 0.5,
                   "goals_p1_avg": 1.2, "goals_p2_avg": 1.5},
    }
    if h2h is not None:
        stats["h2h"] = {"matches": h2h}
    if with_long:
        stats["recentMatchDetails_goals_long"] = {"home": _rows(with_long[0], month=9), "away": _rows(with_long[1], month=9)}
    if corners:
        stats["recentCorners"] = {"home": 6.0, "away": 5.0}
        stats["recentCornersAgainst"] = {"home": 4.0, "away": 5.5}
        stats["recentMatchDetails_long"] = {
            "home": [{"cf": 7.0, "ca": 4.0, "date": f"{20 - i:02d}/09/26"} for i in range(8)],
            "away": [{"cf": 5.0, "ca": 6.0, "date": f"{20 - i:02d}/09/26"} for i in range(8)]}
    stats.update(extra)
    e = {"eventId": "sr:match:1", "home": home, "away": away, "league": league, "kickoff_utc": "2026-11-01T15:00:00Z",
         "stats": stats}
    if xg:
        e["xg"] = {"home": {"xgf": xg[0], "xga": xg[1]}, "away": {"xgf": xg[1], "xga": xg[0]}}
    return e


def _leg(market, desc, odds, spec="", mid=None, **kw):
    leg = {"odds": odds, "book_as": {"market_name": market, "specifier": spec, "selection_desc": desc}}
    if mid is not None:
        leg["mid"] = mid
    leg.update(kw)
    return leg


def _flag(res, name):
    return next((f for f in res["flags"] if f["name"] == name), None)


HIGH = [(2, 1), (3, 1), (2, 2), (1, 1), (3, 0)]          # every match has 2+ goals
LOW = [(0, 0), (1, 0), (0, 1), (0, 0), (1, 0)]           # never more than 1 goal


# ------------------------------------------------------------------ shape and the rule
def test_return_shape_and_required_keys():
    res = F.flags_for_leg(_event(HIGH, HIGH), _leg("Over/Under", "Over 1.5", 1.30, "total=1.5", mid="18"))
    assert set(res) >= {"d", "r", "flags", "n_agree", "n_red"}
    for f in res["flags"]:
        assert set(f) >= {"name", "value", "line_breakeven", "agrees", "red"}
        assert isinstance(f["agrees"], bool) and isinstance(f["red"], bool)
        assert f["line_breakeven"] == pytest.approx(1 / 1.30, abs=1e-4)


def test_all_green_over15_passes():
    res = F.flags_for_leg(_event(HIGH, HIGH), _leg("Over/Under", "Over 1.5", 1.30, "total=1.5", mid="18"))
    assert _flag(res, "recent5")["value"] == 1.0 and _flag(res, "recent5")["n"] == 10
    assert res["n_agree"] >= 3 and res["n_red"] == 0 and res["passes"] is True and F.passes(res)
    assert res["d"] is not None and res["d"] > 1 / 1.30


def test_red_flag_blocks_the_leg():
    res = F.flags_for_leg(_event(LOW, LOW, over15=0.3, over25=0.1), _leg("Over/Under", "Over 2.5", 1.40, "total=2.5", mid="18"))
    rec = _flag(res, "recent5")
    assert rec["value"] == 0.0 and rec["red"] is True and rec["agrees"] is False
    assert res["n_red"] >= 1 and res["passes"] is False


def test_agree_and_red_thresholds_are_inclusive():
    # 4 of 5 for each side = 0.8 exactly; break-even 0.8 at odds 1.25 -> agrees; at 1.0526 (0.95) -> 15 points below -> red
    sc = [(2, 0), (2, 0), (2, 0), (2, 0), (1, 0)]
    e = _event(sc, sc)
    a = _flag(F.flags_for_leg(e, _leg("Over/Under", "Over 1.5", 1.25, "total=1.5", mid="18")), "recent5")
    assert a["value"] == 0.8 and a["agrees"] is True and a["red"] is False
    b = _flag(F.flags_for_leg(e, _leg("Over/Under", "Over 1.5", 1 / 0.95, "total=1.5", mid="18")), "recent5")
    assert b["agrees"] is False and b["red"] is True
    c = _flag(F.flags_for_leg(e, _leg("Over/Under", "Over 1.5", 1 / 0.90, "total=1.5", mid="18")), "recent5")
    assert c["agrees"] is False and c["red"] is False


def test_passes_rule():
    assert F.passes({"n_agree": 3, "n_red": 0}) is True
    assert F.passes({"n_agree": 2, "n_red": 0}) is False
    assert F.passes({"n_agree": 6, "n_red": 1}) is False
    assert F.passes(None) is False


# ------------------------------------------------------------------ the leg is graded in today's roles
def test_side_legs_use_each_team_in_todays_role():
    winners, losers = [(2, 0)] * 5, [(0, 2)] * 5
    e = _event(winners, losers)
    home = _flag(F.flags_for_leg(e, _leg("1X2", "Home", 1.50, mid="1")), "recent5")
    away = _flag(F.flags_for_leg(e, _leg("1X2", "Away", 2.50, mid="1")), "recent5")
    assert home["value"] == 1.0 and away["value"] == 0.0
    tt_home = _flag(F.flags_for_leg(e, _leg("Home O/U", "Over 0.5", 1.25, "total=0.5", mid="19")), "recent5")
    tt_away = _flag(F.flags_for_leg(e, _leg("Away O/U", "Over 0.5", 1.60, "total=0.5", mid="20")), "recent5")
    assert tt_home["value"] == 1.0 and tt_away["value"] == 0.0


def test_asian_handicap_refund_rows_are_left_out():
    # home side always loses by exactly one: Home (+1.0) is a refund every time, Home (+1.5) wins every time
    e = _event([(0, 1)] * 5, [(1, 0)] * 5)
    whole = F.flags_for_leg(e, _leg("Handicap", "Home (+1.0)", 1.40, "hcp=1", mid="16"))
    half = F.flags_for_leg(e, _leg("Handicap", "Home (+1.5)", 1.25, "hcp=1.5", mid="16"))
    assert _flag(whole, "recent5") is None
    assert _flag(half, "recent5")["value"] == 1.0


def test_whole_goal_line_refund_rows_are_left_out():
    e = _event([(1, 1)] * 5, [(2, 0)] * 5)
    res = F.flags_for_leg(e, _leg("Over/Under", "Over 2", 1.30, "total=2", mid="18"))
    assert _flag(res, "recent5") is None            # every match finished on exactly 2 goals
    assert _flag(res, "averages") is not None       # the Poisson grid still prices win-given-no-refund


def test_home_away_split_uses_matching_venues_only():
    # home side scores 3 at home and 0 away; away side concedes 3 away and 0 at home
    hs = [(3, 0), (0, 0)] * 3
    as_ = [(0, 0), (0, 3)] * 3
    e = _event(hs[:5], as_[:5])
    res = F.flags_for_leg(e, _leg("Home O/U", "Over 0.5", 1.30, "total=0.5", mid="19"))
    assert _flag(res, "home_away")["value"] == 1.0
    assert _flag(res, "recent5")["value"] < 1.0


def test_older_matches_feed_last6_20_only_when_present():
    e1 = _event(HIGH, HIGH)
    e2 = _event(HIGH, HIGH, with_long=([(0, 0)] * 6, [(0, 0)] * 6))
    leg = _leg("Over/Under", "Over 1.5", 1.30, "total=1.5", mid="18")
    assert _flag(F.flags_for_leg(e1, leg), "last6_20") is None
    older = _flag(F.flags_for_leg(e2, leg), "last6_20")
    assert older["value"] == 0.0 and older["red"] is True


def test_h2h_is_turned_into_todays_orientation():
    h2h = [{"home_team": "Beta", "away_team": "Alpha", "home_goals": 0, "away_goals": 2},
           {"home_team": "Alpha", "away_team": "Beta", "home_goals": 3, "away_goals": 1},
           {"home_team": "Beta", "away_team": "Alpha", "home_goals": 1, "away_goals": 2}]
    e = _event(HIGH, HIGH, h2h=h2h)
    assert _flag(F.flags_for_leg(e, _leg("1X2", "Home", 1.60, mid="1")), "h2h")["value"] == 1.0
    assert _flag(F.flags_for_leg(e, _leg("1X2", "Away", 2.40, mid="1")), "h2h")["value"] == 0.0


def test_h2h_with_unknown_names_only_feeds_symmetric_legs():
    h2h = [{"home_team": "Gamma", "away_team": "Delta", "home_goals": 2, "away_goals": 1}] * 4
    e = _event(HIGH, HIGH, h2h=h2h)
    assert _flag(F.flags_for_leg(e, _leg("Over/Under", "Over 1.5", 1.30, "total=1.5", mid="18")), "h2h")["value"] == 1.0
    assert _flag(F.flags_for_leg(e, _leg("1X2", "Home", 1.60, mid="1")), "h2h") is None


# ------------------------------------------------------------------ other market kinds
def test_half_market_uses_half_time_scores():
    ht = [(1, 0)] * 5
    stats_rows = _rows([(1, 0)] * 5, ht=ht)
    e = _event(HIGH, HIGH)
    e["stats"]["recentMatchDetails"] = {"home": stats_rows, "away": copy.deepcopy(stats_rows)}
    first = F.flags_for_leg(e, _leg("1st Half - Over/Under", "Over 0.5", 1.40, "total=0.5", mid="68"))
    second = F.flags_for_leg(e, _leg("2nd Half - Total", "Over 0.5", 1.30, "total=0.5", mid="90"))
    assert _flag(first, "recent5")["value"] == 1.0
    assert _flag(second, "recent5")["value"] == 0.0
    assert _flag(first, "h2h") is None              # head-to-head rows carry no half-time score


def test_both_halves_under_no():
    ht = [(2, 0)] * 5                                # two first-half goals every time -> 'No' always wins
    rows = _rows([(2, 0)] * 5, ht=ht)
    e = _event(HIGH, HIGH)
    e["stats"]["recentMatchDetails"] = {"home": rows, "away": copy.deepcopy(rows)}
    res = F.flags_for_leg(e, _leg("Both Halves Under X.5", "No", 1.35, "total=1.5", mid="59"))
    assert _flag(res, "recent5")["value"] == 1.0
    assert 0.0 < _flag(res, "league")["value"] < 1.0


def test_corner_leg_uses_corner_sources_only():
    res = F.flags_for_leg(_event(HIGH, HIGH), _leg("Corners - Over/Under", "Over 8.5", 1.45, "total=8.5", mid="166"))
    names = {f["name"] for f in res["flags"]}
    assert names == {"corners_long", "corners_recent"}
    assert _flag(res, "corners_long")["value"] == 1.0          # every listed match had 11 corners
    under = F.flags_for_leg(_event(HIGH, HIGH), _leg("Corners - Over/Under", "Under 8.5", 2.60, "total=8.5", mid="166"))
    assert _flag(under, "corners_long")["value"] == 0.0


def test_team_or_over_combo():
    e = _event([(1, 0)] * 5, [(0, 1)] * 5)           # home side always wins 1-0
    yes = F.flags_for_leg(e, _leg("Home Team Or Over X.5", "Yes", 1.30, "total=2.5", mid="854"))
    away = F.flags_for_leg(e, _leg("Away Team Or Over X.5", "Yes", 2.20, "total=2.5", mid="858"))
    assert _flag(yes, "recent5")["value"] == 1.0 and _flag(away, "recent5")["value"] == 0.0


def test_season_rate_for_totals_btts_and_results():
    e = _event(HIGH, HIGH, over15=0.9, over25=0.6)
    assert _flag(F.flags_for_leg(e, _leg("Over/Under", "Over 1.5", 1.20, "total=1.5", mid="18")), "season")["value"] == 0.9
    assert _flag(F.flags_for_leg(e, _leg("Over/Under", "Under 2.5", 2.40, "total=2.5", mid="18")), "season")["value"] == pytest.approx(0.4)
    # whole line 2: win = over 2.5 (0.6), refund = exactly 2 (0.9 - 0.6) -> 0.6 / 0.7
    assert _flag(F.flags_for_leg(e, _leg("Over/Under", "Over 2", 1.30, "total=2", mid="18")), "season")["value"] == pytest.approx(0.6 / 0.7, abs=1e-4)
    assert _flag(F.flags_for_leg(e, _leg("GG/NG", "Yes", 1.80, mid="29")), "season")["value"] == pytest.approx(0.55)
    home = _flag(F.flags_for_leg(e, _leg("1X2", "Home", 1.60, mid="1")), "season")["value"]
    assert home == pytest.approx((0.6 + 0.5) / 2)   # home win rate 6/10, away loss rate 5/10
    dc = _flag(F.flags_for_leg(e, _leg("Double Chance", "Home or Draw", 1.25, mid="10")), "season")["value"]
    assert dc == pytest.approx((0.6 + 0.5) / 2 + (0.2 + 0.3) / 2)


def test_league_rate_flag():
    res = F.flags_for_leg(_event(HIGH, HIGH), _leg("Over/Under", "Over 2.5", 1.90, "total=2.5", mid="18"))
    assert _flag(res, "league")["value"] == 0.52 and _flag(res, "league")["n"] == 120


# ------------------------------------------------------------------ data chance and richness
def test_d_is_shrunk_between_the_prior_and_the_rates():
    e = _event(HIGH, HIGH, xg=None)
    for k in ("overunder", "goals", "recentGoals", "league"):
        e["stats"].pop(k)
    leg = _leg("Over/Under", "Over 1.5", 1.30, "total=1.5", mid="18", p_mkt=0.72)
    res = F.flags_for_leg(e, leg)
    assert {f["name"] for f in res["flags"]} == {"recent5", "home_away"}
    assert 0.72 < res["d"] < 1.0                      # both sources say 100%, pulled toward the price chance


def test_d_none_with_a_single_source():
    e = _event(HIGH, HIGH, xg=None)
    for k in ("overunder", "goals", "recentGoals", "league"):
        e["stats"].pop(k)
    for side in ("home", "away"):
        for row in e["stats"]["recentMatchDetails"][side]:
            row["venue"] = "neutral"
    res = F.flags_for_leg(e, _leg("Over/Under", "Over 1.5", 1.30, "total=1.5", mid="18"))
    assert [f["name"] for f in res["flags"]] == ["recent5"] and res["d"] is None


def test_no_stats_gives_zero_richness_and_no_flags():
    e = {"eventId": "x", "home": "A", "away": "B", "league": "L", "kickoff_utc": "2026-11-01T15:00:00Z"}
    res = F.flags_for_leg(e, _leg("Over/Under", "Over 1.5", 1.30, "total=1.5", mid="18"))
    assert res == {"d": None, "r": 0.0, "flags": [], "n_agree": 0, "n_red": 0, "n_flags": 0, "passes": False}
    assert F.richness(e) == 0.0


def test_richness_full_thin_and_context_cuts():
    full = F.richness(_event(HIGH, HIGH))
    assert full == pytest.approx(0.4 + 0.6 * 5 / 6, abs=1e-3)           # every field but football-data
    assert F.richness(_event(HIGH, HIGH), fd={"fd_home": {}, "fd_away": {}}) == 1.0
    assert F.richness(_event(HIGH[:2], HIGH)) == pytest.approx(full * 2 / 5, abs=2e-3)
    assert F.richness(_event(HIGH, HIGH, league="Club Friendly Games")) == pytest.approx(full * 0.6, abs=2e-3)
    assert F.richness(_event(HIGH, HIGH, played=3)) == pytest.approx(full * 0.8, abs=2e-3)
    assert F.richness(_event(HIGH, HIGH, league="U21 Premier League")) == pytest.approx(full * 0.7, abs=2e-3)
    assert F.richness(_event(HIGH, HIGH, home="Alpha Women")) == pytest.approx(full * 0.7, abs=2e-3)
    assert F.richness(_event(HIGH, HIGH, entityMismatch=True)) == pytest.approx(full * 0.5, abs=2e-3)
    rot = _event(HIGH, HIGH, congestion={"home": {"rotation_risk": True}, "away": {"rotation_risk": False}})
    assert F.richness(rot) == pytest.approx(full * 0.85, abs=2e-3)
    assert 0.0 <= F.richness(_event(HIGH, HIGH, league="U19 Friendly", played=2, entityMismatch=True)) <= 1.0


def test_one_side_without_recent_matches_is_r_zero():
    e = _event(HIGH, HIGH)
    e["stats"]["recentMatchDetails"]["away"] = []
    res = F.flags_for_leg(e, _leg("Over/Under", "Over 1.5", 1.30, "total=1.5", mid="18"))
    assert res["r"] == 0.0 and res["flags"] == [] and res["d"] is None


def test_blend_formula_and_fallbacks():
    assert F.blend(0.70, 0.90, 1.0, N=20, n=10) == pytest.approx((20 * 0.70 + 10 * 0.90) / 30)
    assert F.blend(0.70, 0.90, 0.5, N=20, n=10) == pytest.approx((20 * 0.70 + 5 * 0.90) / 25)
    assert F.blend(0.70, None, 1.0, N=20, n=10) == 0.70
    assert F.blend(0.70, 0.90, 0.0, N=20, n=10) == 0.70
    assert F.blend(0.70, 0.90, 1.0, N=20, n=0) == 0.70
    assert F.blend(None, 0.9, 1.0) is None
    expect = (F.BLEND["N"] * 0.6 + F.BLEND["n"] * 0.8) / (F.BLEND["N"] + F.BLEND["n"])
    assert F.blend(0.6, 0.8, 1.0) == pytest.approx(expect)


def test_constants_are_consistent():
    assert F.BLEND["N"] > 0 and F.BLEND["n"] >= 0 and isinstance(F.BLEND["fitted"], bool)
    assert F.COUNTED <= set(F.FLAG_WEIGHTS)
    assert set(F.FLAG_LIFT) == set(F.FLAG_WEIGHTS)
    if F.BLEND["fitted"]:                                      # a fitted n must sit inside its own measured interval
        lo, hi = F.BLEND["fit"]["1.20-3.00"]["n_at_N20_ci95"]
        assert lo <= F.BLEND["n"] <= hi
    # owner 2026-11-29: football-data signals count with the same equal weight as every other signal
    assert all(F.FLAG_WEIGHTS[k] == 1.0 and k in F.COUNTED for k in F.FLAG_WEIGHTS if k.startswith("fd_"))
    assert F.MIN_AGREE == 3 and F.RED_GAP == 0.15


# ------------------------------------------------------------------ snapshot-only, robustness
def test_rows_dated_on_or_after_kickoff_day_are_ignored():
    e = _event(HIGH, HIGH)
    leak = {"venue": "home", "gf": 0.0, "ga": 0.0, "htGf": 0, "htGa": 0, "date": "01/11/26"}   # the kickoff date
    for side in ("home", "away"):
        e["stats"]["recentMatchDetails"][side] = [dict(leak)] + e["stats"]["recentMatchDetails"][side]
    res = F.flags_for_leg(e, _leg("Over/Under", "Over 1.5", 1.30, "total=1.5", mid="18"))
    assert _flag(res, "recent5")["value"] == 1.0 and _flag(res, "recent5")["n"] == 10


def test_football_data_flags_are_counted():
    """Owner 2026-11-29 (supersedes plan decision 23): football-data Elo / goals flags count in the rule and in d."""
    fd = {"elo_p_home": 0.6, "elo_p_draw": 0.22, "elo_p_away": 0.18,
          "fd_home": {"gf": 2.0, "ga": 1.0, "gf_n": 10, "elo_n": 40},
          "fd_away": {"gf": 1.0, "ga": 2.0, "gf_n": 10, "elo_n": 40}}
    e = _event(HIGH, HIGH)
    leg = _leg("1X2", "Home", 1.60, mid="1")
    base = F.flags_for_leg(e, leg)
    with_fd = F.flags_for_leg(e, leg, fd=fd)
    assert _flag(base, "fd_elo") is None
    elo, goals = _flag(with_fd, "fd_elo"), _flag(with_fd, "fd_goals")
    assert elo["value"] == 0.6 and elo["counted"] is True and elo["weight"] == 1.0
    assert goals["counted"] is True and 0.5 < goals["value"] < 1.0
    assert with_fd["n_flags"] == base["n_flags"] + 2
    assert elo["agrees"] is False                              # 60% is under the 1 / 1.60 = 62.5% break-even
    assert with_fd["n_agree"] == base["n_agree"] + int(goals["agrees"])
    assert with_fd["d"] != base["d"]
    assert with_fd["r"] > base["r"]


def test_unknown_or_unhandled_markets_give_no_flags():
    e = _event(HIGH, HIGH)
    assert F.flags_for_leg(e, _leg("Correct Score", "2:1", 9.0, mid="45"))["flags"] == []
    assert F.flags_for_leg(e, _leg("Handicap", "Home (0:1)", 2.5, "hcp=0:1", mid="14"))["flags"] == []
    assert F.flags_for_leg(e, _leg("Handicap", "Home (0:1)", 2.5, "hcp=0:1"))["flags"] == []
    assert F.flags_for_leg(e, _leg("Handicap", "Home (-0.25)", 1.9, "hcp=-0.25", mid="16"))["flags"] == []
    assert F.flags_for_leg(e, _leg("Over/Under", "Over 1.5", 1.0, "total=1.5", mid="18"))["flags"] == []
    assert F.flags_for_leg(e, {"odds": 1.5})["flags"] == []
    assert F.flags_for_leg(e, _leg("Over/Under", "Over 1.5", 1.3, "total=1.5", mid="18"))["r"] > 0


def test_market_name_is_enough_without_a_market_id():
    e = _event(HIGH, HIGH)
    a = F.flags_for_leg(e, _leg("Over/Under", "Over 1.5", 1.30, "total=1.5"))
    b = F.flags_for_leg(e, _leg("Over/Under", "Over 1.5", 1.30, "total=1.5", mid="18"))
    c = F.flags_for_leg(e, _leg("Over/Under", "Over 1.5", 1.30, "total=1.5", mid=18))
    assert a == b == c and a["flags"]


def test_inputs_are_not_mutated_and_calls_are_repeatable():
    e = _event(HIGH, LOW, h2h=[{"home_team": "Alpha", "away_team": "Beta", "home_goals": 1, "away_goals": 1}] * 3)
    leg = _leg("Double Chance", "Home or Draw", 1.25, mid="10", p_mkt=0.76)
    e0, leg0 = copy.deepcopy(e), copy.deepcopy(leg)
    first = F.flags_for_leg(e, leg)
    second = F.flags_for_leg(e, leg)
    assert e == e0 and leg == leg0 and first == second
    assert F.flags_for_leg(copy.deepcopy(e), copy.deepcopy(leg)) == first     # memo does not change the answer


def test_malformed_stats_do_not_raise():
    e = _event(HIGH, HIGH)
    e["stats"].update(overunder="n/a", standings=[], h2h={"matches": [None, {"home_goals": "x"}]}, league=None,
                      recentCorners=7, specialsRecent={"home": {"n": 5}}, goals={"home": None, "away": {}})
    e["stats"]["recentMatchDetails"]["home"].append("junk")
    e["stats"]["recentMatchDetails"]["home"].append({"gf": None, "ga": 1})
    e["xg"] = {"home": None}
    for leg in (_leg("Over/Under", "Over 1.5", 1.30, "total=1.5", mid="18"), _leg("1X2", "Home", 1.6, mid="1"),
                _leg("Corners - Over/Under", "Over 8.5", 1.45, "total=8.5", mid="166")):
        res = F.flags_for_leg(e, leg)
        assert 0.0 <= res["r"] <= 1.0 and res["n_agree"] <= res["n_flags"]


def test_values_stay_in_unit_interval_for_every_market():
    e = _event(HIGH, LOW, with_long=([(1, 1)] * 8, [(2, 3)] * 8),
               h2h=[{"home_team": "Alpha", "away_team": "Beta", "home_goals": 2, "away_goals": 1}] * 5)
    legs = [_leg("1X2", "Home", 1.6, mid="1"), _leg("Double Chance", "Home or Away", 1.3, mid="10"),
            _leg("Draw No Bet", "Home", 1.3, mid="11"), _leg("Home No Bet", "Away", 2.8, mid="12"),
            _leg("Away No Bet", "Home", 1.25, mid="13"), _leg("Handicap", "Away (+1.5)", 1.3, "hcp=-1.5", mid="16"),
            _leg("Over/Under", "Under 3.5", 1.3, "total=3.5", mid="18"), _leg("Home O/U", "Over 1.5", 1.9, "total=1.5", mid="19"),
            _leg("GG/NG", "No", 1.9, mid="29"), _leg("Home Team Clean Sheet", "No", 1.5, mid="31"),
            _leg("Away Team Clean Sheet", "Yes", 2.9, mid="32"), _leg("Both Halves Over X.5", "No", 1.25, "total=1.5", mid="58"),
            _leg("1st Half - Over/Under", "Under 1.5", 1.4, "total=1.5", mid="68"),
            _leg("Home Team Total Corners", "Over 4.5", 1.6, "total=4.5", mid="900300"),
            _leg("Corner Handicap", "Home (-1.5)", 2.2, "hcp=-1.5", mid="165"),
            _leg("Draw Or Under X.5", "No", 1.6, "total=2.5", mid="857")]
    for leg in legs:
        res = F.flags_for_leg(e, leg)
        assert res["flags"], leg
        assert all(0.0 <= f["value"] <= 1.0 for f in res["flags"])
        assert res["d"] is None or 0.0 <= res["d"] <= 1.0
        assert res["n_agree"] == sum(1 for f in res["flags"] if f["counted"] and f["agrees"])
        assert res["n_red"] == sum(1 for f in res["flags"] if f["counted"] and f["red"])


def test_grading_matches_the_settlement_module():
    grading = pytest.importorskip("tools.settlement.grading")
    bag = pytest.importorskip("tools.settlement.book_as_grade")
    legs = [("1X2", "", "Home", "1"), ("Double Chance", "", "Draw or Away", "10"), ("Draw No Bet", "", "Away", "11"),
            ("Handicap", "hcp=1", "Home (+1.0)", "16"), ("Handicap", "hcp=-1.5", "Away (+1.5)", "16"),
            ("Over/Under", "total=2", "Over 2", "18"), ("Over/Under", "total=2.5", "Under 2.5", "18"),
            ("Home O/U", "total=0.5", "Over 0.5", "19"), ("GG/NG", "", "Yes", "29"),
            ("Both Halves Under X.5", "total=1.5", "No", "59"), ("1st Half - Over/Under", "total=0.5", "Over 0.5", "68"),
            ("2nd Half - Total", "total=1.5", "Under 1.5", "90"), ("Corners - Over/Under", "total=9.5", "Over 9.5", "166"),
            ("Home Team Or Over X.5", "total=2.5", "Yes", "854"), ("Away Team Or Over X.5", "total=2.5", "No", "858")]
    name = {1: "win", 0: "loss", -1: "push"}
    checked = 0
    for market, spec, desc, mid in legs:
        f = F._grader(mid, spec, desc)
        for h in range(4):
            for a in range(4):
                for h1 in range(h + 1):
                    for a1 in range(a + 1):
                        res = grading.MatchResult(home_goals=h, away_goals=a, home_goals_ht=h1, away_goals_ht=a1,
                                                  corners=(h + 4, a + 5))
                        g, why = bag.grade_book_as({"market_name": market, "specifier": spec, "selection_desc": desc}, res)
                        assert g is not None, why
                        assert name[f(h, a, h1, a1, h + 4, a + 5)] == g.outcome, (market, desc, h, a, h1, a1)
                        checked += 1
    assert checked == len(legs) * 100
