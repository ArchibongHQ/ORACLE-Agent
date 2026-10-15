"""[2026-10-07 WS1] The directive as constants — the ONLY place these numbers may live.

WHY THIS FILE EXISTS
    The 2026-10-07 audit found the engine carrying the same rule in four places
    with four different values (odds floor 1.19/1.25/1.30, edge 3pp/2.5pp,
    EV 2%/-0.5%, DQ proxy penalty 10/7.5). A rule that has to be edited in N
    places is edited in N-1 of them, and the place that is missed is the one
    nobody re-reads. So the directive is written ONCE, here, and every other
    module imports it.

    THIS MODULE IS THE SINGLE SOURCE OF TRUTH FOR EVERY CONSTANT BELOW. No other
    file may hard-code any of these numbers; import them from here. The one
    sanctioned exception is the TS rollback guard in
    ``packages/runtime/src/directiveGuard.ts`` (WS9a), which cannot import Python
    and is pinned to this file by a parity test that reads both sources.

WHAT IS NOT HERE
    No logic, no I/O, no imports beyond the standard library. Every constant is
    a literal so the file can be read top-to-bottom as the directive, in the
    directive's own order, with the owner's inline comments intact. The block
    below is VERBATIM from
    ``docs/plans/ORACLE_DIRECTIVE_ALIGNMENT_PLAN_2026-10-07.md`` §2 — if a
    number here disagrees with the plan, the plan wins and this file is wrong.
    ``test_directive_constants.py`` locks every value.

HOW A CONSTANT GETS CHANGED
    Change the plan first, then here, then re-run the tests. Editing a literal in
    place — at the call site or in this file without the plan — is the failure
    mode this module exists to make impossible to hide.

THE ROLLBACK FLAG
    ``ORACLE_SELECTION_MODE`` (D-decision S4) picks the selection engine without
    a rebuild: ``directive`` (default) runs the new pattern-first board,
    ``legacy`` runs today's board unchanged. Rollback is a service-env change and
    a restart, not a deploy — which is only true because ``legacy`` is a whole
    engine, not a partially-applied set of thresholds.
"""
from __future__ import annotations

import json
import os
from pathlib import Path as _Path

# --------------------------------------------------------------------------- #
# [W1] Method parameters: loaded ONCE from contract/method_params.json, the
# single source read by both independent Python engines (D20e). Repo root is
# located relative to this file (tools/oracle_engine/directive.py -> root).
# [2026-10-15 contract guard] Loaded via method_params.load_method_params so
# a renamed/deleted key fails HERE with the exact dotted path named
# (MethodParamsError), instead of a bare KeyError at the first _MP read that
# kills the whole engine before a single fixture is analysed (131 scraped ->
# 0 analysed outage). Never catch MethodParamsError at import: a broken
# contract must crash loudly, never run on half a method.
# --------------------------------------------------------------------------- #
METHOD_PARAMS_PATH = _Path(__file__).resolve().parents[2] / "contract" / "method_params.json"
from .method_params import load_method_params as _load_method_params

METHOD_PARAMS: dict = _load_method_params(METHOD_PARAMS_PATH)
METHOD_VERSION: str = METHOD_PARAMS["METHOD_VERSION"]

_MP = METHOD_PARAMS

