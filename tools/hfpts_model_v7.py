"""v7 probability model (plan §5): price anchor, fitted goals/count models, capped input corrections, reliability table.

Phase 4 calls two things (contract, do not rename):
  load_model(path)                -> the nightly model dict (or None: every leg then runs on priors and defaults)
  annotate_legs(event, legs, model) -> legs, mutated in place, never raises. Per modellable leg it adds fair_chance,
                                     fair_source ("sharp"|"grid"), edge, uncertainty, evidence_weight, evidence_n,
                                     evidence_lines, reliability, input_moves, inputs_capped, selection_k, n_searched.
                                     A leg that cannot be modelled gets none of fair_chance/edge/uncertainty and a
                                     model_skip_reason instead.

Blocks (each pure and testable on its own):
  0. family_of / group_of     ONE adapter for market families (Phase 2 registry_family first, else family_of_mid) and
                              for the market groups the input weights are fitted per (results, totals, btts, corners...)
  1. choose_devig_methods     margin removal per family by log-loss on whole graded markets (§5.1); consumed in the
                              fixture score-grid fit (hfpts_market_model.fit_fixture devig_method_of) and count grids
  2. fit_dc / dc_cross_check  Dixon-Coles per league (penaltyblog fitted model, scipy cross-check incl. rho and the
                              low-score cells); fit_rho_league (rho from graded scores at market-fitted lambdas);
                              fit_half_share per league; count models (team rate x opponent allowed / league rate,
                              negative binomial); fit_count_lines (one count distribution fitted to all O/U lines)
  3. adjust / fit_weights     price chance + capped input corrections (each prior-only input <= +/-1.5 pts, total
                              <= +/-6 pts, §5.3 / D4); ridge logistic with the price as fixed offset, shrunk toward
                              PRIOR_WEIGHTS; nested_weights / input_lifts / kill_switch use prior-day weights only
  4. build_reliability / reliability_cut   "legs like this won X of N"; the cut is the cell's measured shortfall
                              against its mean CLAIMED chance, applied only when beyond 2 standard errors (§5.5)
     fit_se_table             fitted uncertainty per fair source x family x price band (between-day spread)
  5. fit_selection_scaling    winner's-curse correction growing with candidates searched (§5.6)
  6. leg_fields               assembles the Phase 4 fields from the pieces above
  7. signals_for_leg / annotate_legs   live path
  8. build_day / walk / main  nightly fit and walk-forward replay: `python -m tools.hfpts_model_v7 fit ...`
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
import os
import re
import sys
import tempfile
from collections import Counter, defaultdict
from datetime import date, timedelta

import numpy as np
from scipy.optimize import minimize, minimize_scalar
from scipy.special import betainc, gammaln, pdtr

try:
    from tools import hfpts_devig as dv
    from tools.hfpts_families import family_of_mid
except ImportError:                      # run as a script
    import hfpts_devig as dv
    from hfpts_families import family_of_mid

EPS = 1e-6
UNFITTED_CAP = 0.015       # max |win-chance change| from one input with no fitting history (1.5 points)
TOTAL_CAP = 0.06           # max |win-chance change| from all inputs together (6 points)
INPUTS = ("elo", "xg", "form", "streak", "position", "shots", "possession", "injuries", "referee", "weather", "h2h",
          "model")
#: D4 priors: live from day one, each clamped to +/-1.5 pts until the nightly fit has >= MIN_FIT_ROWS legs carrying it.
#: Units: log-odds per signal unit. injuries = one usual starter (or the key player) missing on the other side;
#: referee = +100% card rate vs the league; weather = one bad-weather flag (rain >= 2 mm, wind >= 30 km/h, >= 30 C)
#: oriented to the selection (fewer goals / corners). Literature is thin (arXiv 2312.04338), hence small and capped.
PRIOR_WEIGHTS = {"injuries": 0.06, "referee": 0.3, "weather": 0.08}
MIN_FIT_ROWS = 30


def _logit(p):
    p = np.clip(np.asarray(p, float), EPS, 1 - EPS)
    return np.log(p / (1 - p))


def _expit(z):
    return 1.0 / (1.0 + np.exp(-np.asarray(z, float)))


def _logloss(p, y):
    p = np.clip(np.asarray(p, float), EPS, 1 - EPS)
    y = np.asarray(y, float)
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))


def _fl(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


# ------------------------------------------------------------------ 0. family / group adapter

GROUPS = ("results", "totals", "btts", "corners", "cards", "stats", "other")
_GROUP_OF_FAMILY = {
    "result": "results", "handicap": "results", "1x2": "results", "double_chance": "results",
    "goals_totals": "totals", "goal_count": "totals", "totals": "totals", "team_totals": "totals",
    "half_totals": "totals", "halves": "totals",
    "btts": "btts", "btts_halves": "btts", "clean_sheet": "btts",
    "corners": "corners", "team_corners": "corners", "half_corners": "corners",
    "cards": "cards", "booking_points": "cards",
    "shots": "stats", "shots_on_target": "stats", "fouls": "stats", "offsides": "stats",
}
_GROUP_OF_MID = {m: "results" for m in ("1", "10", "11", "12", "13", "14", "16", "60", "63", "64", "65", "66", "83",
                                        "85", "87", "88", "60200", "60100", "60210", "60110")}
_GROUP_OF_MID.update({m: "totals" for m in ("18", "19", "20", "68", "69", "70", "90", "91", "92", "58", "59", "60180")})
_GROUP_OF_MID.update({m: "btts" for m in ("29", "31", "32", "60000")})
_GROUP_OF_MID.update({m: "corners" for m in ("165", "166", "177", "900300", "900301", "900302", "900303")})
_GROUP_OF_MID.update({m: "cards" for m in ("900304", "900305", "900306", "900307", "900312")})
_GROUP_OF_MID.update({m: "stats" for m in ("900393", "900394", "900396", "900546", "900547", "900552", "900553",
                                           "900568", "900569")})


def _mid_of(leg):
    m = leg.get("mid")
    if m is None:
        m = str(leg.get("key") or "").split("|")[0]
    return str(m)


def family_of(leg):
    """THE family adapter: Phase 2's leg['registry_family'] when present, else hfpts_families.family_of_mid."""
    rf = leg.get("registry_family")
    return str(rf) if rf else family_of_mid(_mid_of(leg))


def group_of(leg):
    """Market group the input weights are fitted per."""
    g = _GROUP_OF_FAMILY.get(family_of(leg))
    return g or _GROUP_OF_MID.get(_mid_of(leg), "other")


# ------------------------------------------------------------------ 1. margin removal

def choose_devig_methods(rows, min_n=300, min_gain=0.0005):
    """Pick the margin-removal method per family by multi-outcome log-loss.

    rows: (family, odds_list, winner_index, k); only k == 1 markets are scored (Double Chance has two winners).
    A method replaces proportional only when it beats it by >= min_gain nats per market on >= min_n markets.
    Returns ({family: method}, table) where table[family][method] = (n, mean log-loss)."""
    acc = defaultdict(lambda: defaultdict(lambda: [0, 0.0]))
    for fam, scores in devig_scores(rows):
        for m, ll in scores.items():
            cell = acc[fam][m]
            cell[0] += 1
            cell[1] += ll
    return choose_from_scores(acc, min_n, min_gain)


def devig_scores(rows):
    """[(family, {method: -log p(winner)})] for whole single-winner markets (stored per day by the nightly fit so the
    choice never re-de-vigs old markets)."""
    out = []
    for fam, odds, win, k in rows:
        if k != 1 or not isinstance(win, (int, np.integer)):
            continue
        sc = {}
        for m in dv.METHODS:
            p = dv.devig(list(odds), m, 1)
            if p is not None:
                sc[m] = -math.log(max(p[int(win)], EPS))
        out.append((fam, sc))
    return out


def choose_from_scores(acc, min_n=300, min_gain=0.0005):
    """acc: {family: {method: [n, total log-loss]}} -> ({family: method}, {family: {method: (n, mean)}})."""
    chosen, table = {}, {}
    for fam, by in acc.items():
        table[fam] = {m: (n, t / n) for m, (n, t) in by.items() if n}
        base = table[fam].get("proportional")
        best, best_ll = "proportional", base[1] if base else math.inf
        for m, (n, ll) in table[fam].items():
            if m == "proportional" or n < min_n or base is None or base[0] < min_n:
                continue
            if ll < best_ll - min_gain:
                best, best_ll = m, ll
        chosen[fam] = best
    return chosen, table


def method_for(methods, leg_or_sel):
    return (methods or {}).get(family_of(leg_or_sel), "proportional")


# ------------------------------------------------------------------ 2. goals and count models

def _tau(x, y, lh, la, rho):
    if x == 0 and y == 0:
        return 1 - lh * la * rho
    if x == 0 and y == 1:
        return 1 + lh * rho
    if x == 1 and y == 0:
        return 1 + la * rho
    if x == 1 and y == 1:
        return 1 - rho
    return 1.0


def _fit_dc_pb(matches, as_of_ordinal, xi=0.0019, min_matches=60, return_model=False):
    """Same contract as _fit_dc_scipy, fitted with penaltyblog's DixonColesGoalModel (fitted model only: its
    create_dixon_coles_grid helper is NOT used, see docs/evidence/PENALTYBLOG_EVALUATION_2026-10-04.md)."""
    import penaltyblog as pb
    ms = [m for m in matches if m[4] < as_of_ordinal]
    if len(ms) < min_matches:
        return (None, None) if return_model else None
    w = np.exp(-xi * (as_of_ordinal - np.array([m[4] for m in ms], float)))
    mod = pb.models.DixonColesGoalModel([m[2] for m in ms], [m[3] for m in ms], [m[0] for m in ms],
                                        [m[1] for m in ms], weights=w)
    mod.fit()
    pr = {k: float(v) for k, v in mod.params.items()}
    teams = sorted({m[0] for m in ms} | {m[1] for m in ms})
    fit = {"teams": teams, "attack": {t: pr[f"attack_{t}"] for t in teams},
           "defence": {t: pr[f"defence_{t}"] for t in teams}, "home_adv": pr["home_advantage"], "rho": pr["rho"],
           "base": 0.0, "n": len(ms), "source": "penaltyblog"}
    return (fit, mod) if return_model else fit


def fit_dc(matches, as_of_ordinal, xi=0.0019, min_matches=60, engine="auto"):
    """Dixon-Coles fit for ONE league: penaltyblog when installed (engine="auto"), else the scipy implementation.

    matches: (home, away, home_goals, away_goals, day_ordinal); only days < as_of_ordinal are used.
    xi: time-decay per day (0.0019 -> a match's weight halves every ~365 days).
    Returns {teams, attack, defence, home_adv, rho, base, n, source} or None when fewer than min_matches."""
    if engine in ("auto", "penaltyblog"):
        try:
            return _fit_dc_pb(matches, as_of_ordinal, xi, min_matches)
        except ImportError:
            if engine == "penaltyblog":
                raise
    return _fit_dc_scipy(matches, as_of_ordinal, xi, min_matches)


def _low_cells(lh, la, rho):
    """P(0-0), P(0-1), P(1-0), P(1-1) of the Dixon-Coles 1997 grid (paper tau, not penaltyblog's grid helper)."""
    base = math.exp(-lh - la)
    return [base * _tau(x, y, lh, la, rho) * lh ** x * la ** y for x, y in ((0, 0), (0, 1), (1, 0), (1, 1))]


def dc_cross_check(matches, as_of_ordinal, xi=0.0019, min_matches=60):
    """penaltyblog fit vs the scipy fit for one league, None if either cannot fit. Returns
    {lambda, rho, low_cells, pb_grid_vs_paper}: max |difference| of the lambdas over all team pairs, |rho difference|,
    max |difference| of the four low-score cell probabilities, and max |penaltyblog's own predicted low cells - the
    paper's tau at penaltyblog's lambdas/rho| (catches a cell swap like the one in its grid helper). A large value
    means the league's grid should not be trusted."""
    a, mod = _fit_dc_pb(matches, as_of_ordinal, xi, min_matches, return_model=True)
    b = _fit_dc_scipy(matches, as_of_ordinal, xi, min_matches)
    if not a or not b:
        return None
    out = {"lambda": 0.0, "rho": abs(a["rho"] - b["rho"]), "low_cells": 0.0, "pb_grid_vs_paper": 0.0}
    for h in a["teams"]:
        for t in a["teams"]:
            if h == t:
                continue
            la_, lb_ = dc_lambdas(a, h, t), dc_lambdas(b, h, t)
            out["lambda"] = max(out["lambda"], abs(la_[0] - lb_[0]), abs(la_[1] - lb_[1]))
            ca, cb = _low_cells(*la_, a["rho"]), _low_cells(*lb_, b["rho"])
            out["low_cells"] = max(out["low_cells"], max(abs(x - y) for x, y in zip(ca, cb)))
    h, t = a["teams"][0], a["teams"][1]
    g = np.asarray(mod.predict(h, t).grid, float)
    paper = _low_cells(*dc_lambdas(a, h, t), a["rho"])
    pbc = [g[0, 0], g[0, 1], g[1, 0], g[1, 1]]
    out["pb_grid_vs_paper"] = max(abs(x - y) for x, y in zip(pbc, paper))
    return out


