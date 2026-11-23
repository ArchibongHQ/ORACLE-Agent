"""stats_v1_calibration_wf.py - reliability of the stats-v1 chance (p_stats) and a walk-forward calibration test.

Diagnostic only: reads a replay_stats_v1 output folder (<replay-dir>/<date>/method_<date>.json) and the results
files, writes <out>/calibration_wf.json and <out>/calibration_wf.md. It never writes engine inputs.

Population: every leg of every STATS_<STORY> slip of a day (each fixture's chosen leg of a story, deduped by
eventId + type_key), graded with tools.replay_stats_v1.grade_leg. "Decided" = won or lost outright; refunds and
half results are kept for flat returns only (p_stats is the chance to win given no refund).

1. Reliability: 10 equal-width bins of claimed p_stats vs real hit rate, all legs and per story; the same for
   the Stats Best slip legs (the board's claim, p_stats_win as the replay report shows it).
2. Walk-forward by day: for each test day D every method is fitted ONLY on decided legs dated before D:
   raw        p_stats as the engine gives it
   market     p_fair, the de-vigged book price of the same selection (no fit)
   iso        isotonic (PAV) on p_stats per story; pooled map when the story has < MIN_STORY train legs
   beta       beta calibration (Kull et al. 2017): sigmoid(a ln p - b ln(1-p) + c), per story / pooled fallback
   blend      logit pool toward the market: sigmoid(w logit p_stats + (1-w) logit p_fair), w in [0,1] by
              maximum likelihood, per story / pooled fallback
   stack      sigmoid(c + a logit p_stats + b logit p_fair), small ridge, per story / pooled fallback
   lin20      the shipped blend (owner 2026-11-23 evening): 0.2 x p_stats (CORNERS capped at 0.90) + 0.8 x p_fair
   lin50      the plan's original blend (fix plan 2026-11-23, issue 1): 0.5 x p_stats (CORNERS capped at 0.90) + 0.5 x p_fair
   lin50_map  lin50, then the per-family price map (hfpts_calibration) refitted on days strictly before D
              (--maps-data-root; lin50 when no maps are given)
   logit50    sigmoid(0.5 logit p_stats + 0.5 logit p_fair) (diagnostic: the log pool at the same weight)
   Scored on the test day's decided legs: log-loss, Brier, ECE; difference vs market with a 95% interval that
   resamples whole days. Ranking test: per day, the top N legs by each method's chance (the Stats Best shape) and
   the legs with positive expected value under each method; flat return per settled leg.

CLI: python -m tools.stats_v1_calibration_wf --replay-dir <dir> --results-dir <dir> --out <dir>
         [--min-train 300] [--top-n 40] [--n-boot 2000]
"""
import argparse
import json
import math
import os
import sys
from pathlib import Path

import numpy as np

from tools.hfpts_families import family_of_mid
from tools.hfpts_stats_story import STORIES, three_way
from tools.replay_stats_v1 import grade_leg, load_results

EPS = 1e-6
PROD_LO, PROD_HI = 1e-4, 0.995   # hfpts_stats_story.calibrate clamps every calibrated chance to this range
MIN_STORY = 100         # a story's own map needs this many train legs; else the pooled map
METHODS = ("raw", "market", "iso", "beta", "blend", "stack", "lin20", "lin50", "lin50_map", "logit50")
LIN_W = {"lin20": 0.2, "lin50": 0.5, "lin50_map": 0.5}   # lin20 = the shipped default blend_w (owner 23 Nov evening)
CORNER_CAP = 0.90       # hfpts_stats_story corner_cap: production blends the capped CORNERS chance
BINS = 10


