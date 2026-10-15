"""[W1] contract/method_params.json — the single source of method parameters.

Pins every approved value (decisions D1-D24, 2026-10-09 reference method) and
checks that ``directive.py`` re-exports the same numbers rather than carrying a
second copy.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from . import directive as D

_REPO = Path(__file__).resolve().parents[2]
PARAMS_PATH = _REPO / "contract" / "method_params.json"
P = json.loads(PARAMS_PATH.read_text(encoding="utf-8"))


def _get(path: str):
    node = P
    for part in path.split("."):
        assert isinstance(node, dict) and part in node, f"missing key path {path}"
        node = node[part]
    return node


APPROVED = {
    "METHOD_VERSION": "2026-10-15.1",
    # §20 Corners Only slip (2026-10-12.3 + B5 phi-fit widening cce40ae):
    # total/team lines widened to the fitted grid; odds floor lives in
    # corners_slip call sites (no corners.slip.odds_min key in the contract).
    "corners.slip.total_lines": [5.5, 6.5, 7.5, 8.5, 9.5, 10.5, 11.5, 12.5],
    "corners.slip.team_lines": [1.5, 2.5, 3.5, 4.5, 5.5, 6.5],
    "corners.slip.rich_min_total": 10.0,
    "corners.slip.min_samples": 5,
    "corners.slip.g_min": 0.03,
    "slips.twelve": True,
    "reference_profile.corners_slip": False,
    # §16 amendments (2026-10-11, owner-approved)
    "gates.ev_min": 0.0,
    "evidence_groups.strong_min_groups": 3,
    "evidence_groups.strong_alt_min_groups": 2,
    "evidence_groups.supported_min_applicable": 2,
    "evidence_groups.display_only_families": ["Context"],
    "recalibration.classes": ["R", "G", "H", "C"],
    "recalibration.slate_min_n": 15,
    "recalibration.b_clamp": [0.3, 1.5],
    "recalibration.p_clip": [0.01, 0.99],
    "benter.alpha_default": 0.5,
    "benter.beta_default": 0.5,
    "devig.method": "shin",
    "halves.coherent": True,
    "h2h.skill_min_n": 300,
    "h2h.drop_if_brier_skill_le": 0.0,
    "method_state.path": "contract/method_state.json",
    "flags.green_margin": 0.02,
    "flags.oppose_margin": 0.02,
    "gates.edge_min": 0.03,
    "gates.veto_abs_gap": 0.15,
    "gates.p_min": 0.50,
    "gates.strong_min_flags": 3,
    "gates.strong_max_opposing": 0,
    "gates.supported_min_applicable": 2,
    "calibration.debias_min_n": 15,
    "families.recent_n": 5,
    "families.recent_venue_weight": 2,
    "families.season_shrink_k": 4,
    "families.recent_shrink_k": 3,
    "families.h2h_min_meetings": 3,
    "families.h2h_max_years": 6,
    "families.fh_share_prior_weight": 25,
    "families.fh_share_clamp": [0.40, 0.50],
    "families.league_mu_shrink_k": 4,
    "families.context_rest_gap_days": 2,
    "grid.max_goals": 10,
    "minimums.season_games_min": 1,
    "minimums.recent_records_min": 4,
    "kickoff.analysis_min_minutes": 25,
    "kickoff.booking_min_minutes": 10,
    "booking.reprice_min_ratio": 0.96,
    "booking.odds_min": 1.25,
    "caps.max_picks": 39,
    "caps.max_same_market_per_slip": 12,
    "slips.bankers": {"max_legs": 6, "p_min": 0.70, "odds_max": 1.65, "senior_only": True},
    "goal_rich.slate_mean_min": 2.90,
    "goal_rich.min_fixtures": 2,
    "ah_ladder.min": -2.5,
    "ah_ladder.max": 2.5,
    "corners.line": 7.5,
    "disagreement.engine_mismatch_share": 0.25,
    # §18.5 DC12 draw-risk screen C1-C9 (2026-10-13.1 adds C6-C9; additive defaults, no version bump past 2026-10-13.1)
    "dc12.odds_min_exclusive": 1.01,
    "dc12.g_min": 0.0,
    "dc12.draw_odds_min": 3.6,
    "dc12.total_lambda_min": 2.5,
    "dc12.fair_over25_min": 0.5,
    "dc12.h2h_last_n": 5,
    "dc12.h2h_min_meetings": 3,
    "dc12.h2h_draws_max": 1,
    "dc12.recent_draws_max": 2,
    "dc12.favourite_fair_min": 0.5,
    "dc12.recent_goals_min": 2.5,
    "dc12.combined_draws_max": 2,
    "dc12.draw_fair_max": 0.28,
    "dc12.fav_fair_max": 0.62,
    "dc12.min_evaluable": 3,
    "dc12.uncapped": True,
}


def test_json_loads_and_has_doc_and_version():
    assert PARAMS_PATH.is_file()
    assert "docs/method/ORACLE_METHOD.md" in P["_doc"]
    assert isinstance(P["METHOD_VERSION"], str) and P["METHOD_VERSION"]


@pytest.mark.parametrize("path,expected", sorted(APPROVED.items()))
def test_approved_value(path: str, expected):
    assert _get(path) == expected, f"{path} drifted from the approved value"


def test_goal_rich_and_restricted_structure():
    leagues = _get("goal_rich.leagues")
    assert leagues and all(e["country"] and e["league"] for e in leagues)
    pairs = {(e["country"], e["league"]) for e in leagues}
    assert len(pairs) == len(leagues), "duplicate goal-rich (country, league)"
    for must in [("Netherlands", "Eerste Divisie"), ("France", "Ligue 2"), ("Germany", "Bundesliga")]:
        assert must in pairs
    tids = [e["tournament_id"] for e in leagues]
    assert all(t.startswith("sr:tournament:") for t in tids)
    assert len(set(tids)) == len(tids), "duplicate goal-rich tournament_id"


def test_goal_rich_ids_resolve_on_20261009_sidecar():
    """Goal-rich is keyed by Sportradar leagueId, never by name (names collide across countries)."""
    import gzip
    import json
    sc = _REPO / "docs/evidence/directive/2026-10-09/sportybet_sidecar_2026-10-09.json.gz"
    raw = json.load(gzip.open(sc))
    events = raw["events"] if isinstance(raw, dict) else raw
    seen = {(e["league"], e["leagueId"]) for e in events}
    tids = {e["tournament_id"] for e in _get("goal_rich.leagues")}
    hit = {lg for lg, lid in seen if lid in tids}
    assert hit == {"Bundesliga", "2. Bundesliga", "Eredivisie", "Eerste Divisie", "Challenge League",
                   "Pro League", "Eliteserien", "Ligue 2"}
    # Same-name leagues from other countries must not match.
    assert ("Ligue 2", "sr:tournament:14321") in seen and "sr:tournament:14321" not in tids
    assert ("Pro League", "sr:tournament:915") in seen and "sr:tournament:915" not in tids

    rules = _get("restricted.markets")
    assert rules
    for r in rules:
        re.compile(r["category_pattern"], re.I)
        re.compile(r["side_pattern"], re.I)

    def restricted(cat: str, side: str) -> bool:
        return any(re.search(r["category_pattern"], cat, re.I) and re.search(r["side_pattern"], side, re.I)
                   for r in rules)

    assert restricted("Over/Under", "Under 2.5")
    assert restricted("Over/Under", "Under 3")
    assert restricted("Over/Under", "Under 3.0")
    # wave-1 fix: the narrow Under rule frees Under 3.5 (only lines through 3.0 pivot)
    assert not restricted("Over/Under", "Under 3.5")
    assert not restricted("Over/Under", "Under 4.5")
    assert restricted("Both Teams To Score", "No")
    assert restricted("Home or Over 2.5", "No")
    assert restricted("Away Team Or Over", "No")
    assert not restricted("Over/Under", "Over 2.5")
    assert not restricted("Both Teams To Score", "Yes")
    assert not restricted("Both Halves Under 1.5", "No")  # script ships this one (needs a goal-rich half)
    assert not restricted("Home or Over 2.5", "Yes")
    assert not restricted("Draw No Bet", "Home")


def test_non_senior_pattern_compiles_and_matches():
    pat = re.compile(_get("senior.non_senior_league_pattern"), re.I)
    for name in ("USL Super League, Women", "U21 Pro League", "Reserve League", "Youth Cup"):
        assert pat.search(name), name
    for name in ("Bundesliga", "Eerste Divisie", "Chinese Super League"):
        assert not pat.search(name), name


def test_grids_sorted_nonempty_and_contain_calibration_point():
    for key in ("H_grid", "rho_grid", "S_grid"):
        g = _get(f"calibration.{key}")
        assert g, key
        assert g == sorted(g) or g == sorted(g, reverse=True), f"{key} not monotone"
        assert len(set(g)) == len(g), f"{key} has duplicates"
    # 2026-10-09 calibration point.
    assert 1.04 in _get("calibration.H_grid")
    assert -0.10 in _get("calibration.rho_grid")
    assert 1.05 in _get("calibration.S_grid")


def test_fh_clamp_ordered_and_prior_inside():
    lo, hi = _get("families.fh_share_clamp")
    assert lo < hi
    assert lo <= _get("families.fh_share_prior") <= hi


def test_grid_size_consistent():
    assert _get("grid.n_cells") == _get("grid.max_goals") + 1


# --- directive.py mirrors the JSON ------------------------------------------

DIRECTIVE_MIRRORS = {
    "METHOD_VERSION": "METHOD_VERSION",
    "GREEN_MARGIN": "flags.green_margin",
    "OPPOSE_MARGIN": "flags.oppose_margin",
    "EDGE_MIN": "gates.edge_min",
    "VETO_ABS_GAP": "gates.veto_abs_gap",
    "P_MIN": "gates.p_min",
    "STRONG_MIN_FLAGS": "gates.strong_min_flags",
    "MIN_FAMILIES": "gates.strong_min_flags",
    "STRONG_MAX_OPPOSING": "gates.strong_max_opposing",
    "SUPPORTED_MIN_APPLICABLE": "gates.supported_min_applicable",
    "METHOD_ODDS_MIN": "gates.odds_min",
    "METHOD_ODDS_MAX": "gates.odds_max",
    "DEBIAS_MIN_N": "calibration.debias_min_n",
    "GRID_MAX_GOALS": "grid.max_goals",
    "RECENT_N": "families.recent_n",
    "RECENT_VENUE_WEIGHT": "families.recent_venue_weight",
    "SEASON_SHRINK_K": "families.season_shrink_k",
    "RECENT_SHRINK_K": "families.recent_shrink_k",
    "H2H_MIN_MEETINGS": "families.h2h_min_meetings",
    "H2H_MAX_YEARS": "families.h2h_max_years",
    "FH_SHARE_PRIOR_W": "families.fh_share_prior_weight",
    "LEAGUE_MU_SHRINK_K": "families.league_mu_shrink_k",
    "CONTEXT_REST_GAP_DAYS": "families.context_rest_gap_days",
    "SEASON_GAMES_MIN": "minimums.season_games_min",
    "RECENT_RECORDS_MIN": "minimums.recent_records_min",
    "KICKOFF_ANALYSIS_MIN": "kickoff.analysis_min_minutes",
    "KICKOFF_BOOKING_MIN": "kickoff.booking_min_minutes",
    "REPRICE_MIN_RATIO": "booking.reprice_min_ratio",
    "BOOKING_ODDS_MIN": "booking.odds_min",
    "MAX_PICKS": "caps.max_picks",
    "MAX_SAME_MARKET_PER_SLIP": "caps.max_same_market_per_slip",
    "GOAL_RICH_SLATE_MEAN_MIN": "goal_rich.slate_mean_min",
    "GOAL_RICH_MIN_FIXTURES": "goal_rich.min_fixtures",
    "PIVOT_AH_MIN": "ah_ladder.min",
    "PIVOT_AH_MAX": "ah_ladder.max",
    "CORNERS_LINE": "corners.line",
    "ENGINE_MISMATCH_SHARE": "disagreement.engine_mismatch_share",
}


@pytest.mark.parametrize("name,path", sorted(DIRECTIVE_MIRRORS.items()))
def test_directive_constant_equals_json(name: str, path: str):
    assert getattr(D, name) == _get(path)


def test_directive_tuple_constants_equal_json():
    assert list(D.H_GRID) == _get("calibration.H_grid")
    assert list(D.RHO_GRID) == _get("calibration.rho_grid")
    assert list(D.S_GRID) == _get("calibration.S_grid")
    assert list(D.FH_SHARE_CLAMP) == _get("families.fh_share_clamp")


def test_directive_exposes_loaded_params():
    assert D.METHOD_PARAMS == P
    assert D.METHOD_VERSION == P["METHOD_VERSION"]