def _fit_dc_scipy(matches, as_of_ordinal, xi=0.0019, min_matches=60):
    """Dixon-Coles fit for ONE league, own scipy implementation (fallback and independent cross-check).
    Strengths are log-scale; the sum of attacks is pinned to 0."""
    ms = [m for m in matches if m[4] < as_of_ordinal]
    if len(ms) < min_matches:
        return None
    teams = sorted({m[0] for m in ms} | {m[1] for m in ms})
    ix = {t: i for i, t in enumerate(teams)}
    n = len(teams)
    h = np.array([ix[m[0]] for m in ms])
    a = np.array([ix[m[1]] for m in ms])
    x = np.array([m[2] for m in ms], float)
    y = np.array([m[3] for m in ms], float)
    w = np.exp(-xi * (as_of_ordinal - np.array([m[4] for m in ms], float)))
    lg = np.log(max((x.sum() + y.sum()) / (2 * len(ms)), 0.1))
    low = (x <= 1) & (y <= 1)

    def unpack(th):
        att = th[:n] - th[:n].mean()
        return att, th[n:2 * n], th[2 * n], th[2 * n + 1]

    def nll(th):
        att, de, ha, rho = unpack(th)
        lh = np.exp(lg + ha + att[h] + de[a])
        la = np.exp(lg + att[a] + de[h])
        ll = x * np.log(lh) - lh + y * np.log(la) - la
        tau = np.ones(len(ms))
        for i in np.where(low)[0]:
            tau[i] = max(_tau(int(x[i]), int(y[i]), lh[i], la[i], rho), 1e-6)
        pen = 0.01 * (np.sum(att ** 2) + np.sum(de ** 2))      # tiny ridge: stable for teams with few games
        return -np.sum(w * (ll + np.log(tau))) + pen

    th0 = np.concatenate([np.zeros(2 * n), [0.25, -0.05]])
    bounds = [(-3, 3)] * (2 * n) + [(-0.5, 1.0), (-0.3, 0.3)]
    res = minimize(nll, th0, method="L-BFGS-B", bounds=bounds)
    att, de, ha, rho = unpack(res.x)
    return {"teams": teams, "attack": dict(zip(teams, att.tolist())), "defence": dict(zip(teams, de.tolist())),
            "home_adv": float(ha), "rho": float(rho), "base": float(lg), "n": len(ms), "source": "dc-fit"}


def dc_lambdas(fit, home, away):
    """(lambda_home, lambda_away) from a fit_dc result; None if either team is unknown (caller falls back to the price)."""
    if not fit or home not in fit["attack"] or away not in fit["attack"]:
        return None
    lh = math.exp(fit["base"] + fit["home_adv"] + fit["attack"][home] + fit["defence"][away])
    la = math.exp(fit["base"] + fit["attack"][away] + fit["defence"][home])
    return lh, la


def fit_rho(rows):
    """Dixon-Coles rho by maximum likelihood with the lambdas held fixed: rows (home goals, away goals, lh, la).
    With fixed lambdas the DC tau leaves the grid's total unchanged, so the likelihood in rho is the sum of log tau
    over low-score results. Returns (rho, n); (0.0, 0) without rows."""
    rs = [r for r in rows if r[2] and r[3]]
    if not rs:
        return 0.0, 0

    def nll(rho):
        t = 0.0
        for x, y, lh, la in rs:
            if x <= 1 and y <= 1:
                v = _tau(int(x), int(y), lh, la, rho)
                if v <= 0:
                    return 1e12
                t -= math.log(v)
        return t

    hi = min([0.3] + [0.999 / (lh * la) for _, _, lh, la in rs])
    lo = max([-0.3] + [-0.999 / max(lh, la) for _, _, lh, la in rs])
    res = minimize_scalar(nll, bounds=(lo, hi), method="bounded")
    return float(res.x), len(rs)


def fit_half_share(half_rows, prior_share=0.45, prior_n=200):
    """First-half share of goals from (first_half_goals, full_time_goals) rows, shrunk toward the prior with prior_n goals.
    Only rows that HAVE half-time goals may be passed (about half the results lack them)."""
    g1 = sum(r[0] for r in half_rows)
    gt = sum(r[1] for r in half_rows)
    return (g1 + prior_share * prior_n) / (gt + prior_n)


def shrunk_rate(mean, n, league_rate, k=5.0):
    """Team per-match rate pulled toward the league rate: (n*mean + k*league)/(n+k)."""
    if n is None or n <= 0 or mean is None:
        return float(league_rate)
    return (n * float(mean) + k * float(league_rate)) / (n + k)


def count_lambda(team_for, opp_allowed, league_rate):
    """Expected count for one team: team rate x opponent allowed rate / league rate (multiplicative model)."""
    if league_rate <= 0:
        return None
    return float(team_for) * float(opp_allowed) / float(league_rate)


def nb_pmf(k, mu, disp):
    """Negative binomial with mean mu and variance mu + disp*mu^2 (disp -> 0 is Poisson)."""
    if disp < 1e-9:
        return math.exp(k * math.log(mu) - mu - gammaln(k + 1)) if mu > 0 else float(k == 0)
    r = 1.0 / disp
    p = r / (r + mu)
    return math.exp(gammaln(k + r) - gammaln(r) - gammaln(k + 1) + r * math.log(p) + k * math.log1p(-p))


def nb_cdf(k, mu, disp):
    """P(count <= k) in closed form (regularised incomplete gamma / beta), same distribution as nb_pmf."""
    if k < 0:
        return 0.0
    if mu <= 0:
        return 1.0
    if disp < 1e-9:
        return float(pdtr(k, mu))
    r = 1.0 / disp
    return float(betainc(r, k + 1.0, r / (r + mu)))


def nb_over(mu, line, disp, kmax=80):
    """P(count > line) for a half line (e.g. 9.5) or P(count >= ceil) generally; whole lines return P(count > line)."""
    return max(0.0, min(1.0, 1.0 - nb_cdf(math.floor(line), mu, disp)))


def nb_over_nopush(mu, line, disp):
    """P(over | no push): a whole line refunds on exactly `line`."""
    over = nb_over(mu, line, disp)
    push = (nb_cdf(int(line), mu, disp) - nb_cdf(int(line) - 1, mu, disp)) if float(line).is_integer() else 0.0
    return over / (1 - push) if push < 1 - 1e-9 else None


def fit_dispersion(counts, means):
    """Method-of-moments NB dispersion: sum((x-mu)^2 - mu) / sum(mu^2), floored at 0."""
    c, m = np.asarray(counts, float), np.asarray(means, float)
    if len(c) < 30:
        return 0.0
    return float(max(0.0, np.sum((c - m) ** 2 - m) / max(np.sum(m ** 2), 1e-9)))


def fit_count_lines(lines, disp=None):
    """One count distribution fitted to every O/U line of one count market (fixture 'grid' for corners, cards...).

    lines: [(line, p_over_no_push)] with the margin already removed. With >= 3 lines mean AND dispersion are fitted;
    with 2 lines only the mean (dispersion = `disp`, default Poisson). Returns (mu, disp, rmse) or None."""
    ls = [(float(L), float(p)) for L, p in lines if 0 < p < 1 and (2 * float(L)).is_integer()]
    if len(ls) < 2:
        return None
    d0 = float(disp or 0.0)
    joint = len(ls) >= 3

    def loss(th):
        mu = math.exp(th[0])
        d = min(max(th[1], 0.0), 1.0) if joint else d0
        e = 0.0
        for L, p in ls:
            q = nb_over_nopush(mu, L, d)
            e += (1.0 if q is None else q - p) ** 2
        return e / len(ls)

    mid = float(np.median([L for L, _ in ls])) + 0.5
    best = None
    for d_start in ((0.0, 0.1) if joint else (d0,)):
        r = minimize(loss, np.array([math.log(max(mid, 0.2)), d_start]), method="Nelder-Mead",
                     options={"xatol": 1e-6, "fatol": 1e-12, "maxiter": 400})
        if best is None or r.fun < best.fun:
            best = r
    mu = math.exp(best.x[0])
    d = min(max(best.x[1], 0.0), 1.0) if joint else d0
    return mu, d, math.sqrt(max(best.fun, 0.0))


# ------------------------------------------------------------------ 3. capped input corrections

def _moves(base, signals, weights, fitted, unfitted_cap):
    z0 = float(_logit(base))
    moves = {}
    for name, s in signals.items():
        w = weights.get(name, 0.0)
        if not w or s is None or not math.isfinite(s):
            continue
        d = float(_expit(z0 + w * s)) - base
        if name not in fitted:
            d = max(-unfitted_cap, min(unfitted_cap, d))
        moves[name] = d
    return moves


def adjust(p_price, signals, weights, fitted=None, unfitted_cap=UNFITTED_CAP, total_cap=TOTAL_CAP):
    """Price chance + capped corrections.

    signals: {input: standardised signal}; weights: {input: log-odds weight per signal unit}; fitted: set of inputs that
    have a fitted weight (all others are priors and clamped to +/-unfitted_cap).
    Each input's correction is its change in win chance when added on the log-odds scale; prior-only inputs are clamped
    to +/-1.5 pts, the sum to +/-6 pts (every contribution is scaled down proportionally when the total is clamped, so
    the report's "inputs that moved it" adds up). Returns (p_adjusted, {input: points}, capped_flag)."""
    fitted = fitted or set()
    base = float(np.clip(p_price, EPS, 1 - EPS))
    moves = _moves(base, signals, weights, fitted, unfitted_cap)
    total = sum(moves.values())
    capped = False
    if abs(total) > total_cap:
        scale = total_cap / abs(total)
        moves = {k: v * scale for k, v in moves.items()}
        total, capped = math.copysign(total_cap, total), True
    p = float(np.clip(base + total, 0.01, 0.99))
    return p, moves, capped


def fit_weights_arrays(p0, y, X, inputs=INPUTS, l2=50.0, prior=None, sw=None, min_rows=MIN_FIT_ROWS):
    """Ridge logistic regression, logit(p0) as fixed offset, penalty l2 * sum((w - prior)^2).

    X: (n, len(inputs)) signals, NaN = missing (counts as 0). sw: optional row weights (e.g. 1 / legs per fixture so a
    fixture counts once). An input carried by fewer than min_rows legs keeps its prior and is NOT 'fitted' (it stays
    clamped to +/-1.5 pts by adjust)."""
    prior = prior if prior is not None else PRIOR_WEIGHTS
    w0 = np.array([float(prior.get(k, 0.0)) for k in inputs])
    if len(p0) == 0:
        return {"weights": {k: float(v) for k, v in zip(inputs, w0) if v}, "n": 0, "lift": 0.0, "fitted": [],
                "prior_only": [k for k, v in zip(inputs, w0) if v]}
    X = np.nan_to_num(np.asarray(X, float), nan=0.0)
    y = np.asarray(y, float)
    off = _logit(p0)
    sw = np.ones(len(y)) if sw is None else np.asarray(sw, float)
    have = (np.abs(X) > 0).sum(axis=0)

    def f(w):
        pz = _expit(off + X @ w)
        loss = (sw * _logloss(pz, y)).sum() + l2 * np.sum((w - w0) ** 2)
        grad = X.T @ (sw * (pz - y)) + 2 * l2 * (w - w0)
        return loss, grad

    res = minimize(f, w0.copy(), jac=True, method="L-BFGS-B")
    fitted = have >= min_rows
    w = np.where(fitted, res.x, w0)
    base_ll = np.average(_logloss(p0, y), weights=sw)
    new_ll = np.average(_logloss(_expit(off + X @ w), y), weights=sw)
    return {"weights": {k: float(v) for k, v in zip(inputs, w) if v != 0.0}, "n": int(len(y)),
            "lift": float(base_ll - new_ll), "fitted": [k for k, f_ in zip(inputs, fitted) if f_],
            "prior_only": [k for k, f_, v in zip(inputs, fitted, w0) if not f_ and v]}


