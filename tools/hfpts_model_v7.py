"""v7 probability model (plan §5): price anchor, fitted goals/count models, capped input corrections, reliability table.

Pure functions, no I/O, nothing wired into the live engine yet (Phase 4 selects on top of this). Each block is
independent so Phase 4 can call only what it needs.

  1. choose_devig_methods   margin removal per market family, by log-loss on graded legs (§5.1)
  2. fit_dc / dc_lambdas    Dixon-Coles attack/defence strengths with time decay, per league (§5.2)
     fit_half_share         fitted share of goals scored in the first half (replaces the hand-set 45/55)
     shrunk_rate / count_lambda / nb_over / fit_dispersion
                            corners, cards, shots, fouls, offsides: team rate x opponent allowed rate / league rate
  3. adjust                 price chance + capped input corrections: each unfitted input <= +/-1.5 pts, total
                            <= +/-6 pts (§5.3, decision D4)
     fit_weights            ridge logistic regression with the price as a fixed offset
     input_lifts / kill_switch
                            per-input daily log-loss lift vs price alone; weight -> 0 when the 60-day interval is < 0
  4. build_reliability / reliability_cut
                            "legs like this won X of N" by family x win-chance bin x price band; estimates above the
                            measured rate are cut to it (§5.5)
  5. fit_selection_scaling / selection_k_for
                            winner's-curse correction that grows with the number of candidates searched (§5.6)
"""
from __future__ import annotations

import math
from collections import defaultdict

import numpy as np
from scipy.optimize import minimize
from scipy.special import gammaln

try:
    from tools import hfpts_devig as dv
except ImportError:                      # run as a script
    import hfpts_devig as dv

EPS = 1e-6
UNFITTED_CAP = 0.015       # max |win-chance change| from one input with no fitting history (1.5 points)
TOTAL_CAP = 0.06           # max |win-chance change| from all inputs together (6 points)
INPUTS = ("elo", "xg", "form", "streak", "position", "shots", "possession", "injuries", "referee", "weather", "h2h")


def _logit(p):
    p = np.clip(np.asarray(p, float), EPS, 1 - EPS)
    return np.log(p / (1 - p))


def _expit(z):
    return 1.0 / (1.0 + np.exp(-np.asarray(z, float)))


def _logloss(p, y):
    p = np.clip(np.asarray(p, float), EPS, 1 - EPS)
    y = np.asarray(y, float)
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))


# ------------------------------------------------------------------ 1. margin removal

def choose_devig_methods(rows, min_n=300, min_gain=0.0005):
    """Pick the margin-removal method per family by multi-outcome log-loss.

    rows: (family, odds_list, winner_index, k) with k = winners per market (1; 2 for Double Chance, where winner_index
    is ignored and the row must carry the list of winning indices instead - such markets are skipped here).
    A method replaces proportional only when it beats it by >= min_gain nats per market on >= min_n markets.
    Returns ({family: method}, table) where table[family][method] = (n, mean log-loss)."""
    acc = defaultdict(lambda: defaultdict(lambda: [0, 0.0]))
    for fam, odds, win, k in rows:
        if k != 1 or not isinstance(win, int):
            continue
        for m in dv.METHODS:
            p = dv.devig(odds, m, 1)
            if p is None:
                continue
            cell = acc[fam][m]
            cell[0] += 1
            cell[1] += -math.log(max(p[win], EPS))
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


