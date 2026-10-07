"""[2026-10-07 WS2 §2a] Tests for the directive lambda model (§4.1).

The arithmetic is written out in the tests rather than asserted against a
previous run's number: a golden-value test proves the code still does what it
did, which is not the same as proving it does what §4.1 says. Each expected
value below is the plan's formula evaluated by hand.
"""
from __future__ import annotations

import json

import pytest

from . import contract
from . import directive_model as M
from .directive import (
    DEFAULT_LEAGUE_GPG,
    LAMBDA_ADJ_MAX,
    LAMBDA_ADJ_MIN,
    LAMBDA_POISSON_W,
    LAMBDA_XG_W,
    MU_TEAM_FALLBACK,
    SMALL_SAMPLE_K,
)


def _sc(home_n: int, home_gf: float, home_ga: float,
        away_n: int, away_gf: float, away_ga: float) -> dict:
    """``stats.scoringConceding`` in the sidecar's shape (matches, scored_avg,
    conceded_avg per side)."""
    return {"home": {"matches": home_n, "scored_avg": home_gf, "conceded_avg": home_ga},
            "away": {"matches": away_n, "scored_avg": away_gf, "conceded_avg": away_ga}}


def _event(**over) -> dict:
    """A venue-split fixture with real xG both sides and no context noise, so a
    test that wants one adjustment does not have to remove the others."""
    ev = {
        "home": "A", "away": "B", "league": "Test League",
        "leagueId": "sr:tournament:999",
        "xg": {"home": {"xgf": 1.60, "xga": 1.20, "src": "fotmob"},
               "away": {"xgf": 1.10, "xga": 1.50, "src": "understat"}},
        "stats": {"scoringConceding": _sc(10, 1.80, 1.10, 10, 1.20, 1.40)},
        "newsIntel": {"home": [], "away": []},
    }
    ev.update(over)
    return ev


def _no_xg(ev: dict) -> dict:
    ev["xg"] = {"home": None, "away": None}
    return ev


# The lake baseline used throughout: mu_team = 2.978 / 2 = 1.489.
LAKE = {"byLeagueId": {"sr:tournament:999": 2.978}}
MU = 2.978 / 2


def _shrink(x: float, n: float, mu: float = MU) -> float:
    """§4.1's shrink, evaluated independently of the implementation."""
    return (n * x + SMALL_SAMPLE_K * mu) / (n + SMALL_SAMPLE_K)


# --------------------------------------------------------------------------- #
# mu_team resolution
# --------------------------------------------------------------------------- #

def test_mu_team_comes_from_by_league_id_when_present():
    mu, source = M.mu_team_for(_event(), LAKE)
    assert source == "byLeagueId"
    assert mu == pytest.approx(1.489, abs=1e-12)   # 2.978 / 2, the unit conversion


def test_mu_team_falls_back_to_the_global_prior_not_the_name_table():
    """The load-bearing negative. ``byName`` is present and its key MATCHES the
    event's league name, and it is still not consulted: the name table is the
    collision path (2026-10-02 golden: "Championship" -> Northern-Irish and
    Indonesian fixtures priced with the English second tier's figure)."""
    ev = _event()
    lake = {"byName": {"Test League": 1.50}, "byLeagueId": {}}
    mu, source = M.mu_team_for(ev, lake)
    assert source == "global"
    assert mu == MU_TEAM_FALLBACK == DEFAULT_LEAGUE_GPG / 2 == 1.325


@pytest.mark.parametrize("lake", [None, {}, {"byLeagueId": {}},
                                  {"byLeagueId": {"sr:tournament:999": 0}},
                                  {"byLeagueId": {"sr:tournament:999": -3}},
                                  {"byLeagueId": {"sr:tournament:999": "2.978"}}])
def test_mu_team_falls_back_on_absent_or_unusable_entries(lake):
    """Absent, empty, zero, negative and STRING entries all fall back. A quoted
    number is not a number: reading "2.978" as a rate would make mu_team a
    string-keyed accident waiting to happen."""
    mu, source = M.mu_team_for(_event(), lake)
    assert (source, mu) == ("global", MU_TEAM_FALLBACK)


def test_mu_team_ignores_a_missing_league_id():
    ev = _event()
    ev.pop("leagueId")
    assert M.mu_team_for(ev, LAKE)[1] == "global"


# --------------------------------------------------------------------------- #
# the shrink (defect A9)
# --------------------------------------------------------------------------- #

def test_shrink_with_n_one_pulls_a_two_goal_rate_toward_the_league():
    """n=1 is the defect A9 describes: a one-match "2.0 goals a game" that used
    to survive undiluted. (1*2.0 + 4*1.489)/5 = 1.5912."""
    assert M.shrink(2.0, 1, MU) == pytest.approx((2.0 + 4 * 1.489) / 5, abs=1e-12)
    assert M.shrink(2.0, 1, MU) == pytest.approx(1.5912, abs=1e-9)
    # ...and it is materially below the raw rate.
    assert M.shrink(2.0, 1, MU) < 2.0


def test_shrink_with_a_large_n_is_mild():
    """n=30: (30*1.8 + 4*1.489)/34 = 1.7634 -- the observation leads, the prior
    only nudges. The shrink must not be a permanent 20% haircut."""
    assert M.shrink(1.8, 30, MU) == pytest.approx((54.0 + 5.956) / 34, abs=1e-12)
    assert M.shrink(1.8, 30, MU) == pytest.approx(1.76341, abs=1e-5)


def test_shrink_with_n_zero_returns_the_league_rate():
    """n=0 IS the prior; the "no observation" case is arithmetic, not a default."""
    assert M.shrink(1.8, 0, MU) == MU


def test_shrink_with_no_observation_returns_the_league_rate():
    assert M.shrink(None, 25, MU) == MU


# --------------------------------------------------------------------------- #
# the hand-computed lambda
# --------------------------------------------------------------------------- #

def test_venue_split_lambdas_are_the_hand_computed_product():
    """§4.1: lam_h = home_gf_home * away_ga_away / mu_team.

    mu_team      = 2.978 / 2                    = 1.489
    home_gf_home = (10*1.80 + 4*1.489) / (10+4)  = 23.956/14 = 1.711142857
    away_ga_away = (10*1.40 + 4*1.489) / 14       = 19.956/14 = 1.425428571
    lam_h        = 1.711142857 * 1.425428571 / 1.489 = 1.638087252

    away_gf_away = (10*1.20 + 5.956) / 14         = 17.956/14 = 1.282571429
    home_ga_home = (10*1.10 + 5.956) / 14         = 16.956/14 = 1.211142857
    lam_a        = 1.282571429 * 1.211142857 / 1.489 = 1.043235208
    """
    ev = _no_xg(_event())
    r = M.directive_lambdas(ev, lake_baselines=LAKE)

    home_gf_home = _shrink(1.80, 10)
    away_ga_away = _shrink(1.40, 10)
    away_gf_away = _shrink(1.20, 10)
    home_ga_home = _shrink(1.10, 10)
    assert home_gf_home == pytest.approx(1.711142857142, abs=1e-9)
    assert away_ga_away == pytest.approx(1.425428571428, abs=1e-9)
    assert away_gf_away == pytest.approx(1.282571428571, abs=1e-9)
    assert home_ga_home == pytest.approx(1.211142857142, abs=1e-9)

    assert r["lamPois"][0] == pytest.approx(home_gf_home * away_ga_away / MU, abs=1e-6)
    assert r["lamPois"][1] == pytest.approx(away_gf_away * home_ga_home / MU, abs=1e-6)
    assert r["lambdaPoissonSource"] == "venue_split"
    assert r["venueMatches"] == {"home": 10, "away": 10}


