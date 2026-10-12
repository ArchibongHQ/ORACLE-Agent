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

import math
from collections import defaultdict

import numpy as np

from .directive import METHOD_PARAMS
from .market_scorer import TOT, grid, market_book, p_side

_CAL = METHOD_PARAMS["calibration"]
_RECAL = METHOD_PARAMS["recalibration"]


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


_N = TOT.shape[0]
_DIF_IDX = (np.subtract.outer(np.arange(_N), np.arange(_N)) + (_N - 1)).ravel()
_TOT_IDX = TOT.ravel()


def _coherent_means(fams: dict, P: tuple, sh: float) -> tuple[float, float, float]:
    """§16.7: (P(home), P(draw), P(over 2.5)) of the w-weighted family mix where
    each family's full-time grid G is the convolution of its two half grids.

    Exact shortcut: margin and total are additive over halves, so G's margin
    (total) distribution is the 1-D convolution of the halves' margin (total)
    distributions - the same numbers as reading them off the 2-D convolved G,
    at a fraction of the cost inside the 120-triple grid search."""
    ph = pd = po = den = 0
    for v in fams.values():
        lh, la = v["lh"] * P[2] * P[0], v["la"] * P[2] / P[0]
        F, S = grid(lh * sh, la * sh, P[1]), grid(lh * (1 - sh), la * (1 - sh), P[1])
        d = np.convolve(np.bincount(_DIF_IDX, F.ravel(), 2 * _N - 1), np.bincount(_DIF_IDX, S.ravel(), 2 * _N - 1))
        t = np.convolve(np.bincount(_TOT_IDX, F.ravel(), 2 * _N - 1), np.bincount(_TOT_IDX, S.ravel(), 2 * _N - 1))
        zero = 2 * (_N - 1)                       # index of margin 0 in the convolved margin vector
        ph += d[zero + 1:].sum() * v["w"]
        pd += d[zero] * v["w"]
        po += t[3:].sum() * v["w"]
        den += v["w"]
    return ph / den, pd / den, po / den


def calibrate(targets: list[tuple], coherent: bool = False) -> dict:
    """Grid search over (H, rho, S). ``targets`` = ``[(families, mh, md, mo[, sh])]``
    where ``families`` holds the UNCALIBRATED lambdas of every applicable family
    except Context (Table included, spec §13.3). ``coherent`` (§16.7) scores the
    model on the convolved half grids, which needs each target's first-half
    share ``sh`` as the fifth element. Returns the calibration dict;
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
                if coherent:
                    m = [_coherent_means(x[0], P, x[4]) for x in targets]
                    ph, pd, po = (np.mean([r[i] for r in m]) for i in range(3))
                    err = (ph - mh) ** 2 + (pd - md) ** 2 + (po - mo) ** 2
                    if best is None or err < best[0]:
                        best = (err, P, ph, pd, po)
                    continue
                ph = np.mean([_comb(x[0], P, lambda g: p_side(g, "home")) for x in targets])
                pd = np.mean([_comb(x[0], P, lambda g: np.trace(g)) for x in targets])
                po = np.mean([_comb(x[0], P, lambda g: g[TOT > 2.5].sum()) for x in targets])
                err = (ph - mh) ** 2 + (pd - md) ** 2 + (po - mo) ** 2
                if best is None or err < best[0]:
                    best = (err, P, ph, pd, po)
    err, (H, rho, S), ph, pd, po = best
    return dict(H=H, rho=rho, S=S, target_n=n, market_means=[float(mh), float(md), float(mo)],
                model_means=[float(ph), float(pd), float(po)], err=float(err))


# ── §19.4 strength-gap factor kappa (normative) ──────────────────────────────
def widen(lh: float, la: float, kappa: float) -> tuple[float, float]:
    """``T = lh + la``, ``r = ln(lh/la)``, ``lh' = T / (1 + exp(-kappa r))``, ``la' = T - lh'``
    (total goals kept, only the split widens; ``kappa = 1`` is the identity)."""
    if kappa == 1:
        return lh, la
    T = lh + la
    h = T / (1 + math.exp(-kappa * math.log(lh / la)))
    return h, T - h


def apply_kappa(fams: dict, kappa: float) -> None:
    """In place on every family's (uncalibrated, §3) lambdas."""
    for v in fams.values():
        v["lh"], v["la"] = widen(v["lh"], v["la"], kappa)


