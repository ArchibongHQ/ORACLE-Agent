"""[2026-10-09 W2] Slate calibration and per-market-type de-bias (spec §6).

Plain English: every family uses the same goals model, so they share its
quirks. Before counting agreement we tune three slate-wide dials (home
advantage H, low-score correction rho, goal level S) so the model's average
home-win / draw / over-2.5 chances match the bookmaker's across today's
matches, then remove each bet type's average model-vs-market gap ("offset").
No single fixture is ever anchored to its own price (spec §1.4).

Order, strictness and rounding follow ``myindep.py`` exactly (H outer, rho
middle, S inner, strict ``<`` so the first minimum wins; per-family p rounded
to 3 dp with numpy round-half-even BEFORE the offset is subtracted, while the
combined p is not rounded).
"""
from __future__ import annotations

from collections import defaultdict

import numpy as np

from .directive import METHOD_PARAMS
from .market_scorer import TOT, grid, market_book, p_side

_CAL = METHOD_PARAMS["calibration"]


def target_row(ev: dict) -> tuple[float, float, float] | None:
    """``(mh, md, mo)`` de-vigged market means for one fixture, or None (§6.2)."""
    am = market_book(ev)
    o, u = am.get(("1X2", "")) or {}, am.get(("Over/Under", "total=2.5")) or {}
    if not (all(o.get(k) for k in ("Home", "Draw", "Away")) and u.get("Over 2.5") and u.get("Under 2.5")):
        return None
    inv = [1 / o["Home"], 1 / o["Draw"], 1 / o["Away"]]
    s = sum(inv)
    a, b = 1 / u["Over 2.5"], 1 / u["Under 2.5"]
    return inv[0] / s, inv[1] / s, a / (a + b)


def _comb(fams: dict, P: tuple, fn) -> float:
    num = den = 0
    for v in fams.values():
        g = grid(v["lh"] * P[2] * P[0], v["la"] * P[2] / P[0], P[1])
        num += fn(g) * v["w"]
        den += v["w"]
    return num / den


def calibrate(targets: list[tuple[dict, float, float, float]]) -> dict:
    """Grid search over (H, rho, S). ``targets`` = ``[(families, mh, md, mo)]``
    where ``families`` holds the UNCALIBRATED lambdas of every applicable family
    except Context (Table included, spec §13.3). Returns the calibration dict;
    ``H``/``rho``/``S`` are None when the target set is empty."""
    n = len(targets)
    if not n:
        return dict(H=None, rho=None, S=None, target_n=0, market_means=None, model_means=None, err=None)
    mh = np.mean([x[1] for x in targets])
    md = np.mean([x[2] for x in targets])
    mo = np.mean([x[3] for x in targets])
    best = None
    for H in _CAL["H_grid"]:
        for rho in _CAL["rho_grid"]:
            for S in _CAL["S_grid"]:
                P = (H, rho, S)
                ph = np.mean([_comb(x[0], P, lambda g: p_side(g, "home")) for x in targets])
                pd = np.mean([_comb(x[0], P, lambda g: np.trace(g)) for x in targets])
                po = np.mean([_comb(x[0], P, lambda g: g[TOT > 2.5].sum()) for x in targets])
                err = (ph - mh) ** 2 + (pd - md) ** 2 + (po - mo) ** 2
                if best is None or err < best[0]:
                    best = (err, P, ph, pd, po)
    err, (H, rho, S), ph, pd, po = best
    return dict(H=H, rho=rho, S=S, target_n=n, market_means=[float(mh), float(md), float(mo)],
                model_means=[float(ph), float(pd), float(po)], err=float(err))


def apply_calibration(fams: dict, cal: dict) -> None:
    """In place: ``lh *= S*H``, ``la *= S/H`` (that association, as the reference)."""
    sh, s_over_h = cal["S"] * cal["H"], cal["S"] / cal["H"]
    for v in fams.values():
        v["lh"] *= sh
        v["la"] *= s_over_h


def q3(x) -> float:
    """numpy ``round(x, 3)`` (rint of the double product, half-to-even)."""
    return float(np.round(np.float64(x), 3))


def debias_offsets(cands_in_order: list[dict]) -> dict:
    """``{type_key: {offset, n, selectable}}``; offset None when n < debias_min_n.
    The pool order (fixture order, then canonical candidate order) is the
    summation order of the numpy mean."""
    pool: dict[str, list] = defaultdict(list)
    for c in cands_in_order:
        pool[c["type_key"]].append(c["p_raw"] - c["fair"])
    out = {}
    for k, v in pool.items():
        ok = len(v) >= _CAL["debias_min_n"]
        out[k] = dict(offset=float(np.mean(v)) if ok else None, n=len(v), selectable=ok,
                      raw_mean=float(np.mean(v)))
    return out


def apply_debias(c: dict, off: float | None) -> None:
    """Stamp ``offset``, de-biased ``p``, ``edge`` and per-family p (q3 first)."""
    c["per_q3"] = {k: q3(v) for k, v in c["per_raw"].items()}
    c["offset"] = off
    if off is None:
        c["p"], c["edge"], c["per"] = c["p_raw"], c["p_raw"] - c["fair"], dict(c["per_q3"])
        return
    c["p"] = c["p_raw"] - off
    c["edge"] = c["p"] - c["fair"]
    c["per"] = {k: v - off for k, v in c["per_q3"].items()}
