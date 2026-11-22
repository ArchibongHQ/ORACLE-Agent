"""Correct-score model "DC-DI" (plan PR 3c): Dixon-Coles grid with Karlis-Ntzoufras diagonal inflation.

The score grid is the one goals model behind every goal-type story (GOALS, BTTS, TEAM_GOALS, RESULT_HANDICAP, HALVES,
CORRECT_SCORE) in tools/hfpts_stats_story.py.

Model ladder (chosen per league by walk-forward log-loss; the contract's slips.stats.cs_model names the one used):
  M0  Dixon-Coles on the stats-first rates, rho = -0.13 (no fitting)
  M1  calibrated rates  log lh = c0 + c_h + beta*log lh_stats,  log la = c0 + beta*log la_stats,  plus per-league rho
  M2  M1 plus diagonal inflation: P = (1 - p)*DC + p*theta_k on 0-0 / 1-1 / 2-2  (p <= 0.15, theta on the simplex)
Fitting: time-weighted NLL (w = exp(-xi*age_days)) over matches dated before as_of, scipy L-BFGS-B on transformed
parameters (rho = -0.3 + 0.4*expit, p = 0.15*expit, theta = softmax). Each league is shrunk to the pooled fit with
weight n/(n + 300); a league with fewer than 300 matches uses the pooled fit.

The stats-first rates (lh_stats, la_stats) are venue attack x opponent venue defence x league average (goals blended
50/50 with hybrid xG, shrunk to the league by n/(n+6), rest factor capped at +/-5%), from tools/football_data_features
venue blocks built ONLY from matches before kickoff (history_rows rebuilds them match by match for the walk-forward).

Pricing: any leg that settles on the score is priced by grading it (tools/settlement/book_as_grade) on every grid
cell, so the model and the settlement rule can never disagree. Half-time markets use the half tensor
P(h1, a1, h2, a2) = G(h, a) * Binom(h1; h, s1) * Binom(a1; a, s1): each goal falls in the first half with chance s1,
so the full-time grid (and its diagonal inflation) is kept exactly.

CLI (data is never a blocker: with no football-data history it prints why and exits 0):
  python -m tools.hfpts_cs_model eval --data-root .tmp --out .tmp/cs_eval.json
  python -m tools.hfpts_cs_model fit --as-of 2026-11-21 --out .tmp/cs_model.json [--data-root .tmp]
"""
from __future__ import annotations

import argparse
import itertools
import json
import math
import os
from collections import defaultdict, deque
from datetime import date, timedelta
from pathlib import Path

import numpy as np
from scipy.optimize import minimize
from scipy.special import expit, gammaln, logit, pdtr
from scipy.stats import binom

from tools import football_data_features as fdf
from tools.hfpts_devig import devig
from tools.hfpts_market_model import _clean_grid
from tools.hfpts_model_v7 import count_lambda, fit_half_share, shrunk_rate
from tools.oracle_verify.grid import dc_grid
from tools.settlement import grading
from tools.settlement.book_as_grade import grade_book_as

M = 10                                  # goals 0..10 per team
DIAG = ((0, 0), (1, 1), (2, 2))
M0 = {"c0": 0.0, "c_h": 0.0, "beta": 1.0, "rho": -0.13, "p": 0.0, "theta": [1 / 3] * 3}
P_MAX, RHO_LO, RHO_HI = 0.15, -0.3, 0.1
N0 = 300                                # pooled-shrink prior / minimum league size for its own fit
XI_DEFAULT, XI_GRID = 0.0019, (0.001, 0.0019, 0.003, 0.0065)
SHRINK_N = 6                            # rates shrunk to the league mean by n / (n + 6)
REST_CAP = 0.05
H1_SHARE = 0.45
LEAGUE_WINDOW, LEAGUE_PRIOR_N = 760, 50  # league averages: last 760 matches, shrunk to defaults with 50 matches
SE_FLOOR = 0.005                        # cs_pick: floor on the standard error of a cell chance
CS_DISAGREE = math.log(1.5)             # cs_pick: skip a cell when |log(p / p_mkt)| exceeds this
PROMOTE_SHARE = 0.70
# per team per match; goals by venue
LEAGUE_DEFAULTS = {"goals_home": 1.45, "goals_away": 1.20, "corners": 4.75, "shots": 12.5, "shots_on_target": 4.3,
                   "fouls": 11.5, "cards": 2.1, "offsides": 2.0}