def _kappa_fams(fams: dict, kappa: float) -> dict:
    return {k: dict(v, lh=widen(v["lh"], v["la"], kappa)[0], la=widen(v["lh"], v["la"], kappa)[1])
            for k, v in fams.items()}


def _home_away(fams: dict, P: tuple, sh: float, coherent: bool) -> tuple[float, float]:
    """(P(home), P(away)) of the w-weighted family mix under calibration ``P = (H, rho, S)``."""
    ph = pa = den = 0
    for v in fams.values():
        lh, la = v["lh"] * P[2] * P[0], v["la"] * P[2] / P[0]
        if coherent:
            F, S = grid(lh * sh, la * sh, P[1]), grid(lh * (1 - sh), la * (1 - sh), P[1])
            d = np.convolve(np.bincount(_DIF_IDX, F.ravel(), 2 * _N - 1), np.bincount(_DIF_IDX, S.ravel(), 2 * _N - 1))
            zero = 2 * (_N - 1)
            h, a = d[zero + 1:].sum(), d[:zero].sum()
        else:
            g = grid(lh, la, P[1])
            h, a = p_side(g, "home"), p_side(g, "away")
        ph += h * v["w"]
        pa += a * v["w"]
        den += v["w"]
    return ph / den, pa / den


def fit_kappa(rows: list[tuple], cal: dict, coherent: bool) -> dict:
    """§19.4 step 2. ``rows = [(families, fair_home, fair_away, sh)]`` over the
    fixtures with a 1X2 book (families UNCALIBRATED, non-display). For each
    kappa in ``calibration.kappa_grid`` (ascending) ``D_model = mean |P(H) -
    P(A)|`` under ``cal``; ``D_mkt = mean |fair_H - fair_A|``; the first kappa
    minimising ``|D_model - D_mkt|`` (strict ``<``) wins. Fewer than
    ``calibration.kappa_min_n`` rows: kappa = 1."""
    n = len(rows)
    if n < _CAL["kappa_min_n"]:
        return dict(kappa=1.0, n=n, D_mkt=None, D_model=None, note=f"fewer than {_CAL['kappa_min_n']} 1X2 books")
    P = (cal["H"], cal["rho"], cal["S"])
    d_mkt = float(np.mean([abs(r[1] - r[2]) for r in rows]))
    best = None
    for kappa in _CAL["kappa_grid"]:
        diffs = []
        for fams, _, _, sh in rows:
            ph, pa = _home_away(_kappa_fams(fams, kappa), P, sh, coherent)
            diffs.append(abs(ph - pa))
        dm = float(np.mean(diffs))
        if best is None or abs(dm - d_mkt) < best[0]:
            best = (abs(dm - d_mkt), kappa, dm)
    return dict(kappa=float(best[1]), n=n, D_mkt=d_mkt, D_model=best[2])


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


# ── §16.4 logit recalibration per market class (normative) ───────────────────
def logit(p: float) -> float:
    lo, hi = _RECAL["p_clip"]
    p = min(hi, max(lo, p))
    return math.log(p / (1 - p))


def recal(p: float, ab: tuple[float, float]) -> float:
    """``p' = sigmoid(a + b * logit(clip(p)))``."""
    a, b = ab
    return 1 / (1 + math.exp(-(a + b * logit(p))))


def _clamp_b(b: float) -> float:
    lo, hi = _RECAL["b_clamp"]
    return min(hi, max(lo, b))


