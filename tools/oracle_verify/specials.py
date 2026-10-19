"""§23.13 (2026-10-18.1, PR D WS9-C): negative-binomial count pricers.

Independent re-derivation from docs/method/ORACLE_METHOD.md §23.13 and
contract/method_params.json (`specials`) only. Never imports
tools/oracle_engine (D20). Mirrors tools/oracle_engine/specials.py op for op.
"""

from __future__ import annotations

import math


def _phi_default(P, stat: str) -> float:
    try:
        return float((((P or {}).get("specials") or {}).get("phi_default") or {}).get(stat, 1.2))
    except (TypeError, ValueError):
        return 1.2


def phi_for(P, stat: str, method_state=None) -> float:
    try:
        blk = (method_state or {}).get("specials_phi") or {}
        entry = blk.get(stat) if isinstance(blk, dict) else None
        if isinstance(entry, dict) and entry.get("phi") is not None and int(entry.get("n") or 0) >= 50:
            return float(entry["phi"])
    except (TypeError, ValueError, AttributeError):
        pass
    return _phi_default(P, stat)


def shrink(x, n, mu, k: int = 4):
    if x is None:
        return mu
    count = max(0.0, float(n or 0.0))
    return (count * float(x) + k * mu) / (count + k)


def nb_pmf(k: int, lam: float, phi: float) -> float:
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


def nb_count_probs(lam: float, phi: float, kmax: int = 40) -> list:
    return [nb_pmf(k, lam, phi) for k in range(kmax + 1)]


def nb_over(lam: float, line: float, phi: float) -> float:
    return 1 - sum(nb_pmf(c, lam, phi) for c in range(int(math.floor(line)) + 1))


def count_lambda(for_side, against_opp, league_mean, n) -> float:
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
    return shrink(raw, n, mu)


def cards_lambda(P, team_for, opp_against, league_mean, n, referee_rate=None, referee_n: int = 0,
                 half: bool = False) -> float:
    """Referee blend; ``half`` = 1H cards (full-match referee rate /4, not /2)."""
    base = count_lambda(team_for, opp_against, league_mean, n)
    try:
        w = float(((P or {}).get("specials") or {}).get("cards_referee_weight", 0.35))
    except (TypeError, ValueError):
        w = 0.35
    try:
        need = int(((P or {}).get("specials") or {}).get("cards_referee_min_matches", 8))
    except (TypeError, ValueError):
        need = 8
    try:
        rn = int(referee_n or 0)
    except (TypeError, ValueError):
        rn = 0
    if referee_rate is None or rn < need:
        return base
    try:
        rr = float(referee_rate) / (4.0 if half else 2.0)
    except (TypeError, ValueError):
        return base
    return (1 - w) * base + w * rr


def price_count_market(kind: str, line: float, side: str, lam_h: float, lam_a: float,
                       phi: float):
    lam = (lam_h + lam_a) if kind == "total" else (lam_h if kind == "home" else lam_a)
    whole = abs(line - round(line)) < 1e-9
    push = nb_pmf(int(round(line)), lam, phi) if whole else 0.0
    over = nb_over(lam, line, phi)
    if side == "over":
        return over, push
    return max(0.0, 1 - over - push), push