DEFAULT_OUT = Path(__file__).resolve().parent.parent / ".tmp" / "cs_model.json"


# ------------------------------------------------------------------ grid
def di_grid(lh, la, rho, p_infl=0.0, theta=(1 / 3, 1 / 3, 1 / 3)):
    """Normalised 11x11 DC-DI grid G[home goals, away goals]."""
    G = _clean_grid(dc_grid(lh, la, rho, M))
    if p_infl:
        G = (1.0 - p_infl) * G
        for k, (i, j) in enumerate(DIAG):
            G[i, j] += p_infl * theta[k]
    return G


def calibrated(lh_s, la_s, prm):
    """(lh, la) after the M1/M2 rate calibration (identity for M0)."""
    lh = math.exp(prm["c0"] + prm["c_h"] + prm["beta"] * math.log(max(lh_s, 1e-6)))
    la = math.exp(prm["c0"] + prm["beta"] * math.log(max(la_s, 1e-6)))
    return lh, la


def grid_for(lh_s, la_s, prm=None):
    """(grid, (lh, la)) for stats-first rates and one parameter set (None = M0)."""
    prm = prm or M0
    lh, la = calibrated(lh_s, la_s, prm)
    return di_grid(lh, la, prm["rho"], prm.get("p", 0.0), prm.get("theta") or M0["theta"]), (lh, la)


_FT_CELLS = [(h, a) for h in range(M + 1) for a in range(M + 1)]
# (h1, a1, h2, a2) with h1 + h2 <= M and a1 + a2 <= M: every split of every full-time grid cell, no truncation
_HALF_CELLS = [(h1, a1, h2, a2) for h1, a1, h2, a2 in itertools.product(range(M + 1), repeat=4)
               if h1 + h2 <= M and a1 + a2 <= M]
_HC = np.array(_HALF_CELLS)
_H_FT, _A_FT = _HC[:, 0] + _HC[:, 2], _HC[:, 1] + _HC[:, 3]


def half_tensor(G, s1=H1_SHARE):
    """P(h1, a1, h2, a2) in _HALF_CELLS order: G(h, a) * Binom(h1; h, s1) * Binom(a1; a, s1), renormalised."""
    t = G[_H_FT, _A_FT] * binom.pmf(_HC[:, 0], _H_FT, s1) * binom.pmf(_HC[:, 1], _A_FT, s1)
    return t / t.sum()


# ------------------------------------------------------------------ pricing by the settlement rule
_OUT_W = {"win": 1.0, "half-win": 0.5}
_OUT_P = {"push": 1.0, "half-win": 0.5, "half-loss": 0.5}
_MASKS: dict = {}


def _book_key(b):
    return str(b.get("market_name") or ""), str(b.get("specifier") or ""), str(b.get("selection_desc") or "")


def masks_by_grading(b, results, cache_key=None):
    """(W, P) indicator vectors (half-win = 0.5 W + 0.5 P) of a book_as over a list of MatchResults, or (None, reason)
    when the grader refuses any of them. Cached by cache_key."""
    if cache_key is not None and cache_key in _MASKS:
        return _MASKS[cache_key]
    W, P, out = np.zeros(len(results)), np.zeros(len(results)), None
    for i, r in enumerate(results):
        g, why = grade_book_as(b, r)
        if g is None:
            out = (None, why)
            break
        W[i], P[i] = _OUT_W.get(g.outcome, 0.0), _OUT_P.get(g.outcome, 0.0)
    out = out or (W, P)
    if cache_key is not None:
        _MASKS[cache_key] = out
    return out


_FT_RESULTS = [grading.MatchResult(home_goals=h, away_goals=a) for h, a in _FT_CELLS]
_HALF_RESULTS = [grading.MatchResult(home_goals=h1 + h2, away_goals=a1 + a2, home_goals_ht=h1, away_goals_ht=a1)
                 for h1, a1, h2, a2 in _HALF_CELLS]


def goal_masks(book_as):
    """("ft" | "half", W, P) for a leg settled on the score, or (None, reason)."""
    b = dict(book_as or {})
    k = _book_key(b)
    W, P = masks_by_grading(b, _FT_RESULTS, ("ft",) + k)
    if W is not None:
        return "ft", W, P
    W, P2 = masks_by_grading(b, _HALF_RESULTS, ("half",) + k)
    return ("half", W, P2) if W is not None else (None, None, P2)


