"""[2026-10-11 probe] tools/scrape_match_results.py must import and build its consensus object.

The [B1 2026-08-27] edit put two defaulted half-time fields BEFORE the required `actual_result` on the
`ConsensusResult` dataclass. Python rejects that at class-definition time (`TypeError: non-default
argument 'actual_result' follows default argument`), so the module could not even be imported and the
whole results fallback (resolveFixtures.ts shells out to it; CLAUDE.md section 6 "data is never a
blocker") was dead. No network: only the pure consensus function is exercised.
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
for p in (str(HERE), str(HERE.parent)):
    if p not in sys.path:
        sys.path.insert(0, p)

import scrape_match_results as smr  # noqa: E402  (the import itself is the regression)


def _ok(src, h, a, hth=None, hta=None):
    return smr.ScoreResult(source=src, status="success", home_goals=h, away_goals=a,
                           home_goals_ht=hth, away_goals_ht=hta)


def test_consensus_result_carries_half_time_when_any_source_has_it():
    res = smr.compute_result_consensus(
        "Alpha", "Beta", "League", "2026-10-11",
        [_ok("espn", 2, 1, 1, 0), _ok("sofascore", 2, 1), _ok("google", 0, 0)],
    )
    assert res is not None
    assert (res.home_goals, res.away_goals, res.actual_result) == (2, 1, "home")
    assert (res.home_goals_ht, res.away_goals_ht) == (1, 0)
    assert res.agreeing_sources == 2 and res.total_sources == 3
    assert res.to_dict()["home_goals_ht"] == 1


def test_consensus_result_without_half_time_and_without_agreement():
    res = smr.compute_result_consensus("A", "B", "L", "2026-10-11", [_ok("espn", 1, 1), _ok("sofascore", 1, 1)])
    assert res is not None and res.actual_result == "draw"
    assert res.home_goals_ht is None and res.away_goals_ht is None
    assert smr.compute_result_consensus("A", "B", "L", "2026-10-11", [_ok("espn", 1, 0), _ok("sofascore", 2, 0)]) is None
