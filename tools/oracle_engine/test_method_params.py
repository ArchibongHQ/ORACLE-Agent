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
# The legacy python engine reads its 12-kind `slips` from method_params_legacy.json.
P["slips"] = json.loads((_REPO / "contract" / "method_params_legacy.json").read_text(encoding="utf-8"))["slips"]


def _get(path: str):
    node = P
    for part in path.split("."):
        assert isinstance(node, dict) and part in node, f"missing key path {path}"
        node = node[part]
    return node


APPROVED = {
    "METHOD_VERSION": "2026-10-19.3",
    # [intel 2026-10-26] The fixture-intelligence block ships INERT and stays that way until
    # the owner flips it. Pinning the values here is the point: `enabled`/`gate`/`rank` are a
    # selection change (docs/PROMOTION_CHECKLIST.md), and `support_min`/`weights` are the
    # provisional, uncalibrated numbers the plan names as provisional — a silent edit of any
    # of them must fail this file, not reach a board.
    # docs/plans/FIXTURE_INTELLIGENCE_ENGINE_PLAN_2026_10_25.md §4.3, §4.5, §7.
    "intel.enabled": False,
    "intel.gate": "off",
    "intel.rank": "off",
    "intel.support_calibrated": False,
    "intel.support_min": 60,
    "intel.switch_delta": 10,
    "intel.min_sources": 10,
    "intel.min_prediction_sources": 6,
    "intel.min_matrix_rows": 15,
    "intel.require_ru_source": True,
    "intel.weights.matrix": 0.4,
    "intel.weights.sources": 0.4,
    "intel.weights.green": 0.2,
    "intel.row_weight.model": 1.0,
    "intel.row_weight.source": 0.7,
    "intel.row_weight.soft": 0.25,
    "intel.max_fixtures": 60,
    "intel.max_panel_calls_per_day": 120,
    "intel.max_confirm_fetches_per_fixture": 3,
    "intel.ttl_minutes.predictions": 360,
    "intel.ttl_minutes.news": 120,
    "intel.ttl_minutes.matrix": 10080,
    "intel.retention_days": 30,
    # §23.15 (2026-10-19.2): Under 3.5 / 4.5 LOW_ENV screen + rank gap cap
    # (8 days of evidence; re-check after >= 150 more settled Under legs).
    "sop.under_env.enabled": True,
    "sop.under_env.fair_min.ou_u35": 0.69,
    "sop.under_env.fair_min.ou_u45": 0.76,
    "sop.under_env.family_total_max.ou_u35": 2.6,
    "sop.under_env.family_total_max.ou_u45": 3.0,
    "gates.under_gap_max": 0.10,
    # §23.14 (2026-10-19.1, PR E WS10): the two-objective selection score and
    # the fixture exposure cap. 2026-10-19.3 (close-out WP-1): hardened
    # auto-flip (14 days, 1,500 rows, held-out bars, hash) and D1/D2/D3.
    "selection.mode": "shadow",
    "selection.auto_flip": True,
    "selection.auto_flip_min_n": 150,
    "selection.auto_flip_min_logloss_gain": 0.0,
    "selection.auto_flip_min_roi": 0.0,
    "selection.auto_flip_bars.min_days": 14,
    "selection.auto_flip_bars.min_rows": 1500,
    "selection.auto_flip_bars.min_logloss_gain": 0.0,
    "selection.auto_flip_bars.min_roi": 0.0,
    "selection.auto_flip_bars.require_held_out": True,
    "selection.auto_flip_bars.require_hash": True,
    "selection.auto_flip_bars.hysteresis.min_logloss_gain": 0.005,
    "selection.auto_flip_bars.hysteresis.min_roi": 0.01,
    "selection.n_k": 4,
    "selection.default_n": 10,
    "selection.anchor_alpha": 0.5,
    "selection.min_support": 0.6,
    "selection.kelly_fraction": 0.25,
    "selection.kelly_cap": 0.05,
    "selection.reliability_min_n": 150,
    "selection.reliability_clip": [0.5, 1.0],
    "slips.max_slips_per_fixture": 3,
    "slips.cap_exempt": ["GOALS_ONLY", "BTTS_GG", "CORNERS_OVER", "XG_BACKED"],
    "slips.fill_priority": ["ELITE_BANKERS", "TOP39", "GOALS_ONLY", "BTTS_GG", "CORNERS_OVER",
                            "XG_BACKED", "HALVES", "DEFENCE", "RESULTS", "SPECIALS",
                            "MORNING_KO", "EVENING_KO"],
    "slips.booked.HALVES": True,
    "slips.booked.DEFENCE": True,
    "slips.booked.RESULTS": True,
    "slips.booked.SPECIALS": True,
    # [2026-10-21 owner ruling] the "xG backed" slip is drawn on the board but is
    # never a booking code (the card keeps exactly four), and it is the sole
    # member of slips.display_only.
    "slips.booked.XG_BACKED": False,
    "slips.display_only.kinds": ["XG_BACKED"],
    "corners.slip.require_non_recent_group": True,
    # §23.13 (2026-10-18.1, PR D WS9-F/WS9-C): the promotion bar and the
    # specials NB pricer thresholds.
    # §23.12 (2026-10-17.1, PR C WS7): SeasonVenue / ShotsProxy families, the
    # direct league baseline, the season SOP evidence rows and the votes-only
    # Context signal thresholds.
    "families.venue_min_played": 3,
    "families.venue_weight": 0.45,
    "families.league_direct_min_matches": 20,
    "families.shots_proxy_weight": 0.5,
    "families.shots_proxy_min_matches": 5,
    "families.context_trend_gap": 4,
    "families.context_streak_gap": 4,
    "families.context_travel_km": 1500,
    "families.context_altitude_m": 1500,
    "families.context_altitude_low_m": 500,
    "families.context_wind_kmh": 40,
    "families.context_possession_gap": 10.0,
    "families.context_press_gap": 2.0,
    "families.context_missing_gap": 2,
    "sop.season_rates": True,
    "sop.season_rates_min_matches": 5,
    # §20 Corners Only slip (2026-10-12.3 + B5 phi-fit widening cce40ae):
    # total/team lines widened to the fitted grid; odds floor lives in
    # corners_slip call sites (no corners.slip.odds_min key in the contract).
    "corners.slip.total_lines": [5.5, 6.5, 7.5, 8.5, 9.5, 10.5, 11.5, 12.5],
    "corners.slip.team_lines": [1.5, 2.5, 3.5, 4.5, 5.5, 6.5],
    "corners.slip.rich_min_total": 10.0,
    "corners.slip.min_samples": 5,
    "corners.slip.season_shrink_min_played": 2,
    "corners.slip.recent10_weight": 0.7,
    "corners.slip.g_min": 0.03,
    # §23 (2026-10-15.1, plan §4 Step 3): seven slips (renamed from slips7),
    # allow-list, profile switch; the old slips block is frozen at
    # reference_profile.slips (twelve = the pre-2026-10-15 CORNERS switch).
    "seven": True,
    "reference_profile.seven": False,
    "slips.kinds": ["ELITE_BANKERS", "TOP39", "BTTS_GG", "GOALS_ONLY", "CORNERS_OVER", "MORNING_KO", "EVENING_KO",
                    "HALVES", "DEFENCE", "RESULTS", "SPECIALS", "XG_BACKED"],
    "slips.max_legs": {"ELITE_BANKERS": 15, "TOP39": 39, "BTTS_GG": 39, "GOALS_ONLY": 39, "CORNERS_OVER": 39,
                       "MORNING_KO": 39, "EVENING_KO": 39, "HALVES": 15, "DEFENCE": 15, "RESULTS": 12,
                       "SPECIALS": 15, "XG_BACKED": 39},
    "slips.goals.exclude_cup": True,
    "allowed_markets.ids": [
        "ou_o15",
        "ou_o2",
        "ou_o25",
        "ou_o3",
        "orh25",
        "ora25",
        "weh_h",
        "weh_a",
        "bhu15_no",
        "dnb_h",
        "dnb_a",
        "x12_h",
        "dc_1x",
        "dc_x2",
        "dc_12",
        "shdc_12",
        "ou_o35",
        "shdc_1x",
        "shdc_x2",
        "tth_o15",
        "tth_o25",
        "tth_o35",
        "tta_o15",
        "tta_o25",
        "tta_o35",
        "tth_o05",
        "tta_o05",
        "btts_yes",
        "fh_o05",
        "ou_o05",
        "ou_u35",
        "ou_u45",
        "ou_1h_o15",
        "ou_1h_u15",
        "ou_2h_o15",
        "ou_2h_u15",
        "tth_1h_o05",
        "tta_1h_o05",
        "bh_o05",
        "bh_o15",
        "bh_u15",
        "wtn_both_h",
        "wtn_both_a",
        "wbh_h",
        "wbh_a",
        "hsh_1h",
        "hsh_2h",
        "hsh_eq",
        "btts_1h",
        "btts_2h",
        "cs_h",
        "cs_a",
        "tth_2h_o15",
        "tta_2h_o15",
        "cs_1h_h",
        "cs_1h_a",
        "hsh_home_1h",
        "hsh_home_2h",
        "hsh_home_eq",
        "hsh_away_1h",
        "hsh_away_2h",
        "hsh_away_eq",
        "wtn_h",
        "wtn_a",
        "btts_no",
        "ou_u15",
        "ou_u25",
        "x12_a",
        "ou_u2",
        "ou_u3",
        "tth_u05",
        "tth_u15",
        "tth_u25",
        "tth_u35",
        "tta_u05",
        "tta_u15",
        "tta_u25",
        "tta_u35",
        "orh25_no",
        "ora25_no",
        "ord25_no",
    ],
    "allowed_markets.prefixes": [
        "ah_h_",
        "ah_a_",
        "cor_t_u",
        "cor_h_u",
        "cor_a_u",
        "cor_hcp",
        "cor_1x2",
        "cor_1h_t_o",
        "cor_1h_t_u",
        "cor_1h_h",
        "cor_1h_a",
        "cor_1h_hcp",
        "cor_1h_1x2",
        "cards_ou_",
        "cards_team_",
        "cards_1h_ou_",
        "cards_1h_team_",
        "offsides_ou_",
        "offsides_team_",
        "fouls_ou_",
        "fouls_team_",
        "shots_ou_",
        "shots_team_",
        "sot_ou_",
        "sot_team_",
        "points_ou_",
        "cards_1x2_",
        "offsides_1x2_",
        "fouls_1x2_",
        "shots_1x2_",
        "sot_1x2_",
    ],
    "allowed_markets.pick_odds_floor_exclusive": {"ou_o15": 1.25, "tth_o05": 1.25, "tta_o05": 1.25},
    "sop.direction_rule": True,
    "reference_profile.slips.twelve": True,
    "reference_profile.odds_min": 1.25,
    "reference_profile.odds_max": 3.2,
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
    # §23.10 (2026-10-15.2, D1): Season/Table votes only from played >= 5; not required.
    "minimums.season_games_min": 5,
    "minimums.season_required": False,
    # §23.10 D2-D4.
    "gates.supported_min_green": 2,
    "benter.ev_gate_picks": True,
    "data_hygiene.recent_max_age_days": 120,
    "data_hygiene.block_entity_mismatch": True,
    "data_hygiene.entity_mismatch_rule": "level_or_no_overlap",
    "benter.ev_gate_source": "auto",
    # §23.11 (2026-10-16.1): the p_vote -> c flip needs owner approval.
    "benter.ev_gate_flip_approved": False,
    # §23.14a (2026-10-18): the flip is automatic (evidence block), with an emergency override.
    "benter.ev_gate_flip_mode": "auto",
    "benter.ev_gate_flip_auto.enabled": True,
    "benter.ev_gate_flip_auto.eval_fraction": 0.3,
    "benter.ev_gate_flip_auto.min_eval_rows": 1000,
    "benter.ev_gate_flip_auto.min_eval_picks": 30,
    "benter.ev_gate_flip_auto.min_logloss_gain": 0.002,
    "benter.ev_gate_flip_auto.min_pass_fraction": 0.35,
    "benter.ev_gate_flip_auto.min_roi_delta": -0.02,
    "benter.ev_gate_flip_auto.hysteresis.logloss_gain": 0.002,
    "benter.ev_gate_flip_auto.hysteresis.pass_fraction": 0.1,
    "benter.ev_gate_flip_auto.hysteresis.roi_delta": 0.03,
    "minimums.recent_records_min": 4,
    "kickoff.analysis_min_minutes": 25,
    "kickoff.booking_min_minutes": 10,
    "booking.max_rounds": 8,
    "caps.max_picks": 39,
    "reference_profile.type_cap": 12,
    "reference_profile.bankers": {"max_legs": 6, "p_min": 0.70, "odds_max": 1.65, "senior_only": True},
    "reference_profile.slips.bankers": {"max_legs": 6, "p_min": 0.70, "odds_max": 1.65, "senior_only": True},
    "goal_rich.slate_mean_min": 2.90,
    "goal_rich.min_fixtures": 2,
    "reference_profile.ah_ladder.min": -2.5,
    "reference_profile.ah_ladder.max": 2.5,
    "reference_profile.corners_line": 7.5,
    "disagreement.engine_mismatch_share": 0.25,
    # §23.13 (2026-10-18.1, PR D WS9-F/WS9-C): the promotion bar and the
    # specials NB pricer thresholds.
    "markets_promotion.min_n": 150,
    "markets_promotion.require_logloss_beats_market": True,
    "markets_promotion.min_roi": 0.0,
    "specials.cards_referee_weight": 0.35,
    "specials.cards_referee_min_matches": 8,
    "specials.min_matches": 5,
    # [2026-10-18 audit] the leaves of the dict-typed keys `specials.phi_default`
    # and `selection.quality` (REQUIRED_PATHS only checks that the dicts exist).
    "specials.phi_default.cards": 1.3,
    "specials.phi_default.fouls": 1.15,
    "specials.phi_default.offsides": 1.25,
    "specials.phi_default.shots": 1.1,
    "specials.phi_default.sot": 1.1,
    "selection.quality.SeasonTable": 1.0,
    "selection.quality.Season": 1.0,
    "selection.quality.SeasonVenue": 1.0,
    "selection.quality.Recent5": 0.8,
    "selection.quality.Recent10": 0.8,
    "selection.quality.xG": 1.0,
    "selection.quality.xG(real)": 1.0,
    "selection.quality.ShotsProxy": 0.6,
    "selection.quality.H2H": 0.5,
    "selection.quality.Table": 0.5,
    "selection.quality.specialsRecent": 0.8,
    "selection.quality.Context": 0.0,
}