def price_goal(G, book_as, s1=H1_SHARE):
    """(p_win, p_push) unconditional from grid G, or (None, reason)."""
    kind, W, P = goal_masks(book_as)
    if kind is None:
        return None, P
    g = G.ravel() if kind == "ft" else half_tensor(G, s1)
    return (float(W @ g), float(P @ g)), None


def cs_pick(grid, cs_legs, k=1.0, lo=1.30, hi=15.0, s1=H1_SHARE, allowed=None):
    """Value pick in one correct-score / Multiscore book (plan PR 3c): power de-vig of the WHOLE book (cs_legs = every
    outcome of one market), skip cells where |log(p / p_mkt)| > log 1.5, score = p*odds - 1 - k*odds*se_p (se_p: half
    the spread of the three de-vig methods with half the model-vs-market gap, floor SE_FLOOR) among legs priced lo..hi;
    ties -> higher p. allowed (selection_desc set) limits the candidates, not the de-vig. No value gate (owner 21 Nov): a negative score still picks. Returns (leg copy with cs_* fields,
    None) or (None, 'no value: ...') only when no cell is in band and within x1.5 of the market."""
    try:
        odds = [float(l["odds"]) for l in cs_legs]
    except (KeyError, TypeError, ValueError):
        return None, "no value: correct-score book has an unusable price"
    alts = [devig(odds, m, 1) for m in ("power", "proportional", "shin")]
    pw = alts[0]
    if pw is None:
        return None, "no value: correct-score book cannot be de-vigged"
    best = None
    for i, leg in enumerate(cs_legs):
        pr, _ = price_goal(grid, leg.get("book_as") or {}, s1)
        o = odds[i]
        if allowed is not None and (leg.get("book_as") or {}).get("selection_desc") not in allowed:
            continue                                          # not a usable pool leg; still counted in the de-vig
        if pr is None or not lo <= o <= hi or pr[0] <= 0:
            continue
        p = pr[0]
        if abs(math.log(p / pw[i])) > CS_DISAGREE:
            continue
        got = [a[i] for a in alts if a]
        se = max(SE_FLOOR, math.sqrt(((max(got) - min(got)) / 2) ** 2 + ((p - pw[i]) / 2) ** 2))
        score = p * o - 1 - k * o * se
        if best is None or (score, p) > (best[0], best[1]):
            best = (score, p, i, se)
    if best is None:
        return None, "no value: no correct-score cell in band within x1.5 of the market"
    score, p, i, se = best
    # Owner 21 Nov: no EV gate on Correct Score either - the best-ranked cell is picked even when its score is <= 0;
    # value shows only as the +EV badge downstream.
    return dict(cs_legs[i], cs_score=score, cs_p=p, cs_p_mkt=pw[i], cs_se=se), None


# ------------------------------------------------------------------ stats-first rates
def rest_factor(rest):
    """Capped (+/-5%) rest/congestion multiplier: +1% per rest day above 4 (days counted up to 7, down to 1),
    -1% per match above 3 in the previous 14 days. A heuristic, logged, not fitted."""
    rest = rest or {}
    f, d, m14 = 1.0, rest.get("days_since_last"), rest.get("matches_prev_14d")
    if isinstance(d, (int, float)):
        f += 0.01 * (min(max(d, 1.0), 7.0) - 4.0)
    if isinstance(m14, (int, float)):
        f -= 0.01 * max(0.0, m14 - 3)
    return min(1.0 + REST_CAP, max(1.0 - REST_CAP, f))


def blended(block, goals_key, xg_key):
    """(rate, n): goals mean blended with the hybrid xG mean when the block has xG (xg_src != 'none'). The xG weight
    is the block's `xg_w` (the sidecar rows: 0.5 real, 0.25 proxy, 0.125 mirrored proxy; legacy E9), else 0.5."""
    lt = (block or {}).get("last10") or {}
    g, n = lt.get(goals_key), lt.get(goals_key + "_n") or 0
    if g is None:
        return None, 0
    x = lt.get(xg_key)
    if x is not None and lt.get("xg_src", "none") != "none":
        w = lt.get("xg_w")
        w = 0.5 if not isinstance(w, (int, float)) else min(1.0, max(0.0, float(w)))
        g = (1.0 - w) * g + w * x
    return g, n