def fit_weights(rows, inputs=INPUTS, l2=50.0, prior=None, min_rows=MIN_FIT_ROWS):
    """rows: (p_price, won, {input: signal}) - win/lose only, caller drops pushes. See fit_weights_arrays."""
    p0 = np.array([r[0] for r in rows], float)
    y = np.array([1.0 if r[1] else 0.0 for r in rows])
    X = np.array([[(r[2].get(k) if r[2].get(k) is not None else np.nan) for k in inputs] for r in rows], float) \
        if rows else np.zeros((0, len(inputs)))
    return fit_weights_arrays(p0, y, X, inputs, l2, prior, None, min_rows)


def nested_weights(days, inputs=INPUTS, min_train_days=1, **kw):
    """{date: weights fitted ONLY on dates before it}: days = {date: [(p_price, won, signals)]}. Dates with fewer than
    min_train_days earlier dates get no entry (input_lifts then skips them)."""
    out, ds = {}, sorted(days)
    for i, d in enumerate(ds):
        if i < min_train_days:
            continue
        out[d] = fit_weights([r for x in ds[:i] for r in days[x]], inputs, **kw)["weights"]
    return out


def input_lifts(days, weights_by_day, inputs=INPUTS):
    """Per-input daily lift with weights fitted on EARLIER days only (weights_by_day = nested_weights(...), or the
    walk-forward's per-day models): lift(day) = mean log-loss of the price alone minus mean log-loss with ONLY that
    input added (uncapped, log-odds scale). Days without a weights entry are skipped. Returns {input: {date: lift}}."""
    out = {k: {} for k in inputs}
    for d, rows in days.items():
        w = weights_by_day.get(d)
        if not rows or w is None:
            continue
        p0 = np.array([r[0] for r in rows], float)
        y = np.array([1.0 if r[1] else 0.0 for r in rows])
        base = _logloss(p0, y).mean()
        for k in inputs:
            if not w.get(k):
                continue
            s = np.array([(r[2].get(k) or 0.0) for r in rows], float)
            out[k][d] = float(base - _logloss(_expit(_logit(p0) + w[k] * s), y).mean())
    return {k: v for k, v in out.items() if v}


def kill_switch(lifts, window=60, n_boot=2000, seed=7):
    """Inputs whose 60-day lift interval sits entirely below zero (day-level bootstrap, 95%) are switched off.

    lifts: output of input_lifts (nested weights). Returns ({input: 'keep'|'kill'|'thin'}, {input: (lo, hi, n_days)});
    'thin' (< 10 days) keeps the weight (no evidence either way) but is reported."""
    rng = np.random.default_rng(seed)
    status, ci = {}, {}
    for k, by in lifts.items():
        vals = np.array([v for _, v in sorted(by.items())][-window:], float)
        if len(vals) < 10:
            status[k], ci[k] = "thin", (None, None, len(vals))
            continue
        means = rng.choice(vals, size=(n_boot, len(vals)), replace=True).mean(axis=1)
        lo, hi = np.percentile(means, [2.5, 97.5])
        status[k] = "kill" if hi < 0 else "keep"
        ci[k] = (float(lo), float(hi), len(vals))
    return status, ci


# ------------------------------------------------------------------ 4. reliability table and fitted uncertainty

PRICE_BANDS = (1.0, 1.2, 1.3, 1.5, 1.8, 2.2, 3.0, math.inf)


def _band(odds):
    for lo, hi in zip(PRICE_BANDS, PRICE_BANDS[1:]):
        if lo <= odds < hi:
            return f"[{lo:g},{hi:g})"
    return f"[{PRICE_BANDS[0]:g},{PRICE_BANDS[1]:g})"


def _bin(p, width=0.05):
    return max(0, min(int(p / width), int(round(1 / width)) - 1))


def _rkey(fam, b, band):
    return f"{'*' if fam is None else fam}|{b}|{'*' if band is None else band}"


def build_reliability(rows, width=0.05):
    """rows: (family, p_estimate, odds, won[, fixture id]) for graded win/lose legs, where p_estimate is the SAME
    estimate the table will be looked up with (the walk-forward passes its out-of-sample pre-cut chance). Cells keyed
    family x chance bin x price band, plus pooled cells (*, bin, band) and (*, bin, *). Each cell stores
    [n legs, wins, sum of claimed chances, distinct fixtures]. Tables of different days add up (merge_reliability)
    because a fixture belongs to one day."""
    cells = defaultdict(lambda: [0, 0, 0.0, set()])
    for r in rows:
        fam, p, odds, won = r[:4]
        eid = r[4] if len(r) > 4 else None
        b, pb = _bin(p, width), _band(float(odds))
        for key in ((fam, b, pb), (None, b, pb), (None, b, None)):
            c = cells[_rkey(*key)]
            c[0] += 1
            c[1] += 1 if won else 0
            c[2] += float(p)
            c[3].add(eid if eid is not None else c[0])
    return {"width": width, "cells": {k: [v[0], v[1], v[2], len(v[3])] for k, v in cells.items()}}


def merge_reliability(tables, width=0.05):
    cells = defaultdict(lambda: [0, 0, 0.0, 0])
    for t in tables:
        for k, v in t["cells"].items():
            c = cells[k]
            for i in range(4):
                c[i] += v[i]
    return {"width": width, "cells": dict(cells)} if cells else None


def reliability_cut(table, family, p, odds, min_n=100, z=2.0):
    """Apply the table to one leg. Returns {p_cut, measured, claimed, n, source, text}.

    Lookup order: own family cell -> pooled over families in the same price band ('borrowed', flagged) -> pooled bin
    ('pooled'). The cut is the cell's SHORTFALL (mean claimed chance minus measured win rate), applied only when it is
    more than z standard errors (fixture-clustered: distinct fixtures as the sample size), so calibrated cells are
    left alone. Never raised (a measured rate above the claim does not manufacture confidence)."""
    b, pb = _bin(p, table["width"]), _band(float(odds))
    for src, key in (("own", (family, b, pb)), ("borrowed", (None, b, pb)), ("pooled", (None, b, None))):
        cell = table["cells"].get(_rkey(*key))
        if cell and cell[0] >= min_n:
            n, w, sp = cell[0], cell[1], cell[2]
            nf = cell[3] if len(cell) > 3 and cell[3] else n
            m, c = w / n, sp / n
            se = math.sqrt(max(m * (1 - m), 0.0025) / nf)
            short = c - m
            p_cut = max(0.01, p - short) if short > z * se else p
            return {"p_cut": p_cut, "measured": m, "claimed": c, "n": n, "source": src,
                    "text": f"legs like this won {m * 100:.0f}% of {n} (claimed {c * 100:.0f}%)"
                            + ("" if src == "own" else f" ({src} history)")}
    return {"p_cut": p, "measured": None, "claimed": None, "n": 0, "source": "none", "text": "no comparable history"}


SE_SHARP, SE_GRID_FLOOR, SE_NO_HISTORY = 0.01, 0.015, 0.03     # fallbacks only, used where fit_se_table has no cell
SE_MIN_DAYS, SE_MIN_LEGS, SE_FLOOR = 5, 200, 0.005


def fit_se_table(rows):
    """Fitted uncertainty of the fair chance per fair source x family x price band (§6a item 3).

    rows: (source, family, odds, p, won, day, fixture id) of graded legs, p = the estimate as it was made (walk-forward).
    Per cell: r_d = the day's mean (won - p), v_d = its sampling variance (mean p(1-p) / distinct fixtures).
    se = sqrt(max(0, var_d(r_d) - mean_d(v_d))) - the between-day wobble of how right estimates for legs like this are,
    a systematic error that does not average away within a day (random-effects / DerSimonian-Laird). Binary outcomes
    cannot identify a single leg's error variance, so this is the identifiable part. Floored at SE_FLOOR; cells with
    < SE_MIN_DAYS days or < SE_MIN_LEGS legs are left out (lookup falls back to pooled cells, then the constants)."""
    by_day = defaultdict(list)
    for r in rows:
        by_day[r[5]].append(r)
    return se_from_partials({d: se_partial(rs) for d, rs in by_day.items()})


def se_partial(rows):
    """One day's cells for fit_se_table: {key: [n, sum residual, sum p(1-p), distinct fixtures]}."""
    acc = defaultdict(lambda: [0, 0.0, 0.0, set()])
    for src, fam, odds, p, won, _day, eid in rows:
        r, v = (1.0 if won else 0.0) - p, p * (1 - p)
        b = _band(float(odds))
        for key in (f"{src}|{fam}|{b}", f"{src}|*|{b}", f"{src}|*|*"):
            c = acc[key]
            c[0] += 1
            c[1] += r
            c[2] += v
            c[3].add(eid)
    return {k: [c[0], c[1], c[2], len(c[3])] for k, c in acc.items()}


def se_from_partials(partials):
    acc = defaultdict(dict)
    for d, part in partials.items():
        for key, c in part.items():
            acc[key][d] = c
    out = {}
    for key, by in acc.items():
        n = sum(c[0] for c in by.values())
        if len(by) < SE_MIN_DAYS or n < SE_MIN_LEGS:
            continue
        rd = np.array([c[1] / c[0] for c in by.values()])
        vd = np.array([(c[2] / c[0]) / max(c[3], 1) for c in by.values()])
        tau2 = max(0.0, float(np.var(rd, ddof=1) - vd.mean()))
        out[key] = {"se": max(math.sqrt(tau2), SE_FLOOR), "n": n, "days": len(by), "bias": float(rd.mean())}
    return {"cells": out}


def se_for(se_table, source, family, odds, fit_rmse=None):
    """(se, where) for one leg: own cell -> source x band -> source -> constants. A grid leg never gets less than its
    own fixture's fit error (fit_rmse: how far the fixture's prices sit from the fitted grid)."""
    cells = (se_table or {}).get("cells") or {}
    b = _band(float(odds))
    se, where = None, "constant"
    for key, w in ((f"{source}|{family}|{b}", "own"), (f"{source}|*|{b}", "band"), (f"{source}|*|*", "source")):
        if key in cells:
            se, where = float(cells[key]["se"]), w
            break
    if se is None:
        se = SE_SHARP if source == "sharp" else SE_GRID_FLOOR
    if source == "grid" and fit_rmse:
        se = max(se, float(fit_rmse))
    return se, where


# ------------------------------------------------------------------ 5. selection correction

CAND_BUCKETS = (50, 150, 300, math.inf)
SELECTION_PRIOR_N = 200


def _bucket(n_cand):
    for i, hi in enumerate(CAND_BUCKETS):
        if n_cand <= hi:
            return i
    return len(CAND_BUCKETS) - 1


def fit_selection_scaling(rows, prior_n=SELECTION_PRIOR_N):
    """rows: (n_candidates_searched, predicted_win_chance, won) for each SELECTED leg.
    Per candidate-count bucket: k_raw = lost / predicted lost, shrunk toward 1 with prior_n legs. Returns
    {bucket_index: {"k", "k_raw", "n"}}; a bucket with no legs is absent (selection_k_for returns 1.0)."""
    acc = defaultdict(lambda: [0, 0.0, 0.0])
    for n_cand, p, won in rows:
        c = acc[_bucket(n_cand)]
        c[0] += 1
        c[1] += 0.0 if won else 1.0
        c[2] += 1.0 - p
    out = {}
    for b, (n, lost, pred) in acc.items():
        raw = lost / max(pred, 1e-9)
        out[b] = {"k": 1 + (raw - 1) * n / (n + prior_n), "k_raw": raw, "n": n}
    return out


def selection_k_for(scaling, n_cand):
    """k for a leg picked from n_cand candidates; 1.0 (no correction) when that bucket has no history."""
    cell = (scaling or {}).get(_bucket(n_cand)) or (scaling or {}).get(str(_bucket(n_cand)))
    return float(cell["k"]) if cell else 1.0