# --- G-gates (directive §7) ---
ODDS_MIN_EXCLUSIVE   = 1.19   # G2: odds  > 1.19
EDGE_MIN             = _MP["gates"]["edge_min"]   # G3 (0.03; from method_params): p_ship - 1/odds >= 0.03   (implied = 1/odds, vig INCLUDED)
EV_MIN_EXCLUSIVE     = 0.02   # G4: EV > 0.02  (push-aware: (1-p_push)*(p_win_cond*odds-1))
MIN_FAMILIES         = _MP["gates"]["strong_min_flags"]   # G5 (3; from method_params): >= 3 independent families vote +1
DQ_MIN               = 0.70   # G6
MIN_FAMILY_MARGIN    = 2      # G7 + §8: c - x >= 2  AND  x < c
# --- §4.7 calibration + D1 agreement check ---
SHRINK_TRIGGER       = 0.15   # superseded in directive mode by method_params (W2)
#                              |p_model - q_fair| > 0.15 -> shrink
SHRINK_FACTOR        = 0.5    # superseded in directive mode by method_params (W2)
#                              p_ship = q_fair + 0.5*(p_model - q_fair)
AGREEMENT_MAX_GAP    = 0.15   # |p_model - p_empirical| > 0.15 -> PATTERN_DISAGREEMENT
EMPIRICAL_MIN_N      = 6      # pooled matches needed before p_empirical exists
# --- §4.1 lambdas ---
LAMBDA_POISSON_W     = 0.6
LAMBDA_XG_W          = 0.4
LAMBDA_ADJ_MIN, LAMBDA_ADJ_MAX = 0.90, 1.10   # total context adjustment clamp per side
SMALL_SAMPLE_K       = 4      # empirical-Bayes shrink of team rates toward league (better-suggestion S1)
VENUE_MIN_MATCHES    = 3
# --- §4.2 / §4.4 ---
DC_RHO_DEFAULT       = -0.05  # replaces RHO=-0.13 default (per-league fit still wins if present)
FH_SHARE_DEFAULT     = 0.42   # replaces 0.45 default; team-data share (clamp 0.36-0.56) still wins
# --- families (§6) ---
FAMILY_SUPPORT_P     = 0.60   # superseded in directive mode by method_params (W2)
#                              family's own estimate of P(claim) >= 0.60 -> +1
FAMILY_CONTRA_P      = 0.40   # superseded in directive mode by method_params (W2); was: <= 0.40 -> -1   (i.e. the opposite is >= 60% likely)
# --- union (attachment §"three conditions") ---
UNION_SIDE_MIN_P     = 0.60
UNION_OVER_MIN_P     = 0.62
# --- Kelly (§12) ---
KELLY_MULTIPLIER     = 0.5    # half Kelly
KELLY_CAP            = 0.05   # 5% of bankroll
# --- D5 data quality ---
DQ_MISSING_CORE      = 0.15   # each: real xG, venue splits, league avg
DQ_PROXY_XG          = 0.075  # proxy xG only
DQ_NO_BASELINE       = 0.10   # either team < DQ_BASELINE_N matches
DQ_BASELINE_N        = 10
DQ_NO_H2H            = 0.10   # < 3 meetings
DQ_INJURED_KEY       = 0.05   # per injured key player w/o replacement info, max 3
DQ_SINGLE_BOOK       = 0.10   # only if no second price (see §5.6)
DQ_SECOND_PRICE_MARGIN = 0.08 # sidecar own-market margin < 8% counts as "second price" proxy
# --- AH pivot (D2) ---
PIVOT_LINES          = (-1.0, -0.5, 0.5, 1.0)   # superseded in directive mode by method_params (W2)
# --- tie tolerances (§8) ---
TIE_P, TIE_EDGE, TIE_ODDS, TIE_DQ = 0.005, 0.002, 0.01, 0.01
# --- [W1] method parameters (contract/method_params.json) — directive-mode method ---
GREEN_MARGIN             = _MP["flags"]["green_margin"]
OPPOSE_MARGIN            = _MP["flags"]["oppose_margin"]
VETO_ABS_GAP             = _MP["gates"]["veto_abs_gap"]
P_MIN                    = _MP["gates"]["p_min"]
STRONG_MIN_FLAGS         = _MP["gates"]["strong_min_flags"]
STRONG_MAX_OPPOSING      = _MP["gates"]["strong_max_opposing"]
SUPPORTED_MIN_APPLICABLE = _MP["gates"]["supported_min_applicable"]
METHOD_ODDS_MIN          = _MP["gates"]["odds_min"]
METHOD_ODDS_MAX          = _MP["gates"]["odds_max"]
H_GRID                   = tuple(_MP["calibration"]["H_grid"])
RHO_GRID                 = tuple(_MP["calibration"]["rho_grid"])
S_GRID                   = tuple(_MP["calibration"]["S_grid"])
DEBIAS_MIN_N             = _MP["calibration"]["debias_min_n"]
GRID_MAX_GOALS           = _MP["grid"]["max_goals"]
RECENT_N                 = _MP["families"]["recent_n"]
RECENT_VENUE_WEIGHT      = _MP["families"]["recent_venue_weight"]
SEASON_SHRINK_K          = _MP["families"]["season_shrink_k"]
RECENT_SHRINK_K          = _MP["families"]["recent_shrink_k"]
H2H_MIN_MEETINGS         = _MP["families"]["h2h_min_meetings"]
H2H_MAX_YEARS            = _MP["families"]["h2h_max_years"]
FH_SHARE_PRIOR_W         = _MP["families"]["fh_share_prior_weight"]
FH_SHARE_CLAMP           = tuple(_MP["families"]["fh_share_clamp"])
LEAGUE_MU_SHRINK_K       = _MP["families"]["league_mu_shrink_k"]
CONTEXT_REST_GAP_DAYS    = _MP["families"]["context_rest_gap_days"]
SEASON_GAMES_MIN         = _MP["minimums"]["season_games_min"]
RECENT_RECORDS_MIN       = _MP["minimums"]["recent_records_min"]
KICKOFF_ANALYSIS_MIN     = _MP["kickoff"]["analysis_min_minutes"]
KICKOFF_BOOKING_MIN      = _MP["kickoff"]["booking_min_minutes"]
REPRICE_MIN_RATIO        = _MP["booking"]["reprice_min_ratio"]
BOOKING_ODDS_MIN         = _MP["booking"]["odds_min"]
MAX_PICKS                = _MP["caps"]["max_picks"]
MAX_SAME_MARKET_PER_SLIP = _MP["caps"]["max_same_market_per_slip"]
GOAL_RICH_SLATE_MEAN_MIN = _MP["goal_rich"]["slate_mean_min"]
GOAL_RICH_MIN_FIXTURES   = _MP["goal_rich"]["min_fixtures"]
PIVOT_AH_MIN             = _MP["ah_ladder"]["min"]
PIVOT_AH_MAX             = _MP["ah_ladder"]["max"]
CORNERS_LINE             = _MP["corners"]["line"]
ENGINE_MISMATCH_SHARE    = _MP["disagreement"]["engine_mismatch_share"]
# --- rollback flag ---
SELECTION_MODE_ENV   = "ORACLE_SELECTION_MODE"   # "directive" (default) | "legacy"