def test_dividing_by_the_match_total_instead_of_the_per_team_rate_halves_lambda():
    """The /2 is load-bearing, and this pins the failure it prevents. With the
    MATCH total (2.978) in the denominator every lambda is half what it should
    be: 1.638 becomes 0.819, and every over-line in the board loses about 2pp of
    edge, which is how the 10-02 replay emptied rather than crashed."""
    ev = _no_xg(_event())
    r = M.directive_lambdas(ev, lake_baselines=LAKE)
    home_gf_home = _shrink(1.80, 10)
    away_ga_away = _shrink(1.40, 10)
    halved = home_gf_home * away_ga_away / 2.978
    # `lamPois` is stamped to 6 dp for the report, so the identity holds to
    # 1e-6 rather than to floating-point exactness.
    assert halved == pytest.approx(0.5 * r["lamPois"][0], abs=1e-6)
    assert halved == pytest.approx(0.819044, abs=1e-6)
    assert r["lh"] == pytest.approx(1.638087, abs=1e-6)


# --------------------------------------------------------------------------- #
# the xG blend
# --------------------------------------------------------------------------- #

def test_xg_blend_when_both_sides_are_real():
    """lam_xg_h = xgf_h * xga_a / mu = 1.60 * 1.50 / 1.489 = 1.612223...
    lam_xg_a = 1.10 * 1.20 / 1.489 = 0.886501...
    lam_h    = 0.6 * lam_pois_h + 0.4 * lam_xg_h
    lam_a    = 0.6 * lam_pois_a + 0.4 * lam_xg_a"""
    ev = _event()
    r = M.directive_lambdas(ev, lake_baselines=LAKE)
    lam_xg_h = 1.60 * 1.50 / MU     # 2.40 / 1.489 = 1.611820013
    lam_xg_a = 1.10 * 1.20 / MU     # 1.32 / 1.489 = 0.886501007
    assert r["lamXg"] == pytest.approx((round(lam_xg_h, 6), round(lam_xg_a, 6)), abs=1e-6)
    assert r["xgBlendUsed"] is True
    assert r["lh"] == pytest.approx(
        LAMBDA_POISSON_W * r["lamPois"][0] + LAMBDA_XG_W * lam_xg_h, abs=1e-6)
    assert r["la"] == pytest.approx(
        LAMBDA_POISSON_W * r["lamPois"][1] + LAMBDA_XG_W * lam_xg_a, abs=1e-6)


def test_no_xg_blend_when_there_is_no_xg():
    ev = _no_xg(_event())
    r = M.directive_lambdas(ev, lake_baselines=LAKE)
    assert r["xgBlendUsed"] is False
    assert r["lamXg"] is None
    assert (r["lh"], r["la"]) == r["lamPois"]


def test_no_xg_blend_when_one_side_is_a_goals_proxy():
    """Either side proxy => no blend. A half-proxy blend is a proxy blend: the
    xG row is a fit on the same season goals the Poisson tier already used, so
    blending it double-counts one signal (see xg_source's module docstring)."""
    ev = _event()
    ev["xg"]["away"] = {"xgf": 1.10, "xga": 1.50, "src": "gismo-proxy"}
    r = M.directive_lambdas(ev, lake_baselines=LAKE)
    assert r["xgBlendUsed"] is False
    assert (r["lh"], r["la"]) == r["lamPois"]


def test_xg_blend_weights_are_the_directives():
    """0.6 / 0.4 come from directive, not from this file."""
    assert (LAMBDA_POISSON_W, LAMBDA_XG_W) == (0.6, 0.4)


# --------------------------------------------------------------------------- #
# the three fallback tiers
# --------------------------------------------------------------------------- #

def test_tier_two_venue_rows_when_the_venue_split_is_absent():
    """No ``scoringConceding``; four home-venue rows for the home team (1.8, 2.0,
    1.6, 2.2 -> mean 1.9) and three away-venue rows for the away team
    (conceded 1.2, 1.4, 1.4 -> mean 1.3333).

    home_gf_home = (4*1.9 + 4*1.489)/8 = (7.6 + 5.956)/8 = 1.694500
    away_ga_away = (3*1.3333... + 4*1.489)/7 = 1.42144...
    """
    ev = _no_xg({"home": "A", "away": "B", "leagueId": "sr:tournament:999",
                 "stats": {"recentMatchDetails": {
                     "home": [{"venue": "home", "gf": 1.8, "ga": 1.0},
                              {"venue": "home", "gf": 2.0, "ga": 0.8},
                              {"venue": "home", "gf": 1.6, "ga": 1.1},
                              {"venue": "home", "gf": 2.2, "ga": 0.9},
                              {"venue": "away", "gf": 0.5, "ga": 3.0}],
                     "away": [{"venue": "away", "gf": 1.0, "ga": 1.2},
                              {"venue": "away", "gf": 0.8, "ga": 1.4},
                              {"venue": "away", "gf": 1.3, "ga": 1.4},
                              {"venue": "home", "gf": 2.0, "ga": 0.5}]}},
                 "newsIntel": {"home": [], "away": []}})
    r = M.directive_lambdas(ev, lake_baselines=LAKE)
    assert r["lambdaPoissonSource"] == "venue_rows"
    assert r["venueMatches"] == {"home": 4, "away": 3}
    home_gf_home = _shrink(1.9, 4)
    away_ga_away = _shrink((1.2 + 1.4 + 1.4) / 3, 3)
    away_gf_away = _shrink((1.0 + 0.8 + 1.3) / 3, 3)
    home_ga_home = _shrink((1.0 + 0.8 + 1.1 + 0.9) / 4, 4)
    assert r["lamPois"][0] == pytest.approx(home_gf_home * away_ga_away / MU, abs=1e-6)
    assert r["lamPois"][1] == pytest.approx(away_gf_away * home_ga_home / MU, abs=1e-6)


def test_tier_two_ignores_rows_at_the_wrong_venue():
    """Only the home team's HOME rows and the away team's AWAY rows are the same
    quantity tier 1 measures. Including the others turns a venue split into an
    all-venue average and quietly changes the number."""
    wrong = _no_xg({"home": "A", "away": "B", "leagueId": "sr:tournament:999",
                    "stats": {"recentMatchDetails": {
                        "home": [{"venue": "away", "gf": 5.0, "ga": 0.0}],
                        "away": [{"venue": "home", "gf": 5.0, "ga": 0.0}]}},
                    "newsIntel": {"home": [], "away": []}})
    assert M.directive_lambdas(wrong, lake_baselines=LAKE)["lambdaPoissonSource"] != "venue_rows"


def test_tier_three_ensemble_when_neither_venue_source_exists():
    """No venue split, no venue rows: the legacy ensemble, reached with
    ``include_xg=False``. Tier 3 is where a fixture that has ONLY, say, a
    standings goals block still gets priced."""
    from .oracle_indep_model import estimate_lambdas
    ev = _no_xg({"home": "A", "away": "B", "leagueId": "sr:tournament:999",
                 "stats": {"goals": {"home": {"avg_scored": 1.6, "avg_conceded": 1.1, "n": 20},
                                     "away": {"avg_scored": 1.1, "avg_conceded": 1.3, "n": 20}}},
                 "newsIntel": {"home": [], "away": []}})
    r = M.directive_lambdas(ev, lake_baselines=LAKE)
    assert r["lambdaPoissonSource"] == "ensemble"
    ens = estimate_lambdas(ev, include_xg=False)
    assert r["lh"] == pytest.approx(ens["lh"], abs=1e-6)
    assert r["la"] == pytest.approx(ens["la"], abs=1e-6)


def test_each_tier_is_recorded_in_the_documented_vocabulary():
    """"venue_split" / "venue_rows" / "ensemble" -- §4.1 names these three and
    no others, so a consumer can branch on the string."""
    r = M.directive_lambdas(_no_xg(_event()), lake_baselines=LAKE)
    assert r["lambdaPoissonSource"] in ("venue_split", "venue_rows", "ensemble")


