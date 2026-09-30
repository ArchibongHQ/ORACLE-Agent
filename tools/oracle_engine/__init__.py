"""ORACLE single Python engine (canonical).

ONE objective: for each fixture, crown the bet market with the most
green-flag/datapoint support — ``crown_fixture`` (family championship on
``weightedSupport``, tiebreaks: shrunk edge, then score).

Merged verbatim from Repo A (``ORACLE/scripts/oracle_indep_*.py``) into Repo B
on 2026-09-30; the only change is sibling imports rewritten to explicit
relative package imports. The legacy ``oracle_goals_*`` family was NOT
merged (retired). The TypeScript pricer (``packages/engine``) is the
deprecated path; this package is canonical.

Entry points:
  crown_fixture(cands)  -> (champion_family, champion_candidates)
  score_candidate(c)    -> float
  weighted_support(sigs)-> float
  classify(score, cap)  -> grade string
"""

from .oracle_indep_run import (  # noqa: F401
    classify,
    crown_fixture,
    score_candidate,
    weighted_support,
)

ENGINE_VERSION = "v4.3-single"
ENGINE_OBJECTIVE = "crown per fixture the market with the most green-flag/datapoint support"
