"""[2026-10-07 WS1] The directive constants lock.

Every value in ``directive.py`` §2 is pinned here against the plan
(``docs/plans/ORACLE_DIRECTIVE_ALIGNMENT_PLAN_2026-10-07.md`` §2). The point is
not the tests — it is that they FAIL LOUDLY when someone edits a constant in
place. A directive number that drifts from the plan is the exact defect this
programme exists to remove, and a test is cheaper than discovering it in a board.
"""
from __future__ import annotations

import pytest

from . import directive as D

# --- G-gates (directive §7) ---------------------------------------------------

def test_g_gates():
    assert D.ODDS_MIN_EXCLUSIVE == 1.19    # G2: odds > 1.19 (EXCLUSIVE)
    assert D.EDGE_MIN == 0.03              # G3: >= 3pp
    assert D.EV_MIN_EXCLUSIVE == 0.02      # G4: EV > 2% (EXCLUSIVE)
    assert D.MIN_FAMILIES == 3
    assert D.DQ_MIN == 0.70
    assert D.MIN_FAMILY_MARGIN == 2


# --- §4.7 calibration + D1 agreement check ------------------------------------

def test_calibration_and_agreement():
    assert D.SHRINK_TRIGGER == 0.15
    assert D.SHRINK_FACTOR == 0.5
    assert D.AGREEMENT_MAX_GAP == 0.15
    assert D.EMPIRICAL_MIN_N == 6


# --- §4.1 lambdas -------------------------------------------------------------

def test_lambdas():
    assert D.LAMBDA_POISSON_W == 0.6
    assert D.LAMBDA_XG_W == 0.4
    assert (D.LAMBDA_ADJ_MIN, D.LAMBDA_ADJ_MAX) == (0.90, 1.10)
    assert D.SMALL_SAMPLE_K == 4
    assert D.VENUE_MIN_MATCHES == 3


# --- §4.2 / §4.4 --------------------------------------------------------------

def test_dixon_coles_and_first_half_defaults():
    assert D.DC_RHO_DEFAULT == -0.05
    assert D.FH_SHARE_DEFAULT == 0.42


# --- families, union, Kelly ---------------------------------------------------

def test_family_thresholds_and_union():
    assert D.FAMILY_SUPPORT_P == 0.60
    assert D.FAMILY_CONTRA_P == 0.40
    assert D.UNION_SIDE_MIN_P == 0.60
    assert D.UNION_OVER_MIN_P == 0.62


def test_kelly():
    assert D.KELLY_MULTIPLIER == 0.5
    assert D.KELLY_CAP == 0.05


# --- D5 data quality ----------------------------------------------------------

def test_data_quality_constants():
    assert D.DQ_MISSING_CORE == 0.15
    assert D.DQ_PROXY_XG == 0.075
    assert D.DQ_NO_BASELINE == 0.10
    assert D.DQ_BASELINE_N == 10
    assert D.DQ_NO_H2H == 0.10
    assert D.DQ_INJURED_KEY == 0.05
    assert D.DQ_SINGLE_BOOK == 0.10
    assert D.DQ_SECOND_PRICE_MARGIN == 0.08


# --- pivot, ties, flag, league prior ------------------------------------------

def test_pivot_lines_and_tie_tolerances():
    assert D.PIVOT_LINES == (-1.0, -0.5, 0.5, 1.0)
    assert (D.TIE_P, D.TIE_EDGE, D.TIE_ODDS, D.TIE_DQ) == (0.005, 0.002, 0.01, 0.01)


def test_selection_mode_env_name():
    assert D.SELECTION_MODE_ENV == "ORACLE_SELECTION_MODE"


def test_default_league_gpg_and_the_halving():
    assert D.DEFAULT_LEAGUE_GPG == 2.65
    # The /2 is a UNIT conversion (match total -> goals per team per match), not
    # a tuning factor: attack x defence is in goals-per-team units.
    assert D.MU_TEAM_FALLBACK == D.DEFAULT_LEAGUE_GPG / 2 == 1.325