# Value-set correction (replaces the candidate-count k when the model carries "value_sel"). The candidate-count k was
# fitted on each fixture's single best pick, which turned out calibrated, while the legs that PASS the value test
# (edge >= k x uncertainty) over-claimed by 6-7 points in every price band. So the correction is fitted on exactly the
# legs a value selector can see: every leg whose claimed edge is >= 0, keyed by z = edge / uncertainty (measured BEFORE
# the correction) and price band. z-level k is shrunk toward 1, each (z, band) cell toward its z-level k.
Z_BUCKETS = (0.5, 1.0, 1.5, 2.0, math.inf)
VALUE_BANDS = (1.5, 2.2, 3.0, math.inf)
VALUE_PRIOR_N = 200


def _upper_index(x, edges):
    for i, hi in enumerate(edges):
        if x < hi:
            return i
    return len(edges) - 1


def fit_value_correction(rows, prior_n=VALUE_PRIOR_N):
    """rows: (z, odds, claimed_chance, won) for graded legs with z >= 0 (out-of-sample estimates only).
    k_raw = lost / predicted lost. Returns {"z": {zi: cell}, "cells": {"zi|bi": cell}} with string keys (JSON-safe);
    cell = {"k", "k_raw", "n", "won", "claimed"}."""
    accz, accc = defaultdict(lambda: [0, 0.0, 0.0, 0.0]), defaultdict(lambda: [0, 0.0, 0.0, 0.0])
    for z, odds, p, won in rows:
        if z is None or not math.isfinite(z) or z < 0:
            continue
        zi, bi = _upper_index(z, Z_BUCKETS), _upper_index(float(odds), VALUE_BANDS)
        for acc, key in ((accz, str(zi)), (accc, f"{zi}|{bi}")):
            c = acc[key]
            c[0] += 1
            c[1] += 0.0 if won else 1.0
            c[2] += 1.0 - p
            c[3] += p

    def cell(n, lost, pred, claimed, toward):
        raw = lost / max(pred, 1e-9)
        return {"k": toward + (raw - toward) * n / (n + prior_n), "k_raw": raw, "n": n, "won": 1 - lost / n,
                "claimed": claimed / n}

    zt = {k: cell(*v, 1.0) for k, v in accz.items()}
    ct = {k: cell(*v, zt[k.split("|")[0]]["k"]) for k, v in accc.items()}
    return {"z": zt, "cells": ct}


def value_k_for(corr, z, odds):
    """k for a leg whose pre-correction edge / uncertainty is z; 1.0 when z < 0 or there is no history for it."""
    if not corr or z is None or not math.isfinite(z) or z < 0:
        return 1.0
    zi, bi = _upper_index(z, Z_BUCKETS), _upper_index(float(odds), VALUE_BANDS)
    c = corr.get("cells", {}).get(f"{zi}|{bi}") or corr.get("z", {}).get(str(zi))
    return float(c["k"]) if c else 1.0


# ------------------------------------------------------------------ 6. leg assembly (fields Phase 4 reads)

LINE_N_CAP = 20     # one line never counts for more than 20 matches (a league base rate over 339 games is not 339
                    # confirmations about this fixture) - same cap as hfpts_flags.N_CAP


def make_line(label, rate, n, prior_n=10, overlaps=False):
    """One evidence line: weight n/(n+prior_n) so 3 matches count far less than 30 (plan 5.4). overlaps=True marks a
    line built from matches another line already uses (venue split, season, goal averages): shown, but its matches
    are not added to the effective number of matches."""
    n = int(n or 0)
    ne = min(n, LINE_N_CAP)
    return {"label": label, "text": f"{label}: {rate * 100:.0f}% over {n}", "weight": ne / (ne + prior_n), "n": n,
            "rate": float(rate), "overlaps": bool(overlaps)}


def evidence_summary(lines):
    """(evidence_weight, evidence_n): weighted mean hit rate (0..1) of the non-overlapping lines and their effective
    number of matches (each line capped at LINE_N_CAP). Overlapping lines are shown but do not count (fixes "7/7 is
    not seven confirmations")."""
    ls = [x for x in lines if x.get("n") and not x.get("overlaps")]
    if not ls:
        return None, 0
    tw = sum(x["weight"] for x in ls)
    return sum(x["weight"] * x["rate"] for x in ls) / tw, sum(min(x["n"], LINE_N_CAP) for x in ls)


def leg_fields(p_fair, fair_source, odds, family, signals=None, weights=None, fitted=None, reliability=None,
               scaling=None, n_searched=None, fit_rmse=None, evidence_lines=None, se_table=None, value_corr=None):
    """Assemble the fields Phase 4's selector reads for one leg.

    p_fair: price-anchored chance (sharp de-vig where available, else the fixture grid fitted to all its prices).
    Steps: capped input moves -> reliability cut (shortfall, never raises) -> winner's-curse shrink for n_searched.
    edge = fair_chance * odds - 1; uncertainty = standard error of fair_chance x odds (EV units, so a required edge of
    k x uncertainty is directly comparable). The standard error combines the fitted per-cell error (fit_se_table) and
    the reliability cell's own sampling error. Returns None when p_fair or odds are unusable."""
    try:
        odds = float(odds)
        p0 = float(p_fair)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(odds) and odds > 1.0 and 0.0 < p0 < 1.0 and fair_source in ("sharp", "grid")):
        return None
    p_adj, moves, capped = adjust(p0, signals or {}, weights or {}, fitted)
    rel = reliability_cut(reliability, family, p_adj, odds) if reliability else \
        {"p_cut": p_adj, "measured": None, "n": 0, "source": "none", "text": "no comparable history"}
    p = rel["p_cut"]
    se_src, _ = se_for(se_table, fair_source, family, odds, fit_rmse)
    if se_table is None and fair_source == "grid":
        se_src = max(SE_GRID_FLOOR, float(fit_rmse or 0.0))
    m, n = rel["measured"], rel["n"]
    se_rel = math.sqrt(max(m * (1 - m), 0.01) / n) if (m is not None and n) else SE_NO_HISTORY
    se = math.sqrt(se_src ** 2 + se_rel ** 2)
    z = (p * odds - 1.0) / (se * odds)
    if value_corr:
        k, basis = value_k_for(value_corr, z, odds), "value"
    else:
        k, basis = (selection_k_for(scaling, n_searched) if n_searched else 1.0), "candidates"
    if k > 1.0:
        p = 1.0 - min(1.0, (1.0 - p) * k)
    p = float(np.clip(p, 0.01, 0.99))
    ew, en = evidence_summary(evidence_lines or [])
    return {"fair_chance": p, "fair_source": fair_source, "edge": p * odds - 1.0, "uncertainty": se * odds,
            "evidence_weight": ew, "evidence_n": en, "evidence_lines": list(evidence_lines or []),
            "reliability": {"won": m, "n": n, "flagged": rel["source"] != "own", "text": rel["text"]},
            "input_moves": [{"input": k_, "pts": round(v * 100, 3)} for k_, v in moves.items()],
            "inputs_capped": capped, "selection_k": k, "selection_basis": basis, "value_z": z,
            "n_searched": n_searched}


# ------------------------------------------------------------------ 7. live path: anchors, signals, annotate_legs

def _mods():
    from tools import hfpts_flags as F
    from tools import hfpts_market_model as MM
    from tools import hfpts_pool_v6 as P
    return F, MM, P


_OU_RX = re.compile(r"^\s*(over|under)\s+([-+]?\d+(?:\.\d+)?)", re.I)
_TOTAL_RX = re.compile(r"total=([-+]?\d+(?:\.\d+)?)")
_COUNT_STATS = {  # stat -> (specialsRecent key, possessionValue per-team key, league block key)
    "corners": ("corners", "corners_avg", "corners_avg"), "shots": ("shots", None, "shots_avg"),
    "sot": ("sot", "shots_on_target_avg", "sot_avg"), "fouls": ("fouls", None, "fouls_avg"),
    "offsides": ("offsides", "offsides_avg", "offsides_avg"), "cards": ("cards", None, "cards_avg"),
}
_STAT_OF_FAMILY = {"corners": "corners", "team_corners": "corners", "shots": "shots", "shots_on_target": "sot",
                   "fouls": "fouls", "offsides": "offsides", "cards": "cards"}
_STAT_OF_MID = {"166": ("corners", None), "900300": ("corners", "home"), "900301": ("corners", "away"),
                "900394": ("shots", None), "900552": ("shots", "home"), "900553": ("shots", "away"),
                "900393": ("sot", None), "900546": ("sot", "home"), "900547": ("sot", "away"),
                "900396": ("offsides", None), "900568": ("offsides", "home"), "900569": ("offsides", "away")}
_GOAL_GRID_FALLBACK_OK = False      # goal legs come from the goals grid only (never a count grid on goal lines)


def _ou_of(leg):
    ba = leg.get("book_as") or {}
    m = _OU_RX.match(str(ba.get("selection_desc") or leg.get("label") or ""))
    return (m.group(1).lower(), float(m.group(2))) if m else (None, None)


def _count_stat(leg):
    """(stat, side) of a count O/U leg, else None. side None = both teams."""
    mid = _mid_of(leg)
    if mid in _STAT_OF_MID:
        return _STAT_OF_MID[mid]
    stat = _STAT_OF_FAMILY.get(family_of(leg))
    if not stat:
        return None
    name = str((leg.get("book_as") or {}).get("market_name") or "").lower()
    if "half" in name:
        return None
    side = "home" if "home" in name else ("away" if "away" in name else None)
    return stat, side


class _CountGroups:
    """Lazy {(mid, specifier without total=): (mu, disp, rmse, n_lines) | None}: a count grid is fitted only when a leg
    of that market asks (player markets alone can be 100+ groups per event)."""

    def __init__(self, event, methods):
        self.lines, self.fits = _count_lines(event, methods), {}

    def get(self, key):
        if key not in self.fits:
            ls = self.lines.get(key)
            f = fit_count_lines(ls) if ls else None
            self.fits[key] = f + (len(ls),) if f else None
        return self.fits[key]


def _count_lines(event, methods):
    """{(mid, specifier without total=): [(line, p_over de-vigged)]} for every two-way O/U market."""
    by = defaultdict(list)
    for m in (event.get("odds") or {}).get("allMarkets") or []:
        mid, spec = str(m.get("id")), str(m.get("specifier") or "")
        t = _TOTAL_RX.search(spec)
        outs = m.get("outcomes") or []
        if not t or len(outs) != 2:
            continue
        L = float(t.group(1))
        od = {}
        for o in outs:
            mm_ = _OU_RX.match(str(o.get("desc") or ""))
            v = _fl(o.get("odds"))
            if mm_ and v and v > 1.0 and abs(float(mm_.group(2)) - L) < 1e-9:
                od[mm_.group(1).lower()] = v
        if len(od) != 2:
            continue
        meth = (methods or {}).get(family_of({"mid": mid}), "proportional")
        p = dv.devig([od["over"], od["under"]], meth, 1) or dv.devig([od["over"], od["under"]], "proportional", 1)
        if p:
            by[(mid, _TOTAL_RX.sub("", spec).strip("&|, "))].append((L, p[0]))
    return dict(by)


def _sharp_index(event):
    """{(mid, specifier): [(desc, odds)]} from event['sharp_odds'] - a sharp reference (Pinnacle / exchange) in the
    same shape as odds.allMarkets. Nothing in the scrape fills it today, so every leg is 'grid' until a source does."""
    idx = {}
    for m in event.get("sharp_odds") or []:
        try:
            idx[(str(m.get("id")), str(m.get("specifier") or ""))] = [(o.get("desc"), _fl(o.get("odds")))
                                                                      for o in m.get("outcomes") or []]
        except AttributeError:
            continue
    return idx


def _league_key(event):
    return str(event.get("leagueId") or event.get("league") or "")


def _league_params(model, event):
    lg = ((model or {}).get("leagues") or {}).get(_league_key(event)) or {}
    pooled = (model or {}).get("leagues_pooled") or {}
    rho = lg.get("rho", pooled.get("rho"))
    h1 = lg.get("h1_share", pooled.get("h1_share"))
    return (float(rho) if isinstance(rho, (int, float)) else None), (float(h1) if isinstance(h1, (int, float)) else None)


def _p_nopush(pr):
    if pr is None:
        return None
    w, q = pr
    return w / (1 - q) if q < 1 - 1e-9 else None