def _fit_dc_pb(matches, as_of_ordinal, xi=0.0019, min_matches=60):
    """Same contract as _fit_dc_scipy, fitted with penaltyblog's DixonColesGoalModel (fitted model only: its
    create_dixon_coles_grid helper is NOT used, see docs/evidence/PENALTYBLOG_EVALUATION_2026-10-04.md)."""
    import penaltyblog as pb
    ms = [m for m in matches if m[4] < as_of_ordinal]
    if len(ms) < min_matches:
        return None
    w = np.exp(-xi * (as_of_ordinal - np.array([m[4] for m in ms], float)))
    mod = pb.models.DixonColesGoalModel([m[2] for m in ms], [m[3] for m in ms], [m[0] for m in ms],
                                        [m[1] for m in ms], weights=w)
    mod.fit()
    pr = {k: float(v) for k, v in mod.params.items()}
    teams = sorted({m[0] for m in ms} | {m[1] for m in ms})
    return {"teams": teams, "attack": {t: pr[f"attack_{t}"] for t in teams}, "defence": {t: pr[f"defence_{t}"] for t in teams},
            "home_adv": pr["home_advantage"], "rho": pr["rho"], "base": 0.0, "n": len(ms), "source": "penaltyblog"}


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


def dc_cross_check(matches, as_of_ordinal, xi=0.0019, min_matches=60):
    """Max |lambda difference| over all team pairs between the penaltyblog and scipy fits (None if either cannot fit).
    A large value means one of the two fits is off for that league: the caller should not trust the league's grid."""
    a = _fit_dc_pb(matches, as_of_ordinal, xi, min_matches)
    b = _fit_dc_scipy(matches, as_of_ordinal, xi, min_matches)
    if not a or not b:
        return None
    worst = 0.0
    for h in a["teams"]:
        for t in a["teams"]:
            if h != t:
                la, lb = dc_lambdas(a, h, t), dc_lambdas(b, h, t)
                worst = max(worst, abs(la[0] - lb[0]), abs(la[1] - lb[1]))
    return worst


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


def fit_half_share(half_rows, prior_share=0.45, prior_n=200):
    """First-half share of goals from (first_half_goals, full_time_goals) rows, shrunk toward the prior with prior_n goals."""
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


def nb_over(mu, line, disp, kmax=80):
    """P(count > line) for a half line (e.g. 9.5) or P(count >= ceil) generally; whole lines return P(count > line)."""
    lo = math.floor(line) + 1
    return max(0.0, min(1.0, 1.0 - sum(nb_pmf(k, mu, disp) for k in range(0, lo))))


def fit_dispersion(counts, means):
    """Method-of-moments NB dispersion: sum((x-mu)^2 - mu) / sum(mu^2), floored at 0."""
    c, m = np.asarray(counts, float), np.asarray(means, float)
    if len(c) < 30:
        return 0.0
    return float(max(0.0, np.sum((c - m) ** 2 - m) / max(np.sum(m ** 2), 1e-9)))


# ------------------------------------------------------------------ 3. capped input corrections

def adjust(p_price, signals, weights, fitted=None, unfitted_cap=UNFITTED_CAP, total_cap=TOTAL_CAP):
    """Price chance + capped corrections.

    signals: {input: standardised signal}; weights: {input: log-odds weight per signal unit}; fitted: set of inputs that
    have a fitted weight (all others are treated as priors and clamped to +/-unfitted_cap).
    Each input's correction is its change in win chance when added on the log-odds scale; unfitted inputs are clamped to
    +/-1.5 pts, the sum to +/-6 pts (every contribution is scaled down proportionally when the total is clamped, so the
    report's "inputs that moved it" adds up). Returns (p_adjusted, {input: points}, capped_flag)."""
    fitted = fitted or set()
    base = float(np.clip(p_price, EPS, 1 - EPS))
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
    total = sum(moves.values())
    capped = False
    if abs(total) > total_cap:
        scale = total_cap / abs(total)
        moves = {k: v * scale for k, v in moves.items()}
        total, capped = math.copysign(total_cap, total), True
    p = float(np.clip(base + total, 0.01, 0.99))
    return p, moves, capped