def _f(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _clip(p):
    return np.clip(np.asarray(p, float), EPS, 1 - EPS)


def _logit(p):
    p = _clip(p)
    return np.log(p / (1 - p))


def _sig(z):
    return 1 / (1 + np.exp(-np.asarray(z, float)))


# ------------------------------------------------------------------ data
def collect(replay_dir, results_dir):
    """[leg row] over every day folder: story-slip legs (pool) and Stats Best / TOP39 membership."""
    rows, top39 = [], []
    for day in sorted(os.listdir(replay_dir)):
        p = Path(replay_dir) / day / f"method_{day}.json"
        if not p.exists():
            continue
        with open(p, encoding="utf-8") as fh:
            slips = json.load(fh).get("slips") or {}
        res, _ = load_results(day, results_dir, {}, None)
        if not res:
            continue
        best = {(l.get("eventId"), l.get("type_key")) for l in slips.get("STATS_BEST") or []}
        seen = set()
        for kind, legs in slips.items():
            if not kind.startswith("STATS_") or kind.startswith("STATS_BEST"):
                continue
            for leg in legs or []:
                key = (leg.get("eventId"), leg.get("type_key"))
                st = leg.get("stats") or {}
                ps = _f(st.get("p_stats_raw")) if st.get("p_stats_raw") is not None else _f(st.get("p_stats"))
                pf = _f(st.get("p_fair"))         # None = no de-vigged price: kept for reliability, not walk-forward
                if key in seen or ps is None or _f(leg.get("odds")) is None:
                    continue
                seen.add(key)
                out, mult, _ = grade_leg(leg, res)
                if out is None:
                    continue
                rows.append({"date": day, "story": st.get("story"), "three_way": three_way(leg), "p": ps,
                             "fam": family_of_mid(leg.get("mid")),
                             "p_fair": pf, "p_push": _f(st.get("p_stats_push")) or 0.0,
                             "p_win": _f(st.get("p_stats_win")), "odds": float(leg["odds"]), "outcome": out,
                             "ret": mult - 1, "best": key in best})
        for leg in slips.get("TOP39") or []:
            out, mult, _ = grade_leg(leg, res)
            if out is not None:
                top39.append({"date": day, "ret": mult - 1, "outcome": out})
    return rows, top39


def decided(rows):
    return [r for r in rows if r["outcome"] in ("win", "loss")]


# ------------------------------------------------------------------ reliability
def reliability(rows, key="p"):
    """[{bin, n, claimed, hit, p_fair}] over 10 equal-width bins of `key` on decided legs."""
    out = []
    dec = decided(rows)
    for b in range(BINS):
        sub = [r for r in dec if min(int(r[key] * BINS), BINS - 1) == b]
        if not sub:
            continue
        pf = [r["p_fair"] for r in sub if r["p_fair"] is not None]
        out.append({"bin": f"{b * 10}-{b * 10 + 10}%", "n": len(sub),
                    "claimed": float(np.mean([r[key] for r in sub])),
                    "hit": float(np.mean([r["outcome"] == "win" for r in sub])),
                    "p_fair": float(np.mean(pf)) if pf else None})
    return out


def priced(rows):
    return [r for r in rows if r["p_fair"] is not None]


def summary(rows, key="p"):
    """Claim / hit / ECE / flat return on every decided leg; log-loss and Brier vs the book on the priced ones."""
    dec = decided(rows)
    if not dec:
        return None
    y = np.array([r["outcome"] == "win" for r in dec], float)
    p = np.array([r[key] for r in dec])
    pr = priced(dec)
    yp = np.array([r["outcome"] == "win" for r in pr], float)
    pp, pf = np.array([r[key] for r in pr]), np.array([r["p_fair"] for r in pr])
    return {"n": len(dec), "n_unpriced": len(dec) - len(pr), "claimed": float(p.mean()), "hit": float(y.mean()),
            "p_fair": float(pf.mean()) if len(pr) else None, "ece": ece(p, y),
            "ll": logloss(pp, yp) if len(pr) else None, "ll_market": logloss(pf, yp) if len(pr) else None,
            "brier": brier(pp, yp) if len(pr) else None, "brier_market": brier(pf, yp) if len(pr) else None,
            "ret": float(np.mean([r["ret"] for r in rows]))}


def ece(p, y):
    p, y = np.asarray(p, float), np.asarray(y, float)
    idx = np.minimum((p * BINS).astype(int), BINS - 1)
    return float(sum((idx == b).mean() * abs(y[idx == b].mean() - p[idx == b].mean())
                     for b in range(BINS) if (idx == b).any()))


def logloss(p, y):
    p = _clip(p)
    y = np.asarray(y, float)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def brier(p, y):
    return float(np.mean((np.asarray(p, float) - np.asarray(y, float)) ** 2))


# ------------------------------------------------------------------ fits (train = decided legs)
def fit_iso(p, y):
    """The producer's own map (stats_story_gate.fit_isotonic) evaluated exactly as production applies it:
    hfpts_calibration._eval_base, then the [1e-4, 0.995] clamp of hfpts_stats_story.calibrate."""
    from tools.hfpts_calibration import _eval_base
    from tools.stats_story_gate import fit_isotonic
    m = fit_isotonic(p, y)
    return lambda q, f: np.clip(_eval_base(m, np.asarray(q, float)), PROD_LO, PROD_HI)


def _nll_fit(X, y, theta0, bounds=None, ridge=0.0, prior=None):
    from scipy.optimize import minimize
    prior = np.zeros_like(theta0) if prior is None else prior

    def nll(t):
        q = _clip(_sig(X @ t))
        return -float(np.sum(y * np.log(q) + (1 - y) * np.log(1 - q))) + ridge * float(np.sum((t - prior) ** 2))
    return minimize(nll, theta0, method="L-BFGS-B", bounds=bounds).x


def fit_beta(p, y):
    p, y = _clip(p), np.asarray(y, float)
    X = np.column_stack([np.log(p), -np.log(1 - p), np.ones_like(p)])
    t = _nll_fit(X, y, np.array([1.0, 1.0, 0.0]), bounds=[(0, None), (0, None), (None, None)], ridge=1.0,
                 prior=np.array([1.0, 1.0, 0.0]))
    return lambda q, f: _sig(np.column_stack([np.log(_clip(q)), -np.log(1 - _clip(q)), np.ones(len(q))]) @ t)


def fit_blend(p, f, y):
    X = np.column_stack([_logit(p) - _logit(f)])
    y = np.asarray(y, float)
    from scipy.optimize import minimize_scalar

    def nll(w):
        q = _clip(_sig(_logit(f) + w * X[:, 0]))
        return -float(np.sum(y * np.log(q) + (1 - y) * np.log(1 - q)))
    w = float(minimize_scalar(nll, bounds=(0.0, 1.0), method="bounded").x)
    fn = lambda q, ff: _sig(w * _logit(q) + (1 - w) * _logit(ff))
    fn.w = w
    return fn


def fit_stack(p, f, y):
    X = np.column_stack([np.ones(len(p)), _logit(p), _logit(f)])
    t = _nll_fit(X, np.asarray(y, float), np.array([0.0, 0.0, 1.0]), ridge=1.0, prior=np.array([0.0, 0.0, 1.0]))
    fn = lambda q, ff: _sig(np.column_stack([np.ones(len(q)), _logit(q), _logit(ff)]) @ t)
    fn.t = t
    return fn


FITTERS = {"iso": lambda p, f, y: fit_iso(p, y), "beta": lambda p, f, y: fit_beta(p, y),
           "blend": fit_blend, "stack": fit_stack}


def fit_all(train):
    """{method: {story or '*': fn}} fitted on train decided legs."""
    def arr(rs):
        return (np.array([r["p"] for r in rs]), np.array([r["p_fair"] for r in rs]),
                np.array([r["outcome"] == "win" for r in rs], float))
    out = {}
    for m, fit in FITTERS.items():
        out[m] = {"*": fit(*arr(train))}
        for s in STORIES:
            sub = [r for r in train if r["story"] == s]
            if len(sub) >= MIN_STORY and 0 < sum(r["outcome"] == "win" for r in sub) < len(sub):
                out[m][s] = fit(*arr(sub))
    return out


def predict(models, method, rows, maps=None):
    if not rows:
        return np.array([])
    p = np.array([r["p"] for r in rows])
    f = np.array([r["p_fair"] for r in rows])
    if method == "raw":
        return p
    if method == "market":
        return f
    if method in LIN_W:
        pc = np.array([min(r["p"], CORNER_CAP) if r["story"] == "CORNERS" else r["p"] for r in rows])
        q = LIN_W[method] * pc + (1 - LIN_W[method]) * f
        if method == "lin50_map" and maps is not None:
            from tools.hfpts_calibration import apply_vec
            fam = np.array([r.get("fam") or "other" for r in rows], object)
            for fm in set(fam.tolist()):
                idx = np.flatnonzero(fam == fm)
                q[idx] = apply_vec(maps, fm, q[idx])
        return np.clip(q, EPS, 1 - EPS)
    if method == "logit50":
        return _sig(0.5 * _logit(p) + 0.5 * _logit(f))
    out = np.empty(len(rows))
    for s in {r["story"] for r in rows}:
        idx = [i for i, r in enumerate(rows) if r["story"] == s]
        fn = models[method].get(s) or models[method]["*"]
        out[idx] = np.asarray(fn(p[idx], f[idx]), float)
    return np.clip(out, EPS, 1 - EPS)


# ------------------------------------------------------------------ walk-forward
def walk_forward(rows, top39, min_train=300, top_n=40, n_boot=2000, seed=7, maps_for=None):
    """Score every method on each day from fits on earlier days only. Legs without a de-vigged price are left out
    (the market arm and the blends need p_fair). maps_for(date) -> family maps fitted before that date, or None."""
    rows = priced(rows)
    days = sorted({r["date"] for r in rows})
    per_day, scored, weights = [], [], []
    for d in days:
        train = decided([r for r in rows if r["date"] < d])
        test = [r for r in rows if r["date"] == d]
        if len(train) < min_train or not test:
            continue
        models = fit_all(train)
        w = getattr(models["blend"]["*"], "w", None)
        weights.append({"date": d, "n_train": len(train), "blend_w_pooled": w,
                        "blend_w_story": {s: round(fn.w, 3) for s, fn in models["blend"].items() if s != "*"}})
        day_maps = maps_for(d) if maps_for else None
        preds = {m: predict(models, m, test, day_maps) for m in METHODS}
        for i, r in enumerate(test):
            scored.append(dict(r, **{f"q_{m}": float(preds[m][i]) for m in METHODS}))
        rec = {"date": d, "n_test": len(test)}
        for m in METHODS:
            q = preds[m]
            ev = q * (1 - np.array([r["p_push"] for r in test])) * np.array([r["odds"] for r in test]) \
                + np.array([r["p_push"] for r in test]) - 1
            top = np.argsort(-q, kind="stable")[:top_n]
            rec[m] = {"top_ret_sum": float(sum(test[i]["ret"] for i in top)), "top_n": len(top),
                      "ev_ret_sum": float(sum(test[i]["ret"] for i in np.where(ev > 0)[0])),
                      "ev_n": int((ev > 0).sum())}
        t39 = [t["ret"] for t in top39 if t["date"] == d]
        rec["top39"] = {"ret_sum": float(sum(t39)), "n": len(t39)}
        per_day.append(rec)
    return scored, per_day, weights


def score_methods(scored, per_day, n_boot=2000, seed=7):
    """Log-loss / Brier / ECE per method on decided legs, diff vs market with a by-day 95% bootstrap."""
    dec = decided(scored)
    y = np.array([r["outcome"] == "win" for r in dec], float)
    days = sorted({r["date"] for r in dec})
    di = {d: [i for i, r in enumerate(dec) if r["date"] == d] for d in days}
    rng = np.random.default_rng(seed)
    boots = [np.concatenate([di[days[j]] for j in rng.integers(0, len(days), len(days))]) for _ in range(n_boot)]
    qm = np.array([r["q_market"] for r in dec])
    llm_i = -(y * np.log(_clip(qm)) + (1 - y) * np.log(1 - _clip(qm)))
    out = {}
    for m in METHODS:
        q = np.array([r[f"q_{m}"] for r in dec])
        ll_i = -(y * np.log(_clip(q)) + (1 - y) * np.log(1 - _clip(q)))
        diff = ll_i - llm_i
        bs = [float(diff[b].mean()) for b in boots]
        out[m] = {"n": len(dec), "mean_p": float(q.mean()), "hit": float(y.mean()), "log_loss": float(ll_i.mean()),
                  "brier": brier(q, y), "ece": ece(q, y), "ll_minus_market": float(diff.mean()),
                  "ll_minus_market_ci95": [float(np.percentile(bs, 2.5)), float(np.percentile(bs, 97.5))]}
    # ranking returns
    for m in METHODS:
        tn = sum(d[m]["top_n"] for d in per_day)
        en = sum(d[m]["ev_n"] for d in per_day)
        out[m]["top_ret_per_leg"] = sum(d[m]["top_ret_sum"] for d in per_day) / tn if tn else None
        out[m]["top_legs"] = tn
        out[m]["ev_ret_per_leg"] = sum(d[m]["ev_ret_sum"] for d in per_day) / en if en else None
        out[m]["ev_legs"] = en
        # day bootstrap of top-N return minus the market-ranked top-N
        if tn:
            a = np.array([d[m]["top_ret_sum"] for d in per_day])
            b = np.array([d["market"]["top_ret_sum"] for d in per_day])
            na = np.array([d[m]["top_n"] for d in per_day])
            bs = []
            for _ in range(n_boot):
                k = rng.integers(0, len(per_day), len(per_day))
                bs.append(a[k].sum() / na[k].sum() - b[k].sum() / na[k].sum())
            out[m]["top_ret_minus_market_ci95"] = [float(np.percentile(bs, 2.5)), float(np.percentile(bs, 97.5))]
    t39n = sum(d["top39"]["n"] for d in per_day)
    out["_top39"] = {"legs": t39n, "ret_per_leg": sum(d["top39"]["ret_sum"] for d in per_day) / t39n if t39n else None}
    return out


def wf_per_story(scored):
    """{story: {n, hit, market LL, method LL minus market LL, mean ret/leg of all its legs}} on walk-forward legs."""
    out = {}
    for s in STORIES:
        dec = decided([r for r in scored if r["story"] == s])
        if not dec:
            continue
        y = np.array([r["outcome"] == "win" for r in dec], float)
        llm = logloss([r["q_market"] for r in dec], y)
        out[s] = {"n": len(dec), "hit": float(y.mean()), "ll_market": llm,
                  "ret": float(np.mean([r["ret"] for r in scored if r["story"] == s])),
                  **{f"d_{m}": logloss([r[f"q_{m}"] for r in dec], y) - llm for m in METHODS if m != "market"}}
    return out


def scored_reliability(scored, method):
    return reliability([dict(r, p=r[f"q_{method}"]) for r in scored])


# ------------------------------------------------------------------ report
def _pc(x):
    return "-" if x is None else f"{100 * x:.1f}%"


def _rel_table(rel):
    L = ["| claimed bin | n | mean claimed | hit rate | gap (hit - claimed) | mean p_fair |", "|---|---|---|---|---|---|"]
    for b in rel:
        L.append(f"| {b['bin']} | {b['n']} | {_pc(b['claimed'])} | {_pc(b['hit'])} | "
                 f"{100 * (b['hit'] - b['claimed']):+.1f} pts | {_pc(b['p_fair'])} |")
    return L


def build_report(doc):
    L = ["# stats-v1 calibration: reliability and walk-forward test", "", doc["note"], ""]
    L += ["## 1. Reliability of the raw stats chance (all story-slip legs, decided)", ""]
    L += _rel_table(doc["reliability"]["all"]) + [""]
    L += ["### Per story", "", "Log-loss and Brier are on the priced legs only (n minus unpriced).", "",
          "| story | n | unpriced | claimed | hit | gap | ECE | log-loss | log-loss book | Brier | Brier book | flat ret/leg |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    n3 = lambda x: "-" if x is None else f"{x:.3f}"
    for s, v in doc["story_summary"].items():
        if v:
            L.append(f"| {s} | {v['n']} | {v['n_unpriced']} | {_pc(v['claimed'])} | {_pc(v['hit'])} | "
                     f"{100 * (v['hit'] - v['claimed']):+.1f} | {v['ece']:.3f} | {n3(v['ll'])} | {n3(v['ll_market'])} | "
                     f"{n3(v['brier'])} | {n3(v['brier_market'])} | {100 * v['ret']:+.1f}% |")
    L += ["", "### Per story, by claimed bin", ""]
    for s, rel in doc["reliability"]["per_story"].items():
        if rel:
            L += [f"**{s}**", ""] + _rel_table(rel) + [""]
    L += ["### Stats Best legs only", ""] + _rel_table(doc["reliability"]["best"]) + [""]
    sb = doc["best_summary"]
    if sb:
        L += [(f"Stats Best decided legs {sb['n']} ({sb['n_unpriced']} without a de-vigged price): claimed "
               f"{_pc(sb['claimed'])}, hit {_pc(sb['hit'])}, book {_pc(sb['p_fair'])}, "
               f"flat return {100 * sb['ret']:+.1f}%/leg."), ""]
    L += ["## 2. Walk-forward (fit on days strictly before the scored day)", "",
          (f"Scored days: {len(doc['per_day'])} ({doc['per_day'][0]['date'] if doc['per_day'] else '-'} to "
           f"{doc['per_day'][-1]['date'] if doc['per_day'] else '-'}); a day is scored once >= {doc['min_train']} "
           "decided legs precede it."), "",
          "| method | n | mean p | hit | log-loss | minus market [95% by day] | Brier | ECE | top-N ret/leg | minus market-ranked [95%] | +EV legs | +EV ret/leg |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for m in METHODS:
        v = doc["walk_forward"][m]
        ci = v["ll_minus_market_ci95"]
        rc = v.get("top_ret_minus_market_ci95") or [None, None]
        L.append(f"| {m} | {v['n']} | {_pc(v['mean_p'])} | {_pc(v['hit'])} | {v['log_loss']:.4f} | "
                 f"{v['ll_minus_market']:+.4f} [{ci[0]:+.4f}, {ci[1]:+.4f}] | {v['brier']:.4f} | {v['ece']:.3f} | "
                 f"{_pc(v['top_ret_per_leg'])} ({v['top_legs']}) | "
                 f"{'-' if rc[0] is None else f'[{100 * rc[0]:+.1f}, {100 * rc[1]:+.1f}] pts'} | {v['ev_legs']} | "
                 f"{_pc(v['ev_ret_per_leg'])} |")
    t = doc["walk_forward"]["_top39"]
    L += ["", f"TOP39 price-only benchmark on the same days: {t['legs']} settled legs, flat return {_pc(t['ret_per_leg'])}/leg.", ""]
    L += ["### Walk-forward log-loss per story (method minus market; negative = better than the price)", "",
          "| story | n | hit | market LL | " + " | ".join(m for m in METHODS if m != "market") + " | flat ret/leg |",
          "|---|---|---|---|" + "---|" * (len(METHODS) - 1) + "---|"]
    for s, v in doc["wf_per_story"].items():
        L.append(f"| {s} | {v['n']} | {_pc(v['hit'])} | {v['ll_market']:.4f} | "
                 + " | ".join(f"{v['d_' + m]:+.4f}" for m in METHODS if m != "market") + f" | {100 * v['ret']:+.1f}% |")
    L += ["", "### Walk-forward reliability of the calibrated chances", ""]
    for m in ("iso", "blend"):
        L += [f"**{m}**", ""] + _rel_table(doc["wf_reliability"][m]) + [""]
    L += ["### Fitted blend weight w (share of logit p_stats; 0 = pure market)", "",
          "| test day | train legs | pooled w | per-story w |", "|---|---|---|---|"]
    for w in doc["weights"]:
        L.append(f"| {w['date']} | {w['n_train']} | {w['blend_w_pooled']:.3f} | "
                 f"{', '.join(f'{k} {v}' for k, v in w['blend_w_story'].items()) or '-'} |")
    return "\n".join(L) + "\n"


def maps_loader(data_root, window_days=120, cache_dir=None):
    """maps_for(date): the production family maps (logit, hfpts_calibration.fit_from_days) refitted on the graded
    v6-pool days strictly before `date` (cache: cache_dir, default <data_root>/learning/v6_days), so lin50_map is
    out of sample."""
    cache_dir = cache_dir or os.path.join(data_root, "learning", "v6_days")
    from datetime import date as _d, timedelta

    from tools.backtest_v6 import load_days_v6
    from tools.hfpts_calibration import fit_from_days
    memo = {}

    def maps_for(d):
        if d not in memo:
            as_of = _d.fromisoformat(d)
            days = load_days_v6(data_root, d_from=(as_of - timedelta(days=window_days)).isoformat(),
                                d_to=(as_of - timedelta(days=1)).isoformat(),
                                cache_dir=cache_dir, sel={})
            cal = {k: [g for g in v if g["won"] is not None] for k, v in days.items()}
            memo[d] = fit_from_days(cal, d, kind="logit", window_days=window_days) if cal else None
        return memo[d]
    return maps_for


def run(replay_dir, results_dir, out_dir, min_train=300, top_n=40, n_boot=2000, maps_data_root=None,
        maps_cache_dir=None):
    rows, top39 = collect(replay_dir, results_dir)
    mf = maps_loader(maps_data_root, cache_dir=maps_cache_dir) if maps_data_root else None
    scored, per_day, weights = walk_forward(rows, top39, min_train, top_n, n_boot, maps_for=mf)
    best = [r for r in rows if r["best"]]
    doc = {"note": f"Replay dir {replay_dir}; {len(rows)} settled story-slip legs ({len(decided(rows))} decided, "
                   f"{len(decided(rows)) - len(priced(decided(rows)))} of them without a de-vigged price and so left "
                   f"out of the walk-forward) over {len({r['date'] for r in rows})} days; top-N = {top_n}.",
           "min_train": min_train,
           "reliability": {"all": reliability(rows), "best": reliability(best),
                           "per_story": {s: reliability([r for r in rows if r["story"] == s]) for s in STORIES}},
           "story_summary": {s: summary([r for r in rows if r["story"] == s]) for s in STORIES},
           "best_summary": summary(best),
           "walk_forward": score_methods(scored, per_day, n_boot) if scored else {},
           "wf_reliability": {m: scored_reliability(scored, m) for m in METHODS} if scored else {},
           "wf_per_story": wf_per_story(scored),
           "per_day": per_day, "weights": weights}
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "calibration_wf.json").write_text(json.dumps(doc, indent=1), encoding="utf-8")
    (out / "calibration_wf.md").write_text(build_report(doc) if scored else "no scored days\n", encoding="utf-8")
    return doc


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--replay-dir", required=True)
    ap.add_argument("--results-dir", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--min-train", type=int, default=300)
    ap.add_argument("--top-n", type=int, default=40)
    ap.add_argument("--n-boot", type=int, default=2000)
    ap.add_argument("--maps-data-root", help="data root with learning/v6_days: refit family maps per day (lin50_map)")
    ap.add_argument("--maps-cache-dir", help="graded-day cache for the map refit (default <maps-data-root>/learning/v6_days)")
    a = ap.parse_args(argv)
    run(a.replay_dir, a.results_dir, a.out, a.min_train, a.top_n, a.n_boot, a.maps_data_root, a.maps_cache_dir)
    print(f"wrote {Path(a.out) / 'calibration_wf.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
