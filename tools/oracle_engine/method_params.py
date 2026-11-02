"""[2026-10-15 contract guard] Validated loader for contract/method_params.json.

WHY THIS MODULE EXISTS
    The 2026-10-15 outage: an uncommitted working-tree edit renamed
    ``slips7`` -> ``slips`` and deleted ~180 keys (``gates.odds_min``,
    ``caps.max_picks``, ``booking.reprice_min_ratio``, ``dc12``, ...).
    ``directive.py`` read every one of those keys BARE at import time, so
    the whole Python engine died with ``KeyError: 'odds_min'`` before
    touching a single fixture: 131 scraped -> 0 analysed, 0 fixtureReports,
    V-HARNESS V2-STATUS FAIL, 3 empty punt prompts + "0 analysed" summary.

    This module is the single choke point: load + validate + fail LOUD with
    the exact missing key path, instead of a bare KeyError three imports
    deep. The worker surfaces ``MethodParamsError`` text in the Telegram
    alert (see engineSlate.ts ENGINE_CAUSE_DETAIL_MAX), so the owner sees
    "contract missing gates.odds_min" instead of "0 analysed".

HOW TO ADD/REMOVE A KEY
    1. Update REQUIRED_PATHS below (dotted path -> expected python type).
    2. Update contract/method_params.json.
    3. Update tools/oracle_engine/test_method_params.py APPROVED + mirrors.
    All three must agree; CI runs the test, production runs this loader.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class MethodParamsError(Exception):
    """contract/method_params.json is missing or has a missing/mistyped key."""


# Dotted path -> expected type(s). Every bare ``_MP["a"]["b"]`` read in
# directive.py (and every ``P["a"]["b"]`` in oracle_verify) must have an
# entry here, so a rename/deletion fails HERE with the path named.
REQUIRED_PATHS: dict[str, type | tuple[type, ...]] = {
    "METHOD_VERSION": str,
    "method_state.path": str,
    "flags.green_margin": (int, float),
    "flags.oppose_margin": (int, float),
    "gates.edge_min": (int, float),
    "gates.veto_abs_gap": (int, float),
    "gates.p_min": (int, float),
    "gates.strong_min_flags": int,
    "gates.strong_max_opposing": int,
    "gates.supported_min_applicable": int,
    "gates.ev_min": (int, float),
    "gates.pick_edge_on": str,
    "calibration.H_grid": list,
    "calibration.rho_grid": list,
    "calibration.S_grid": list,
    "calibration.debias_min_n": int,
    "grid.max_goals": int,
    "families.recent_n": int,
    "families.recent_venue_weight": (int, float),
    "families.season_shrink_k": (int, float),
    "families.recent_shrink_k": (int, float),
    "families.h2h_min_meetings": int,
    "families.h2h_max_years": int,
    "families.fh_share_prior_weight": (int, float),
    "families.fh_share_clamp": list,
    "families.league_mu_shrink_k": (int, float),
    "families.context_rest_gap_days": int,
    "minimums.season_games_min": int,
    "minimums.recent_records_min": int,
    # §23.10 (2026-10-15.2) owner decisions D1-D4.
    "minimums.season_required": bool,
    "gates.supported_min_green": int,
    "benter.ev_gate_picks": bool,
    "data_hygiene.recent_max_age_days": int,
    "data_hygiene.block_entity_mismatch": bool,
    "data_hygiene.entity_mismatch_rule": str,
    "benter.ev_gate_source": str,
    # §23.11 (2026-10-16.1): the p_vote -> c gate flip needs owner approval, and
    # the thin-season corner table shrinks toward the league mean instead of
    # being dropped.
    "benter.ev_gate_flip_approved": bool,
    # §23.14a (2026-10-18): automatic, evidence-based p_vote -> c flip + emergency override.
    "benter.ev_gate_flip_mode": str,
    "benter.ev_gate_flip_auto.enabled": bool,
    "benter.ev_gate_flip_auto.eval_fraction": (int, float),
    "benter.ev_gate_flip_auto.min_eval_rows": int,
    "benter.ev_gate_flip_auto.min_eval_picks": int,
    "benter.ev_gate_flip_auto.min_logloss_gain": (int, float),
    "benter.ev_gate_flip_auto.min_pass_fraction": (int, float),
    "benter.ev_gate_flip_auto.min_roi_delta": (int, float),
    "benter.ev_gate_flip_auto.hysteresis.logloss_gain": (int, float),
    "benter.ev_gate_flip_auto.hysteresis.pass_fraction": (int, float),
    "benter.ev_gate_flip_auto.hysteresis.roi_delta": (int, float),
    "corners.slip.season_shrink_min_played": int,
    # §23.12 (2026-10-17.1): weight of the Recent10 corner group (default = families.recent_weight).
    "corners.slip.recent10_weight": (int, float),
    # D4 (2026-10-19.3): a corner pick needs one season-level group.
    "corners.slip.require_non_recent_group": bool,
    "kickoff.analysis_min_minutes": (int, float),
    "kickoff.booking_min_minutes": (int, float),
    "booking.max_rounds": int,
    "caps.max_picks": int,
    "goal_rich.slate_mean_min": (int, float),
    "goal_rich.min_fixtures": int,
    "disagreement.engine_mismatch_share": (int, float),
    # §23 (2026-10-15.1) live seven-slip method: profile switch, allow-list,
    # the seven slips block (renamed from slips7), SOP switch.
    "seven": bool,
    "allowed_markets.ids": list,
    "allowed_markets.corner_prefixes": list,
    "allowed_markets.total_over_ids": list,
    "allowed_markets.total_under_ids": list,
    "slips.kinds": list,
    "slips.labels": dict,
    "slips.max_legs": dict,
    "slips.elite.p_vote_min": (int, float),
    "sop.direction_rule": bool,
    # Frozen 2026-10-09 reference profile: every retired key the replay still
    # reads lives here (plan §4 Step 3).
    "reference_profile.seven": bool,
    "reference_profile.odds_min": (int, float),
    "reference_profile.odds_max": (int, float),
    "reference_profile.type_cap": int,
    "reference_profile.corners_line": (int, float),
    "reference_profile.ah_ladder.min": (int, float),
    "reference_profile.ah_ladder.max": (int, float),
    "reference_profile.restricted.markets": list,
    "reference_profile.bankers.max_legs": int,
    "reference_profile.slips.bankers.max_legs": int,
    "reference_profile.slips.goals.max_legs": int,
    "reference_profile.slips.goalrich.max_legs": int,
    "reference_profile.slips.long_shots.book_by_default": bool,
    # §23.12 (2026-10-17.1, PR C WS7): the SeasonVenue / ShotsProxy families,
    # the direct league baseline, and the votes-only Context signal thresholds.
    "families.venue_min_played": int,
    "families.venue_weight": (int, float),
    "families.league_direct_min_matches": int,
    "families.shots_proxy_weight": (int, float),
    "families.shots_proxy_min_matches": int,
    "families.context_trend_gap": int,
    "families.context_streak_gap": int,
    "families.context_travel_km": (int, float),
    "families.context_altitude_m": (int, float),
    "families.context_altitude_low_m": (int, float),
    "families.context_wind_kmh": (int, float),
    "families.context_possession_gap": (int, float),
    "families.context_press_gap": (int, float),
    "families.context_missing_gap": int,
    "sop.season_rates": bool,
    "sop.season_rates_min_matches": int,
    # §23.13 (WS9-F/WS9-C): the shadow→live catalogue, the promotion bar, and
    # the specials NB pricer thresholds.
    "markets": dict,
    "markets_promotion.min_n": int,
    "markets_promotion.require_logloss_beats_market": bool,
    "markets_promotion.min_roi": (int, float),
    "specials.phi_default": dict,
    "specials.cards_referee_weight": (int, float),
    "specials.cards_referee_min_matches": int,
    "specials.min_matches": int,
    # §23.14 (2026-10-19.1, PR E WS10): the two-objective selection score and
    # the fixture exposure cap.
    "selection.mode": str,
    "selection.auto_flip": bool,
    "selection.auto_flip_min_n": int,
    "selection.auto_flip_min_logloss_gain": (int, float),
    "selection.auto_flip_min_roi": (int, float),
    # §23.14 close-out WP-1.4 (2026-10-19.3): the hardened auto-flip bars.
    "selection.auto_flip_bars": dict,
    "selection.auto_flip_bars.min_days": int,
    "selection.auto_flip_bars.min_rows": int,
    "selection.auto_flip_bars.min_logloss_gain": (int, float),
    "selection.auto_flip_bars.min_roi": (int, float),
    "selection.auto_flip_bars.require_held_out": bool,
    "selection.auto_flip_bars.require_hash": bool,
    "selection.auto_flip_bars.hysteresis.min_logloss_gain": (int, float),
    "selection.auto_flip_bars.hysteresis.min_roi": (int, float),
    "selection.n_k": (int, float),
    "selection.default_n": (int, float),
    "selection.anchor_alpha": (int, float),
    "selection.min_support": (int, float),
    "selection.kelly_fraction": (int, float),
    "selection.kelly_cap": (int, float),
    "selection.reliability_min_n": int,
    "selection.reliability_clip": list,
    "selection.quality": dict,
    "slips.max_slips_per_fixture": int,
    # §23.14 close-out WP-1 (2026-10-19.3, D1/D2/D3).
    "slips.cap_exempt": list,
    "slips.booked": dict,
    "slips.fill_priority": list,
    # §23.15 (2026-10-19.2): the Under 3.5 / 4.5 low-scoring-environment screen
    # (LOW_ENV) and the Under rank gap cap.
    "sop.under_env.enabled": bool,
    "sop.under_env.fair_min": dict,
    "sop.under_env.family_total_max": dict,
    "gates.under_gap_max": (int, float),
}


def _resolve(params: dict[str, Any], path: str) -> Any:
    node: Any = params
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            raise MethodParamsError(
                f"contract/method_params.json missing required key '{path}' "
                f"(absent part '{part}'). Refusing to run with an incomplete "
                f"method contract rather than crashing mid-board."
            )
        node = node[part]
    return node


def overlay_legacy_slips(params: dict[str, Any], path: str | Path) -> dict[str, Any]:
    """The DEPRECATED python engine keeps its original 12-kind ``slips`` section in
    contract/method_params_legacy.json (the main contract's ``slips`` is the 10-slip
    layout for the TS layer / HFPTS engine). Overlay it when present; otherwise fall
    back to the main contract's ``slips``."""
    legacy = Path(path).with_name("method_params_legacy.json")
    try:
        slips = json.loads(legacy.read_text(encoding="utf-8")).get("slips")
    except (OSError, json.JSONDecodeError):
        return params
    if isinstance(slips, dict):
        params["slips"] = slips
    return params


def load_method_params(path: str | Path) -> dict[str, Any]:
    """Load + validate the method contract. Raises MethodParamsError."""
    p = Path(path)
    try:
        params = json.loads(p.read_text(encoding="utf-8"))
    except OSError as err:
        raise MethodParamsError(f"contract unreadable at {p}: {err}") from err
    except json.JSONDecodeError as err:
        raise MethodParamsError(f"contract invalid JSON at {p}: {err}") from err
    if not isinstance(params, dict):
        raise MethodParamsError(f"contract at {p} is not a JSON object")
    overlay_legacy_slips(params, p)
    problems: list[str] = []
    for dotted, want in REQUIRED_PATHS.items():
        try:
            value = _resolve(params, dotted)
        except MethodParamsError as err:
            problems.append(str(err))
            continue
        if not isinstance(value, want):
            problems.append(
                f"contract key '{dotted}' has type {type(value).__name__}, "
                f"expected {getattr(want, '__name__', want)}"
            )
    if problems:
        raise MethodParamsError(
            f"contract/method_params.json failed validation "
            f"({len(problems)} problem(s)):\n- " + "\n- ".join(problems[:12])
        )
    return params