#: [2026-10-18 audit] every leaf of the dict-typed `markets` block: id -> (status,
#: slip_eligible). Excluded ids must carry an excluded_reason; the held ids carry a
#: promotion_hold (booking points / cards: SportyBet rule text not read verbatim).
MARKETS_APPROVED = {
    "ou_o15": ("live", ()),
    "ou_o2": ("live", ()),
    "ou_o25": ("live", ()),
    "ou_o3": ("live", ()),
    "ou_u35": ("live", ()),
    "ou_u45": ("live", ()),
    "tth_o05": ("live", ()),
    "tta_o05": ("live", ()),
    "tth_o15": ("live", ()),
    "tta_o15": ("live", ()),
    "orh25": ("live", ()),
    "ora25": ("live", ()),
    "bhu15_no": ("live", ()),
    "btts_yes": ("live", ()),
    "cor_t_o": ("live", ()),
    "cor_h_o": ("live", ()),
    "cor_a_o": ("live", ()),
    "ou_o05": ("live", ("TOP39", "ELITE_BANKERS", "MORNING_KO", "EVENING_KO")),
    "ou_o35": ("live", ("TOP39", "ELITE_BANKERS", "MORNING_KO", "EVENING_KO")),
    "fh_o05": ("live", ("TOP39", "ELITE_BANKERS", "MORNING_KO", "EVENING_KO", "HALVES")),
    "ou_u15": ("live", ("DEFENCE",)),
    "ou_u25": ("live", ("DEFENCE",)),
    "ou_1h_o15": ("live", ("HALVES",)),
    "ou_1h_u15": ("live", ("HALVES",)),
    "ou_2h_o15": ("live", ("HALVES",)),
    "ou_2h_u15": ("live", ("HALVES",)),
    "tth_o25": ("live", ("TOP39", "ELITE_BANKERS", "MORNING_KO", "EVENING_KO")),
    "tta_o25": ("live", ("TOP39", "ELITE_BANKERS", "MORNING_KO", "EVENING_KO")),
    "tth_1h_o05": ("live", ("HALVES",)),
    "tta_1h_o05": ("live", ("HALVES",)),
    "x12_h": ("live", ("RESULTS",)),
    "x12_a": ("live", ("RESULTS",)),
    "dnb_h": ("live", ("RESULTS",)),
    "dnb_a": ("live", ("RESULTS",)),
    "dc_1x": ("live", ("RESULTS",)),
    "dc_x2": ("live", ("RESULTS",)),
    "dc_12": ("live", ("RESULTS",)),
    "weh_h": ("live", ("HALVES",)),
    "weh_a": ("live", ("HALVES",)),
    "bh_o05": ("live", ("HALVES",)),
    "bh_o15": ("live", ("HALVES",)),
    "wtn_both_h": ("live", ("HALVES",)),
    "wtn_both_a": ("live", ("HALVES",)),
    "wbh_h": ("live", ("HALVES",)),
    "wbh_a": ("live", ("HALVES",)),
    "hsh_1h": ("live", ("HALVES",)),
    "hsh_2h": ("live", ("HALVES",)),
    "hsh_eq": ("live", ("HALVES",)),
    "btts_1h": ("live", ("HALVES",)),
    "btts_2h": ("live", ("HALVES",)),
    "cs_h": ("live", ("DEFENCE",)),
    "cs_a": ("live", ("DEFENCE",)),
    "wtn_h": ("live", ("DEFENCE",)),
    "wtn_a": ("live", ("DEFENCE",)),
    "btts_no": ("live", ("DEFENCE",)),
    "bh_u15": ("live", ("HALVES",)),
    "cor_t_u": ("live", ("SPECIALS",)),
    "cor_h_u": ("live", ("SPECIALS",)),
    "cor_a_u": ("live", ("SPECIALS",)),
    "cor_hcp": ("live", ("SPECIALS",)),
    "cor_1x2": ("live", ("SPECIALS",)),
    "cor_1h_t_o": ("live", ("SPECIALS",)),
    "cor_1h_t_u": ("live", ("SPECIALS",)),
    "cor_1h_h": ("live", ("SPECIALS",)),
    "cor_1h_a": ("live", ("SPECIALS",)),
    "cor_1h_hcp": ("live", ("SPECIALS",)),
    "cor_1h_1x2": ("live", ("SPECIALS",)),
    "cards": ("live", ("SPECIALS",)),
    "cards_1h": ("live", ("SPECIALS",)),
    "cards_1x2": ("live", ("SPECIALS",)),
    "points": ("live", ("SPECIALS",)),
    "offsides": ("live", ("SPECIALS",)),
    "fouls": ("live", ("SPECIALS",)),
    "shots": ("live", ("SPECIALS",)),
    "sot": ("live", ("SPECIALS",)),
    "offsides_1x2": ("live", ("SPECIALS",)),
    "fouls_1x2": ("live", ("SPECIALS",)),
    "shots_1x2": ("live", ("SPECIALS",)),
    "sot_1x2": ("live", ("SPECIALS",)),
    "tth_o35": ("live", ("TOP39", "ELITE_BANKERS", "MORNING_KO", "EVENING_KO")),
    "tta_o35": ("live", ("TOP39", "ELITE_BANKERS", "MORNING_KO", "EVENING_KO")),
    "shdc_12": ("live", ("HALVES",)),
    "shdc_1x": ("live", ("HALVES",)),
    "shdc_x2": ("live", ("HALVES",)),
    "ah_h": ("live", ("RESULTS",)),
    "ah_a": ("live", ("RESULTS",)),
    "ou_u2": ("live", ("DEFENCE",)),
    "ou_u3": ("live", ("DEFENCE",)),
    "tth_u": ("live", ("DEFENCE",)),
    "tta_u": ("live", ("DEFENCE",)),
    "orh25_no": ("live", ()),
    "ora25_no": ("live", ()),
    "ord25_no": ("live", ()),
    "x12_d": ("excluded", ()),
    "odd_even": ("excluded", ()),
    "correct_score": ("excluded", ()),
    "exact_goals": ("excluded", ()),
    "multigoals": ("excluded", ()),
    "htft": ("excluded", ()),
    "xth_corner": ("excluded", ()),
    "next_goal": ("excluded", ()),
    "last_goal": ("excluded", ()),
    "ah_pivot": ("excluded", ()),
    "tth_2h": ("live", ("HALVES",)),
    "tta_2h": ("live", ("HALVES",)),
    "cs_1h": ("live", ("DEFENCE",)),
    "wtts": ("excluded", ()),
    "hsh_home": ("live", ("HALVES",)),
    "hsh_away": ("live", ("HALVES",)),
}
#: [2026-11-17] holds lifted by the owner: bookings graded as yellow 1 / red 2, booking points 10 / 25.
MARKETS_HELD: set = set()