def fit_weights(rows, inputs=INPUTS, l2=50.0):
    """Ridge logistic regression with logit(price) as a fixed offset.

    rows: (p_price, won, {input: signal}) - win/lose only, caller drops pushes. Missing signals count as 0.
    l2: penalty on the sum of squared weights, in units of rows (50 ~ a prior worth 50 legs of zero effect).
    Returns {"weights": {input: w}, "n": n, "lift": mean log-loss gain per leg vs price alone, "fitted": [inputs with data]}"""
    if not rows:
        return {"weights": {}, "n": 0, "lift": 0.0, "fitted": []}
    p0 = np.array([r[0] for r in rows], float)
    y = np.array([1.0 if r[1] else 0.0 for r in rows])
    X = np.array([[(r[2].get(k) if r[2].get(k) is not None else 0.0) for k in inputs] for r in rows], float)
    have = (np.abs(X) > 0).sum(axis=0)
    off = _logit(p0)

    def f(w):
        z = off + X @ w
        pz = _expit(z)
        loss = _logloss(pz, y).sum() + l2 * np.sum(w ** 2)
        grad = X.T @ (pz - y) + 2 * l2 * w
        return loss, grad

    res = minimize(f, np.zeros(len(inputs)), jac=True, method="L-BFGS-B")
    w = np.where(have >= 30, res.x, 0.0)             # an input seen on < 30 legs keeps zero weight
    base_ll = _logloss(p0, y).mean()
    new_ll = _logloss(_expit(off + X @ w), y).mean()
    return {"weights": {k: float(v) for k, v in zip(inputs, w) if v != 0.0}, "n": len(rows),
            "lift": float(base_ll - new_ll), "fitted": [k for k, h in zip(inputs, have) if h >= 30]}


def input_lifts(days, weights, inputs=INPUTS):
    """Per-input daily lift: days = {date: [(p_price, won, signals), ...]}. For each input, lift(day) = mean log-loss of
    price alone minus mean log-loss with ONLY that input added (uncapped, log-odds scale). Returns {input: {date: lift}}."""
    out = {k: {} for k in inputs if weights.get(k)}
    for d, rows in days.items():
        if not rows:
            continue
        p0 = np.array([r[0] for r in rows], float)
        y = np.array([1.0 if r[1] else 0.0 for r in rows])
        base = _logloss(p0, y).mean()
        for k in out:
            s = np.array([(r[2].get(k) or 0.0) for r in rows], float)
            out[k][d] = float(base - _logloss(_expit(_logit(p0) + weights[k] * s), y).mean())
    return out


def kill_switch(lifts, window=60, n_boot=2000, seed=7):
    """Inputs whose 60-day lift interval sits entirely below zero (day-level bootstrap, 95%) are switched off.

    lifts: output of input_lifts. Returns ({input: 'keep'|'kill'|'thin'}, {input: (lo, hi, n_days)}); 'thin' (< 10 days)
    keeps the weight (no evidence either way) but is reported."""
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


# ------------------------------------------------------------------ 4. reliability table

PRICE_BANDS = (1.0, 1.2, 1.3, 1.5, 1.8, 2.2, 3.0, math.inf)


def _band(odds):
    for lo, hi in zip(PRICE_BANDS, PRICE_BANDS[1:]):
        if lo <= odds < hi:
            return f"[{lo:g},{hi:g})"
    return f"[{PRICE_BANDS[0]:g},{PRICE_BANDS[1]:g})"


def _bin(p, width=0.05):
    return min(int(p / width), int(1 / width) - 1)


def build_reliability(rows, width=0.05):
    """rows: (family, p_estimate, odds, won) for graded win/lose legs. Cells keyed (family, bin, band) plus pooled
    cells keyed (None, bin, band) and (None, bin, None)."""
    cells = defaultdict(lambda: [0, 0])
    for fam, p, odds, won in rows:
        b, pb = _bin(p, width), _band(float(odds))
        for key in ((fam, b, pb), (None, b, pb), (None, b, None)):
            cells[key][0] += 1
            cells[key][1] += 1 if won else 0
    return {"width": width, "cells": {k: tuple(v) for k, v in cells.items()}}