def league_avg(cs_params, div):
    """Per-team league averages: the fit file's league entry, else LEAGUE_DEFAULTS."""
    got = (((cs_params or {}).get("leagues") or {}).get(str(div)) or {}).get("avg") or {}
    return {k: float(got.get(k) or v) for k, v in LEAGUE_DEFAULTS.items()}


def stats_lambdas(row, avg=None):
    """(lh_stats, la_stats, info) from a features row (venue_home / venue_away blocks), or None without goals data.
    lh = shrunk home attack (at home) x shrunk away defence (away) / league home average; la likewise."""
    avg = avg or dict(LEAGUE_DEFAULTS)
    H, A = row.get("venue_home") or {}, row.get("venue_away") or {}
    gh, ga = avg["goals_home"], avg["goals_away"]
    (ah, n1), (da, n2) = blended(H, "gf", "xg_for"), blended(A, "ga", "xg_against")
    (aa, n3), (dh, n4) = blended(A, "gf", "xg_for"), blended(H, "ga", "xg_against")
    if None in (ah, da, aa, dh):
        return None
    fh, fa = rest_factor(H.get("rest")), rest_factor(A.get("rest"))
    lh = count_lambda(shrunk_rate(ah, n1, gh, SHRINK_N), shrunk_rate(da, n2, gh, SHRINK_N), gh) * fh
    la = count_lambda(shrunk_rate(aa, n3, ga, SHRINK_N), shrunk_rate(dh, n4, ga, SHRINK_N), ga) * fa
    return max(lh, 0.05), max(la, 0.05), {"rest_home": round(fh, 4), "rest_away": round(fa, 4)}


# ------------------------------------------------------------------ fitting
def _transform(th, model):
    c0, ch, beta = float(th[0]), float(th[1]), float(th[2])
    rho = RHO_LO + (RHO_HI - RHO_LO) * float(expit(th[3]))
    if model == "M2":
        e = np.exp([th[5], th[6], 0.0] - np.max([th[5], th[6], 0.0]))
        return {"c0": c0, "c_h": ch, "beta": beta, "rho": rho, "p": P_MAX * float(expit(th[4])),
                "theta": (e / e.sum()).tolist()}
    return {"c0": c0, "c_h": ch, "beta": beta, "rho": rho, "p": 0.0, "theta": list(M0["theta"])}


def _nll(th, d, model):
    prm = _transform(th, model)
    lh = np.exp(prm["c0"] + prm["c_h"] + prm["beta"] * d["llh"])
    la = np.exp(prm["c0"] + prm["beta"] * d["lla"])
    x, y, rho = d["x"], d["y"], prm["rho"]
    tau = np.ones_like(lh)
    tau = np.where(d["00"], 1 - lh * la * rho, tau)
    tau = np.where(d["01"], 1 + lh * rho, tau)
    tau = np.where(d["10"], 1 + la * rho, tau)
    tau = np.where(d["11"], 1 - rho, tau)
    # di_grid clips a negative Dixon-Coles cell to 0, so the fit must not go there: penalise any match whose
    # 0-0 / 0-1 / 1-0 factor would be negative at these rates (smooth, so L-BFGS-B steers back)
    neg = np.maximum(0.0, -np.minimum(np.minimum(1 - lh * la * rho, 1 + lh * rho), 1 + la * rho))
    logp = x * np.log(lh) - lh - d["gx"] + y * np.log(la) - la - d["gy"]
    # Dixon-Coles tau leaves the grid total unchanged, so the 0..M normaliser is the two truncated Poisson masses
    base = np.exp(logp) * np.maximum(tau, 1e-10) / (pdtr(M, lh) * pdtr(M, la))
    pr = (1 - prm["p"]) * base
    for k, key in enumerate(("00", "11", "22")):
        pr = pr + prm["p"] * prm["theta"][k] * d[key]
    return (-float(np.sum(d["w"] * np.log(np.maximum(pr, 1e-300)))) + 1e3 * float(np.sum(d["w"] * neg))) / d["wsum"]


def _as_of(as_of):
    return date.fromisoformat(str(as_of)[:10])