def test_a_zero_sample_venue_split_does_not_count_as_a_venue_split():
    """``matches = 0`` on one side is §4.1's ``< 1`` fallback trigger: a rate
    with no observations is not a rate."""
    ev = _no_xg(_event())
    ev["stats"]["scoringConceding"]["away"]["matches"] = 0
    ev["stats"]["recentMatchDetails"] = {"home": [], "away": []}
    ev["stats"]["goals"] = {"home": {"avg_scored": 1.6, "avg_conceded": 1.1, "n": 20},
                            "away": {"avg_scored": 1.1, "avg_conceded": 1.3, "n": 20}}
    assert M.directive_lambdas(ev, lake_baselines=LAKE)["lambdaPoissonSource"] == "ensemble"


# --------------------------------------------------------------------------- #
# rest adjustments
# --------------------------------------------------------------------------- #

def _rest(home_days: float | None, away_days: float | None) -> dict:
    congestion = {}
    if home_days is not None:
        congestion["home"] = {"rest_days": home_days}
    if away_days is not None:
        congestion["away"] = {"rest_days": away_days}
    return congestion


def _with_rest(ev: dict, home_days, away_days) -> dict:
    ev["stats"]["congestion"] = _rest(home_days, away_days)
    return ev


def test_rest_gap_of_two_days_moves_both_sides():
    """home 6.0 rest days vs away 4.0 -> gap 2 -> rested home x1.03, tired away
    x0.97. Both fire from the same gap; that is not double counting, it is the
    same fact seen from both sides."""
    ev = _no_xg(_with_rest(_event(), 6.0, 4.0))
    r = M.directive_lambdas(ev, lake_baselines=LAKE)
    codes = [(a["code"], a["side"], a["factor"]) for a in r["adjustments"]]
    assert ("REST_GAP", "home", 1.03) in codes
    assert ("REST_GAP", "away", 0.97) in codes
    assert r["lh"] == pytest.approx(1.03 * r["lamPois"][0], abs=1e-6)
    assert r["la"] == pytest.approx(0.97 * r["lamPois"][1], abs=1e-6)


def test_rest_gap_of_one_day_moves_nothing():
    ev = _no_xg(_with_rest(_event(), 6.0, 5.0))
    assert M.directive_lambdas(ev, lake_baselines=LAKE)["adjustments"] == []


def test_short_rest_applies_even_without_a_gap():
    """2-day rest is congestion regardless of the opponent. The gap here is 1.5
    days, under the 2-day bar, so only the congestion rule fires."""
    ev = _no_xg(_with_rest(_event(), 3.5, 2.0))
    r = M.directive_lambdas(ev, lake_baselines=LAKE)
    assert [(a["code"], a["side"]) for a in r["adjustments"]] == [("REST_SHORT", "away")]
    assert r["la"] == pytest.approx(0.97 * r["lamPois"][1], abs=1e-6)


def test_missing_rest_days_produce_no_adjustment():
    """Only the away side has ``rest_days``, so no gap can be computed and the gap
    rule cannot fire. The away side's own 2 days still do."""
    ev = _no_xg(_with_rest(_event(), None, 2.0))
    r = M.directive_lambdas(ev, lake_baselines=LAKE)
    assert [(a["code"], a["side"]) for a in r["adjustments"]] == [("REST_SHORT", "away")]


def test_no_rest_block_at_all_produces_no_adjustment():
    ev = _no_xg(_event())
    assert "congestion" not in ev["stats"]
    assert M.directive_lambdas(ev, lake_baselines=LAKE)["adjustments"] == []


def test_short_rest_can_stack_with_the_gap_on_one_side():
    """home 6.0/away 1.0: gap 5 (away tired x0.97) AND away under 3 days
    (x0.97 again) -> 0.9409 on the away side, inside the [0.90, 1.10] clamp."""
    ev = _no_xg(_with_rest(_event(), 6.0, 1.0))
    r = M.directive_lambdas(ev, lake_baselines=LAKE)
    away_factors = [a["factor"] for a in r["adjustments"] if a["side"] == "away"]
    assert away_factors == [0.97, 0.97]
    assert r["la"] == pytest.approx(0.97 * 0.97 * r["lamPois"][1], abs=1e-6)


# --------------------------------------------------------------------------- #
# injury adjustments
# --------------------------------------------------------------------------- #

def _news(row: dict, side: str) -> dict:
    return {"newsIntel": {"home": [], "away": [], side: [row]}}


def _row(**over) -> dict:
    row = {"player": "P", "category": "injury", "polarity": "negative",
           "summary": "P out", "source": "s", "sourceDateUtc": "2026-10-06T10:00:00Z"}
    row.update(over)
    return row


def test_absent_striker_cuts_that_side_by_five_percent():
    ev = _no_xg(_event()); ev.update(_news(_row(position="Striker"), "home"))
    r = M.directive_lambdas(ev, lake_baselines=LAKE)
    assert [(a["code"], a["side"], a["factor"]) for a in r["adjustments"]] == [
        ("INJURY_STRIKER", "home", 0.95)]
    assert r["lh"] == pytest.approx(0.95 * r["lamPois"][0], abs=1e-6)
    assert r["la"] == r["lamPois"][1]


def test_absent_defender_raises_the_opponent():
    ev = _no_xg(_event()); ev.update(_news(_row(role="Centre-Back"), "home"))
    r = M.directive_lambdas(ev, lake_baselines=LAKE)
    assert [(a["code"], a["side"], a["factor"]) for a in r["adjustments"]] == [
        ("INJURY_DEFENDER", "away", 1.04)]
    assert r["la"] == pytest.approx(1.04 * r["lamPois"][1], abs=1e-6)


def test_injury_without_role_info_is_never_guessed():
    """A confirmed absence whose row carries no position/role/text/title adjusts
    NOTHING. The plan is explicit ("no role info -> no adjustment, never guess")
    and the reason matters: a missing player is not a missing striker."""
    ev = _no_xg(_event())
    ev.update(_news(_row(player="Some Lad", summary="Some Lad is unavailable"), "home"))
    assert M.directive_lambdas(ev, lake_baselines=LAKE)["adjustments"] == []


def test_injury_caps_at_two_rows_per_class():
    ev = _no_xg(_event())
    ev["newsIntel"] = {"home": [_row(player=f"H{i}", position="Striker") for i in range(4)],
                       "away": []}
    assert len([a for a in M.directive_lambdas(ev, lake_baselines=LAKE)["adjustments"]
                if a["code"] == "INJURY_STRIKER"]) == 2


def test_positive_and_unverified_rows_are_not_absences():
    ev = _no_xg(_event())
    ev["newsIntel"] = {"home": [_row(position="Striker", polarity="positive"),
                                _row(position="Striker", category="lineup"),
                                _row(position="Striker", verified=False)], "away": []}
    assert M.directive_lambdas(ev, lake_baselines=LAKE)["adjustments"] == []


def test_striker_regex_matches_any_of_the_four_role_fields():
    for field in ("position", "role", "text", "title"):
        ev = _no_xg(_event()); ev.update(_news(_row(**{field: "Winger"}), "away"))
        codes = [a["code"] for a in M.directive_lambdas(ev, lake_baselines=LAKE)["adjustments"]]
        assert codes == ["INJURY_STRIKER"], field


# --------------------------------------------------------------------------- #
# motivation adjustments
# --------------------------------------------------------------------------- #