# --------------------------------------------------------------------------- #
# League-prior fallback (WS2a: ``mu_team = league_gpg / 2``)
# --------------------------------------------------------------------------- #

#: Goals per MATCH for a league with no ``lakeBaselines.byName`` entry. The
#: global football prior, and the same figure the legacy engine carries as
#: ``evidence.LEAGUE_MU_TOTAL`` — the directive did not move the league mean, it
#: moved how the mean is USED (see below).
DEFAULT_LEAGUE_GPG = 2.65

#: The per-team, per-match goal rate used to normalise ``attack x defence``.
#:
#: WHY THE /2 IS LOAD-BEARING (not a fudge factor): §4.1 prices
#: ``lambda = own_attack x opponent_defence / mu_team`` and that product is
#: measured in GOALS PER TEAM PER MATCH. ``lakeBaselines`` carries goals per
#: MATCH for the whole fixture, so dividing by 2 is the unit conversion, not a
#: tuning knob. Using the match total here would halve every lambda: a 1.4 g
#: attack against a 1.3 g defence becomes 0.69 goals a game, every over-line
#: loses ~2pp of edge, and the board silently empties — the exact symptom the
#: 10-02 replay already showed. Do not "tune" this factor; if a league mean
#: arrives in per-team units, fix the producer, not this line.
MU_TEAM_FALLBACK = DEFAULT_LEAGUE_GPG / 2

#: The two values ``ORACLE_SELECTION_MODE`` accepts. Anything else is a typo,
#: and a typo must not silently select a different engine (see ``selection_mode``).
SELECTION_MODES = ("directive", "legacy")


def selection_mode(raw: str | None = None) -> tuple[str, str | None]:
    """Resolve ``ORACLE_SELECTION_MODE`` to ``("directive"|"legacy", warning)``.

    ``raw=None`` reads the environment variable. The default — unset, empty or
    whitespace — is ``"directive"`` with no warning: directive mode is what a
    bare service should do, and a missing env var is not an error worth crying
    about on every call.

    AN UNRECOGNISED VALUE FALLS BACK TO ``"directive"``, never to ``"legacy"``,
    and returns a warning. The asymmetry is the whole point: the two failure
    modes are not symmetric. ``directive`` on a typo'd var is a service running
    the code we shipped and a warning in the census. ``legacy`` on a typo'd var
    is a service that has silently reverted to the pre-alignment board, reports
    it as normal, and nobody finds out until the ledger shows it. So the
    unreadable value resolves the same way as an absent one, and says so.

    Case and surrounding whitespace are ignored: the value is hand-typed into a
    service env, and ``"Legacy"`` is not a different engine from ``"legacy"``.

    Returns ``(mode, warning_or_None)``.
    """
    value = raw if raw is not None else os.environ.get(SELECTION_MODE_ENV)
    text = str(value or "").strip().lower()
    if not text:
        return "directive", None
    if text in SELECTION_MODES:
        return text, None
    return "directive", (
        f"{SELECTION_MODE_ENV}={value!r} is not a known selection mode; "
        f"expected one of {SELECTION_MODES}. Falling back to 'directive'."
    )


