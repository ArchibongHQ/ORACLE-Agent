"""Scoreline grid and event probabilities (spec §4.1–§4.6).

Ported from packages/engine/src/core/grid.ts (`dixonColesGrid`, `dcTau`,
`modelProbability`) and the AH push maths in oracleBetMarketEngine.ts, rewritten
to the spec's exact formulation: the Poisson pmf is exp(−λ' + k·lnλ' − lnΓ(k+1))
(not the TS recurrence), the grid is (M+1)×(M+1) with M from params, and the
Dixon–Coles factors use the raw λ.
"""

from __future__ import annotations

import math

import numpy as np

EPS = 1e-9

_cache: dict = {}


def _consts(M: int):
    c = _cache.get(M)
    if c is None:
        k = np.arange(M + 1, dtype=float)
        lg = np.array([math.lgamma(i + 1) for i in range(M + 1)])
        I, J = np.meshgrid(np.arange(M + 1), np.arange(M + 1), indexing="ij")
        c = {"k": k, "lg": lg, "I": I, "J": J, "D": I - J, "T": I + J}
        _cache[M] = c
    return c


def pois_vec(lam: float, M: int) -> np.ndarray:
    c = _consts(M)
    lp = max(lam, 1e-6)
    return np.exp(-lp + c["k"] * math.log(lp) - c["lg"])


def dc_grid(lh: float, la: float, rho: float, M: int) -> np.ndarray:
    """§4.1 grid G[i, j], i = home goals, j = away goals, normalised."""
    G = np.outer(pois_vec(lh, M), pois_vec(la, M))
    G[0, 0] *= 1 - lh * la * rho
    G[0, 1] *= 1 + lh * rho
    G[1, 0] *= 1 + la * rho
    G[1, 1] *= 1 - rho
    return G / G.sum()


def dc_grids_batch(lh: np.ndarray, la: np.ndarray, rho: float, M: int) -> np.ndarray:
    """Vectorised §4.1 for the calibration search: shape (N, M+1, M+1)."""
    c = _consts(M)
    lph = np.maximum(lh, 1e-6)[:, None]
    lpa = np.maximum(la, 1e-6)[:, None]
    ph = np.exp(-lph + c["k"][None, :] * np.log(lph) - c["lg"][None, :])
    pa = np.exp(-lpa + c["k"][None, :] * np.log(lpa) - c["lg"][None, :])
    G = ph[:, :, None] * pa[:, None, :]
    G[:, 0, 0] *= 1 - lh * la * rho
    G[:, 0, 1] *= 1 + lh * rho
    G[:, 1, 0] *= 1 + la * rho
    G[:, 1, 1] *= 1 - rho
    return G / G.sum(axis=(1, 2))[:, None, None]


# ---- event probabilities (W, Q) -------------------------------------------

def masks(G):
    return _consts(G.shape[0] - 1)


def Ph(G):
    return float(G[masks(G)["D"] > 0].sum())


def Px(G):
    return float(G[masks(G)["D"] == 0].sum())


def Pa(G):
    return float(G[masks(G)["D"] < 0].sum())


def _is_whole(L: float) -> bool:
    return abs(L - round(L)) < EPS


def _is_quarter(h: float) -> bool:
    return abs(math.fmod(abs(h), 0.5) - 0.25) < EPS