def fit_recalibration(cands_in_order: list[dict], state: dict | None, interim: str = "slate") -> dict:
    """``{class: {a, b, source, n}}`` for every class in ``recalibration.classes``.

    Source ``outcomes`` when ``method_state.recalibration[k]`` has ``n >=
    outcomes_min_n`` (its (a, b), b clamped); else source ``slate``: OLS of
    ``logit(fair)`` on ``logit(p_raw)`` (combined) over the slate's scored,
    non-restricted candidates of class k when there are ``>= slate_min_n`` of
    them (``b`` clamped to ``b_clamp`` and ``a`` refitted as ``mean(y) - b *
    mean(x)`` so the line still passes through the centroid); else the
    identity ``a = 0, b = 1`` (source ``identity``).

    ``interim="identity"`` (§19.1, normative 2026-10-12.2): without an outcomes
    fit every class is the identity (``b = recalibration.interim_b``), source
    ``identity``; ``n`` still counts the class's slate candidates."""
    xs: dict[str, list[float]] = defaultdict(list)
    ys: dict[str, list[float]] = defaultdict(list)
    for c in cands_in_order:
        if c["restricted"]:
            continue
        xs[c["recal_class"]].append(logit(c["p_raw"]))
        ys[c["recal_class"]].append(logit(c["fair"]))
    fitted = ((state or {}).get("recalibration") or {})
    out = {}
    for k in _RECAL["classes"]:
        f = fitted.get(k) or {}
        if (isinstance(f, dict) and f.get("a") is not None and f.get("b") is not None
                and (f.get("n") or 0) >= _RECAL["outcomes_min_n"]):
            out[k] = dict(a=0.0, b=_clamp_b(float(f["b"])), source="outcomes", n=int(f["n"]))
            continue
        x, y = xs.get(k, []), ys.get(k, [])
        n = len(x)
        if interim == "identity":
            out[k] = dict(a=0.0, b=float(_RECAL.get("interim_b", 1.0)), source="identity", n=n)
            continue
        if n < _RECAL["slate_min_n"]:
            out[k] = dict(a=0.0, b=1.0, source="identity", n=n)
            continue
        # Symmetric fit (§16.4): each observation stands with its complement
        # (-x, -y), so the least-squares line passes through the origin (a = 0)
        # and p'(A) + p'(not A) = 1 stays exact.
        sxx = sum(v * v for v in x)
        sxy = sum(u * v for u, v in zip(x, y))
        b = _clamp_b(sxy / sxx if sxx > 0 else 1.0)
        out[k] = dict(a=0.0, b=b, source="slate", n=n)
    return out


def apply_recalibration(c: dict, fit: dict) -> None:
    """Normative replacement for ``apply_debias``: recalibrate the combined p
    and every family p (display-only families too, for the report). No q3
    rounding (that belonged to the §6.5 offsets); ``per_q3`` is kept for the
    record only."""
    ab = (fit["a"], fit["b"])
    c["per_q3"] = {k: q3(v) for k, v in c["per_raw"].items()}
    c["offset"] = None
    c["recal"] = dict(cls=c["recal_class"], a=fit["a"], b=fit["b"])
    c["p"] = recal(c["p_raw"], ab)
    c["edge"] = c["p"] - c["fair"]
    c["per"] = {k: recal(v, ab) for k, v in c["per_raw"].items()}


# ── §17.1 value probability: shrink toward the market (normative) ────────────
def shrink_to_market(p_raw: float, fair: float, w: float) -> float:
    """``p_val``: ``logit p_val = logit fair + w * (logit p_raw - logit fair)``,
    both logits clipped to ``recalibration.p_clip``. ``p_raw`` is the §16.4
    PRE-recalibration combined probability (conditional on no push for push
    markets; ``fair`` is then the matching two-way fair). ``w = 0`` returns the
    (clipped) fair price, ``w = 1`` the (clipped) raw model probability."""
    lf = logit(fair)
    return 1 / (1 + math.exp(-(lf + w * (logit(p_raw) - lf))))