__all__ = [
    # [W1] method parameters loader
    "METHOD_PARAMS",
    "METHOD_PARAMS_PATH",
    "METHOD_VERSION",
    "GREEN_MARGIN",
    "OPPOSE_MARGIN",
    "VETO_ABS_GAP",
    "P_MIN",
    "STRONG_MIN_FLAGS",
    "STRONG_MAX_OPPOSING",
    "SUPPORTED_MIN_APPLICABLE",
    "METHOD_ODDS_MIN",
    "METHOD_ODDS_MAX",
    "H_GRID",
    "RHO_GRID",
    "S_GRID",
    "DEBIAS_MIN_N",
    "GRID_MAX_GOALS",
    "RECENT_N",
    "RECENT_VENUE_WEIGHT",
    "SEASON_SHRINK_K",
    "RECENT_SHRINK_K",
    "H2H_MIN_MEETINGS",
    "H2H_MAX_YEARS",
    "FH_SHARE_PRIOR_W",
    "FH_SHARE_CLAMP",
    "LEAGUE_MU_SHRINK_K",
    "CONTEXT_REST_GAP_DAYS",
    "SEASON_GAMES_MIN",
    "RECENT_RECORDS_MIN",
    "KICKOFF_ANALYSIS_MIN",
    "KICKOFF_BOOKING_MIN",
    "REPRICE_MIN_RATIO",
    "BOOKING_ODDS_MIN",
    "MAX_PICKS",
    "MAX_SAME_MARKET_PER_SLIP",
    "GOAL_RICH_SLATE_MEAN_MIN",
    "GOAL_RICH_MIN_FIXTURES",
    "PIVOT_AH_MIN",
    "PIVOT_AH_MAX",
    "CORNERS_LINE",
    "ENGINE_MISMATCH_SHARE",
    # G-gates (directive §7)
    "ODDS_MIN_EXCLUSIVE",
    "EDGE_MIN",
    "EV_MIN_EXCLUSIVE",
    "MIN_FAMILIES",
    "DQ_MIN",
    "MIN_FAMILY_MARGIN",
    # §4.7 calibration + D1 agreement check
    "SHRINK_TRIGGER",
    "SHRINK_FACTOR",
    "AGREEMENT_MAX_GAP",
    "EMPIRICAL_MIN_N",
    # §4.1 lambdas
    "LAMBDA_POISSON_W",
    "LAMBDA_XG_W",
    "LAMBDA_ADJ_MIN",
    "LAMBDA_ADJ_MAX",
    "SMALL_SAMPLE_K",
    "VENUE_MIN_MATCHES",
    # §4.2 / §4.4
    "DC_RHO_DEFAULT",
    "FH_SHARE_DEFAULT",
    # families (§6)
    "FAMILY_SUPPORT_P",
    "FAMILY_CONTRA_P",
    # union
    "UNION_SIDE_MIN_P",
    "UNION_OVER_MIN_P",
    # Kelly (§12)
    "KELLY_MULTIPLIER",
    "KELLY_CAP",
    # D5 data quality
    "DQ_MISSING_CORE",
    "DQ_PROXY_XG",
    "DQ_NO_BASELINE",
    "DQ_BASELINE_N",
    "DQ_NO_H2H",
    "DQ_INJURED_KEY",
    "DQ_SINGLE_BOOK",
    "DQ_SECOND_PRICE_MARGIN",
    # AH pivot (D2)
    "PIVOT_LINES",
    # tie tolerances (§8)
    "TIE_P",
    "TIE_EDGE",
    "TIE_ODDS",
    "TIE_DQ",
    # rollback flag
    "SELECTION_MODE_ENV",
    "SELECTION_MODES",
    # league prior
    "DEFAULT_LEAGUE_GPG",
    "MU_TEAM_FALLBACK",
    # functions
    "selection_mode",
]