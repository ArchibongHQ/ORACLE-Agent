"""Shin (1993) de-vig with the 1/booksum term — Python half of the parity pin.

Formula (Strumbelj 2014; R `implied::shin_func`; penaltyblog `_shin_func`):

    p_i(z) = ( sqrt(z^2 + 4(1-z) * q_i^2 / B) - z ) / ( 2(1-z) ),  q_i = 1/o_i, B = sum q

with z solving sum p_i(z) = 1. The shared fixture
`packages/engine/test/fixtures/shin_reference.json` is read by BOTH this file and
`packages/engine/test/shinReference.test.ts`, so the two engines are pinned to
the same numbers. Its `external` cases come from the mberk/shin README (an
independent Rust implementation using the Jullien-Salanie iteration).
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools.oracle_engine.core import (
    SHIN_Z_MAX,
    DevigInputError,
    devig_proportional,
    devig_shin,
    shin_solve,
)

FIXTURE = (
    Path(__file__).resolve().parents[2]
    / "packages" / "engine" / "test" / "fixtures" / "shin_reference.json"
)
REF = json.loads(FIXTURE.read_text(encoding="utf-8"))
CASES = REF["cases"]
TOL = REF["tolerances"]


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_shin_solve_matches_reference(case):
    probs, z = shin_solve(case["odds"])
    assert z == pytest.approx(case["z"], abs=TOL["z"])
    for got, want in zip(probs, case["probs"], strict=True):
        assert got == pytest.approx(want, abs=TOL["prob"])
    assert sum(probs) == pytest.approx(1.0, abs=1e-12)
    assert 0.0 <= z < 1.0


@pytest.mark.parametrize(
    "case", [c for c in CASES if len(c["odds"]) == 3], ids=lambda c: c["name"]
)
def test_devig_shin_is_shin_solve_on_1x2(case):
    assert devig_shin(case["odds"]) == shin_solve(case["odds"])[0]


def _book(true_p, margin):
    """Proportional-margin odds from a true distribution."""
    return [1.0 / (p * (1.0 + margin)) for p in true_p]


def test_booksum_near_one_gives_z_near_zero_and_normalised_implied():
    odds = _book([0.5, 0.3, 0.2], 1e-6)
    probs, z = shin_solve(odds)
    assert z < 1e-5
    for got, want in zip(probs, devig_proportional(odds), strict=True):
        assert got == pytest.approx(want, abs=1e-6)


def test_z_is_monotonic_in_margin_and_longshot_is_shaded():
    true_p = [0.55, 0.27, 0.18]
    zs = []
    for m in (0.01, 0.03, 0.05, 0.08, 0.12):
        odds = _book(true_p, m)
        probs, z = shin_solve(odds)
        zs.append(z)
        # Shin removes more margin from the longshot than proportional does.
        assert probs[2] < devig_proportional(odds)[2]
        assert sum(probs) == pytest.approx(1.0, abs=1e-12)
    assert zs == sorted(zs) and len(set(zs)) == len(zs)
    assert zs[-1] < SHIN_Z_MAX


def test_booksum_term_is_present():
    """Without /B the 1.2/6/12 book solved to z=0.10252, home 0.8244 (the
    pre-fix pin). With /B it is z=0.04469, home 0.7961."""
    probs, z = shin_solve([1.2, 6.0, 12.0])
    assert abs(probs[0] - 0.8244) > 0.02
    assert z == pytest.approx(0.04468815169314835, abs=1e-9)


def test_shin_solve_rejects_vig_free_and_bad_books():
    for book in ([4.0, 4.0, 4.0], [2.0, 2.0], [1.5, 1.0, 3.0], [], [2.0]):
        with pytest.raises(DevigInputError):
            shin_solve(book)
