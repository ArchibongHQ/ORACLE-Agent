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
    "gates.odds_min": (int, float),
    "gates.odds_max": (int, float),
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
    "kickoff.analysis_min_minutes": (int, float),
    "kickoff.booking_min_minutes": (int, float),
    "booking.reprice_min_ratio": (int, float),
    "booking.odds_min": (int, float),
    "booking.max_rounds": int,
    "caps.max_picks": int,
    "caps.max_same_market_per_slip": int,
    "goal_rich.slate_mean_min": (int, float),
    "goal_rich.min_fixtures": int,
    "ah_ladder.min": (int, float),
    "ah_ladder.max": (int, float),
    "corners.line": (int, float),
    "disagreement.engine_mismatch_share": (int, float),
    "dc12.odds_min_exclusive": (int, float),
    "dc12.min_evaluable": int,
    "slips7.kinds": list,
    "slips.bankers.max_legs": int,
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
