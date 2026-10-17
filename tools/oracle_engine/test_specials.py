"""§23.13 (2026-10-18.1, PR D WS9-C): the specials NB pricers.

Engine/verifier parity (D20): every case runs the engine fn and the verifier
mirror on the same inputs and asserts equality, plus hand-computed values.
"""
from __future__ import annotations

import math

import pytest

from tools.oracle_engine import specials as SP
from tools.oracle_verify import specials as VS


def _phi_nb_pmf(k, lam, phi):
    # Independent NB reference: r = lam/(phi-1), p = 1/phi,
    # P(X=k) = C(k+r-1, k) p^r (1-p)^k.
    r, p = lam / (phi - 1), 1 / phi
    return math.exp(math.lgamma(k + r) - math.lgamma(r) - math.lgamma(k + 1)
                    + r * math.log(p) + k * math.log(1 - p))


def test_nb_pmf_matches_reference_and_mirror():
    for lam, phi in ((3.35, 1.3), (9.65, 1.2), (1.75, 1.25)):
        for k in range(0, 12):
            assert SP.nb_pmf(k, lam, phi) == pytest.approx(_phi_nb_pmf(k, lam, phi), abs=1e-12)
            assert VS.nb_pmf(k, lam, phi) == pytest.approx(SP.nb_pmf(k, lam, phi), abs=1e-12)


def test_nb_falls_back_to_poisson_at_phi_one():
    lam = 3.35
    for k in (0, 1, 3, 7):
        pois = math.exp(-lam + k * math.log(lam) - math.lgamma(k + 1))
        assert SP.nb_pmf(k, lam, 1.0) == pytest.approx(pois, abs=1e-12)
        assert VS.nb_pmf(k, lam, 1.0) == pytest.approx(pois, abs=1e-12)


def test_nb_over_under_push_split_and_mirror():
    lam_h, lam_a, phi = 1.75, 1.60, 1.3
    lam = lam_h + lam_a
    over, push = SP.price_count_market("total", 3.5, "over", lam_h, lam_a, phi)
    under, push2 = SP.price_count_market("total", 3.5, "under", lam_h, lam_a, phi)
    assert push == push2 == 0.0  # half line never pushes
    assert over + under == pytest.approx(1.0, abs=1e-12)
    assert over == pytest.approx(1 - sum(SP.nb_pmf(c, lam, phi) for c in range(4)), abs=1e-12)
    vo, vp = VS.price_count_market("total", 3.5, "over", lam_h, lam_a, phi)
    assert (vo, vp) == pytest.approx((over, push))
    # whole line: over + under + push == 1
    over3, push3 = SP.price_count_market("total", 3.0, "over", lam_h, lam_a, phi)
    under3, _ = SP.price_count_market("total", 3.0, "under", lam_h, lam_a, phi)
    assert over3 + under3 + push3 == pytest.approx(1.0, abs=1e-12)
    assert push3 == pytest.approx(SP.nb_pmf(3, lam, phi), abs=1e-12)


def test_count_lambda_shrink_and_mirror():
    # raw = 2.0 * 1.5 / 1.325 = 2.264...; shrink (10*raw + 4*1.325)/14
    got = SP.count_lambda(2.0, 1.5, 1.325, 10)
    assert got == pytest.approx((10 * (2.0 * 1.5 / 1.325) + 4 * 1.325) / 14, abs=1e-12)
    assert VS.count_lambda(2.0, 1.5, 1.325, 10) == pytest.approx(got, abs=1e-12)
    # missing input -> the league mean (posterior IS the prior)
    assert SP.count_lambda(None, 1.5, 1.325, 10) == pytest.approx(1.325)
    assert VS.count_lambda(2.0, None, 1.325, 10) == pytest.approx(1.325)


def test_cards_lambda_referee_blend_and_gate():
    base = SP.count_lambda(2.0, 2.0, 3.4, 10)
    # referee with >= 8 matches blends at 0.35 on the per-team share
    got = SP.cards_lambda(2.0, 2.0, 3.4, 10, referee_rate=4.0, referee_n=10)
    assert got == pytest.approx(0.65 * base + 0.35 * 2.0, abs=1e-12)
    # under the match bar -> team-only
    assert SP.cards_lambda(2.0, 2.0, 3.4, 10, referee_rate=4.0, referee_n=7) == pytest.approx(base)
    assert VS.cards_lambda(None, 2.0, 2.0, 3.4, 10, referee_rate=4.0, referee_n=10) == pytest.approx(got, abs=1e-12)


def test_phi_defaults_from_contract():
    from tools.oracle_engine.directive import METHOD_PARAMS as P
    assert SP.phi_for("cards", None) == pytest.approx(1.3)
    assert SP.phi_for("fouls", None) == pytest.approx(1.15)
    assert VS.phi_for(P, "sot", None) == pytest.approx(1.1)
    assert VS.phi_for(P, "shots", None) == pytest.approx(1.1)
