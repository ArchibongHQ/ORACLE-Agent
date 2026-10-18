"""[2026-10-18 WS9-C] Negative-binomial count pricers for the specials markets.

Plain English: corners Unders, cards, offsides, fouls, shots and shots on
target are COUNTS (0, 1, 2, ...), not scorelines, so the Dixon-Coles goal grid
cannot price them. Each side gets a Poisson-style rate (lambda) shrunk toward
the league mean, and the count distribution around that rate is
negative-binomial (overdispersed Poisson: variance = phi * mean, phi = the
``specials.phi_default.<stat>`` contract value until ``method_state`` carries
a fitted phi). Written from ``docs/method/ORACLE_METHOD.md`` §23.13 and
``contract/method_params.json`` (``specials``) only; the verifier mirrors this
file op for op (D20).

Cards blend the referee rate at ``specials.cards_referee_weight`` (0.35, the
same weight as the IM cards model) when the referee has >=
``specials.cards_referee_min_matches`` (8) matches; else team-only.
"""
from __future__ import annotations

import math
from typing import Any

from .directive import METHOD_PARAMS
from .directive_model import shrink as dm_shrink

_P = METHOD_PARAMS
_SPEC = _P.get("specials") or {}


def _phi_default(stat: str) -> float:
    """Overdispersion for one stat; contract default, never raises."""
    try:
        return float((_SPEC.get("phi_default") or {}).get(stat, 1.2))
    except (TypeError, ValueError):
        return 1.2


def phi_for(stat: str, method_state: dict | None = None) -> float:
    """Fitted phi from method_state when present, else the contract default."""
    try:
        st = method_state or {}
        blk = st.get("specials_phi") or {}
        entry = blk.get(stat) if isinstance(blk, dict) else None
        if isinstance(entry, dict) and entry.get("phi") is not None and int(entry.get("n") or 0) >= 50:
            return float(entry["phi"])
    except (TypeError, ValueError, AttributeError):
        pass
    return _phi_default(stat)


def nb_pmf(k: int, lam: float, phi: float) -> float:
    """P(X = k) for NB(mean lam, variance phi * lam); phi <= 1 -> Poisson."""
    lam = max(float(lam), 1e-6)
    if k < 0:
        return 0.0
    try:
        phi = float(phi)
    except (TypeError, ValueError):
        phi = 1.0
    if not (phi > 1 + 1e-9):
        return math.exp(-lam + k * math.log(lam) - math.lgamma(k + 1))
    r = lam / (phi - 1)
    q = 1 / phi
    try:
        logq, log1mq = math.log(q), math.log(1 - q)
    except ValueError:
        return math.exp(-lam + k * math.log(lam) - math.lgamma(k + 1))
    return math.exp(math.lgamma(k + r) - math.lgamma(r) - math.lgamma(k + 1)
                    + r * logq + k * log1mq)


def nb_count_probs(lam: float, phi: float, kmax: int = 40) -> list[float]:
    """P(X = 0..kmax) for the NB count distribution (sums to ~1)."""
    return [nb_pmf(k, lam, phi) for k in range(kmax + 1)]


def nb_over(lam: float, line: float, phi: float) -> float:
    """P(count > line) for a half/whole line (ties push outside this fn)."""
    return 1 - sum(nb_pmf(c, lam, phi) for c in range(int(math.floor(line)) + 1))


def count_lambda(for_side: float | None, against_opp: float | None,
                 league_mean: float, n: float) -> float:
    """Per-side rate = shrink(for_side x against_opp / league_mean, n, league_mean).

    for_side = the side's own per-match rate, against_opp = what the opponent
    concedes per match, league_mean = the per-team league rate, n = the sample
    size behind for_side. A missing input falls back to the league mean (the
    shrink arithmetic: no data -> the posterior IS the prior).
    """
    try:
        mu = float(league_mean)
    except (TypeError, ValueError):
        mu = 1.0
    if mu <= 0:
        mu = 1.0
    try:
        raw = float(for_side) * float(against_opp) / mu if for_side is not None and against_opp is not None else None
    except (TypeError, ValueError):
        raw = None
    if raw is None:
        return mu
    return dm_shrink(raw, n, mu)


def cards_lambda(team_for: float | None, opp_against: float | None, league_mean: float,
                 n: float, referee_rate: float | None = None,
                 referee_n: int = 0, half: bool = False) -> float:
    """Cards lambda with the referee blend (WS9-C §23.13).

    ``referee_rate`` is the referee's FULL-MATCH cards total: /2 gives a
    per-team rate, /4 a per-team FIRST-HALF rate (``half=True``), the same
    50% first-half share the league mean uses (count_slip ``_league_mean``)."""
    base = count_lambda(team_for, opp_against, league_mean, n)
    try:
        w = float(_SPEC.get("cards_referee_weight", 0.35))
    except (TypeError, ValueError):
        w = 0.35
    try:
        need = int(_SPEC.get("cards_referee_min_matches", 8))
    except (TypeError, ValueError):
        need = 8
    try:
        rn = int(referee_n or 0)
    except (TypeError, ValueError):
        rn = 0
    if referee_rate is None or rn < need:
        return base
    try:
        rr = float(referee_rate) / (4.0 if half else 2.0)  # match total -> per-team (1H) share
    except (TypeError, ValueError):
        return base
    return (1 - w) * base + w * rr


def price_count_market(kind: str, line: float, side: str, lam_h: float, lam_a: float,
                       phi: float) -> tuple[float, float]:
    """``(p_win, p_push)`` for one count market on its line.

    kind in {"total", "home", "away"}; side in {"over", "under"}. Whole lines
    push on an exact hit (p_push = P(X == line)); half lines never push.
    """
    lam = (lam_h + lam_a) if kind == "total" else (lam_h if kind == "home" else lam_a)
    whole = abs(line - round(line)) < 1e-9
    push = nb_pmf(int(round(line)), lam, phi) if whole else 0.0
    over = nb_over(lam, line, phi)
    if side == "over":
        return over, push
    under = max(0.0, 1 - over - push)
    return under, push


__all__ = ["phi_for", "nb_pmf", "nb_count_probs", "nb_over", "count_lambda",
           "cards_lambda", "price_count_market"]
