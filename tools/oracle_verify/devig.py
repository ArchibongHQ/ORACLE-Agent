"""Margin removal. Python ports of the TS engine's well-tested maths
(rewritten, not imported; tools/oracle_engine is never touched):

  packages/engine/src/core/devig.ts
    impliedProbabilities -> implied_probabilities
    marginOf             -> margin_of
    devigProportional    -> devig_proportional
    devigPower           -> devig_power
    devigShin            -> devig_shin
  packages/engine/src/marketsV3/oracleBetMarketEngine.ts
    shinSolve / shinPiAt -> shin_solve / _shin_pi_at
    devig2 / devig3      -> devig2_additive / devig3_additive (legacy additive, parity only)
    readDcTrio/dcTrioFair/dcTrioMargin -> dc_trio_fair / dc_trio_margin

The METHOD itself (spec §5) only uses the proportional forms below
(`fair_two_way`, `fair_three_way`, `fair_sum2`), with the spec's operation order.
Power and Shin exist for the parity contract (golden parity_cases.json).
"""

from __future__ import annotations

import math


class DevigInputError(ValueError):
    pass


def inv(o: float) -> float:
    return 1 / o


# ---- spec §5 (the method) -------------------------------------------------

def fair_two_way(o_sel, o_partner):
    """§5.1: inv(o_sel) / (inv(o_sel) + inv(o_partner)); None when either is missing."""
    if not o_sel or not o_partner:
        return None
    a = inv(o_sel)
    return a / (a + inv(o_partner))


def fair_three_way(o_sel, priced: list):
    """§5.2: inv(o_sel) / Σ inv(o) over every priced outcome (needs ≥ 3)."""
    if not o_sel:
        return None
    vals = [o for o in priced if o]
    if len(vals) < 3:
        return None
    s = 0.0
    for o in vals:
        s += inv(o)
    return inv(o_sel) / s


def fair_sum2(o_sel, trio: list):
    """§5.3: 2·inv(o_sel) / Σ_{three outcomes} inv(o) (all three required)."""
    if not o_sel or len(trio) != 3 or not all(trio):
        return None
    s = 0.0
    for o in trio:
        s += inv(o)
    return 2 * inv(o_sel) / s


# ---- ports of core/devig.ts ------------------------------------------------

def implied_probabilities(odds) -> list:
    if not isinstance(odds, (list, tuple)) or len(odds) == 0:
        raise DevigInputError("devig: empty book")
    out = []
    for i, o in enumerate(odds):
        if isinstance(o, bool) or not isinstance(o, (int, float)) or not math.isfinite(o) or o <= 1:
            raise DevigInputError(f"devig: odds[{i}] = {o!r} is not a finite price strictly above 1")
        out.append(1 / o)
    return out


def margin_of(odds) -> float:
    return sum(implied_probabilities(odds)) - 1


def devig_proportional(odds) -> list:
    p = implied_probabilities(odds)
    total = sum(p)
    return [v / total for v in p]


_POWER_BISECT_TOL = 1e-10
_POWER_RESIDUAL_TOL = 1e-12
_POWER_K_MAX = 1024


def devig_power(odds) -> list:
    p = implied_probabilities(odds)
    if len(p) == 1:
        return [1.0]
    book = sum(p)
    if abs(book - 1) <= 1e-12:
        return [v / book for v in p]

    def g(k):
        return sum(v ** k for v in p) - 1

    lo, hi = 0.0, 1.0
    while g(hi) > 0:
        lo = hi
        hi *= 2
        if hi > _POWER_K_MAX:
            raise DevigInputError("devig_power: no exponent within k ≤ 1024")
    for _ in range(200):
        mid = (lo + hi) / 2
        f = g(mid)
        if abs(f) < _POWER_RESIDUAL_TOL or hi - lo < _POWER_BISECT_TOL:
            break
        if f > 0:
            lo = mid
        else:
            hi = mid
    k = (lo + hi) / 2
    powered = [v ** k for v in p]
    total = sum(powered)
    return [v / total for v in powered]


SHIN_Z_MAX = 0.35


def _shin_pi_at(z, inv_p, book):
    om = 1 - z
    return [(math.sqrt(z * z + (4 * om * q * q) / book) - z) / (2 * om) for q in inv_p]