def test_json_loads_and_has_doc_and_version():
    assert PARAMS_PATH.is_file()
    assert "docs/method/ORACLE_METHOD.md" in P["_doc"]
    assert isinstance(P["METHOD_VERSION"], str) and P["METHOD_VERSION"]


@pytest.mark.parametrize("path,expected", sorted(APPROVED.items()))
def test_approved_value(path: str, expected):
    assert _get(path) == expected, f"{path} drifted from the approved value"


def test_dict_leaves_are_all_pinned():
    for blk in ("specials.phi_default", "selection.quality", "sop.under_env.fair_min",
                "sop.under_env.family_total_max"):
        assert set(_get(blk)) == {k[len(blk) + 1:] for k in APPROVED if k.startswith(blk + ".")}, blk


def test_markets_block_pinned_leaf_by_leaf():
    mk = {k: v for k, v in _get("markets").items() if not k.startswith("_")}
    assert set(mk) == set(MARKETS_APPROVED), set(mk) ^ set(MARKETS_APPROVED)
    for mid, (status, slips) in MARKETS_APPROVED.items():
        v = mk[mid]
        assert v["status"] == status, mid
        assert tuple(v.get("slip_eligible") or ()) == slips, mid
        allowed = {"status", "slip_eligible", "excluded_reason", "promotion_hold"}
        assert set(v) <= allowed, (mid, set(v) - allowed)
        assert bool(v.get("excluded_reason")) == (status == "excluded"), mid
        assert bool(v.get("promotion_hold")) == (mid in MARKETS_HELD), mid
    allowed_ids = set(_get("allowed_markets.ids"))
    prefixes = tuple(_get("allowed_markets.prefixes") or ())
    corner_prefixes = tuple(_get("allowed_markets.corner_prefixes") or ())

    def _family_allowed(key: str) -> bool:
        if key in allowed_ids or key in corner_prefixes:
            return True
        if any(key.startswith(p) for p in prefixes + corner_prefixes):
            return True
        # A live family key is also allowed when it is the stem of an explicit
        # id or an admitted dynamic prefix (ah_h -> ah_h_, tth_u -> tth_u05).
        return any(i.startswith(key) for i in allowed_ids) or any(p.startswith(key) for p in prefixes)

    assert not any(v["status"] == "live" for k, v in mk.items() if not _family_allowed(k))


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
                   "Pro League", "Eliteserien", "Ligue 2", "Saudi Pro League"}
    # Same-name leagues from other countries must not match.
    assert ("Ligue 2", "sr:tournament:14321") in seen and "sr:tournament:14321" not in tids
    assert ("Pro League", "sr:tournament:915") in seen and "sr:tournament:915" not in tids

    rules = _get("reference_profile.restricted.markets")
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
    "MAX_PICKS": "caps.max_picks",
    "GOAL_RICH_SLATE_MEAN_MIN": "goal_rich.slate_mean_min",
    "GOAL_RICH_MIN_FIXTURES": "goal_rich.min_fixtures",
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


def test_retired_live_mirrors_are_gone():
    """plan §4 Step 3: the live mirrors of deleted keys leave directive.py."""
    for name in ("METHOD_ODDS_MIN", "METHOD_ODDS_MAX", "REPRICE_MIN_RATIO", "BOOKING_ODDS_MIN",
                 "MAX_SAME_MARKET_PER_SLIP", "PIVOT_AH_MIN", "PIVOT_AH_MAX", "CORNERS_LINE"):
        assert not hasattr(D, name), name


def test_directive_exposes_loaded_params():
    assert D.METHOD_PARAMS == P
    assert D.METHOD_VERSION == P["METHOD_VERSION"]


def test_recent10_weight_defaults_to_the_recent_family_weight():
    """§23.12: the Recent10 corner group votes with the Recent5 weight until the learning loop says otherwise."""
    assert D.METHOD_PARAMS["corners"]["slip"]["recent10_weight"] == D.METHOD_PARAMS["families"]["recent_weight"]