def test_derby_cuts_both_sides():
    """detect_high_stakes' reason vocabulary does not contain the literal string
    "derby" (see M.DERBY_REASONS); Arsenal v Tottenham IS a rivalry pair."""
    ev = _no_xg({"home": "Arsenal", "away": "Tottenham",
                 "leagueId": "sr:tournament:999",
                 "stats": {"scoringConceding": _sc(10, 1.8, 1.1, 10, 1.2, 1.4)},
                 "newsIntel": {"home": [], "away": []}})
    ev["xg"] = {"home": None, "away": None}
    r = M.directive_lambdas(ev, lake_baselines=LAKE)
    assert [(a["code"], a["side"], a["factor"]) for a in r["adjustments"]] == [
        ("DERBY", "home", 0.95), ("DERBY", "away", 0.95)]
    assert r["lh"] == pytest.approx(0.95 * r["lamPois"][0], abs=1e-6)
    assert r["la"] == pytest.approx(0.95 * r["lamPois"][1], abs=1e-6)


def test_top_two_with_twenty_played_is_sharper():
    ev = _no_xg(_event())
    ev["stats"]["standings"] = {"home": {"pos": 2, "played": 20},
                                "away": {"pos": 9, "played": 20}}
    r = M.directive_lambdas(ev, lake_baselines=LAKE)
    assert [(a["code"], a["side"], a["factor"]) for a in r["adjustments"]] == [
        ("TITLE_RACE", "home", 1.03)]
    assert r["lh"] == pytest.approx(1.03 * r["lamPois"][0], abs=1e-6)


def test_top_two_but_under_twenty_played_is_not_a_season_yet():
    ev = _no_xg(_event())
    ev["stats"]["standings"] = {"home": {"pos": 1, "played": 19}, "away": None}
    assert M.directive_lambdas(ev, lake_baselines=LAKE)["adjustments"] == []


def test_missing_standings_produce_no_adjustment():
    assert M.directive_lambdas(_no_xg(_event()), lake_baselines=LAKE)["adjustments"] == []


def test_negative_availability_without_a_known_role_never_adjusts():
    """The most load-bearing "never guess" case on its own: a confirmed absence
    with no position information moves NOTHING. No fixture on the 2026-10-02 or
    10-03 golden sidecars carries news role info at all, so without this rule the
    injury term would fire on data that cannot support it."""
    ev = _no_xg(_event())
    ev["newsIntel"] = {"home": [_row(player="Anon", summary="Anon unavailable")],
                       "away": []}
    assert M.directive_lambdas(ev, lake_baselines=LAKE)["adjustments"] == []


# --------------------------------------------------------------------------- #
# the [0.90, 1.10] context clamp
# --------------------------------------------------------------------------- #

def test_context_product_is_clamped_at_the_top():
    """1.03 x 1.03 = 1.0609 is inside the clamp, so the product stands: the
    clamp is on the product, not on the individual factors."""
    adjustments = [{"code": "X", "side": "home", "factor": 1.03},
                   {"code": "X", "side": "home", "factor": 1.03}]
    lh, la = M.apply_adjustments(1.0, 1.0, adjustments)
    assert lh == pytest.approx(1.0609, abs=1e-9)


def test_context_product_is_clamped_at_the_bottom():
    """Four 0.97s and a 1.03 leave 0.91185 unreduced -- inside the clamp, so the
    arithmetic is what this asserts. One more 0.97 takes the product to 0.88450,
    under the 0.90 bar, and the clamp takes over. Without it the context layer
    could multiply a lambda down by a sixth, which is no longer a context
    adjustment."""
    four = [{"code": "X", "side": "home", "factor": f} for f in (1.03, 0.97, 0.97, 0.97, 0.97)]
    lh, _ = M.apply_adjustments(1.0, 1.0, four)
    assert 1.03 * 0.97 ** 4 == pytest.approx(0.911852, abs=1e-6)
    assert lh == pytest.approx(0.911852, abs=1e-6)

    five = four + [{"code": "X", "side": "home", "factor": 0.97}]
    assert 1.03 * 0.97 ** 5 == pytest.approx(0.884496, abs=1e-6)
    assert 1.03 * 0.97 ** 5 < LAMBDA_ADJ_MIN
    lh5, _ = M.apply_adjustments(1.0, 1.0, five)
    assert lh5 == pytest.approx(LAMBDA_ADJ_MIN, abs=1e-12)


def test_the_clamp_bounds_are_the_directives():
    assert (LAMBDA_ADJ_MIN, LAMBDA_ADJ_MAX) == (0.90, 1.10)


def test_clamp_is_per_side():
    adjustments = [{"code": "X", "side": "home", "factor": 0.97}]
    lh, la = M.apply_adjustments(1.0, 1.0, adjustments)
    assert (lh, la) == (pytest.approx(0.97), 1.0)


# --------------------------------------------------------------------------- #
# the final [0.15, 4.6] clamp
# --------------------------------------------------------------------------- #

def test_final_clamp_low():
    """A side that scores and concedes almost nothing: 0.10/game each over 40
    matches, so the shrink barely bites and the product lands under 0.15.
    lam_pois = 0.0337 before the clamp."""
    ev = _no_xg(_event())
    ev["stats"]["scoringConceding"] = _sc(40, 0.10, 0.10, 40, 0.10, 0.10)
    r = M.directive_lambdas(ev, lake_baselines=LAKE)
    assert r["lamPois"][0] < M.LAM_MIN
    assert r["lh"] == pytest.approx(M.LAM_MIN, abs=1e-9)
    assert r["la"] == pytest.approx(M.LAM_MIN, abs=1e-9)


def test_final_clamp_high():
    """The mirror: 5.0/game each way over 40 matches gives lam_pois 16.4, and the
    final clamp is what keeps a Poisson mean of 4.6 out of the grid."""
    ev = _no_xg(_event())
    ev["stats"]["scoringConceding"] = _sc(40, 5.00, 5.00, 40, 5.00, 5.00)
    r = M.directive_lambdas(ev, lake_baselines=LAKE)
    assert r["lamPois"][0] > M.LAM_MAX
    assert r["lh"] == pytest.approx(M.LAM_MAX, abs=1e-9)
    assert r["la"] == pytest.approx(M.LAM_MAX, abs=1e-9)


def test_the_final_clamp_bounds_are_the_legacy_bounds():
    """§4.1 says "existing bounds"; these are ``estimate_lambdas``'s."""
    from .oracle_indep_model import clamp as model_clamp
    assert (M.LAM_MIN, M.LAM_MAX) == (0.15, 4.6)
    assert model_clamp(9.0, 0.15, 4.6) == M.LAM_MAX


def test_a_healthy_lambda_is_not_touched_by_the_clamps():
    ev = _no_xg(_event())
    r = M.directive_lambdas(ev, lake_baselines=LAKE)
    assert 0.15 < r["lh"] < 4.6


# --------------------------------------------------------------------------- #
# include_xg behaviour neutrality + mode gating
# --------------------------------------------------------------------------- #

def test_estimate_lambdas_include_xg_default_is_byte_identical():
    """`include_xg` defaults to True, so every existing call site is untouched.
    Pinned with a full-dict comparison: the default call and an explicit
    ``include_xg=True`` call must produce identical dicts, not merely equal
    lambdas."""
    from .oracle_indep_model import estimate_lambdas
    ev = _event()
    assert estimate_lambdas(ev) == estimate_lambdas(ev, include_xg=True)