def shin_solve(odds, iterations: int = 80):
    """n-way Shin (Shin 1993 with the /B term). Returns (probs, z) or None."""
    if len(odds) < 2 or any(not (o > 1) or not math.isfinite(o) for o in odds):
        return None
    inv_p = [1 / o for o in odds]
    book = sum(inv_p)
    if not (book > 1) or not math.isfinite(book):
        return None
    if not (sum(_shin_pi_at(SHIN_Z_MAX, inv_p, book)) - 1 < 0):
        return None
    lo, hi, mid = 0.0, SHIN_Z_MAX, 0.0
    for _ in range(iterations):
        mid = (lo + hi) / 2
        f = sum(_shin_pi_at(mid, inv_p, book)) - 1
        if abs(f) < 1e-12:
            break
        if f > 0:
            lo = mid
        else:
            hi = mid
    out = _shin_pi_at(mid, inv_p, book)
    total = sum(out)
    if not math.isfinite(total) or total <= 0 or abs(total - 1) > 1e-6:
        return None
    return out, mid


def devig_shin(odds) -> list:
    if len(odds) != 3:
        raise DevigInputError("devig_shin: needs exactly 3 outcomes")
    implied_probabilities(odds)
    solved = shin_solve(list(odds))
    if solved is None:
        raise DevigInputError("devig_shin: no interior Shin root")
    return list(solved[0])


# ---- ports of oracleBetMarketEngine.ts helpers -----------------------------

def devig2_additive(o1, o2):
    if o1 <= 1 or o2 <= 1:
        return None
    p1, p2 = 1 / o1, 1 / o2
    half = (p1 + p2 - 1) / 2
    return [p1 - half, p2 - half]


def devig3_additive(o1, o2, o3):
    if o1 <= 1 or o2 <= 1 or o3 <= 1:
        return None
    p1, p2, p3 = 1 / o1, 1 / o2, 1 / o3
    third = (p1 + p2 + p3 - 1) / 3
    return [p1 - third, p2 - third, p3 - third]


def dc_trio_fair(trio, i: int):
    """2·inv_i/Σinv over a DC trio (no 0.99 clip: the method never clips)."""
    invs = [1 / o if o and o > 1 else 0.0 for o in trio]
    s = sum(invs)
    if not (s > 0):
        return None
    return 2 * invs[i] / s


def dc_trio_margin(trio):
    if len(trio) != 3 or not all(o and o > 1 for o in trio):
        return None
    return sum(1 / o for o in trio) / 2 - 1


# ---- spec §16.5 Shin de-vig (the normative method from 2026-10-11.1) -------

def _shin_at(z: float, pis: list, B: float) -> list:
    """fair_i(z) = (sqrt(z² + 4(1−z)·π_i²/B) − z) / (2(1−z))."""
    om = 1 - z
    return [(math.sqrt(z * z + 4 * om * q * q / B) - z) / (2 * om) for q in pis]


def shin_book(odds, z_tol: float = 1e-12, max_iter: int = 200):
    """§16.5 Shin over a whole book (two-way or n-way, same formula).

    Bisection on z ∈ [0, 1) for Σ fair_i(z) = 1 until the bracket is narrower than
    z_tol (or max_iter halvings). Σ fair_i is √B at z = 0 and tends to Σπ²/B < 1 as
    z → 1, so a root exists whenever the book has an overround (B > 1). A book with
    B ≤ 1 has no Shin root; it falls back to proportional (z = 0). Returns
    (fair list, z) or None when any price is missing or ≤ 0."""
    if not odds or any((o is None) or not (o > 0) for o in odds):
        return None
    pis = [1 / o for o in odds]
    B = 0.0
    for q in pis:
        B += q
    if not (B > 1):
        return [q / B for q in pis], 0.0
    lo, hi = 0.0, 1.0
    for _ in range(max_iter):
        if hi - lo < z_tol:
            break
        mid = (lo + hi) / 2
        s = 0.0
        for v in _shin_at(mid, pis, B):
            s += v
        if s > 1:
            lo = mid
        else:
            hi = mid
    z = (lo + hi) / 2
    return _shin_at(z, pis, B), z


def shin_two_way(o_sel, o_partner, z_tol: float = 1e-12, max_iter: int = 200):
    """§16.5 two-way Shin fair of the selection; None when either price is missing."""
    if not o_sel or not o_partner:
        return None
    r = shin_book([o_sel, o_partner], z_tol, max_iter)
    return None if r is None else r[0][0]
