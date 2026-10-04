"""Goals-market library for the ORACLE 2026-09-22 slate.

Nothing here is league-specific. Every league/profile value is derived from the
payload itself: team match samples, the de-vigged odds ladder, or the de-vigged
1X2 market.
"""
import math
from collections import Counter, defaultdict

import numpy as np
from scipy.stats import nbinom

MAXN = 26


# ---------------------------------------------------------------- odds utils
def ladder_points(odds):
    """Collect every two-way total line as (total, over_odds, under_odds, is_whole)."""
    pts = {}
    for key, total in (("ou15", 1.5), ("ou25", 2.5), ("ou35", 3.5)):
        d = odds.get(key) or {}
        try:
            o, u = float(d["over"]), float(d["under"])
        except (TypeError, ValueError, KeyError):
            continue
        pts[total] = (total, o, u, False)
    for mk in odds.get("allMarkets") or []:
        if (mk.get("name") or "") != "Over/Under":
            continue
        sp = mk.get("specifier") or ""
        if not sp.startswith("total="):
            continue
        try:
            total = float(sp.split("=", 1)[1])
        except ValueError:
            continue
        oc = {c.get("desc", ""): c.get("odds") for c in (mk.get("outcomes") or [])}
        o = next((v for k, v in oc.items() if k.lower().startswith("over")), None)
        u = next((v for k, v in oc.items() if k.lower().startswith("under")), None)
        try:
            o, u = float(o), float(u)
        except (TypeError, ValueError):
            continue
        pts[total] = (total, o, u, float(total).is_integer())
    return [pts[k] for k in sorted(pts)]


def price_over(total, odds):
    """Best available price for the Over side of a total line."""
    for p in ladder_points(odds):
        if abs(p[0] - total) < 1e-9:
            return p[1]
    return None


def devig_over(total, o, u):
    """Vig-free market probability of the Over side.

    Half lines use proportional de-vig. Whole lines can push, so the two prices
    pin the win:loss ratio by (u-1)/u : (o-1)/o.
    """
    if o is None or u is None or o <= 1.0 or u <= 1.0:
        return None
    if float(total).is_integer():
        wo, wu = (u - 1.0) / u, (o - 1.0) / o
        s = wo + wu
        return wo / s if s > 0 else None
    po, pu = 1.0 / o, 1.0 / u
    return po / (po + pu)


# ------------------------------------------------------------- distribution
def nb_survival(lam, k, maxn=MAXN):
    """P(N >= t) for t = 0..maxn under a negative binomial with mean lam."""
    lam = np.clip(np.asarray(lam, dtype=float), 0.02, 40.0)
    p = k / (k + lam)
    pmf = nbinom.pmf(np.arange(0, maxn + 1)[:, None], k, p[None, :])
    surv = 1.0 - np.cumsum(pmf, axis=0)
    surv = np.vstack([np.ones(surv.shape[1]), surv])[: maxn + 1]
    return np.clip(surv, 0.0, 1.0)


def fit_ladder(points, lam_grid, k_grid):
    """Least-squares fit of (lambda, dispersion k) to the de-vigged ladder."""
    obs = []
    for total, o, u, whole in points:
        pm = devig_over(total, o, u)
        if pm is None or min(o, u) < 1.02:
            continue
        obs.append((total, pm, whole))
    if not obs:
        return None, None, None
    best = (None, None, 1e9)
    for k in k_grid:
        surv = nb_survival(lam_grid, k)
        err = np.zeros(lam_grid.size)
        for total, pm, whole in obs:
            if whole:
                t = int(total)
                win = surv[t + 1]
                loss = 1.0 - surv[t]
                model = win / np.clip(win + loss, 1e-9, None)
            else:
                model = surv[int(math.floor(total)) + 1]
            err += (model - pm) ** 2
        j = int(np.argmin(err))
        if err[j] < best[2]:
            best = (float(lam_grid[j]), float(k), float(err[j]))
    return best


def nb_probs(lam, k):
    """Return P(0-2), P(3), P(4+), P(>=2), P(>=3) for a NB(lam, k)."""
    surv = nb_survival(np.array([lam]), k, maxn=MAXN)[:, 0]
    return {
        "loss": float(1.0 - surv[3]),
        "push": float(surv[3] - surv[4]),
        "win": float(surv[4]),
        "o15": float(surv[2]),
        "o25": float(surv[3]),
    }