def test_estimate_lambdas_include_xg_false_drops_only_the_xg_source():
    """With real xG present, ``include_xg=False`` removes the S4 source and
    nothing else: same sources otherwise, same diagnostics, `has_real_xg` False
    because the ensemble did not use one."""
    from .oracle_indep_model import estimate_lambdas
    ev = _event()
    with_xg = estimate_lambdas(ev, include_xg=True)
    without = estimate_lambdas(ev, include_xg=False)
    assert "xG attack x defence" in with_xg["sources"]
    assert "xG attack x defence" not in without["sources"]
    assert with_xg["has_real_xg"] is True
    assert without["has_real_xg"] is False
    assert (set(with_xg["sources"]) - {"xG attack x defence"}) == set(without["sources"])
    # Everything that describes the EVENT rather than the ensemble is unchanged.
    # `agreement` and `source_count` are excluded deliberately: they summarise the
    # surviving source list, so removing a source must change them -- an
    # unchanged `agreement` here would mean the two branches disagreed about
    # which sources ran.
    for key in ("ht_share", "venue_split_used", "trim_excluded", "trim_flagged",
                "outlier_affected", "outlier_reason", "lambdaBase"):
        assert with_xg[key] == without[key], key
    assert with_xg["source_count"] == without["source_count"] + 1


def test_estimate_lambdas_include_xg_false_on_a_fixture_with_no_xg_is_identical():
    from .oracle_indep_model import estimate_lambdas
    ev = _no_xg(_event())
    assert estimate_lambdas(ev, include_xg=False) == estimate_lambdas(ev)


def test_legacy_mode_leaves_the_grid_on_the_ensemble(monkeypatch):
    """THE MODE GATE. With ``ORACLE_SELECTION_MODE=legacy`` the Grid is built
    from ``estimate_lambdas`` and ``directive_lambdas`` is never called, so the
    pricing path is byte-for-byte today's."""
    from .oracle_indep_run import analyze_fixture
    from . import oracle_indep_run as R
    monkeypatch.setenv("ORACLE_SELECTION_MODE", "legacy")
    called = []
    original = R.directive_lambdas
    monkeypatch.setattr(R, "directive_lambdas",
                        lambda *a, **k: called.append(1) or original(*a, **k))
    out = analyze_fixture(_analysable_event(), _NOW(), keep_vetoed=True)
    assert out["status"] == "ANALYZED"
    assert called == []
    assert "directiveLambda" not in out["model"]
    assert out["model"]["lh"] == out["model"]["lamEnsemble"][0]
    assert out["model"]["la"] == out["model"]["lamEnsemble"][1]


def test_directive_mode_prices_the_grid_from_the_directive_model(monkeypatch):
    from .oracle_indep_run import analyze_fixture
    monkeypatch.setenv("ORACLE_SELECTION_MODE", "directive")
    out = analyze_fixture(_analysable_event(), _NOW(), keep_vetoed=True)
    assert out["status"] == "ANALYZED"
    dl = out["model"]["directiveLambda"]
    assert dl["lh"] == out["model"]["lh"]
    assert dl["la"] == out["model"]["la"]
    assert out["model"]["lamEnsemble"][0] != out["model"]["lh"]
    assert "lamEnsemble" in out["model"]


def test_directive_is_the_default_mode(monkeypatch):
    monkeypatch.delenv("ORACLE_SELECTION_MODE", raising=False)
    from .oracle_indep_run import analyze_fixture
    out = analyze_fixture(_analysable_event(), _NOW(), keep_vetoed=True)
    assert "directiveLambda" in out["model"]


def test_a_typo_in_the_mode_runs_directive_and_records_the_warning(monkeypatch):
    from .oracle_indep_run import analyze_fixture
    monkeypatch.setenv("ORACLE_SELECTION_MODE", "directve")
    out = analyze_fixture(_analysable_event(), _NOW(), keep_vetoed=True)
    assert "directiveLambda" in out["model"]
    assert "directve" in out["model"]["directiveLambda"]["modeWarning"]


# --------------------------------------------------------------------------- #
# analyse_fixture plumbing
# --------------------------------------------------------------------------- #

def _NOW():
    from datetime import datetime, timezone
    return datetime(2026, 10, 2, 7, 0, tzinfo=timezone.utc)


def _analysable_event() -> dict:
    """A fixture that clears every early return in ``analyze_fixture``: a future
    kickoff, at least one market, and a granular goals source.

    The granular source checked at :364 is ``recentGoals`` / ``goals`` /
    ``recentMatchDetails`` -- NOT ``scoringConceding`` -- so the event carries a
    ``goals`` block as well as the venue split the directive model reads.
    """
    return {
        "eventId": "sr:match:1", "home": "A", "away": "B",
        "league": "Test League", "leagueId": "sr:tournament:999",
        "kickoff_utc": "2026-10-02T14:00:00Z",
        "stats": {
            "scoringConceding": _sc(10, 1.80, 1.10, 10, 1.20, 1.40),
            "goals": {"home": {"avg_scored": 1.80, "avg_conceded": 1.10, "n": 20},
                      "away": {"avg_scored": 1.20, "avg_conceded": 1.40, "n": 20}},
        },
        "xg": {"home": None, "away": None},
        "odds": {"allMarkets": [{
            "id": "1", "specifier": "Full Time Result",
            "outcomes": [{"desc": "Home", "odds": 2.10}, {"desc": "Draw", "odds": 3.40},
                         {"desc": "Away", "odds": 3.60}]}]},
    }


def test_analyze_fixture_passes_league_baselines_through(monkeypatch):
    """The baselines argument reaches the lambda model: a fixture whose leagueId
    is in ``byLeagueId`` resolves its league, the same fixture without one falls
    back to the global prior, and both say which."""
    from .oracle_indep_run import analyze_fixture
    monkeypatch.setenv("ORACLE_SELECTION_MODE", "directive")
    out = analyze_fixture(_analysable_event(), _NOW(), keep_vetoed=True,
                          league_baselines={"byLeagueId": {"sr:tournament:999": 3.20}})
    dl = out["model"]["directiveLambda"]
    assert dl["muSource"] == "byLeagueId"
    assert dl["muTeam"] == pytest.approx(1.60)
    out2 = analyze_fixture(_analysable_event(), _NOW(), keep_vetoed=True)
    assert out2["model"]["directiveLambda"]["muSource"] == "global"


def test_analyze_fixture_defaults_to_no_baselines(monkeypatch):
    """The new parameter defaults to None, so every existing call site (and every
    legacy test) keeps working and cannot accidentally receive a dict."""
    from .oracle_indep_run import analyze_fixture
    monkeypatch.setenv("ORACLE_SELECTION_MODE", "directive")
    out = analyze_fixture(_analysable_event(), _NOW(), keep_vetoed=True)
    assert out["model"]["directiveLambda"]["muSource"] == "global"


def test_a_directive_failure_prices_by_the_ensemble_and_says_why(monkeypatch):
    """A fixture the directive model cannot price must still be ANALYZED, and the
    reason must be on the record. An exception here would be a crashed board."""
    from .oracle_indep_run import analyze_fixture
    from . import oracle_indep_run as R
    monkeypatch.setenv("ORACLE_SELECTION_MODE", "directive")

    def boom(*_a, **_k):
        raise ValueError("no")

    monkeypatch.setattr(R, "directive_lambdas", boom)
    out = analyze_fixture(_analysable_event(), _NOW(), keep_vetoed=True)
    assert out["status"] == "ANALYZED"
    dl = out["model"]["directiveLambda"]
    assert "ValueError: no" in dl["error"]
    assert dl["lambdaPoissonSource"] == "ensemble_fallback"
    assert out["model"]["lh"] == out["model"]["lamEnsemble"][0]


# --------------------------------------------------------------------------- #
# [2026-10-07 WS2 review] fix 3 — the derby rule's INTENT, proven against the
# reason strings `detect_high_stakes` actually emits.
#
# The plan says the trigger is a reason "containing 'derby'". The function emits
# "rivalry pair" and "top-4 clash, PPG gap <= 0.5". These tests drive the REAL
# helper and then the REAL directive model, so the vocabulary question is
# answered by the engine rather than by a restatement of it: whatever
# `detect_high_stakes` says for a genuine derby MUST produce the adjustment, and
# whatever it says for a non-derby MUST NOT.
# --------------------------------------------------------------------------- #