def _data(matches, as_of, xi, lam_fn):
    """Arrays for the NLL: played matches dated before as_of with a stats-first rate pair and both scores <= M."""
    cut = _as_of(as_of)
    rows = []
    for m in matches:
        if not m.get("date") or m.get("fthg") is None or m.get("ftag") is None:
            continue
        d = date.fromisoformat(m["date"])
        if d >= cut or m["fthg"] > M or m["ftag"] > M:
            continue
        lam = lam_fn(m)
        if not lam:
            continue
        rows.append((lam[0], lam[1], m["fthg"], m["ftag"], (cut - d).days))
    if not rows:
        return None
    a = np.array(rows, float)
    x, y = a[:, 2], a[:, 3]
    w = np.exp(-xi * a[:, 4])
    return {"llh": np.log(np.maximum(a[:, 0], 1e-6)), "lla": np.log(np.maximum(a[:, 1], 1e-6)), "x": x, "y": y,
            "gx": gammaln(x + 1), "gy": gammaln(y + 1), "w": w, "wsum": float(w.sum()), "n": len(rows),
            "00": ((x == 0) & (y == 0)).astype(float), "01": ((x == 0) & (y == 1)).astype(float),
            "10": ((x == 1) & (y == 0)).astype(float), "11": ((x == 1) & (y == 1)).astype(float),
            "22": ((x == 2) & (y == 2)).astype(float)}


def fit_league(matches, as_of, xi=XI_DEFAULT, lam_fn=None, model="M2"):
    """M1/M2 parameters fitted on matches dated < as_of (time weight exp(-xi*age_days)); None without data.
    lam_fn(match) -> (lh_stats, la_stats) built from earlier matches only (default: match['lam_stats'])."""
    d = _data(matches, as_of, xi, lam_fn or (lambda m: m.get("lam_stats")))
    if d is None:
        return None
    th0 = np.array([0.0, 0.0, 1.0, float(logit((M0["rho"] - RHO_LO) / (RHO_HI - RHO_LO))),
                    float(logit(0.02 / P_MAX)), 0.0, 0.0])
    bounds = [(-1.5, 1.5), (-1.0, 1.0), (0.1, 2.5)] + [(-12.0, 12.0)] * 4
    if model != "M2":
        th0, bounds = th0[:4], bounds[:4]
    res = minimize(_nll, th0, args=(d, model), method="L-BFGS-B", bounds=bounds)
    out = _transform(res.x, model)
    out.update(n=d["n"], nll=round(float(res.fun), 6), xi=xi, model=model)
    return out


def shrink(own, pooled, n, n0=N0):
    """own pulled to pooled with weight n / (n + n0) (convex in every parameter, so bounds and the simplex hold)."""
    w = n / (n + n0)
    out = {k: w * own[k] + (1 - w) * pooled[k] for k in ("c0", "c_h", "beta", "rho", "p")}
    out["theta"] = [w * a + (1 - w) * b for a, b in zip(own["theta"], pooled["theta"])]
    out.update(n=n, model=own.get("model"), source="league+pooled", w_league=round(w, 4))
    return out


def fit_all(matches, as_of, xi=XI_DEFAULT, lam_fn=None, models=("M1", "M2")):
    """{"pooled": {model: params}, "leagues": {div: {model: params}}}: each league with >= N0 usable matches is its own
    fit shrunk to the pooled one; smaller leagues take the pooled fit."""
    lam_fn = lam_fn or (lambda m: m.get("lam_stats"))
    pooled = {mdl: fit_league(matches, as_of, xi, lam_fn, mdl) for mdl in models}
    by_div = defaultdict(list)
    for m in matches:
        by_div[m.get("div")].append(m)
    leagues = {}
    for div, ms in by_div.items():
        d = _data(ms, as_of, xi, lam_fn)
        n = d["n"] if d else 0
        if not n:
            continue
        ent = {}
        for mdl in models:
            if pooled[mdl] is None:
                continue
            if n < N0:
                ent[mdl] = dict(pooled[mdl], n=n, source="pooled")
            else:
                ent[mdl] = shrink(fit_league(ms, as_of, xi, lam_fn, mdl), pooled[mdl], n)
        leagues[str(div)] = ent
    return {"pooled": pooled, "leagues": leagues, "as_of": str(_as_of(as_of)), "xi": xi}


def params_for(cs_params, div, model="M2"):
    """Parameters of one league and model from a fit file (league, else pooled), else M0."""
    if model == "M0" or not cs_params:
        return dict(M0)
    lg = ((cs_params.get("leagues") or {}).get(str(div)) or {}).get(model)
    return dict(lg or (cs_params.get("pooled") or {}).get(model) or M0)


