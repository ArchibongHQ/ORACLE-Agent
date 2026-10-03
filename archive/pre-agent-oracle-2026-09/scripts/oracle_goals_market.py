"""Market blocks that were not used in the first pass.

team-total 0.5 prices give the market's own expectation for each side scoring;
BTTS prices give the market's own both-teams-score probability. Both are direct
cross-checks on the model's lambda split and total.
"""
import math

from scipy.optimize import brentq


def devig_two_way(o, u):
    if not o or not u:
        return None
    try:
        o, u = float(o), float(u)
    except (TypeError, ValueError):
        return None
    if min(o, u) <= 1.0:
        return None
    po, pu = 1.0 / o, 1.0 / u
    return po / (po + pu)


def p_ge1(lam, k):
    """P(N >= 1) under a negative binomial with mean lam and dispersion k."""
    return 1.0 - (k / (k + lam)) ** k


def lam_from_p_ge1(p, k):
    """Invert p_ge1: solve for the mean that reproduces the market probability."""
    if p is None or k is None or p <= 0.0 or p >= 1.0:
        return None
    f = lambda lam: p_ge1(lam, k) - p
    lo, hi = 1e-4, 12.0
    if f(lo) > 0 or f(hi) < 0:
        return None
    return brentq(f, lo, hi)


def team_total_split(odds, k):
    """Market-implied (lam_home, lam_away) from the 0.5 team-total lines."""
    ph = devig_two_way((odds.get("tt_home_05") or {}).get("over"),
                       (odds.get("tt_home_05") or {}).get("under"))
    pa = devig_two_way((odds.get("tt_away_05") or {}).get("over"),
                       (odds.get("tt_away_05") or {}).get("under"))
    lh = lam_from_p_ge1(ph, k)
    la = lam_from_p_ge1(pa, k)
    if lh is None or la is None:
        return None, None, None, None
    tot = lh + la
    return lh, la, tot, {"p_home": ph, "p_away": pa}


def btts_market(odds):
    d = odds.get("btts") or {}
    return devig_two_way(d.get("yes"), d.get("no"))


def model_btts(lh, la, k):
    return p_ge1(lh, k) * p_ge1(la, k)


def corner_expectation(stats):
    """Expected total corners from both teams' own and conceded corner rates."""
    rc, rca = stats.get("recentCorners") or {}, stats.get("recentCornersAgainst") or {}
    vals = []
    for side in ("home", "away"):
        a, b = rc.get(side), rca.get(side)
        if isinstance(a, (int, float)) and isinstance(b, (int, float)):
            vals.append((a + b) / 2.0)
    if len(vals) < 2:
        return None
    return sum(vals)


def commentary_signals(fx):
    """Pull the streak and scoring facts the payload's commentary feed carries."""
    lines = fx["stats"].get("commentary") or []
    hits = []
    for t in lines:
        t = (t or "").lower()
        if any(k in t for k in ("streak", "haven't lost", "have not lost", "winning streak",
                                "scored in", "conceded in", "goals", "lost in")):
            hits.append(t.strip())
    return hits
