"""De-vig: remove the bookmaker's margin from one market's prices to get fair chances.

Three methods:
  proportional - scale every implied chance (1/odds) down by the same factor.
  power        - raise every implied chance to one common exponent; long shots lose
                 more of their price than favourites (favourite-longshot bias).
  shin         - Shin's (1992/1993) model: the margin protects the bookmaker against
                 insiders; also shifts chance towards the favourite. Only defined for
                 single-winner markets (k=1); for k=2 it returns None and the caller
                 falls back (devig_market falls back to proportional).

k is how many outcomes win at once: 1 for normal markets, 2 for Double Chance.
"""
import math

from scipy.optimize import brentq

METHODS = ("proportional", "power", "shin")
DEFAULT_METHOD = "proportional"


def _implied(odds, k):
    """Implied chances 1/odds, or None if the market is unusable or has no margin."""
    try:
        q = [1.0 / float(x) for x in odds if float(x) > 1.0 and math.isfinite(float(x))]
    except (TypeError, ValueError):
        return None
    if len(q) < 2 or len(q) != len(odds) or sum(q) <= k:
        return None
    return q


def _proportional(q, k):
    s = sum(q)
    return [x / s * k for x in q]


def _power(q, k):
    f = lambda e: sum(x ** e for x in q) - k  # noqa: E731 - decreasing in e, f(1) > 0
    hi = 2.0
    while f(hi) > 0:
        hi *= 2
        if hi > 1e6:
            return None
    e = brentq(f, 1.0, hi, xtol=1e-14, maxiter=200)
    return [x ** e for x in q]


def _shin_p(q, s, z):
    return [(math.sqrt(z * z + 4 * (1 - z) * x * x / s) - z) / (2 * (1 - z)) for x in q]


def _shin(q, k):
    if k != 1:
        return None
    s = sum(q)
    if len(q) == 2:
        d2 = (q[0] - q[1]) ** 2
        z = (s - 1) * (d2 - s) / (s * (d2 - 1))  # closed form for two outcomes
    else:
        f = lambda z: sum(_shin_p(q, s, z)) - 1  # noqa: E731 - f(0) = sqrt(s) - 1 > 0
        hi = 0.999
        if f(hi) > 0:
            return None
        z = brentq(f, 0.0, hi, xtol=1e-14, maxiter=200)
    if not 0 <= z < 1:
        return None
    return _shin_p(q, s, z)


_FNS = {"proportional": _proportional, "power": _power, "shin": _shin}


def devig(odds, method=DEFAULT_METHOD, k=1):
    """Fair chances for all outcomes of one market (summing to k), or None if unusable."""
    q = _implied(odds, k)
    if q is None or method not in _FNS:
        return None
    try:
        p = _FNS[method](q, k)
    except (ValueError, ZeroDivisionError, OverflowError):
        return None
    if p is None or not all(0 < x < 1 and math.isfinite(x) for x in p):
        return None
    if abs(sum(p) - k) > 1e-6:
        return None
    return p


def devig_market(odds, family, method_by_family=None, k=1):
    """(probs, method_used) using the family's chosen method; proportional on failure."""
    method = (method_by_family or {}).get(family, DEFAULT_METHOD)
    p = devig(odds, method, k)
    if p is not None:
        return p, method
    if method != DEFAULT_METHOD:
        p = devig(odds, DEFAULT_METHOD, k)
        if p is not None:
            return p, DEFAULT_METHOD
    return None, None