def h1_share_for(cs_params, div):
    v = (((cs_params or {}).get("leagues") or {}).get(str(div)) or {}).get("h1_share")
    return float(v) if isinstance(v, (int, float)) and 0.2 <= v <= 0.7 else H1_SHARE


def load_params(path=DEFAULT_OUT):
    """The fit file written by `fit`, or None when missing / unreadable (then M0 is used)."""
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) and isinstance(d.get("leagues"), dict) else None


# ------------------------------------------------------------------ history (leakage-safe, one chronological pass)
def _league_rec(m):
    def tot(hk, ak, scale=0.5):
        h, a = m.get(hk), m.get(ak)
        return None if h is None or a is None else (h + a) * scale
    cards = None
    if None not in (m.get("hy"), m.get("ay"), m.get("hr"), m.get("ar")):
        cards = (m["hy"] + m["ay"] + 2 * (m["hr"] + m["ar"])) / 2
    return {"goals_home": m["fthg"], "goals_away": m["ftag"], "corners": tot("hc", "ac"), "shots": tot("hs", "as_"),
            "shots_on_target": tot("hst", "ast"), "fouls": tot("hf", "af"), "cards": cards}


def league_avg_of(recs):
    """Per-team averages over league match records, each shrunk to LEAGUE_DEFAULTS with LEAGUE_PRIOR_N matches."""
    out = {}
    for k, v in LEAGUE_DEFAULTS.items():
        vals = [r[k] for r in recs if r.get(k) is not None]
        out[k] = (sum(vals) + LEAGUE_PRIOR_N * v) / (len(vals) + LEAGUE_PRIOR_N)
    return out


def history_rows(matches):
    """[(match, row)] in kickoff order; row is a features-like dict (div, venue_home, venue_away with n / last10 /
    consistency / rest, league_avg) built ONLY from matches that kicked off earlier (football_data_features helpers)."""
    played = [m for m in matches if m.get("played", True) and m.get("date") and m.get("fthg") is not None
              and m.get("ftag") is not None and m.get("div")]
    played.sort(key=fdf.match_datetime)
    venue = defaultdict(lambda: deque(maxlen=fdf.VENUE_WINDOW))
    seen = defaultdict(list)
    lg = defaultdict(lambda: deque(maxlen=LEAGUE_WINDOW))
    out = []
    # matches sharing a kickoff (or a whole day when the time is missing) are built from earlier groups only,
    # then all of the group's results are added together
    for dt, group in itertools.groupby(played, key=fdf.match_datetime):
        group = list(group)
        for m in group:
            div = m["div"]
            row = {"div": div, "league_avg": league_avg_of(lg[div])}
            for side, team, vn in ((0, m["home"], "home"), (1, m["away"], "away")):
                recs, prior = list(venue[(div, team, vn)]), seen[(div, team)]
                rest = {"days_since_last": round((dt - prior[-1]).total_seconds() / 86400.0, 2) if prior else None,
                        "matches_prev_14d": sum(1 for t in prior[-8:]
                                                if t >= dt - timedelta(days=fdf.CONGESTION_DAYS))}
                row["venue_" + vn] = {"venue": vn, "n": len(recs), "last10": fdf._agg(recs),
                                      "consistency": fdf._consistency(recs), "rest": rest}
            out.append((m, row))
        for m in group:
            div = m["div"]
            for side, team, vn in ((0, m["home"], "home"), (1, m["away"], "away")):
                venue[(div, team, vn)].append(fdf._record(m, side, fdf.PROXY_DEFAULT))
                seen[(div, team)].append(dt)
            lg[div].append(_league_rec(m))
    return out


def _mkey(m):
    return m.get("div"), m.get("date"), m.get("home"), m.get("away")


def lam_table(rows):
    """{match key: (lh_stats, la_stats)} from history_rows (None-rate matches left out)."""
    out = {}
    for m, row in rows:
        r = stats_lambdas(row, row["league_avg"])
        if r:
            out[_mkey(m)] = (r[0], r[1])
    return out


# ------------------------------------------------------------------ walk-forward evaluation
def _rps(probs, obs):
    c, o = np.cumsum(probs), np.cumsum(np.eye(len(probs))[obs])
    return float(np.sum((c - o)[:-1] ** 2) / (len(probs) - 1))


_I, _J = np.meshgrid(np.arange(M + 1), np.arange(M + 1), indexing="ij")