def _stakes_reason(home: str, away: str, standings: dict | None = None) -> str:
    """The reason string the shared helper really produces, asserted non-empty so
    a change to `gates_policy`'s vocabulary fails HERE loudly instead of quietly
    making a derby test pass for the wrong reason."""
    from .gates_policy import detect_high_stakes
    reason = detect_high_stakes(home, away, standings).get("reason")
    assert reason, f"expected a high-stakes reason for {home} v {away}"
    return str(reason)


@pytest.mark.parametrize("home,away", [
    ("Arsenal", "Tottenham"),
    ("Braga", "Guimaraes"),
    ("Inter", "Milan"),
    ("Celtic", "Rangers"),
])
def test_the_reason_the_helper_emits_for_a_real_derby_fires_the_adjustment(home, away):
    """The intent, end to end: a fixture `detect_high_stakes` calls high-stakes
    via its rivalry branch gets x0.95 on both sides -- even though the string it
    emits is not the one the plan names."""
    reason = _stakes_reason(home, away)
    assert "derby" not in reason.lower(), (
        f"{home} v {away} emitted a reason containing 'derby'; if the vocabulary "
        "has changed, update DERBY_REASONS and this test together")
    assert reason.lower() in M.DERBY_REASONS
    ev = _no_xg({"home": home, "away": away, "leagueId": "sr:tournament:999",
                 "stats": {"scoringConceding": _sc(10, 1.8, 1.1, 10, 1.2, 1.4)},
                 "newsIntel": {"home": [], "away": []}})
    r = M.directive_lambdas(ev, lake_baselines=LAKE)
    assert [(a["code"], a["side"], a["factor"]) for a in r["adjustments"]] == [
        ("DERBY", "home", 0.95), ("DERBY", "away", 0.95)]
    assert r["lh"] == pytest.approx(0.95 * r["lamPois"][0], abs=1e-6)
    assert r["la"] == pytest.approx(0.95 * r["lamPois"][1], abs=1e-6)
    # Both factors are recorded, and the reason that caused them travels with
    # them so a report line cannot claim a derby the helper did not call.
    assert all("rivalry pair" in a["plain"] for a in r["adjustments"])


def test_a_top_four_clash_is_not_a_derby_and_does_not_take_the_derby_discount():
    """The OTHER reason the helper emits is deliberately not derby vocabulary.
    Two sides in the top four with a PPG gap <= 0.5 is a title signal, and it is
    already handled by the standings rule (+1.03 on a top-2 side). Reading it as
    a derby too would fight that rule on the same fixture."""
    standings = {"home": {"pos": 1, "points": 26, "played": 26},
                 "away": {"pos": 2, "points": 25, "played": 26}}
    reason = _stakes_reason("Alpha FC", "Beta United", standings)
    assert reason == "top-4 clash, PPG gap <= 0.5"
    assert "derby" not in reason.lower()
    assert reason.lower() not in M.DERBY_REASONS
    ev = _no_xg({"home": "Alpha FC", "away": "Beta United", "leagueId": "sr:tournament:999",
                 "stats": {"scoringConceding": _sc(26, 1.8, 1.1, 26, 1.2, 1.4),
                           "standings": standings},
                 "newsIntel": {"home": [], "away": []}})
    r = M.directive_lambdas(ev, lake_baselines=LAKE)
    codes = [a["code"] for a in r["adjustments"]]
    assert "DERBY" not in codes
    # And the half that SHOULD fire does: the home side is top 2 on 26 played.
    assert "TITLE_RACE" in codes


def test_a_plain_fixture_with_no_high_stakes_reason_takes_no_derby_factor():
    """The negative case, so the two above cannot both pass by accident."""
    from .gates_policy import detect_high_stakes
    assert detect_high_stakes("Alpha FC", "Beta United", None).get("reason") is None
    ev = _no_xg({"home": "Alpha FC", "away": "Beta United", "leagueId": "sr:tournament:999",
                 "stats": {"scoringConceding": _sc(10, 1.8, 1.1, 10, 1.2, 1.4)},
                 "newsIntel": {"home": [], "away": []}})
    assert M.directive_lambdas(ev, lake_baselines=LAKE)["adjustments"] == []


def test_the_literal_plan_string_would_have_been_dead_code():
    """Why this file exists: pinned so a future reader who thinks the plan's
    wording needs 'fixing' in `gates_policy` sees the cost first. It asserts a
    fact about the CURRENT vocabulary -- no emitted reason contains "derby" --
    which is precisely why DERBY_REASONS carries "rivalry pair" instead."""
    from .gates_policy import RIVALRY_PAIRS, detect_high_stakes
    emitted = set()
    for x, y in RIVALRY_PAIRS:
        emitted.add(detect_high_stakes(x.title(), y.title(), None)["reason"])
    emitted.add(detect_high_stakes("A", "B", {"home": {"pos": 1, "points": 26, "played": 26},
                                              "away": {"pos": 2, "points": 25, "played": 26}})["reason"])
    assert all(r is None or "derby" not in r.lower() for r in emitted)
    assert "rivalry pair" in emitted


# --------------------------------------------------------------------------- #
# [2026-10-07 WS2 review] fix 2 — the bottom-3 half, now decidable.
# --------------------------------------------------------------------------- #

def _standings_event(home_row: dict, away_row: dict, table_size: int | None) -> dict:
    """A fixture whose only standings signal is the two rows under test."""
    ev = _no_xg(_event())
    st: dict = {"home": home_row, "away": away_row}
    if table_size is not None:
        st["tableSize"] = table_size
    ev["stats"] = {**ev["stats"], "standings": st}
    return ev


def test_bottom_three_of_twenty_takes_the_stakes_factor():
    ev = _standings_event({"pos": 18, "played": 30}, {"pos": 12, "played": 30}, 20)
    r = M.directive_lambdas(ev, lake_baselines=LAKE)
    assert [(a["code"], a["side"], a["factor"]) for a in r["adjustments"]] == [
        ("RELEGATION_FIGHT", "home", 1.03)]
    assert r["lh"] == pytest.approx(1.03 * r["lamPois"][0], abs=1e-6)


def test_bottom_three_of_ten_is_a_different_set_of_teams_than_of_twenty():
    """The defect this fixes, stated as a test. The SAME position means different
    things in different-sized tables, so the position alone cannot decide it:
    8th of 10 is bottom 3 (fires), 8th of 20 is mid-table (does not), and 12th of
    14 is bottom 3 while 12th of 20 is not. An assumed league size picks one of
    those answers for every fixture and is wrong for the rest."""
    def _codes(pos: int, size: int) -> list[str]:
        ev = _standings_event({"pos": pos, "played": 24}, {"pos": 4, "played": 24}, size)
        return [a["code"] for a in M.directive_lambdas(ev, lake_baselines=LAKE)["adjustments"]]

    assert _codes(8, 10) == ["RELEGATION_FIGHT"]      # 8 >= 10-3+1
    assert _codes(8, 20) == []                       # 8 <  20-3+1
    assert _codes(12, 14) == ["RELEGATION_FIGHT"]     # 12 >= 14-3+1
    assert _codes(12, 20) == []                      # 12 <  20-3+1


def test_the_boundary_positions_of_bottom_three_are_exact():
    """18th, 19th and 20th of 20 qualify; 17th does not. Off-by-one here means a
    relegation discount on a team with four games of margin, or none for a team
    about to go down."""
    for pos, expect in ((17, False), (18, True), (19, True), (20, True)):
        ev = _standings_event({"pos": pos, "played": 30}, {"pos": 1, "played": 30}, 20)
        codes = [a["code"] for a in M.directive_lambdas(ev, lake_baselines=LAKE)["adjustments"]]
        assert ("RELEGATION_FIGHT" in codes) is expect, pos