class _Fixture:
    """Everything shared by the legs of one event: the goals grid, count grids, orientation grids, scraped facts."""

    def __init__(self, event, legs, model):
        F, MM, P = _mods()
        self.F, self.MM, self.event, self.model = F, MM, event, model or {}
        methods = (self.model.get("devig") or {}).get("chosen") or {}
        self.methods = methods
        self.fd = next((lg.get("fd") for lg in legs if isinstance(lg.get("fd"), dict)), None)
        sels = P.selections_v6(event)
        self.sel_by_key = {s.get("key"): s for s in sels if s.get("key") is not None}
        rho, h1 = _league_params(model, event)
        self.rho, self.h1 = rho, h1
        self.gfit = MM.fit_fixture(sels, rho=rho, h1_share=h1,
                                   devig_method_of=(lambda s: method_for(methods, s)) if methods else None)
        self.cgroups = _CountGroups(event, methods)
        self.sharp = _sharp_index(event)
        self.C = F._context(event, self.fd)
        st = self.C["stats"]
        self.stats = st
        self.lg = st.get("league") if isinstance(st.get("league"), dict) else {}
        self._facts()
        self._model_lambdas()

    # -------------------------------------------------- scraped facts (None = not in the scrape, reported, not faked)
    def _side(self, block, side):
        b = block.get(side) if isinstance(block, dict) else None
        return b if isinstance(b, dict) else {}

    def _facts(self):
        st, f = self.stats, {}
        sd = st.get("standings") if isinstance(st.get("standings"), dict) else {}
        h, a = self._side(sd, "home"), self._side(sd, "away")
        ph, pa = _fl(h.get("played")), _fl(a.get("played"))
        f["ppg"] = ((_fl(h.get("points")) or 0) / ph - (_fl(a.get("points")) or 0) / pa) \
            if ph and pa and ph >= 3 and pa >= 3 and h.get("points") is not None and a.get("points") is not None else None
        sp = st.get("specialsRecent") if isinstance(st.get("specialsRecent"), dict) else {}
        sh, sa = self._side(sp, "home"), self._side(sp, "away")

        def sv(b, which, k):
            x = b.get(which) if isinstance(b.get(which), dict) else {}
            return _fl(x.get(k))
        self.spec = (sh, sa)
        vals = [sv(sh, "for", "shots"), sv(sh, "against", "shots"), sv(sa, "for", "shots"), sv(sa, "against", "shots")]
        n_ok = min(int(_fl(sh.get("n")) or 0), int(_fl(sa.get("n")) or 0)) >= 3
        f["shot_share"] = None
        f["shot_total_rel"] = None
        if n_ok and None not in vals and vals[0] + vals[1] > 0 and vals[2] + vals[3] > 0:
            f["shot_share"] = vals[0] / (vals[0] + vals[1]) - vals[2] / (vals[2] + vals[3])
            lgs = _fl(self.lg.get("shots_avg"))
            if lgs:
                f["shot_total_rel"] = (vals[0] + vals[3] + vals[2] + vals[1]) / 2 / lgs - 1
        pv = st.get("possessionValue") if isinstance(st.get("possessionValue"), dict) else {}
        self.pv = (self._side(pv, "home"), self._side(pv, "away"))
        x, y = _fl(self.pv[0].get("possession_pct_avg")), _fl(self.pv[1].get("possession_pct_avg"))
        f["poss"] = (x - y) / 100.0 if x is not None and y is not None else None
        av = st.get("availability") if isinstance(st.get("availability"), dict) else None
        if not av or not any(isinstance(av.get(s), dict) and "missing_usual_starters" in av.get(s) for s in ("home", "away")):
            av = self.event.get("availability") if isinstance(self.event.get("availability"), dict) else {}

        def miss(s):
            b = av.get(s) if isinstance(av.get(s), dict) else {}
            m, k = _fl(b.get("missing_usual_starters")), _fl(b.get("keyPlayerPresent"))
            if m is None and k is None:
                return None
            return (m or 0.0) + (1.0 if k == 0 else 0.0)
        mh, ma = miss("home"), miss("away")
        f["miss"] = (ma - mh) if mh is not None and ma is not None else None
        cond = st.get("conditions") if isinstance(st.get("conditions"), dict) else None
        if cond is None and isinstance(self.event.get("weather"), dict):
            cond = self.event["weather"]
        if cond:
            rain, wind, temp = _fl(cond.get("precip_mm")), _fl(cond.get("wind_kmh")), _fl(cond.get("temp_c"))
            if rain is None and wind is None and temp is None:
                f["bad_weather"] = None
            else:
                f["bad_weather"] = float((rain or 0) >= 2.0) + float((wind or 0) >= 30.0) + float((temp or 0) >= 30.0)
        else:
            f["bad_weather"] = None
        # the referee: event.referee, else stats.conditions.referee where the gismo scrape stores it (2026-11-29)
        from tools.stats_sidecar_features import referee_of
        from tools.football_data_features import event_referee_factor
        ref = referee_of(self.event)
        rate, lgc = ref.get("cardsRate"), _fl(self.lg.get("cards_avg"))
        f["ref_cards"] = rate / lgc - 1 if rate is not None and lgc else None
        if f["ref_cards"] is None and ref:          # no scraped rate: the lake table (compute_referee_cards), clamped
            rf = event_referee_factor(self.event)
            f["ref_cards"] = rf["factor"] - 1 if rf.get("ref_src") == "empirical" else None
        self.facts = f

    # -------------------------------------------------- data-chance models (§5.2)
    def _model_lambdas(self):
        """Goal rates for the 'model' input: per-league DC strengths (football-data fit in the model file) when both
        teams are known there, else team rate x opponent allowed rate / league rate from the scraped standings (venue
        split, so home advantage comes from the data) or season goal averages, each shrunk toward the league."""
        self.lam, self.lam_src, self.lam_n = None, None, 0
        dc = ((self.model.get("dc") or {}).get(str((self.fd or {}).get("div") or "")) if self.fd else None)
        if dc:
            names = ((self.fd.get("fd_home") or {}).get("team"), (self.fd.get("fd_away") or {}).get("team"))
            l = dc_lambdas(dc, *names) if all(names) else None
            if l:
                self.lam, self.lam_src, self.lam_n = l, "dc", int(dc.get("n") or 0)
                return
        L = _fl(self.lg.get("goals_ft_avg"))
        sd = self.stats.get("standings") if isinstance(self.stats.get("standings"), dict) else {}
        hv = self._side(self._side(sd, "home").get("venue"), "home")
        avv = self._side(self._side(sd, "away").get("venue"), "away")
        if (_fl(hv.get("played")) or 0) >= 3 and (_fl(avv.get("played")) or 0) >= 3:
            nh, na = _fl(hv["played"]), _fl(avv["played"])
            hgf, hga, agf, aga = (_fl(hv.get("gf")), _fl(hv.get("ga")), _fl(avv.get("gf")), _fl(avv.get("ga")))
            if None not in (hgf, hga, agf, aga):
                if not L:
                    L = (hgf / nh + aga / na + agf / na + hga / nh) / 2
                side = L / 2
                lh = count_lambda(shrunk_rate(hgf / nh, nh, side), shrunk_rate(aga / na, na, side), side)
                la = count_lambda(shrunk_rate(agf / na, na, side), shrunk_rate(hga / nh, nh, side), side)
                self.lam, self.lam_src, self.lam_n = (lh, la), "team-rates-venue", int(min(nh, na))
                return
        g = self.stats.get("goals") if isinstance(self.stats.get("goals"), dict) else {}
        h, a = self._side(g, "home"), self._side(g, "away")
        v = [_fl(h.get("avg_scored")), _fl(h.get("avg_conceded")), _fl(a.get("avg_scored")), _fl(a.get("avg_conceded"))]
        n = min(int(_fl(h.get("n")) or 0), int(_fl(a.get("n")) or 0))
        if None in v or n < 3:
            return
        if not L:
            L = sum(v) / 2
        side = L / 2
        lh = count_lambda(shrunk_rate(v[0], n, side), shrunk_rate(v[3], n, side), side)
        la = count_lambda(shrunk_rate(v[2], n, side), shrunk_rate(v[1], n, side), side)
        self.lam, self.lam_src, self.lam_n = (lh, la), "team-rates", n

    def count_mu(self, stat, side):
        """(mu, n) of a count for one team (side) or both (None): team rate x opponent allowed / league rate."""
        keys = _COUNT_STATS.get(stat)
        lgv = _fl(self.lg.get(keys[2])) if keys else None
        if not keys or not lgv:
            return None
        per = lgv / 2
        sh, sa = self.spec

        def rate(b, which, pv):
            x = b.get(which) if isinstance(b.get(which), dict) else {}
            v, n = _fl(x.get(keys[0])), int(_fl(b.get("n")) or 0)
            if v is None and which == "for" and keys[1]:
                v, n = _fl(pv.get(keys[1])), int(_fl(pv.get("matches")) or 0)
            return v, n
        (hf, nhf), (ha, nha) = rate(sh, "for", self.pv[0]), rate(sh, "against", self.pv[0])
        (af, naf), (aa, naa) = rate(sa, "for", self.pv[1]), rate(sa, "against", self.pv[1])
        if hf is None or af is None:
            return None
        mh = count_lambda(shrunk_rate(hf, nhf, per), shrunk_rate(aa, naa, per) if aa is not None else per, per)
        ma = count_lambda(shrunk_rate(af, naf, per), shrunk_rate(ha, nha, per) if ha is not None else per, per)
        n = min(nhf, naf)
        return ({"home": mh, "away": ma}.get(side, mh + ma), n)

    # -------------------------------------------------- per leg
    def orient(self, leg, sel):
        """(o_side, o_total): how much the selection gains when the home side is stronger, and when the match is
        higher-scoring (differences of the selection's chance between two reference grids). Count O/U legs: o_total =
        +1 Over / -1 Under, o_side 0. Unknown: (0, 0)."""
        MM = self.MM
        m = MM._masks(sel) if sel is not None else None
        if m:
            kind, W, P = m
            if kind == "ft":
                gs = [MM._ft_grid(1.8, 1.0, None), MM._ft_grid(1.0, 1.8, None), MM._ft_grid(1.8, 1.8, None),
                      MM._ft_grid(0.9, 0.9, None)]
            else:
                gs = [MM._half_tensor(1.8, 1.0, 0.45), MM._half_tensor(1.0, 1.8, 0.45), MM._half_tensor(1.8, 1.8, 0.45),
                      MM._half_tensor(0.9, 0.9, 0.45)]
            pc = [float(W @ g) / max(1 - float(P @ g), 1e-9) for g in gs]
            return pc[0] - pc[1], pc[2] - pc[3]
        ou, _ = _ou_of(leg)
        return 0.0, (1.0 if ou == "over" else -1.0 if ou == "under" else 0.0)

    def anchor(self, leg, sel):
        """(p, source, fit_rmse, reason): sharp reference > goals grid > count grid; p is the no-push chance."""
        ba = leg.get("book_as") or {}
        mid, spec, desc = _mid_of(leg), str(ba.get("specifier") or ""), ba.get("selection_desc")
        sh = self.sharp.get((mid, spec))
        if sh and desc in [d for d, _ in sh] and all(o for _, o in sh):
            k = 2 if mid == "10" else 1
            p, _ = dv.devig_market([o for _, o in sh], family_of(leg), self.methods, k)
            if p:
                return p[[d for d, _ in sh].index(desc)], "sharp", 0.0, None
        if sel is not None and self.gfit is not None:
            p = _p_nopush(self.MM.price(self.gfit, sel))
            if p is not None:
                if self.gfit.fit_rmse > 2 * self.MM.RMSE_MAX:
                    return None, None, None, "grid_inconsistent"
                return p, "grid", self.gfit.fit_rmse, None
        cs = _count_stat(leg)
        ou, L = _ou_of(leg)
        if ou and (cs or mid not in _GROUP_OF_MID or _GROUP_OF_MID.get(mid) != "totals"):
            g = self.cgroups.get((mid, _TOTAL_RX.sub("", spec).strip("&|, ")))
            if g and (2 * L).is_integer():
                mu, d, rmse, _ = g
                po = nb_over_nopush(mu, L, d)
                if po is not None:
                    return (po if ou == "over" else 1 - po), "grid", rmse, None
                return None, None, None, "count_grid_push_only"
            return None, None, None, "single_line_count_market" if not g else "quarter_line"
        if self.gfit is None and sel is not None and self.MM._masks(sel) is not None:
            return None, None, None, "no_goal_grid"
        return None, None, None, "no_fair_source"

    def parts(self, leg, sel, p_ref):
        """(signals {input: value|None}, evidence lines, p_model) for one leg, oriented to the selection
        (positive = this selection more likely). Missing data -> None, never a made-up value."""
        F = self.F
        sig = {k: None for k in INPUTS}
        lines = []
        z_ref = float(_logit(p_ref))
        o_side, o_tot = self.orient(leg, sel)
        S = {}
        mid, spec, desc = F._leg_market(leg)
        if mid:
            try:
                S, _ = F._sources(mid, spec, desc, self.C)
            except Exception:
                S = {}

        def shr(name, k=4.0):
            v, n = S[name]
            return (float(v) * n + p_ref * k) / (n + k), n
        if "recent5" in S and "last6_20" in S:
            sig["form"] = float(_logit(shr("recent5")[0])) - float(_logit(shr("last6_20")[0]))
        if "h2h" in S:
            sig["h2h"] = float(_logit(shr("h2h", 10.0)[0])) - z_ref
        if "xg" in S and "averages" in S:
            sig["xg"] = float(_logit(min(max(S["xg"][0], 0.005), 0.995))) - float(_logit(min(max(S["averages"][0], 0.005), 0.995)))
        if "fd_elo" in S:
            sig["elo"] = float(_logit(min(max(S["fd_elo"][0], 0.005), 0.995))) - z_ref
        sig["streak"] = self._streak(mid, spec, desc, p_ref) if mid else None
        f = self.facts
        if f["ppg"] is not None and o_side:
            sig["position"] = o_side * f["ppg"]
        if f["shot_share"] is not None and (o_side or o_tot):
            sig["shots"] = o_side * f["shot_share"] + o_tot * (f["shot_total_rel"] or 0.0)
        if f["poss"] is not None and o_side:
            sig["possession"] = o_side * f["poss"]
        if f["miss"] is not None and o_side:
            sig["injuries"] = o_side * f["miss"]
        g = group_of(leg)
        if f["ref_cards"] is not None and g == "cards":
            sig["referee"] = o_tot * f["ref_cards"]
        if f["bad_weather"] is not None and g in ("totals", "btts", "corners") and o_tot:
            sig["weather"] = -o_tot * f["bad_weather"]
        p_model, n_model, lab = self._model_chance(leg, sel)
        if p_model is not None:
            sig["model"] = float(_logit(min(max(p_model, 0.005), 0.995))) - z_ref
        labels = (("recent5", "last 5", False), ("last6_20", "matches 6-20", False), ("home_away", "venue split", True),
                  ("season", "season", True), ("h2h", "head-to-head", False), ("league", "league base rate", False),
                  ("averages", "goal averages", True), ("xg", "xG", False), ("fd_goals", "football-data", False),
                  ("corners_long", "corners last 20", False), ("corners_recent", "corners last 5", True),
                  ("corners_specials", "corners specials", True), ("fd_elo", "football-data Elo", False))
        for name, label, ov in labels:
            if name in S:
                v, n = S[name]
                lines.append(make_line(label, max(0.0, min(1.0, float(v))), n, overlaps=ov))
        if p_model is not None:
            lines.append(make_line(f"model ({lab})", p_model, n_model, overlaps=True))
        return sig, lines, p_model

    def _streak(self, mid, spec, desc, p_ref):
        """Mean current run (capped at 5) of this selection winning in each side's latest matches, in today's roles,
        minus the run expected at the price chance. None when the market is not replayable or rows are missing."""
        f = self.F._grader(mid, spec, desc)
        if f is None:
            return None
        runs = []
        for rows, home in ((self.C["past_h"], True), (self.C["past_a"], False)):
            run, ok = 0, False
            for gf, ga, h1, a1, _ in rows[:5]:
                r = f(gf, ga, h1, a1, None, None) if home else f(ga, gf, a1, h1, None, None)
                if r is None or r == -1:
                    break
                ok = True
                if r != 1:
                    break
                run += 1
            if not ok:
                return None
            runs.append(run)
        expected = sum(p_ref ** k for k in range(1, 6))
        return sum(runs) / 2 - expected

    def _model_chance(self, leg, sel):
        """(p, n, label) from the data-chance models: DC / team-rate goal grid (per-league fitted rho and half share)
        for goal markets; negative-binomial team-rate model (per-family fitted dispersion) for count O/U legs."""
        if sel is not None and self.lam is not None and self.MM._masks(sel) is not None:
            fit = self.MM.FixtureFit(lh=self.lam[0], la=self.lam[1], rho=self.rho, h1_share=self.h1 or 0.45,
                                     fit_rmse=0.0, inconsistent=False, n_groups=0, devig_1x2=None, shin_1x2=None)
            p = _p_nopush(self.MM.price(fit, sel))
            if p is not None:
                return p, self.lam_n, self.lam_src
        cs = _count_stat(leg)
        ou, L = _ou_of(leg)
        if cs and ou and (2 * L).is_integer():
            r = self.count_mu(*cs)
            if r:
                d = float(((self.model.get("count_disp") or {}).get(cs[0])) or 0.0)
                po = nb_over_nopush(r[0], L, d)
                if po is not None:
                    return (po if ou == "over" else 1 - po), r[1], f"{cs[0]} rates"
        return None, 0, None