def reliability_cut(table, family, p, odds, min_n=100):
    """Apply the table to one leg. Returns {p_cut, measured, n, source, text}.
    Lookup order: own family cell -> pooled over families in the same price band ('borrowed', flagged) -> pooled bin only.
    The estimate is cut to the measured rate only when the measured rate is lower (never raised: a thin cell must not
    manufacture confidence)."""
    b, pb = _bin(p, table["width"]), _band(float(odds))
    for src, key in (("own", (family, b, pb)), ("borrowed", (None, b, pb)), ("pooled", (None, b, None))):
        n_win = table["cells"].get(key)
        if n_win and n_win[0] >= min_n:
            n, w = n_win
            m = w / n
            return {"p_cut": min(p, m), "measured": m, "n": n, "source": src,
                    "text": f"legs like this won {m * 100:.0f}% of {n}" + ("" if src == "own" else f" ({src} history)")}
    return {"p_cut": p, "measured": None, "n": 0, "source": "none", "text": "no comparable history"}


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


# ------------------------------------------------------------------ 6. leg assembly (fields Phase 4 reads)

def make_line(label, rate, n, prior_n=10):
    """One non-overlapping evidence line: weight n/(n+prior_n) so 3 matches count far less than 30 (plan 5.4)."""
    n = int(n or 0)
    return {"label": label, "text": f"{label}: {rate * 100:.0f}% over {n}", "weight": n / (n + prior_n), "n": n,
            "rate": float(rate)}


def evidence_summary(lines):
    """(evidence_weight, evidence_n): weighted mean of the lines' rates (0..1) and the effective number of matches."""
    ls = [x for x in lines if x.get("n")]
    if not ls:
        return None, 0
    tw = sum(x["weight"] for x in ls)
    return sum(x["weight"] * x["rate"] for x in ls) / tw, sum(x["n"] for x in ls)


SE_SHARP, SE_GRID_FLOOR, SE_NO_HISTORY = 0.01, 0.015, 0.03


def leg_fields(p_fair, fair_source, odds, family, signals=None, weights=None, fitted=None, reliability=None,
               scaling=None, n_searched=None, fit_rmse=None, evidence_lines=None):
    """Assemble the fields Phase 4's selector reads for one leg.

    p_fair: price-anchored chance (sharp de-vig where available, else the fixture score grid fitted to all prices).
    Steps: capped input moves -> reliability cut (never raises) -> winner's-curse shrink for n_searched candidates.
    edge = fair_chance * odds - 1; uncertainty = standard error of fair_chance * odds (EV units, so a required edge of
    k x uncertainty is directly comparable). Returns None when p_fair or odds are unusable (the leg is not a candidate)."""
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
    k = selection_k_for(scaling, n_searched) if n_searched else 1.0
    if k > 1.0:
        p = 1.0 - min(1.0, (1.0 - p) * k)
    p = float(np.clip(p, 0.01, 0.99))
    se_src = SE_SHARP if fair_source == "sharp" else max(SE_GRID_FLOOR, float(fit_rmse or 0.0))
    m, n = rel["measured"], rel["n"]
    se_rel = math.sqrt(max(m * (1 - m), 0.01) / n) if (m is not None and n) else SE_NO_HISTORY
    se = math.sqrt(se_src ** 2 + se_rel ** 2 + (sum(abs(v) for v in moves.values()) / 2) ** 2)
    ew, en = evidence_summary(evidence_lines or [])
    return {"fair_chance": p, "fair_source": fair_source, "edge": p * odds - 1.0, "uncertainty": se * odds,
            "evidence_weight": ew, "evidence_n": en, "evidence_lines": list(evidence_lines or []),
            "reliability": {"won": m, "n": n, "flagged": rel["source"] != "own", "text": rel["text"]},
            "input_moves": [{"input": k_, "pts": round(v * 100, 3)} for k_, v in moves.items()],
            "inputs_capped": capped, "selection_k": k, "n_searched": n_searched}