def test_no_table_size_means_the_bottom_three_half_is_skipped_not_guessed():
    """THE load-bearing case for fix 2. With no `tableSize` the bottom-3 half
    does not fire at all, on any position. Assuming a league size here would put
    a relegation discount on a mid-table team of a small league, silently."""
    for pos in (1, 5, 8, 15, 18, 20):
        ev = _standings_event({"pos": pos, "played": 30}, {"pos": 30, "played": 1}, None)
        codes = [a["code"] for a in M.directive_lambdas(ev, lake_baselines=LAKE)["adjustments"]]
        assert "RELEGATION_FIGHT" not in codes, pos
    # And the top-2 half, which needs no table size, still works without one.
    ev = _standings_event({"pos": 2, "played": 30}, {"pos": 18, "played": 30}, None)
    assert [a["code"] for a in M.directive_lambdas(ev, lake_baselines=LAKE)["adjustments"]] == [
        "TITLE_RACE"]


def test_top_two_keeps_working_and_is_unaffected_by_the_table_size():
    """The top-2 half was already correct and must not have been broken by the
    bottom-3 work: identical result with and without `tableSize`."""
    for size in (None, 10, 20):
        ev = _standings_event({"pos": 1, "played": 22}, {"pos": 2, "played": 22}, size)
        got = [(a["code"], a["side"], a["factor"])
               for a in M.directive_lambdas(ev, lake_baselines=LAKE)["adjustments"]]
        assert got == [("TITLE_RACE", "home", 1.03), ("TITLE_RACE", "away", 1.03)], size


def test_bottom_three_still_needs_twenty_played():
    """`played >= 20` gates BOTH halves of the standings rule; a table position
    in a five-match season is noise, not a season."""
    ev = _standings_event({"pos": 19, "played": 19}, {"pos": 1, "played": 19}, 20)
    codes = [a["code"] for a in M.directive_lambdas(ev, lake_baselines=LAKE)["adjustments"]]
    assert "RELEGATION_FIGHT" not in codes


def test_a_tiny_table_does_not_put_the_whole_league_in_a_relegation_fight():
    """In a 3-team table every team is in the bottom 3, so the rule would fire on
    the entire slate and mean nothing. The floor is on WHEN the rule is
    meaningful; it never invents a size to satisfy the rule. Both sides here are
    top 2 as well, so the top-2 half still fires — only the bottom-3 half is
    suppressed by the floor."""
    ev = _standings_event({"pos": 2, "played": 30}, {"pos": 1, "played": 30}, 3)
    codes = [a["code"] for a in M.directive_lambdas(ev, lake_baselines=LAKE)["adjustments"]]
    assert codes == ["TITLE_RACE", "TITLE_RACE"]
    assert "RELEGATION_FIGHT" not in codes
    # The same rows in a 10-team table: 2nd is still top 2, and now the third
    # place exists, so a 3rd-placed side qualifies where it did not before.
    ten = _standings_event({"pos": 2, "played": 30}, {"pos": 3, "played": 30}, 10)
    assert [a["code"] for a in M.directive_lambdas(ten, lake_baselines=LAKE)["adjustments"]] == [
        "TITLE_RACE"]


def test_an_unusable_table_size_is_treated_as_absent():
    """A garbage `tableSize` must not become an arithmetic accident (`pos >=
    "18" - 2` would raise; `pos >= 0 - 2` would fire on everyone). `_count`
    turns any non-number into 0, which is below the floor, so the half skips."""
    for bad in (None, 0, 1, -5, "twenty", [], {}, True, 2.5):
        ev = _standings_event({"pos": 18, "played": 30}, {"pos": 12, "played": 30}, bad)
        if bad is None:
            ev["stats"]["standings"].pop("tableSize", None)
        codes = [a["code"] for a in M.directive_lambdas(ev, lake_baselines=LAKE)["adjustments"]]
        assert "RELEGATION_FIGHT" not in codes, bad


def test_the_skip_is_reported_by_the_relegation_half_being_absent():
    """The skip is observable: a priced lambda whose adjustment list does not
    contain RELEGATION_FIGHT is making no claim about one. This is the "reported
    on the row" half of fix 2 — the row is `adjustments`."""
    with_size = M.directive_lambdas(
        _standings_event({"pos": 19, "played": 30}, {"pos": 5, "played": 30}, 20),
        lake_baselines=LAKE)
    without = M.directive_lambdas(
        _standings_event({"pos": 19, "played": 30}, {"pos": 5, "played": 30}, None),
        lake_baselines=LAKE)
    assert "RELEGATION_FIGHT" in {a["code"] for a in with_size["adjustments"]}
    assert "RELEGATION_FIGHT" not in {a["code"] for a in without["adjustments"]}
    # Both lambdas are valid prices; the one without the size is simply unadjusted.
    assert without["lh"] > 0 and without["la"] > 0
    assert with_size["lh"] == pytest.approx(1.03 * without["lh"], abs=1e-6)


# --------------------------------------------------------------------------- #
# [2026-10-07 WS2 review] fix 2, scraper side — the contract `directive_model`
# depends on. `_parse_standings` is what supplies `tableSize`, so the guard above
# is only as trustworthy as the producer of the field.
# --------------------------------------------------------------------------- #

def _tables_doc(totalrows, row_positions=(1, 2), home_id=111, away_id=222, played=22):
    """A `stats_season_tables` payload in the live shape: `tables[0]` with a
    declared `totalrows` and `tablerows` carrying the nested team `_id`. `played`
    defaults past §4.1's 20-match gate so these rows can qualify at all."""
    return {"tables": [{"totalrows": totalrows, "tablerows": [
        {"team": {"_id": away_id}, "pos": row_positions[1], "pointsTotal": 40,
         "total": played, "goalsForTotal": 32, "goalsAgainstTotal": 25},
        {"team": {"_id": home_id}, "pos": row_positions[0], "pointsTotal": 50,
         "total": played, "goalsForTotal": 40, "goalsAgainstTotal": 20},
    ]}]}


def test_the_standings_parse_stamps_the_table_size_from_totalrows():
    from tools.scrape_fixtures import _parse_standings
    out = _parse_standings(_tables_doc(20), 111, 222)
    assert out["tableSize"] == 20
    # It is table-level, so it is NOT duplicated into the two per-team rows.
    assert "tableSize" not in out["home"] and "tableSize" not in out["away"]


def test_the_standings_parse_omits_the_size_rather_than_inventing_one():
    """The never-guess half, at the producer. A payload with no `totalrows` must
    yield a standings dict with NO size key — not 20, not 0, not None. Every
    value other than absent is a guess the directive guard would then trust."""
    from tools.scrape_fixtures import _parse_standings
    out = _parse_standings({"tables": [{"tablerows": _tables_doc(20)["tables"][0]["tablerows"]}]},
                           111, 222)
    assert out is not None and "home" in out and "away" in out
    assert "tableSize" not in out
    # The five base fields are untouched by this change.
    assert out["home"] == {"pos": 1, "points": 50, "played": 22, "gf": 40, "ga": 20}


def test_the_size_is_read_from_totalrows_and_not_from_the_row_count():
    """A live 2026-10-07 World Cup group capture reports `totalrows: 4` with
    only 2 rows in the page (still paginating). `len(tablerows)` would call that
    a 2-team league, and under it 'bottom 3' is every team — the rule would fire
    on the whole group. The table's own declaration is the authority."""
    from tools.scrape_fixtures import _parse_standings
    doc = {"tables": [{"totalrows": 4, "tablerows": [
        {"team": {"_id": 222}, "pos": 1, "pointsTotal": 6, "total": 2,
         "goalsForTotal": 4, "goalsAgainstTotal": 1},
        {"team": {"_id": 111}, "pos": 2, "pointsTotal": 3, "total": 2,
         "goalsForTotal": 2, "goalsAgainstTotal": 3},
    ]}]}
    assert _parse_standings(doc, 111, 222)["tableSize"] == 4