def signals_for_leg(event, leg, p_ref=None, model=None, fd=None):
    """{input: signal or None} for one leg, oriented so positive = this selection more likely (plan §5.3).
    p_ref: the chance the signals are measured against (default the leg's de-vigged price)."""
    if fd is not None:
        leg = dict(leg, fd=fd)
    fx = _Fixture(event, [leg], model)
    sel = fx.sel_by_key.get(leg.get("key"))
    p = _fl(p_ref) or _fl(leg.get("p_mkt")) or 0.5
    return fx.parts(leg, sel, p)[0]


_FIELDS = ("fair_chance", "fair_source", "edge", "uncertainty", "evidence_weight", "evidence_n", "evidence_lines",
           "reliability", "input_moves", "inputs_capped", "selection_k", "selection_basis", "value_z", "n_searched",
           "model_skip_reason", "model_signals")


def _group_weights(model, g):
    """(weights, fitted set) the model uses for group g: fitted weights minus killed inputs; priors when unfitted."""
    m = model or {}
    w = dict(PRIOR_WEIGHTS)
    w.update(((m.get("weights") or {}).get(g)) or {})
    fitted = set(((m.get("fitted") or {}).get(g)) or [])
    for k, st in (((m.get("kill") or {}).get(g)) or {}).items():
        if st == "kill":
            w.pop(k, None)
    return w, fitted


def _fixture_rows(event, legs, model, fx=None):
    """Per leg: dict(p, src, rmse, reason, sig, lines) - the raw, model-weight-free part shared by the live path and
    the nightly replay (so the table is looked up with exactly the estimate it was built from)."""
    fx = fx or _Fixture(event, legs, model)
    out = []
    for leg in legs:
        try:
            sel = fx.sel_by_key.get(leg.get("key"))
            p, src, rmse, reason = fx.anchor(leg, sel)
            if p is None or not (0.0 < p < 1.0):
                out.append({"p": None, "reason": reason or "no_fair_source"})
                continue
            sig, lines, _ = fx.parts(leg, sel, p)
            out.append({"p": float(p), "src": src, "rmse": float(rmse or 0.0), "sig": sig, "lines": lines,
                        "reason": None})
        except Exception as err:                       # one leg must not lose the fixture
            out.append({"p": None, "reason": f"error: {type(err).__name__}"})
    return out


def annotate_legs(event, legs, model):
    """Phase 4 contract: mutate each leg in place with the v7 fields; returns the same list; never raises.
    model: load_model(...) output, or None (priors, no reliability table, no selection correction)."""
    try:
        for leg in legs:
            for k in _FIELDS:
                leg.pop(k, None)
        rows = _fixture_rows(event, legs, model)
        n_s = sum(1 for r in rows if r["p"] is not None)
        m = model or {}
        for leg, r in zip(legs, rows):
            try:
                if r["p"] is None:
                    leg["model_skip_reason"] = r["reason"]
                    continue
                w, fitted = _group_weights(m, group_of(leg))
                f = leg_fields(r["p"], r["src"], leg.get("odds"), family_of(leg), signals=r["sig"], weights=w,
                               fitted=fitted, reliability=m.get("reliability"), scaling=_scaling(m),
                               n_searched=n_s, fit_rmse=r["rmse"], evidence_lines=r["lines"], se_table=m.get("se"),
                               value_corr=m.get("value_sel"))
                if f is None:
                    leg["model_skip_reason"] = "unusable_odds"
                    continue
                leg.update(f)
                leg["model_signals"] = {k: v for k, v in r["sig"].items() if v is not None}
            except Exception as err:
                for k in _FIELDS:
                    leg.pop(k, None)
                leg["model_skip_reason"] = f"error: {type(err).__name__}"
    except Exception as err:
        for leg in legs:
            for k in _FIELDS:
                leg.pop(k, None)
            leg["model_skip_reason"] = f"error: {type(err).__name__}"
    return legs


def _scaling(m):
    s = m.get("selection") or {}
    return {int(k): v for k, v in s.items()} if s else None


MODEL_VERSION = 1


def save_model(model, path):
    """Atomic write: temp file in the same folder, then os.replace."""
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(model, f)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def load_model(path, today=None, max_age_days=3):
    """The nightly model dict, or None when missing, unreadable, the wrong version, fitted after `today` or older than
    max_age_days (today = None skips the age check). Never raises."""
    try:
        with open(path, encoding="utf-8") as f:
            m = json.load(f)
        if not isinstance(m, dict) or m.get("version") != MODEL_VERSION:
            return None
        if today is not None:
            age = (date.fromisoformat(str(today)[:10]) - date.fromisoformat(str(m["as_of"]))).days
            if age < 0 or age > max_age_days:
                return None
        return m
    except Exception:
        return None


# ------------------------------------------------------------------ 8. nightly fit and walk-forward replay

#: Bump when build_day / _Fixture / _fixture_rows change what a cached day holds (this file is not hashed, so
#: edits to the fitting code do not throw away hours of built days).
ROWS_VERSION = 1


def _code_version():
    h = hashlib.sha256(f"v7-rows-{ROWS_VERSION}".encode())
    here = os.path.dirname(os.path.abspath(__file__))
    for name in ("hfpts_pool_v6.py", "hfpts_market_model.py", "hfpts_flags.py",
                 "hfpts_selection_engine.py", "hfpts_devig.py", "hfpts_families.py",
                 os.path.join("settlement", "book_as_grade.py"), os.path.join("settlement", "grading.py")):
        try:
            with open(os.path.join(here, name), "rb") as f:
                h.update(f.read())
        except OSError:
            h.update(name.encode())
    return h.hexdigest()[:16]


def _stat_actual(res, stat, side):
    v = res.get({"sot": "sot"}.get(stat, stat))
    if stat == "sot" and not isinstance(v, dict):
        v = res.get("shots_on_target")
    if not isinstance(v, dict):
        return None
    h, a = _fl(v.get("home")), _fl(v.get("away"))
    if h is None or a is None:
        return None
    return {"home": h, "away": a}.get(side, h + a)


