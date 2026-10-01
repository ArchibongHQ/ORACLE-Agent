"""ORACLE single Python engine (canonical direction).

Objective (Phase 1, stated plainly so it cannot drift again): select the
strongest RISK-ADJUSTED POSITIVE-EV opportunities — the calibration → CLV →
profit chain. Corroborating support ranks and tiebreaks; it never overrides
a failed price-vs-model gate.

Two crown modes (`ORACLE_CROWN_OBJECTIVE`): `support` (legacy: most
weightedSupport wins, edge tiebreak) and `ev` (EV leads, support tiebreak,
hard +EV floor, AH championship, band-discounted + information-gain-scaled
support). Default is `support` until the ev mode proves parity-or-better on
shadow replay + ledger precision (see PROMOTION_CHECKLIST.md).

Entry points:
  crown_fixture(cands)  -> (champion_family, champion_candidates)
  score_candidate(c)    -> float
  weighted_support(sigs)-> float
  effective_support(c)  -> band-discounted, gain-scaled support (ev mode)
  classify(score, cap)  -> grade string
"""

from .oracle_indep_run import (  # noqa: F401
    classify,
    crown_fixture,
    score_candidate,
    weighted_support,
)

ENGINE_VERSION = "v4.3-single"
ENGINE_OBJECTIVE = "select the strongest risk-adjusted positive-EV opportunities (support ranks, never overrides)"
