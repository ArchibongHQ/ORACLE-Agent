"""[intel §7 Phase 1] Tier A: the matrix must be pure, honest about what it lacks, and ≥15 rows.

The number that matters is ``coverageN``: Phase 1's whole acceptance is a histogram of it
over a full slate (plan §7 Phase 1). That number is only meaningful if a missing side is
never filled in, so the "missing" tests below are the load-bearing ones.
"""
from __future__ import annotations

import copy
import json
import os

import pytest

from tools.fixture_intel import matrix as M

EVENT = {
    "eventId": "sr:test:1",
    "stats": {
        "goals": {"home": {"avg_scored": 2.1, "avg_conceded": 0.8},
                  "away": {"avg_scored": 1.3, "avg_conceded": 1.4}},
        "recentGoals": {"home": {"scored_avg": 2.4, "conceded_avg": 0.6},
                        "away": {"scored_avg": 1.0, "conceded_avg": 1.6}},
        "scoringConceding": {
            "home": {"scored_avg": 2.5, "conceded_avg": 0.5, "btts_rate": 0.25,
                     "clean_sheet_rate": 0.5, "failed_to_score_rate": 0.0},
            "away": {"scored_avg": 1.5, "conceded_avg": 1.5, "btts_rate": 0.75,
                     "clean_sheet_rate": 0.25, "failed_to_score_rate": 0.25},
        },
        "overunder": {
            "home": {"over15_pct": 0.75, "over25_pct": 0.5, "over35_pct": 0.25},
            "away": {"over15_pct": 0.5, "over25_pct": 0.5, "over35_pct": 0.25},
        },
        "recentCorners": {"home": 5.2, "away": 4.4},
        "recentCornersAgainst": {"home": 4.0, "away": 5.0},
        "specialsRecent": {
            "home": {"for": {"corners": 5.8}, "against": {"corners": 4.1}},
            "away": {"for": {"corners": 4.6}, "against": {"corners": 5.3}},
        },
        "seasonHalves": {"home": {"goals_p1": 8, "goals_p2": 9, "matches": 8},
                         "away": {"goals_p1": 5, "goals_p2": 6, "matches": 8}},
        "recentMatchDetails": {
            "home": [{"venue": "home", "gf": 2, "ga": 1}, {"venue": "away", "gf": 1, "ga": 1}],
            "away": [{"venue": "away", "gf": 0, "ga": 2}, {"venue": "home", "gf": 1, "ga": 3}],
        },
        "form": {"home": {"w": 4, "d": 1, "l": 0}, "away": {"w": 1, "d": 1, "l": 3}},
        "standings": {"home": {"pos": 2}, "away": {"pos": 11}},
    },
    "xg": {"home": {"xgf": 2.0, "xga": 1.0, "src": "fotmob"},
           "away": {"xgf": 1.2, "xga": 1.9, "src": "fotmob"}},
}


def test_matrix_is_deterministic_and_clock_free():
    a = M.build_matrix(copy.deepcopy(EVENT))
    b = M.build_matrix(copy.deepcopy(EVENT), now="2030-01-01T00:00:00Z")
    assert a == b, "a clock must not change a matrix"


def test_coverage_counts_only_rows_that_have_both_sides():
    m = M.build_matrix(copy.deepcopy(EVENT))
    assert m["coverageN"] == len(m["rows"])
    assert m["coverageN"] >= M.MIN_MATRIX_ROWS, "the plan's floor is 15 comparable rows"
    for r in m["rows"]:
        assert r["home"] is not None and r["away"] is not None


def test_a_missing_side_lands_in_missing_and_is_never_filled():
    ev = copy.deepcopy(EVENT)
    del ev["stats"]["recentCorners"]["away"]
    m = M.build_matrix(ev)
    assert "corners.taken.pg" in m["missing"]
    assert all(r["key"] != "corners.taken.pg" for r in m["rows"])
    assert m["coverageN"] == len(m["rows"])


def test_a_proxy_xg_side_is_not_scored_as_xg():
    """§4.4/§9.1 R7: a socket label does not turn goals data into xG."""
    ev = copy.deepcopy(EVENT)
    ev["xg"]["away"]["src"] = "gismo-proxy"
    m = M.build_matrix(ev)
    keys = {r["key"] for r in m["rows"]}
    assert "xg.for.pg" not in keys and "xg.for.pg" in m["missing"]


def test_soft_context_rows_carry_the_soft_weight():
    m = M.build_matrix(copy.deepcopy(EVENT))
    soft = [r for r in m["rows"] if r["key"] in ("form.ppg", "table.position")]
    assert soft and all(r["weight"] == M.SOFT_WEIGHT for r in soft)


def test_the_venue_split_flag_is_only_claimed_when_a_split_row_exists():
    m = M.build_matrix(copy.deepcopy(EVENT))
    assert m["venueSplit"] is True
    sparse = M.build_matrix({"eventId": "e", "stats": {}})
    assert sparse["venueSplit"] is False and sparse["coverageN"] == 0


SIDECAR = ".tmp/fixtures/sportybet_today.json"


def test_a_real_slate_reaches_the_floor_on_most_fixtures():
    """Measured, not asserted in the abstract: the floor must be reachable on real data."""
    if not os.path.exists(SIDECAR):
        pytest.skip("live sidecar not present (it is not committed)")
    doc = json.load(open(SIDECAR, encoding="utf-8"))
    events = doc.get("events") or doc
    hits = 0
    for ev in events[:100]:
        if M.build_matrix(ev)["coverageN"] >= M.MIN_MATRIX_ROWS:
            hits += 1
    assert hits >= 80, f"only {hits}/100 fixtures reach {M.MIN_MATRIX_ROWS} rows"