def build_day(date_, pairs, params):
    """One graded day -> rows for the fits. pairs: [(event, result)] (backtest_v6._day_candidates); params: the
    devig / league / dispersion fits made from EARLIER days only (fit_params). Senior pool legs with a settled outcome,
    like backtest_v6.load_days_v6. Returns {legs: {column: list}, devig: [(family, {method: log-loss})], fixtures}."""
    from tools import backtest_v6 as B
    from tools import hfpts_pool_v6 as P
    cols = defaultdict(list)
    mrows, fixtures = [], []
    for ev, res in pairs:
        try:
            legs, _, _ = P.pool_event_v6(ev, None, None, None)
            mr = B._match_result(res)
            for lg in legs:
                lg["outcome"] = B.grade_v6(lg, mr)
            legs = [lg for lg in legs if lg["senior"] and lg["outcome"] is not None]
            if not legs:
                continue
            fxm = _Fixture(ev, legs, params)
            rows = _fixture_rows(ev, legs, params, fxm)
        except Exception as err:
            print(f"[v7] {date_} {ev.get('eventId')}: {type(err).__name__}: {err}", file=sys.stderr)
            continue
        n_s = sum(1 for r in rows if r["p"] is not None)
        fx = P.fixture_of(ev)
        mk = defaultdict(list)
        for lg, r in zip(legs, rows):
            won = {"win": 1.0, "loss": 0.0}.get(lg["outcome"], float("nan"))
            mult = B.leg_mult(lg["outcome"], lg["odds"])
            cols["eid"].append(str(lg["eventId"]))
            cols["mid"].append(_mid_of(lg))
            cols["fam"].append(family_of(lg))
            cols["grp"].append(group_of(lg))
            cols["odds"].append(float(lg["odds"]))
            cols["p"].append(float(lg["p_mkt"]))
            cols["won"].append(won)
            cols["ret"].append(float("nan") if mult is None else mult - 1)
            cols["anchor"].append(float("nan") if r["p"] is None else r["p"])
            cols["src"].append({"grid": 1, "sharp": 2}.get(r.get("src"), 0))
            cols["rmse"].append(float(r.get("rmse") or 0.0))
            cols["ns"].append(n_s)
            cols["reason"].append(r.get("reason") or "")
            sig = r.get("sig") or {}
            cols["sig"].append([float("nan") if sig.get(k) is None else float(sig[k]) for k in INPUTS])
            ew, en = evidence_summary(r.get("lines") or [])
            cols["evw"].append(float("nan") if ew is None else ew)
            cols["evn"].append(float(en))
            g = P.market_group(lg, fx)
            if not isinstance(g, str):
                mk[(lg["mid"], (lg.get("book_as") or {}).get("specifier") or "")].append((g, lg["outcome"], family_of(lg)))
        for members in mk.values():
            odds_t, _, k = members[0][0]
            if k != 1 or len(members) != len(odds_t) or any(o not in ("win", "loss") for _, o, _ in members):
                continue
            wins = [g[1] for g, o, _ in members if o == "win"]
            if len(wins) == 1 and len({g[1] for g, _, _ in members}) == len(odds_t):
                mrows.append((members[0][2], list(odds_t), int(wins[0]), 1))
        hg, ag = res.get("home_goals"), res.get("away_goals")
        h1 = (res.get("home_goals_ht"), res.get("away_goals_ht"))
        st = ev.get("stats") if isinstance(ev.get("stats"), dict) else {}
        lgb = st.get("league") if isinstance(st.get("league"), dict) else {}
        counts = []
        for mid, cs in _STAT_OF_MID.items():
            g = fxm.cgroups.get((mid, ""))
            act = _stat_actual(res, *cs) if g else None
            if g and act is not None:
                counts.append([cs[0], g[0], act])
        gf = fxm.gfit
        fixtures.append({"eid": str(ev.get("eventId")), "league": _league_key(ev), "hg": hg, "ag": ag,
                         "ht": (h1[0] + h1[1]) if None not in h1 else None,
                         "lh": gf.lh if gf else None, "la": gf.la if gf else None,
                         "lg_p1": _fl(lgb.get("goals_p1_avg")), "lg_p2": _fl(lgb.get("goals_p2_avg")),
                         "counts": counts})
    return {"legs": dict(cols), "devig": devig_scores(mrows), "fixtures": fixtures}


def fit_params(days, prior_n_rho=200, prior_n_half=200):
    """Fits the row builder itself needs, from earlier days only: de-vig method per family (whole-market log-loss,
    walk-forward because only earlier days are passed), per-league Dixon-Coles rho (graded scores at market-fitted
    lambdas, shrunk to the pooled rho), first-half share (results WITH half-time goals only; prior = the league block's
    1st/2nd-half averages, else the pooled share) and the count dispersion per stat (count grid mean vs real count)."""
    acc = defaultdict(lambda: defaultdict(lambda: [0, 0.0]))
    for d in days:
        for fam, sc in d.get("devig") or []:
            for m, ll in sc.items():
                c = acc[fam][m]
                c[0] += 1
                c[1] += ll
    chosen, table = choose_from_scores(acc)
    fx = [f for d in days for f in d.get("fixtures") or []]
    pooled_rho, n_all = fit_rho([(f["hg"], f["ag"], f["lh"], f["la"]) for f in fx if f["lh"] and f["hg"] is not None])
    half_all = [(f["ht"], f["hg"] + f["ag"]) for f in fx if f["ht"] is not None and f["hg"] is not None]
    pooled_h1 = fit_half_share(half_all)
    by = defaultdict(list)
    for f in fx:
        by[f["league"]].append(f)
    leagues = {}
    for lg, fs in by.items():
        r, n = fit_rho([(f["hg"], f["ag"], f["lh"], f["la"]) for f in fs if f["lh"] and f["hg"] is not None])
        p1 = [f for f in fs if f["lg_p1"] and f["lg_p2"]]
        prior = (p1[-1]["lg_p1"] / (p1[-1]["lg_p1"] + p1[-1]["lg_p2"])) if p1 else pooled_h1
        hr = [(f["ht"], f["hg"] + f["ag"]) for f in fs if f["ht"] is not None and f["hg"] is not None]
        leagues[lg] = {"rho": round((n * r + prior_n_rho * pooled_rho) / (n + prior_n_rho), 5), "rho_n": n,
                       "h1_share": round(fit_half_share(hr, prior, prior_n_half), 5), "h1_n": len(hr)}
    cd = defaultdict(lambda: ([], []))
    for f in fx:
        for stat, mu, act in f.get("counts") or []:
            cd[stat][0].append(act)
            cd[stat][1].append(mu)
    disp = {s: round(fit_dispersion(a, m), 5) for s, (a, m) in cd.items()}
    return {"devig": {"chosen": chosen, "table": {f: {m: [v[0], round(v[1], 6)] for m, v in t.items()}
                                                  for f, t in table.items()}},
            "leagues": leagues, "leagues_pooled": {"rho": round(pooled_rho, 5), "rho_n": n_all,
                                                   "h1_share": round(pooled_h1, 5), "h1_n": len(half_all)},
            "count_disp": disp}


def _params_key(params):
    return hashlib.sha256(json.dumps(params, sort_keys=True, default=str).encode()).hexdigest()[:12]


def history(data_root, d_from=None, d_to=None, cache_dir=None, log=print):
    """{date: day} for every graded archive date in range (load_days_v6 date and fixture rules), built in date order:
    day D's rows use fit_params of the days before D only. Cached per day under cache_dir (<date>.v7.json.gz, keyed by
    code version + params + input files). Each returned day carries numpy arrays under 'a'."""
    from tools import backtest_v6 as B
    out, taken = {}, set()
    for date_, snap, rp in B._day_files(data_root, d_from, d_to):
        params = fit_params([out[d] for d in sorted(out)])
        key = {"code": _code_version(), "params": _params_key(params), "snapshot": os.path.basename(snap),
               "results": B._file_sig(rp)}
        path = os.path.join(cache_dir, f"{date_}.v7.json.gz") if cache_dir else None
        day = None
        if path and os.path.exists(path):
            try:
                with gzip.open(path, "rt", encoding="utf-8") as f:
                    doc = json.load(f)
                if doc.get("key") == key:
                    day = doc["day"]
            except (OSError, ValueError, EOFError):
                day = None
        if day is None:
            pairs = [(e, r) for e, r in B._day_candidates(date_, snap, rp) if e.get("eventId") not in taken]
            day = {"eids": sorted({str(e.get("eventId")) for e, _ in pairs}), "params": params,
                   "skip": sum(B._regex_senior(e) for e, _ in pairs) < B.MIN_FIXTURES}
            if not day["skip"]:
                day.update(build_day(date_, pairs, params))
            if path:
                os.makedirs(cache_dir, exist_ok=True)
                fd, tmp = tempfile.mkstemp(dir=cache_dir, suffix=".tmp")
                with gzip.open(os.fdopen(fd, "wb"), "wt", encoding="utf-8") as f:
                    json.dump({"key": key, "day": day}, f)
                os.replace(tmp, path)
            log(f"[v7] built {date_}: {len((day.get('legs') or {}).get('eid', []))} legs")
        taken |= set(day.get("eids") or [])
        if day.get("skip"):
            continue
        day["a"] = _arrays(day)
        day.pop("legs", None)
        out[date_] = day
    return out


def _arrays(day):
    L = day["legs"]
    a = {k: np.asarray(L.get(k, []), float) for k in ("odds", "p", "won", "ret", "anchor", "rmse", "evw", "evn")}
    a["src"] = np.asarray(L.get("src", []), int)
    a["ns"] = np.asarray(L.get("ns", []), int)
    for k in ("eid", "mid", "fam", "grp", "reason"):
        a[k] = np.asarray(L.get(k, []), object)
    sig = L.get("sig") or []
    a["sig"] = np.asarray(sig, float).reshape(len(sig), len(INPUTS)) if sig else np.zeros((0, len(INPUTS)))
    return a


def apply_model(model, a):
    """Vectorised leg_fields over one day's rows (same maths; test_apply_model_matches_leg_fields pins it)."""
    n = len(a["p"])
    ok = (a["src"] > 0) & np.isfinite(a["anchor"])
    p0 = np.clip(np.where(ok, a["anchor"], 0.5), EPS, 1 - EPS)
    z0 = _logit(p0)
    moves = np.zeros((n, len(INPUTS)))
    for g in set(a["grp"].tolist()):
        m = ok & (a["grp"] == g)
        if not m.any():
            continue
        w, fitted = _group_weights(model, g)
        for j, k in enumerate(INPUTS):
            wk = w.get(k, 0.0)
            if not wk:
                continue
            s = a["sig"][m, j]
            d = np.where(np.isfinite(s), _expit(z0[m] + wk * np.nan_to_num(s)) - p0[m], 0.0)
            if k not in fitted:
                d = np.clip(d, -UNFITTED_CAP, UNFITTED_CAP)
            moves[m, j] = d
    total = moves.sum(axis=1)
    total = np.where(np.abs(total) > TOTAL_CAP, np.sign(total) * TOTAL_CAP, total)
    p_adj = np.clip(p0 + total, 0.01, 0.99)
    rel = model.get("reliability")
    p_cut, rel_m, rel_n, se_src = p_adj.copy(), np.full(n, np.nan), np.zeros(n), np.zeros(n)
    fams, odds, rmse, src = a["fam"], a["odds"], a["rmse"], a["src"]
    se_t = model.get("se")
    for i in np.flatnonzero(ok):
        if rel:
            r = reliability_cut(rel, fams[i], p_adj[i], odds[i])
            p_cut[i], rel_n[i] = r["p_cut"], r["n"]
            if r["measured"] is not None:
                rel_m[i] = r["measured"]
        s = "sharp" if src[i] == 2 else "grid"
        se_src[i] = se_for(se_t, s, fams[i], odds[i], rmse[i])[0]
        if se_t is None and s == "grid":
            se_src[i] = max(SE_GRID_FLOOR, float(rmse[i]))
    have = rel_n > 0
    se_rel = np.full(n, SE_NO_HISTORY)
    mm = np.nan_to_num(rel_m)
    se_rel[have] = np.sqrt(np.maximum(mm[have] * (1 - mm[have]), 0.01) / rel_n[have])
    se = np.sqrt(se_src ** 2 + se_rel ** 2)
    z = (p_cut * odds - 1) / np.maximum(se * odds, 1e-12)
    vc = model.get("value_sel")
    sc = _scaling(model)
    if vc:
        k = np.array([value_k_for(vc, z[i], odds[i]) if ok[i] else 1.0 for i in range(n)])
    else:
        k = np.array([selection_k_for(sc, c) if c else 1.0 for c in a["ns"]]) if sc else np.ones(n)
    p_fair = np.clip(np.where(k > 1.0, 1.0 - np.minimum(1.0, (1.0 - p_cut) * k), p_cut), 0.01, 0.99)
    nan = np.full(n, np.nan)
    return {"ok": ok, "p_adj": np.where(ok, p_adj, nan), "p_cut": np.where(ok, p_cut, nan),
            "p_fair": np.where(ok, p_fair, nan), "edge": np.where(ok, p_fair * odds - 1, nan),
            "unc": np.where(ok, se * odds, nan), "z": np.where(ok, z, nan)}