def score_metrics(G, x, y):
    """Per-match metrics of a grid against the actual score x-y."""
    D, T = _I - _J, _I + _J
    p1x2 = [float(G[D > 0].sum()), float(G[D == 0].sum()), float(G[D < 0].sum())]
    o1x2 = 0 if x > y else (1 if x == y else 2)
    ptot = [float(G[T == t].sum()) for t in range(6)] + [float(G[T >= 6].sum())]
    pgd = [float(G[D <= -3].sum())] + [float(G[D == d].sum()) for d in range(-2, 3)] + [float(G[D >= 3].sum())]
    one = np.zeros_like(G)
    one[x, y] = 1.0
    top = np.unravel_index(int(np.argmax(G)), G.shape)
    return {"logloss": -math.log(max(float(G[x, y]), 1e-15)), "rps_1x2": _rps(p1x2, o1x2),
            "rps_total": _rps(ptot, min(x + y, 6)), "rps_gd": _rps(pgd, min(max(x - y, -3), 3) + 3),
            "brier121": float(np.sum((G - one) ** 2)), "top_p": float(G[top]), "top_hit": float(top == (x, y)),
            "diag_p": [float(G[i, j]) for i, j in DIAG], "diag_hit": [float((x, y) == c) for c in DIAG]}


def _ece(ps, hits, bins=10):
    ps, hits = np.asarray(ps), np.asarray(hits)
    if not len(ps):
        return None
    idx = np.minimum((ps * bins).astype(int), bins - 1)
    return float(sum(abs(ps[idx == b].mean() - hits[idx == b].mean()) * (idx == b).sum()
                     for b in range(bins) if (idx == b).any()) / len(ps))


def summarise(recs, base=None):
    """League summary of per-match metric records; base = M0 records of the same matches (Diebold-Mariano)."""
    n = len(recs)
    out = {"n": n}
    for k in ("logloss", "rps_1x2", "rps_total", "rps_gd", "brier121"):
        out[k] = round(float(np.mean([r[k] for r in recs])), 6)
    out["top_ece"] = round(_ece([r["top_p"] for r in recs], [r["top_hit"] for r in recs]), 6)
    z = {}
    for i, (a, b) in enumerate(DIAG):
        p = np.array([r["diag_p"][i] for r in recs])
        obs = sum(r["diag_hit"][i] for r in recs)
        sd = math.sqrt(max(float(np.sum(p * (1 - p))), 1e-12))
        z[f"{a}-{b}"] = round((obs - float(p.sum())) / sd, 3)
    out["draw_z"] = z
    if base is not None and len(base) == n and n > 1:
        d = np.array([r["logloss"] - b["logloss"] for r, b in zip(recs, base)])
        sd = float(d.std(ddof=1))
        out["dm_vs_m0"] = round(float(d.mean()) / (sd / math.sqrt(n)), 3) if sd > 0 else 0.0
    return out


def walk_forward_eval(matches, lam_fn=None, xi=XI_DEFAULT, start=None, step_days=30, models=("M0", "M1", "M2"),
                      burn_in_days=365):
    """Refit every step_days on matches before the fold start, score the fold's matches per league and model.
    Returns {"leagues": {div: {model: summary}}, "promotion": {...}, "folds": n}."""
    lam_fn = lam_fn or (lambda m: m.get("lam_stats"))
    usable = [m for m in matches if m.get("date") and m.get("fthg") is not None and m.get("ftag") is not None
              and m["fthg"] <= M and m["ftag"] <= M and lam_fn(m)]
    if not usable:
        return {"leagues": {}, "promotion": None, "folds": 0, "note": "no usable matches"}
    first = min(date.fromisoformat(m["date"]) for m in usable)
    last = max(date.fromisoformat(m["date"]) for m in usable)
    b = _as_of(start) if start else first + timedelta(days=burn_in_days)
    recs = defaultdict(lambda: defaultdict(list))
    folds = 0
    while b <= last:
        e = b + timedelta(days=step_days)
        test = [m for m in usable if b <= date.fromisoformat(m["date"]) < e]
        if test:
            fits = fit_all(usable, b.isoformat(), xi, lam_fn, tuple(x for x in models if x != "M0"))
            folds += 1
            for m in test:
                lh_s, la_s = lam_fn(m)
                for mdl in models:
                    G, _ = grid_for(lh_s, la_s, params_for(fits, m.get("div"), mdl))
                    recs[m.get("div")][mdl].append(score_metrics(G, m["fthg"], m["ftag"]))
        b = e
    leagues = {}
    for div, by in recs.items():
        leagues[str(div)] = {mdl: summarise(rs, by.get("M0") if mdl != "M0" else None) for mdl, rs in by.items()}
    return {"leagues": leagues, "promotion": promotion(leagues), "folds": folds, "xi": xi}