def total_over(G, L):
    T = masks(G)["T"]
    if _is_quarter(L):
        a, b = total_over(G, L - 0.25), total_over(G, L + 0.25)
        return (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
    W = float(G[T > L + EPS].sum())
    Q = float(G[np.abs(T - L) <= EPS].sum()) if _is_whole(L) else 0.0
    return W, Q


def total_under(G, L):
    T = masks(G)["T"]
    if _is_quarter(L):
        a, b = total_under(G, L - 0.25), total_under(G, L + 0.25)
        return (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
    W = float(G[T < L - EPS].sum())
    Q = float(G[np.abs(T - L) <= EPS].sum()) if _is_whole(L) else 0.0
    return W, Q


def team_over(G, team, L):
    X = masks(G)["I"] if team == "home" else masks(G)["J"]
    W = float(G[X > L + EPS].sum())
    Q = float(G[np.abs(X - L) <= EPS].sum()) if _is_whole(L) else 0.0
    return W, Q


def team_under(G, team, L):
    X = masks(G)["I"] if team == "home" else masks(G)["J"]
    W = float(G[X < L - EPS].sum())
    Q = float(G[np.abs(X - L) <= EPS].sum()) if _is_whole(L) else 0.0
    return W, Q


def btts_yes(G):
    m = masks(G)
    return float(G[(m["I"] >= 1) & (m["J"] >= 1)].sum())


def or_over_yes(G, who, N):
    """§4.3 'Home/Away/Draw or Over N – Yes'."""
    m = masks(G)
    D, T = m["D"], m["T"]
    if who == "home":
        return Ph(G) + float(G[(T > N) & (D <= 0)].sum())
    if who == "away":
        return Pa(G) + float(G[(T > N) & (D >= 0)].sum())
    return Px(G) + float(G[(T > N) & (D != 0)].sum())


def le_total(G, n):
    return float(G[masks(G)["T"] <= n].sum())


def ah_event(G, side: str, key: float):
    """§4.4: Home at key k -> margin D + k; Away at key k -> margin −D − k.
    Quarter lines split the stake at h ± 0.25 (h = the side's own handicap)."""
    h = key if side == "home" else -key

    def one(hh):
        D = masks(G)["D"]
        m = (D + hh) if side == "home" else (-D + hh)
        return float(G[m > EPS].sum()), float(G[np.abs(m) <= EPS].sum())

    if _is_quarter(h):
        w1, q1 = one(h - 0.25)
        w2, q2 = one(h + 0.25)
        return (w1 + w2) / 2, (q1 + q2) / 2
    return one(h)


def pois_pmf(c: int, lam: float) -> float:
    lp = max(lam, 1e-6)
    return math.exp(-lp + c * math.log(lp) - math.lgamma(c + 1))


def corners_over(lam: float, line: float) -> float:
    """§4.6: W = 1 − Σ_{c=0}^{⌊line⌋} Pois(c; λc)."""
    s = 0.0
    for c in range(int(math.floor(line)) + 1):
        s += pois_pmf(c, lam)
    return 1 - s


def nb_corners_over(lam: float, line: float, phi: float) -> float:
    """§23.6 (2026-10-15.1) negative-binomial corner Over: mean λ, var = phi·λ.

    phi ≤ 1 (+eps) is Poisson. Else r = λ/(phi−1), q = 1/phi,
    P(X=c) = exp(lgamma(c+r) − lgamma(r) − lgamma(c+1) + r·ln q + c·ln(1−q)),
    P(Over L) = 1 − Σ_{c=0}^{⌊L⌋} P(X=c)."""
    if phi <= 1 + 1e-9:
        return corners_over(lam, line)
    lp = max(lam, 1e-6)
    r = lp / (phi - 1)
    q = 1 / phi
    s = 0.0
    for c in range(int(math.floor(line)) + 1):
        s += math.exp(math.lgamma(c + r) - math.lgamma(r) - math.lgamma(c + 1)
                      + r * math.log(q) + c * math.log(1 - q))
    return 1 - s


# ---- §16.7 coherent half-time / full-time model ------------------------------

def convolve_halves(F: np.ndarray, S: np.ndarray) -> np.ndarray:
    """G(i, j) = Σ_{a,b} F(a, b)·S(i−a, j−b). F and S are (n×n); G is the full
    (2n−1)×(2n−1) support, so no mass is truncated and ΣG = ΣF·ΣS = 1."""
    n = F.shape[0]
    G = np.zeros((2 * n - 1, 2 * n - 1))
    for a in range(n):
        for b in range(n):
            G[a:a + n, b:b + n] += F[a, b] * S
    return G


def _diag_dists(Gs: np.ndarray, M: int):
    """Batch (N, M+1, M+1) -> margin distribution over d = −M..M and total over t = 0..2M."""
    c = _consts(M)
    D, T = c["D"], c["T"]
    pd = np.stack([Gs[:, D == d].sum(axis=1) for d in range(-M, M + 1)], axis=1)
    pt = np.stack([Gs[:, T == t].sum(axis=1) for t in range(0, 2 * M + 1)], axis=1)
    return pd, pt


def coherent_batch_probs(Fs: np.ndarray, Ss: np.ndarray, M: int):
    """For the §6.3 search under §16.7: P(home win), P(draw), P(total > 2.5) of the
    convolved full-time grid, from the half grids' margin / total distributions
    (FT margin = HT margin + 2H margin; FT total likewise)."""
    dF, tF = _diag_dists(Fs, M)
    dS, tS = _diag_dists(Ss, M)
    r = np.arange(-M, M + 1)
    msum = r[:, None] + r[None, :]
    t = np.arange(0, 2 * M + 1)
    tsum = t[:, None] + t[None, :]
    ph = np.einsum("ni,nj,ij->n", dF, dS, (msum > 0).astype(float))
    px = np.einsum("ni,nj,ij->n", dF, dS, (msum == 0).astype(float))
    po = np.einsum("ni,nj,ij->n", tF, tS, (tsum > 2.5).astype(float))
    return ph, px, po