def _lifts(model, a):
    """{"group|input": lift} for one day with the day's own (earlier-fitted) weights: log-loss of the anchor alone
    minus with only that input added, on that group's graded legs."""
    out = {}
    ok = (a["src"] > 0) & np.isfinite(a["anchor"]) & np.isfinite(a["won"])
    for g in set(a["grp"][ok].tolist()):
        m = ok & (a["grp"] == g)
        p0, y = a["anchor"][m], a["won"][m]
        base = _logloss(p0, y).mean()
        w, _ = _group_weights(model, g)
        for j, k in enumerate(INPUTS):
            if not w.get(k):
                continue
            s = np.nan_to_num(a["sig"][m, j])
            if not s.any():
                continue
            out[f"{g}|{k}"] = float(base - _logloss(_expit(_logit(p0) + w[k] * s), y).mean())
    return out


def _partials(a, ap, day):
    """Additive per-day pieces of the reliability table, uncertainty table and selection rows, from the day's
    OUT-OF-SAMPLE estimates (made with the model fitted before that day)."""
    m = ap["ok"] & np.isfinite(a["won"])
    idx = np.flatnonzero(m)
    rel = build_reliability([(a["fam"][i], ap["p_adj"][i], a["odds"][i], a["won"][i] == 1.0, a["eid"][i])
                             for i in idx])
    se = se_partial([("sharp" if a["src"][i] == 2 else "grid", a["fam"][i], a["odds"][i], ap["p_cut"][i],
                      a["won"][i] == 1.0, day, a["eid"][i]) for i in idx])
    sel = [(int(a["ns"][i]), float(ap["p_cut"][i]), bool(a["won"][i] == 1.0)) for i in _picked(a, ap)]
    val = [(float(ap["z"][i]), float(a["odds"][i]), float(ap["p_cut"][i]), bool(a["won"][i] == 1.0))
           for i in idx if ap["z"][i] >= 0]
    return {"rel": rel, "se": se, "sel": sel, "val": val}


def fit_model(days, applied, train, params, as_of, l2=50.0, kill_window=60, max_rows=400000):
    """The model used on `as_of`, from `train` dates only. days: history(); applied: {date: walk outputs made with that
    date's own earlier-fitted model} - the reliability table, uncertainty table, selection scaling and kill switch read
    those out-of-sample estimates, never in-sample refits. Input weights: one ridge fit per market group, each fixture
    counting once per group (rows weighted 1 / its legs), shrunk toward PRIOR_WEIGHTS."""
    model = {"version": MODEL_VERSION, "as_of": as_of, "n_days": len(train), "train_days": list(train)}
    model.update(params)
    weights, fitted, prior_only = {}, {}, {}
    if train:
        A = [days[d]["a"] for d in train]
        cat = {k: np.concatenate([x[k] for x in A]) for k in ("anchor", "won", "src", "grp", "eid")}
        sig = np.concatenate([x["sig"] for x in A])
        ok = (cat["src"] > 0) & np.isfinite(cat["anchor"]) & np.isfinite(cat["won"]) & np.isfinite(sig).any(axis=1)
        rng = np.random.default_rng(11)
        for g in GROUPS:
            idx = np.flatnonzero(ok & (cat["grp"] == g))
            if not len(idx):
                continue
            _, inv, cnt = np.unique(cat["eid"][idx], return_inverse=True, return_counts=True)
            sw = 1.0 / cnt[inv]
            if len(idx) > max_rows:                    # memory / time bound on an 8 GB box; weights keep the scale
                keep = np.sort(rng.choice(len(idx), max_rows, replace=False))
                idx, sw = idx[keep], sw[keep] * len(inv) / max_rows
            r = fit_weights_arrays(cat["anchor"][idx], cat["won"][idx], sig[idx], l2=l2, sw=sw)
            weights[g], fitted[g], prior_only[g] = r["weights"], r["fitted"], r["prior_only"]
    model.update(weights=weights, fitted=fitted, prior_only=prior_only)
    lifts = defaultdict(dict)
    for d in train:
        for key, v in (applied.get(d, {}).get("lifts") or {}).items():
            lifts[key][d] = v
    status, ci = kill_switch(lifts, window=kill_window)
    kill = defaultdict(dict)
    for key, st in status.items():
        g, k = key.split("|")
        kill[g][k] = st
    model["kill"] = dict(kill)
    model["kill_ci"] = {k: list(v) for k, v in ci.items()}
    parts = [applied[d]["parts"] for d in train if d in applied]
    model["reliability"] = merge_reliability([p["rel"] for p in parts])
    se = se_from_partials({d: applied[d]["parts"]["se"] for d in train if d in applied})
    model["se"] = se if se["cells"] else None
    sel_rows = [r for p in parts for r in p["sel"]]
    model["selection"] = {str(k): v for k, v in fit_selection_scaling(sel_rows).items()} if sel_rows else {}
    val_rows = [r for p in parts for r in p.get("val", [])]
    model["value_sel"] = fit_value_correction(val_rows) if val_rows else None
    return model


def _picked(a, ap):
    """Per fixture, the graded leg with the largest edge / uncertainty: what a value selector would pick (the rows the
    winner's-curse correction is fitted on)."""
    m = ap["ok"] & np.isfinite(a["won"]) & (np.nan_to_num(ap["unc"]) > 0)
    best = {}
    score = np.full(len(m), -np.inf)
    score[m] = ap["edge"][m] / ap["unc"][m]
    for i in np.flatnonzero(m):
        e = a["eid"][i]
        if e not in best or score[i] > score[best[e]]:
            best[e] = i
    return list(best.values())


def _train_window(dates, d, window_days):
    lo = (date.fromisoformat(d) - timedelta(days=window_days)).isoformat()
    return [x for x in dates if lo <= x < d]


def walk(days, as_of=None, window_days=60, log=print):
    """Walk forward over history() days: for each date D, fit the model on dates before D (within the window) and
    apply it to D. Returns (model for as_of - default the day after the last date, {date: applied})."""
    dates = sorted(d for d in days if as_of is None or d < as_of)
    applied = {}
    for d in dates:
        train = _train_window(dates, d, window_days)
        model = fit_model(days, applied, train, days[d]["params"], d)
        a = days[d]["a"]
        ap = apply_model(model, a)
        ap["lifts"] = _lifts(model, a)
        ap["n_train"] = len(train)
        ap["parts"] = _partials(a, ap, d)
        applied[d] = ap
        log(f"[v7] walk {d}: {len(train)} training days, {int(ap['ok'].sum())} modelled legs")
    end = as_of or ((date.fromisoformat(dates[-1]) + timedelta(days=1)).isoformat() if dates else None)
    params = fit_params([days[x] for x in dates])
    return fit_model(days, applied, _train_window(dates, end, window_days), params, end), applied


def _boot_mean(vals, n_boot=2000, seed=7):
    v = np.asarray(vals, float)
    if len(v) < 2:
        return [None, None]
    rng = np.random.default_rng(seed)
    b = v[rng.integers(0, len(v), (n_boot, len(v)))].mean(axis=1)
    return [float(x) for x in np.percentile(b, [2.5, 97.5])]


def evaluate_walk(applied, days, min_train_days=7, ks=(0.5, 1.0, 1.5, 2.0)):
    """Out-of-sample scoring on dates whose model saw >= min_train_days earlier dates. Per family: mean log-loss of
    the price-only chance (p, proportional de-vig of the leg's own market), the anchor, anchor + inputs, and the final
    fair chance, with the day-bootstrap interval of (fair - price); legs/day passing edge >= k x uncertainty."""
    tests = [d for d in sorted(applied) if applied[d]["n_train"] >= min_train_days]
    rep = {"test_days": tests, "families": {}, "overall": None, "value": {}, "skip_reasons": {}}
    per = defaultdict(lambda: defaultdict(list))
    reasons = Counter()
    for d in tests:
        a, ap = days[d]["a"], applied[d]
        reasons.update(a["reason"][~ap["ok"]].tolist())
        m = ap["ok"] & np.isfinite(a["won"])
        for fam in sorted(set(a["fam"][m].tolist())) + ["ALL"]:
            mm_ = m if fam == "ALL" else m & (a["fam"] == fam)
            if not mm_.any():
                continue
            y = a["won"][mm_]
            row = {"n": int(mm_.sum())}
            for name, q in (("price", a["p"][mm_]), ("anchor", a["anchor"][mm_]), ("adjusted", ap["p_adj"][mm_]),
                            ("cut", ap["p_cut"][mm_]), ("fair", ap["p_fair"][mm_])):
                row[name] = float(_logloss(q, y).mean())
            row["won"] = float(y.mean())
            row["claimed_fair"] = float(ap["p_fair"][mm_].mean())
            per[fam][d] = row
    for fam, by in per.items():
        n = sum(r["n"] for r in by.values())
        agg = {k: sum(r[k] * r["n"] for r in by.values()) / n for k in ("price", "anchor", "adjusted", "cut", "fair",
                                                                        "won", "claimed_fair")}
        diffs = [r["fair"] - r["price"] for r in by.values()]
        agg.update(n=n, days=len(by), fair_minus_price=agg["fair"] - agg["price"],
                   fair_minus_price_ci95_days=_boot_mean(diffs))
        if fam == "ALL":
            rep["overall"] = agg
        else:
            rep["families"][fam] = agg
    for k in ks:
        legs, fixt, won, ret, odds, pred = [], [], [], [], [], []
        for d in tests:
            a, ap = days[d]["a"], applied[d]
            m = ap["ok"] & (ap["edge"] >= k * ap["unc"])
            legs.append(int(m.sum()))
            fixt.append(len(set(a["eid"][m].tolist())))
            g = m & np.isfinite(a["won"])
            won += a["won"][g].tolist()
            pred += ap["p_fair"][g].tolist()
            r = m & np.isfinite(a["ret"])
            ret += a["ret"][r].tolist()
            odds += a["odds"][m].tolist()
        rep["value"][str(k)] = {"legs_per_day": float(np.mean(legs)) if legs else 0.0,
                                "fixtures_per_day": float(np.mean(fixt)) if fixt else 0.0,
                                "graded_legs": len(won), "win_rate": float(np.mean(won)) if won else None,
                                "claimed": float(np.mean(pred)) if pred else None,
                                "flat_return": float(np.mean(ret)) if ret else None,
                                "mean_odds": float(np.mean(odds)) if odds else None}
    rep["skip_reasons"] = dict(reasons.most_common())
    return rep


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m tools.hfpts_model_v7")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("fit", "validate"):
        s = sub.add_parser(name)
        s.add_argument("--data-root", required=True)
        s.add_argument("--cache-dir", help="per-day model-row cache (default <data-root>/learning/v7_days)")
        s.add_argument("--window-days", type=int, default=60)
        s.add_argument("--from", dest="d_from")
        s.add_argument("--min-days", type=int, default=0)
        if name == "fit":
            s.add_argument("--as-of", required=True)
            s.add_argument("--out", required=True)
        else:
            s.add_argument("--out", help="report JSON path")
            s.add_argument("--min-train-days", type=int, default=7)
    a = ap.parse_args(argv)
    cache = a.cache_dir or os.path.join(a.data_root, "learning", "v7_days")
    if a.cmd == "fit":
        as_of = date.fromisoformat(a.as_of).isoformat()
        d_to = (date.fromisoformat(as_of) - timedelta(days=1)).isoformat()
        days = history(a.data_root, a.d_from, d_to, cache)
        if len(days) < a.min_days:
            print(f"not written: {len(days)} usable days < --min-days {a.min_days}; {a.out} left as it was")
            return 0
        model, applied = walk(days, as_of=as_of, window_days=a.window_days)
        model["report"] = evaluate_walk(applied, days)
        save_model(model, a.out)
        print(f"wrote {a.out} ({model['n_days']} training days)")
    else:
        days = history(a.data_root, a.d_from, None, cache)
        model, applied = walk(days, window_days=a.window_days)
        rep = evaluate_walk(applied, days, a.min_train_days)
        rep["final_kill"] = model.get("kill")
        rep["final_weights"] = model.get("weights")
        rep["final_fitted"] = model.get("fitted")
        rep["devig"] = model.get("devig")
        rep["leagues_pooled"] = model.get("leagues_pooled")
        rep["count_disp"] = model.get("count_disp")
        rep["selection"] = model.get("selection")
        rep["value_sel"] = model.get("value_sel")
        txt = json.dumps(rep, indent=1, default=str)
        if a.out:
            os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
            with open(a.out, "w", encoding="utf-8") as f:
                f.write(txt)
            print(f"wrote {a.out}")
        else:
            print(txt)
    return 0


if __name__ == "__main__":
    sys.exit(main())