def test_a_paginated_partial_table_does_not_reach_the_directive_bottom_three():
    """The end-to-end consequence of the previous test, through the real parser
    and the real model: a 4-team group is below `MOTIVATION_BOTTOM_MIN_SIZE`, so
    the bottom-3 half stays off for the whole group even though the payload DID
    supply a size. A size the rule can use is not the same as a size it should."""
    from tools.scrape_fixtures import _parse_standings
    parsed = _parse_standings(
        {"tables": [{"totalrows": 4, "tablerows": [
            {"team": {"_id": 222}, "pos": 1, "pointsTotal": 30, "total": 22,
             "goalsForTotal": 30, "goalsAgainstTotal": 22},
            {"team": {"_id": 111}, "pos": 2, "pointsTotal": 24, "total": 22,
             "goalsForTotal": 24, "goalsAgainstTotal": 30},
        ]}]}, 111, 222)
    ev = _no_xg(_event())
    ev["stats"] = {**ev["stats"], "standings": parsed}
    codes = [a["code"] for a in M.directive_lambdas(ev, lake_baselines=LAKE)["adjustments"]]
    assert "RELEGATION_FIGHT" not in codes


def test_the_top_two_half_fires_on_a_real_parsed_payload():
    """The half that already worked, still working on a genuinely parsed row
    rather than a hand-built one — the two sides of Fix 2 in one test. Both rows
    here are 1st and 2nd, so both qualify; nothing about the new `tableSize`
    changes that."""
    from tools.scrape_fixtures import _parse_standings
    parsed = _parse_standings(_tables_doc(20, row_positions=(1, 2)), 111, 222)
    ev = _no_xg(_event())
    ev["stats"] = {**ev["stats"], "standings": parsed}
    got = [(a["code"], a["side"]) for a in M.directive_lambdas(ev, lake_baselines=LAKE)["adjustments"]]
    assert got == [("TITLE_RACE", "home"), ("TITLE_RACE", "away")]


def test_a_real_parsed_payload_drives_the_bottom_three_half_too():
    """Same producer, the half that needed it: 19th of 20 on 22 played."""
    from tools.scrape_fixtures import _parse_standings
    parsed = _parse_standings(_tables_doc(20, row_positions=(19, 4)), 111, 222)
    ev = _no_xg(_event())
    ev["stats"] = {**ev["stats"], "standings": parsed}
    got = [(a["code"], a["side"]) for a in M.directive_lambdas(ev, lake_baselines=LAKE)["adjustments"]]
    assert got == [("RELEGATION_FIGHT", "home")]


def test_the_parse_still_returns_none_when_no_team_matches():
    """Unchanged behaviour: the size must not make an empty match set non-empty."""
    from tools.scrape_fixtures import _parse_standings
    assert _parse_standings(_tables_doc(20), 999, 888) is None


# --------------------------------------------------------------------------- #
# [2026-10-07 WS2 review] fix 1 — production reachability of `league_baselines`.
# --------------------------------------------------------------------------- #

def test_analyze_one_forwards_the_baselines_it_is_given(monkeypatch):
    """THE defect. `analyze_one` is `run.py`'s only per-fixture call, and it used
    to call `analyze_fixture` without the baselines argument at all — so §4.1's
    per-league rate was unreachable in production and `muSource` was always
    "global" on every fixture of every run, while the unit test below proved the
    argument worked when supplied by hand."""
    from . import run as R
    from .oracle_indep_run import analyze_fixture
    seen: dict = {}

    def spy(ev, now, keep_vetoed=False, league_baselines=None):
        seen["baselines"] = league_baselines
        return analyze_fixture(ev, now, keep_vetoed=keep_vetoed,
                               league_baselines=league_baselines)

    monkeypatch.setattr(R.legacy, "analyze_fixture", spy)
    R.analyze_one(_analysable_event(), _NOW().isoformat(), None,
                  league_baselines={"byLeagueId": {"sr:tournament:999": 3.10}})
    assert seen["baselines"] == {"byLeagueId": {"sr:tournament:999": 3.10}}


def test_analyze_all_threads_the_baselines_to_every_job():
    """`analyze_all` builds the job tuples that reach `analyze_one`; if it does
    not carry the argument, the fix above is unreachable through the CLI."""
    from . import run as R
    got: list = []
    monkey = pytest.MonkeyPatch()
    try:
        monkey.setattr(R, "analyze_one", lambda *a: got.append(a[3]))
        R.analyze_all([_analysable_event(), _analysable_event()], _NOW().isoformat(),
                      None, 1, memo_key=None, league_baselines={"byLeagueId": {}})
        assert got == [{"byLeagueId": {}}, {"byLeagueId": {}}]
    finally:
        monkey.undo()


def test_the_run_call_site_passes_the_lake_it_already_parsed(tmp_path, monkeypatch):
    """End to end from `run()`: the `lake` it parses from `inputs.lakeBaselines`
    is the same object it hands to the analysis stage. Without this the fix is
    correct code on an unreachable path."""
    from . import golden, run as R
    seen: dict = {}

    class Stop(Exception):
        pass

    def fake(events, now_iso, news, workers, memo_key=None, league_baselines=None):
        seen["baselines"] = league_baselines
        raise Stop

    monkeypatch.setattr(R, "analyze_all", fake)
    lake = {"Championship": 2.507, "byLeagueId": {"sr:tournament:140756": 2.507}}
    inp = tmp_path / "inputs.json"
    inp.write_text(json.dumps({"contractVersion": contract.contract_version(),
                               "date": golden.GOLDEN_DATE, "lakeBaselines": lake}),
                   encoding="utf-8")
    with pytest.raises(Stop):
        R.run(golden.GOLDEN_DATE, inp, str(golden.GOLDEN_SIDECAR_PATH),
              golden.GOLDEN_NOW_UTC, tmp_path)
    assert seen["baselines"] == lake


def test_forwarding_the_baselines_is_a_no_op_in_legacy_mode(monkeypatch):
    """Pinning the no-op claim. In legacy mode `analyze_fixture` never consults
    `league_baselines` (it is read only on the `selection_mode() == "directive"`
    branch), so the same fixture with and without baselines must produce a
    byte-identical analysis in legacy mode — including the absence of the
    `directiveLambda` stamp entirely."""
    from .oracle_indep_run import analyze_fixture
    monkeypatch.setenv("ORACLE_SELECTION_MODE", "legacy")
    ev = _analysable_event()
    without = analyze_fixture(ev, _NOW(), keep_vetoed=True)
    with_lake = analyze_fixture(ev, _NOW(), keep_vetoed=True,
                                league_baselines={"byLeagueId": {"sr:tournament:999": 3.20}})
    assert without == with_lake
    # The directive path is genuinely off, not merely equal by coincidence.
    assert "directiveLambda" not in without["model"]


def test_in_directive_mode_the_baselines_actually_change_the_price(monkeypatch):
    """The other half of the no-op claim: forwarding them must NOT be a no-op in
    directive mode, or fix 1 would be a cosmetic change."""
    from .oracle_indep_run import analyze_fixture
    monkeypatch.setenv("ORACLE_SELECTION_MODE", "directive")
    ev = _analysable_event()
    without = analyze_fixture(ev, _NOW(), keep_vetoed=True)["model"]["directiveLambda"]
    with_lake = analyze_fixture(ev, _NOW(), keep_vetoed=True,
                                league_baselines={"byLeagueId": {"sr:tournament:999": 3.20}}
                                )["model"]["directiveLambda"]
    assert without["muSource"] == "global"
    assert with_lake["muSource"] == "byLeagueId"
    assert with_lake["muTeam"] != without["muTeam"]