def promotion(leagues, model="M2", base="M0", share=PROMOTE_SHARE):
    """Promote `model` only if its log-loss is no worse than `base` in at least `share` of leagues."""
    cmp = [v[model]["logloss"] <= v[base]["logloss"] for v in leagues.values() if model in v and base in v]
    if not cmp:
        return None
    s = sum(cmp) / len(cmp)
    return {"model": model, "vs": base, "leagues": len(cmp), "no_worse_share": round(s, 4), "promoted": s >= share}


# ------------------------------------------------------------------ CLI
def _load(data_root):
    matches, note = fdf.load_matches_safe(data_root)
    if not matches:
        print(f"[cs-model] no football-data history under {data_root} ({note or 'empty'}); nothing to do. "
              f"Fetch it with: python -m tools.fetch_football_data_uk")
    return matches


def _write(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(payload, indent=1, sort_keys=True, allow_nan=False), encoding="utf-8")
    os.replace(tmp, path)


def league_context(rows, as_of):
    """{div: {"avg", "h1_share", "n_ctx"}} from the last LEAGUE_WINDOW league matches before as_of."""
    cut = str(_as_of(as_of))
    by = defaultdict(list)
    for m, _ in rows:
        if m["date"] < cut:
            by[m["div"]].append(m)
    out = {}
    for div, ms in by.items():
        ms = ms[-LEAGUE_WINDOW:]
        half = [(m["hthg"] + m["htag"], m["fthg"] + m["ftag"]) for m in ms
                if m.get("hthg") is not None and m.get("htag") is not None]
        out[div] = {"avg": {k: round(v, 4) for k, v in league_avg_of([_league_rec(m) for m in ms]).items()},
                    "h1_share": round(fit_half_share(half), 4), "n_ctx": len(ms)}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="DC-DI correct-score model: walk-forward eval and fit.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    ev = sub.add_parser("eval")
    ev.add_argument("--data-root", default=".tmp")
    ev.add_argument("--out", required=True)
    ev.add_argument("--xi", type=float, nargs="*", default=list(XI_GRID))
    ev.add_argument("--start", help="first fold date (default first match + 365 days)")
    ft = sub.add_parser("fit")
    ft.add_argument("--data-root", default=".tmp")
    ft.add_argument("--as-of", required=True)
    ft.add_argument("--out", default=str(DEFAULT_OUT))
    ft.add_argument("--xi", type=float, default=XI_DEFAULT)
    a = ap.parse_args(argv)
    matches = _load(a.data_root)
    if not matches:
        return 0
    rows = history_rows(matches)
    lams = lam_table(rows)

    def lam_fn(m):
        return lams.get(_mkey(m))

    if a.cmd == "eval":
        runs = {str(x): walk_forward_eval(matches, lam_fn, x, a.start) for x in a.xi}
        score = {k: np.mean([v["M2"]["logloss"] for v in r["leagues"].values() if "M2" in v] or [math.inf])
                 for k, r in runs.items()}
        best = min(score, key=score.get)
        _write(a.out, {"runs": runs, "best_xi": float(best), "promotion": runs[best]["promotion"]})
        print(f"[cs-model] eval: best xi {best}; promotion {runs[best]['promotion']} -> {a.out}")
        return 0
    from tools import (
        hfpts_stats_story as story,  # lazy: the story module imports this one
    )
    fits = fit_all(matches, a.as_of, a.xi, lam_fn)
    ctx = league_context(rows, a.as_of)
    for div, c in ctx.items():
        fits["leagues"].setdefault(div, {}).update(c)
    fits["leagues"] = {k: v for k, v in fits["leagues"].items() if v}
    refs, disp = story.fit_refs(rows, a.as_of, fits)
    for div, r in refs.items():
        fits["leagues"].setdefault(div, {})["ref"] = r
    fits.update(count_disp=disp, version=1, model_default="M2")
    _write(a.out, fits)
    print(f"[cs-model] fit as of {fits['as_of']}: {len(fits['leagues'])} leagues -> {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