# --- the whole §2 block, by name ----------------------------------------------

PLAN_SECTION_2 = {
    "ODDS_MIN_EXCLUSIVE": 1.19,
    "EDGE_MIN": 0.03,
    "EV_MIN_EXCLUSIVE": 0.02,
    "MIN_FAMILIES": 3,
    "DQ_MIN": 0.70,
    "MIN_FAMILY_MARGIN": 2,
    "SHRINK_TRIGGER": 0.15,
    "SHRINK_FACTOR": 0.5,
    "AGREEMENT_MAX_GAP": 0.15,
    "EMPIRICAL_MIN_N": 6,
    "LAMBDA_POISSON_W": 0.6,
    "LAMBDA_XG_W": 0.4,
    "LAMBDA_ADJ_MIN": 0.90,
    "LAMBDA_ADJ_MAX": 1.10,
    "SMALL_SAMPLE_K": 4,
    "VENUE_MIN_MATCHES": 3,
    "DC_RHO_DEFAULT": -0.05,
    "FH_SHARE_DEFAULT": 0.42,
    "FAMILY_SUPPORT_P": 0.60,
    "FAMILY_CONTRA_P": 0.40,
    "UNION_SIDE_MIN_P": 0.60,
    "UNION_OVER_MIN_P": 0.62,
    "KELLY_MULTIPLIER": 0.5,
    "KELLY_CAP": 0.05,
    "DQ_MISSING_CORE": 0.15,
    "DQ_PROXY_XG": 0.075,
    "DQ_NO_BASELINE": 0.10,
    "DQ_BASELINE_N": 10,
    "DQ_NO_H2H": 0.10,
    "DQ_INJURED_KEY": 0.05,
    "DQ_SINGLE_BOOK": 0.10,
    "DQ_SECOND_PRICE_MARGIN": 0.08,
    "PIVOT_LINES": (-1.0, -0.5, 0.5, 1.0),
    "TIE_P": 0.005,
    "TIE_EDGE": 0.002,
    "TIE_ODDS": 0.01,
    "TIE_DQ": 0.01,
    "SELECTION_MODE_ENV": "ORACLE_SELECTION_MODE",
    "DEFAULT_LEAGUE_GPG": 2.65,
    "MU_TEAM_FALLBACK": 1.325,
}


@pytest.mark.parametrize("name,expected", sorted(PLAN_SECTION_2.items()))
def test_plan_section_2_value_is_unchanged(name: str, expected):
    """The lock. Fails loudly if a directive number is edited in place rather
    than in the plan — which is the whole reason this module is the single
    source of truth."""
    assert hasattr(D, name), f"plan §2 constant {name} is missing from directive.py"
    assert getattr(D, name) == expected, f"plan §2 constant {name} was changed"


def test_method_version_is_pinned():
    # The contract version every engine stamps into its output (contract/method_params.json,
    # pinned in tools/oracle_engine/test_method_params.py APPROVED). DC12 C6-C9 landed as
    # additive defaults under 2026-10-13.1 with no bump.
    assert D.METHOD_VERSION == "2026-10-16.1"


def test_all_lists_every_public_name():
    """``__all__`` is the module's contract; a public constant missing from it is
    invisible to ``from directive import *`` and to the WS9a parity test.

    Imported MODULES are excluded (``os`` is imported for the env lookup, and
    ``annotations`` is the ``__future__`` feature flag): neither is part of the
    directive's surface."""
    import types

    public = {n for n in dir(D)
              if not n.startswith("_") and not isinstance(getattr(D, n), types.ModuleType)}
    public.discard("annotations")
    missing = public - set(D.__all__)
    assert not missing, f"public names missing from directive.__all__: {sorted(missing)}"
    # ...and nothing listed that does not exist (a stale entry breaks the import).
    stale = set(D.__all__) - set(dir(D))
    assert not stale, f"names in directive.__all__ that do not exist: {sorted(stale)}"