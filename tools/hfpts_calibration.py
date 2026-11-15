"""Calibration maps: turn the bookmaker's price-implied chance into an honest win chance.

The de-vigged price understates how often short-priced outcomes win (implied 92% won
~96%). This module fits one correction map per market family on days strictly BEFORE
the day it is used, so the corrected chance is honest out of sample.

Map kinds:
  identity - no change.
  logit    - logit(p_hat) = a + b*logit(p), fitted by maximum likelihood (b must be > 0).
  isotonic - a free-form increasing step fit, read by straight-line interpolation between
             its knots, blended 0.1% with p so that higher p always ranks strictly higher.

Every map is monotone (a higher implied chance never gets a lower corrected chance) and
clamped to [1e-4, 0.995]. A broken or missing map file passes p through unchanged.
"""
import argparse
import json
import os
import sys
import tempfile
from datetime import date, timedelta

import numpy as np

from tools.hfpts_families import POOLED, family_of_mid

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_ROOT = os.path.join(REPO, ".tmp")
MAPS_PATH = os.path.join(REPO, ".tmp", "learning", "calibration_maps.json")
VERSION = 1
LO, HI = 1e-4, 0.995
TIE = 1e-3
BANDS = [(0.5, 0.7), (0.7, 0.8), (0.8, 0.9), (0.9, 0.95), (0.95, 0.98), (0.98, 1.0)]


def _logit(p):
    p = np.clip(np.asarray(p, float), 1e-6, 1 - 1e-6)
    return np.log(p / (1 - p))


def _expit(z):
    return 1.0 / (1.0 + np.exp(-np.clip(z, -35, 35)))


def _fit_logit(p, y):
    """Maximum-likelihood (a, b) by Newton steps; identity when the fit is unusable."""
    if len(p) < 2 or y.min() == y.max():
        return {"kind": "identity"}
    X = np.column_stack([np.ones(len(p)), _logit(p)])
    w = np.array([0.0, 1.0])
    step = np.full(2, np.inf)
    for _ in range(100):
        mu = _expit(X @ w)
        H = (X * (mu * (1 - mu))[:, None]).T @ X + 1e-9 * np.eye(2)
        step = np.linalg.solve(H, X.T @ (y - mu))
        w = w + step
        if not np.all(np.isfinite(w)):
            return {"kind": "identity"}
        if np.max(np.abs(step)) < 1e-10:
            break
    if np.max(np.abs(step)) > 1e-6 or w[1] <= 0:  # not converged (e.g. separable data)
        return {"kind": "identity"}
    return {"kind": "logit", "params": [float(w[0]), float(w[1])]}


def _fit_isotonic(p, y):
    if len(p) < 2:
        return {"kind": "identity"}
    from sklearn.isotonic import IsotonicRegression
    iso = IsotonicRegression(increasing=True, out_of_bounds="clip", y_min=0.0, y_max=1.0).fit(p, y)
    return {"kind": "isotonic", "knots": [iso.X_thresholds_.tolist(), iso.y_thresholds_.tolist()]}


def _fit_kind(kind, p, y):
    fits = {"logit": _fit_logit, "isotonic": _fit_isotonic, "identity": lambda p, y: {"kind": "identity"}}
    return fits[kind](p, y)


def _eval_base(m, p):
    """One map on an array of p, before the top-band join and the clamp."""
    k = m["kind"]
    if k == "identity":
        return p.copy()
    if k == "logit":
        a, b = (float(v) for v in m["params"])
        if not b > 0:
            raise ValueError("logit slope must be > 0")
        return _expit(a + b * _logit(p))
    if k == "isotonic":
        x, y = (np.asarray(v, float) for v in m["knots"])
        if len(x) == 0 or len(x) != len(y) or np.any(np.diff(x) < 0) or np.any(np.diff(y) < 0):
            raise ValueError("isotonic knots must be non-decreasing")
        return (1 - TIE) * np.interp(p, x, y) + TIE * p
    raise ValueError(f"unknown kind {k!r}")


def _eval_entry(e, pooled, top, p):
    """Apply a family's map; above `top` swap in pooled/pass-through, kept monotone by a running max."""
    out = _eval_base(e, p)
    mode = e.get("top", "own")
    hi = p >= top
    if mode != "own" and hi.any():
        alt = _eval_entry(pooled, pooled, top, p[hi]) if mode == POOLED and e is not pooled else p[hi]
        # TIE*(p-top) keeps ranking strict when both maps flatten in the top band
        out[hi] = np.maximum(alt, _eval_base(e, np.array([top]))[0]) + TIE * (p[hi] - top)
    return out


def apply_vec(maps, family, p):
    """Vector version of apply_map. Any problem with `maps` returns p unchanged (fail-open)."""
    p = np.asarray(p, float)
    try:
        if maps.get("version") != VERSION:
            raise ValueError("wrong version")
        pooled, top = maps["pooled"], float(maps.get("top", 0.90))
        e = maps["families"].get(family)
        if not e or e.get("source") != "own":
            e = pooled
        out = _eval_entry(e, pooled, top, p)
        if not np.all(np.isfinite(out)):
            raise ValueError("non-finite output")
        return np.clip(out, LO, HI)
    except Exception:
        return p.copy()


def apply_map(maps, family, p):
    """Corrected win chance for one implied chance p in `family` (unknown family -> pooled map)."""
    return float(apply_vec(maps, family, [p])[0])


def _arrays(rows):
    if isinstance(rows, dict):
        return (np.asarray(rows["fam"], object), np.asarray(rows["p"], float),
                np.asarray(rows["won"], float), np.asarray(rows["eid"], object))
    rows = list(rows)
    if not rows:
        return np.array([], object), np.array([]), np.array([]), np.array([], object)
    f, p, y, e = zip(*rows)
    return np.asarray(f, object), np.asarray(p, float), np.asarray(y, float), np.asarray(e, object)


def fit_maps(rows, kind="logit", min_fixtures=2000, min_top_rows=500, top=0.90, as_of=None, n_days=None):
    """Fit the pooled map plus one map per family that has >= min_fixtures distinct fixtures.

    rows: (family, p, won, eid) tuples, or a dict of arrays with keys fam/p/won/eid.
    A family with too few rows at p >= top uses the pooled map there (or pass-through
    when the pooled set is also thin)."""
    fam, p, y, eid = _arrays(rows)

    def one(mask):
        pp = p[mask]
        m = _fit_kind(kind, pp, y[mask])
        m.update(n_rows=int(mask.sum()), n_fixtures=len(set(eid[mask].tolist())),
                 n_top_rows=int((pp >= top).sum()), source="own")
        return m

    pooled = one(np.ones(len(p), bool))
    pooled["top"] = "own" if pooled["n_top_rows"] >= min_top_rows else "identity"
    fams = {}
    for f in sorted(set(fam.tolist())):
        mask = fam == f
        n_fix = len(set(eid[mask].tolist()))
        if n_fix >= min_fixtures:
            m = one(mask)
            if m["n_top_rows"] < min_top_rows:
                m["top"] = POOLED if pooled["top"] == "own" else "identity"
            else:
                m["top"] = "own"
        else:
            m = {"kind": pooled["kind"], "n_rows": int(mask.sum()), "n_fixtures": n_fix,
                 "n_top_rows": int((p[mask] >= top).sum()), "source": POOLED}
        fams[f] = m
    return {"version": VERSION, "kind": kind, "as_of": as_of, "n_days": n_days, "top": top,
            "families": fams, "pooled": pooled}


def _train_dates(dates, as_of, window_days):
    as_of = date.fromisoformat(str(as_of)).isoformat()  # "20261108" is valid ISO but sorts wrongly as text
    lo =(date.fromisoformat(as_of) - timedelta(days=window_days)).isoformat()
    return [d for d in sorted(dates) if lo <= d < as_of]


def fit_from_days(days, as_of, kind="logit", window_days=120, prob_fn=None, **kw):
    """Fit maps from load_days() output using only dates strictly before `as_of` (within the window)."""
    prob_fn = prob_fn or (lambda g: g["p"])
    as_of = date.fromisoformat(str(as_of)).isoformat()
    used = _train_dates(days, as_of, window_days)
    rows = [(family_of_mid(g["mid"]), float(prob_fn(g)), bool(g["won"]), g["eid"]) for d in used for g in days[d]]
    return fit_maps(rows, kind=kind, as_of=as_of, n_days=len(used), **kw)


COST_BANDS = (1.0, 1.2, 1.3, 1.5, 1.8, 2.2, 3.0, float("inf"))   # scoreboard odds bands (hfpts_pool_v6.band_of)


def _band(odds):
    for lo, hi in zip(COST_BANDS, COST_BANDS[1:]):
        if lo <= odds < hi:
            return f"[{lo:g},{hi:g})"
    return f"[{COST_BANDS[0]:g},{COST_BANDS[1]:g})"


def _leg_ret(g):
    if g.get("ret") is not None:
        return float(g["ret"])
    return float(g["odds"]) - 1 if g["won"] else -1.0


def fit_costs(days, as_of, window_days=120, min_n=200):
    """Measured cost table (decision 28e): realised flat return of a 1-unit stake per family x odds band,
    on dates strictly before `as_of` within the window. A family cell with fewer than `min_n` legs is
    marked source 'pooled' (readers use the pooled band). Legs: dicts with mid (or family), odds and
    ret (refund = 0) or won."""
    as_of = date.fromisoformat(str(as_of)).isoformat()
    fam, pooled = {}, {}
    for d in _train_dates(days, as_of, window_days):
        for g in days[d]:
            f = g.get("family") or family_of_mid(g["mid"])
            b, r = _band(float(g["odds"])), _leg_ret(g)
            for cell in (fam.setdefault(f, {}).setdefault(b, [0, 0.0]), pooled.setdefault(b, [0, 0.0])):
                cell[0] += 1
                cell[1] += r
    out_f = {f: {b: {"n": n, "ret": t / n, "source": "own" if n >= min_n else POOLED}
                 for b, (n, t) in sorted(bands.items())} for f, bands in sorted(fam.items())}
    return {"as_of": as_of, "window_days": window_days, "min_n": min_n, "families": out_f,
            "pooled": {b: {"n": n, "ret": t / n} for b, (n, t) in sorted(pooled.items())}}


#: Decision 46: walk-forward selection correction. k = actual / predicted loss rate over a slip's selected legs;
#: TOP39 and PATTERN40 always, themed slips only with >= SELECTION_MIN_N legs. Shrunk toward 1 with SELECTION_PRIOR_N.
SELECTION_CORE = ("TOP39", "PATTERN40")
SELECTION_THEMES = ("GOALS_ONLY", "BTTS_GG", "CORNERS_OVER", "HALVES", "RESULTS")
SELECTION_PRIOR_N = 200
SELECTION_MIN_N = 200


def _selected(smod, kind, legs):
    if kind == "TOP39":
        return smod.build_top_price_only(legs)[0]
    if kind == "PATTERN40":
        return smod.build_top(legs)[0]
    return smod.build_theme(legs, kind)[0]


def fit_selection_k(days, sel_days, as_of, window_days=120, min_train_days=7, n_boot=2000, seed=7, smod=None):
    """{kind: {k, k_raw, n, n_days, ci95_raw, mean_pred_win, win_rate}} from the slips' own selections on earlier
    graded days: day D's legs are priced with maps and costs fitted on the days before D only, the builders pick
    the slip, and k_raw = sum(lost) / sum(1 - predicted win chance). k = 1 + (k_raw - 1) * n / (n + 200).
    Ranking is never changed by k (Set 2 applies it to the shown chance and the slip maths)."""
    from tools.backtest_v6 import _boot_days, _pred_win
    from tools.hfpts_pool_v6 import cost_of, p_hat_of, set_probs
    if smod is None:
        from tools import hfpts_slips_v6 as smod
    as_of = date.fromisoformat(str(as_of)).isoformat()
    rows = {k: [] for k in SELECTION_CORE + SELECTION_THEMES}
    for d in _train_dates(sel_days, as_of, window_days):
        tdates = _train_dates(days, d, window_days)
        if len(tdates) < min_train_days or not sel_days[d]:
            continue
        maps = fit_from_days({x: [g for g in days[x] if g["won"] is not None] for x in tdates}, d)
        costs = fit_costs({x: days[x] for x in tdates}, d)
        legs = []
        for x in sel_days[d]:
            leg = dict(x)
            p, src = p_hat_of(maps, leg["family"], leg["p_mkt"])
            set_probs(leg, p, src, leg.get("p_push") or 0.0)
            leg["cost"] = cost_of(costs, leg["family"], leg["odds"])
            legs.append(leg)
        for kind in rows:
            try:
                picked = _selected(smod, kind, legs)
            except Exception:
                continue
            rows[kind] += [(d, _pred_win(smod, kind, r), r["outcome"] == "win") for r in picked]
    out = {"as_of": as_of, "prior_n": SELECTION_PRIOR_N, "min_n_themes": SELECTION_MIN_N}
    for kind, rr in rows.items():
        n = len(rr)
        if not n or (kind not in SELECTION_CORE and n < SELECTION_MIN_N):
            continue
        lost, pred_lost = [0.0 if w else 1.0 for _, _, w in rr], [1.0 - q for _, q, _ in rr]
        raw = sum(lost) / max(sum(pred_lost), 1e-12)
        out[kind] = {"k": 1 + (raw - 1) * n / (n + SELECTION_PRIOR_N), "k_raw": raw, "n": n,
                     "n_days": len({d for d, _, _ in rr}),
                     "ci95_raw": _boot_days([d for d, _, _ in rr], lost, pred_lost, n_boot, seed),
                     "mean_pred_win": sum(q for _, q, _ in rr) / n, "win_rate": sum(w for _, _, w in rr) / n}
    return out


def save_maps(maps, path=MAPS_PATH):
    """Atomic write: temp file in the same folder, then os.replace."""
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(maps, f)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def load_maps(path=MAPS_PATH, today=None, max_age_days=3):
    """Maps dict, or None when missing, unparseable, wrong version or older than max_age_days."""
    try:
        with open(path, encoding="utf-8") as f:
            maps = json.load(f)
        if not isinstance(maps, dict) or maps.get("version") != VERSION or "pooled" not in maps:
            return None
        today = date.fromisoformat(str(today)).isoformat() if today else date.today().isoformat()
        age = (date.fromisoformat(today) - date.fromisoformat(str(maps["as_of"]))).days
        if age < 0 or age > max_age_days:  # a map fitted after today would have seen the future
            return None
        return maps
    except Exception:
        return None


# ---------------------------------------------------------------- walk-forward evaluator

def _ll(q, y):
    q = np.clip(q, 1e-9, 1 - 1e-9)
    return -(y * np.log(q) + (1 - y) * np.log(1 - q))


def _boot_fixtures(d, codes, n_boot, seed):
    """95% interval of the mean of d, resampling fixtures (all their legs move together)."""
    _, inv = np.unique(codes, return_inverse=True)
    s, c = np.bincount(inv, weights=d), np.bincount(inv).astype(float)
    k, rng, stats = len(s), np.random.default_rng(seed), []
    for i in range(0, n_boot, 200):
        w = rng.multinomial(k, np.full(k, 1.0 / k), size=min(200, n_boot - i)).astype(float)
        stats.append((w @ s) / (w @ c))
    lo, hi = np.percentile(np.concatenate(stats), [2.5, 97.5])
    return {"mean": float(d.mean()), "lo": float(lo), "hi": float(hi)}


def _calib_table(q, y):
    out = {}
    for lo, hi in BANDS:
        m = (q >= lo) & ((q <= hi) if hi == 1.0 else (q < hi))
        n = int(m.sum())
        out[f"[{lo},{hi}{']' if hi == 1.0 else ')'}"] = {
            "n": n, "mean_pred": float(q[m].mean()) if n else None, "win_rate": float(y[m].mean()) if n else None}
    return out


def _report(mask, preds, y, codes, kinds, n_boot, seed):
    base = _ll(preds["identity"][mask], y[mask])
    r = {"n_legs": int(mask.sum()), "n_fixtures": int(len(np.unique(codes[mask]))),
         "log_loss": {}, "brier": {}, "paired_logloss_vs_identity": {}, "calibration": {}}
    for k in kinds:
        q = preds[k][mask]
        ll = _ll(q, y[mask])
        r["log_loss"][k] = float(ll.mean())
        r["brier"][k] = float(((q - y[mask]) ** 2).mean())
        r["calibration"][k] = _calib_table(q, y[mask])
        if k != "identity":
            r["paired_logloss_vs_identity"][k] = _boot_fixtures(ll - base, codes[mask], n_boot, seed)
    return r


def evaluate(days, kinds=("identity", "logit", "isotonic"), min_train_days=7, n_boot=2000, seed=7,
             prob_fn=None, window_days=120, top_k=40, **kw):
    """Walk forward: for each date with >= min_train_days earlier dates, fit on earlier dates only
    and score that date. The identity baseline is the raw de-vigged p (no clamp)."""
    prob_fn = prob_fn or (lambda g: g["p"])
    kinds = tuple(dict.fromkeys(("identity",) + tuple(kinds)))
    dates = sorted(days)
    tests = [d for d in dates if len(_train_dates(dates, d, window_days)) >= min_train_days]
    legs = [(d, g) for d in dates for g in days[d]]
    di = np.array([d for d, _ in legs], object)
    fam = np.array([family_of_mid(g["mid"]) for _, g in legs], object)
    p = np.array([float(prob_fn(g)) for _, g in legs])
    y = np.array([1.0 if g["won"] else 0.0 for _, g in legs])
    odds = np.array([float(g["odds"]) for _, g in legs])
    codes = np.unique(np.array([str(g["eid"]) for _, g in legs], object), return_inverse=True)[1]
    preds = {k: np.full(len(p), np.nan) for k in kinds}
    preds["identity"] = p.copy()
    top = {k: {"pred": [], "won": []} for k in kinds}
    for d in tests:
        tr = np.isin(di, _train_dates(dates, d, window_days))
        te = np.flatnonzero(di == d)
        rows = {"fam": fam[tr], "p": p[tr], "won": y[tr], "eid": codes[tr]}
        for k in kinds:
            if k != "identity":
                maps = fit_maps(rows, kind=k, as_of=d, **kw)
                for f in set(fam[te].tolist()):
                    idx = te[fam[te] == f]
                    preds[k][idx] = apply_vec(maps, f, p[idx])
            q = preds[k][te]
            o = np.lexsort((-odds[te], -q))
            _, first = np.unique(codes[te][o], return_index=True)
            sel = te[o[np.sort(first)[:top_k]]]
            top[k]["pred"].append(float(preds[k][sel].mean()))
            top[k]["won"].append(float(y[sel].mean()))
    mask = np.isin(di, tests)
    out = {"test_dates": tests, "min_train_days": min_train_days, "n_boot": n_boot, "seed": seed,
           "overall": _report(mask, preds, y, codes, kinds, n_boot, seed), "families": {}, "top_check": {}}
    for f in sorted(set(fam[mask].tolist())):
        out["families"][f] = _report(mask & (fam == f), preds, y, codes, kinds, n_boot, seed)
    rng = np.random.default_rng(seed)
    nd = len(tests)
    bidx = rng.integers(0, nd, (n_boot, nd)) if nd else None
    for k in kinds:
        pr, wn = np.array(top[k]["pred"]), np.array(top[k]["won"])
        diff = wn - pr
        ci = np.percentile(diff[bidx].mean(axis=1), [2.5, 97.5]).tolist() if nd else [None, None]
        out["top_check"][k] = {"n_days": nd, "legs_per_day": top_k,
                               "mean_pred": float(pr.mean()) if nd else None,
                               "win_rate": float(wn.mean()) if nd else None,
                               "won_minus_pred": float(diff.mean()) if nd else None, "ci95": ci}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m tools.hfpts_calibration")
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fit")
    f.add_argument("--data-root", default=DATA_ROOT)
    f.add_argument("--as-of", required=True)
    f.add_argument("--out", default=MAPS_PATH)
    f.add_argument("--kind", default="logit", choices=["identity", "logit", "isotonic"])
    f.add_argument("--min-days", type=int, default=0,
                   help="leave the maps file untouched when fewer usable training days exist")
    f.add_argument("--cache-dir", help="per-day graded-leg cache (default <data-root>/learning/v6_days)")
    f.add_argument("--window-days", type=int, default=120)
    f.add_argument("--legs", default="v6", choices=["v6", "market"],
                   help="v6 = every v6-pool market graded through book_as (default); market = the 13 replay markets")
    e = sub.add_parser("evaluate")
    e.add_argument("--data-root", default=DATA_ROOT)
    e.add_argument("--out")
    a = ap.parse_args(argv)
    from tools.backtest_v6 import load_days, load_days_v6
    if a.cmd == "fit":
        if a.legs == "v6":
            as_of = date.fromisoformat(str(a.as_of))   # only the training window, never the as-of day itself
            sel_days = {}
            days = load_days_v6(a.data_root, d_from=(as_of - timedelta(days=a.window_days)).isoformat(),
                                d_to=(as_of - timedelta(days=1)).isoformat(),
                                cache_dir=a.cache_dir or os.path.join(a.data_root, "learning", "v6_days"), sel=sel_days)
            cal = {d: [g for g in v if g["won"] is not None] for d, v in days.items()}   # refunds: no conditional outcome
        else:
            days, _ = load_days(a.data_root)
            cal = days
        maps = fit_from_days(cal, a.as_of, kind=a.kind, window_days=a.window_days)
        if maps["n_days"] < a.min_days:
            print(f"not written: {maps['n_days']} usable days < --min-days {a.min_days}; {a.out} left as it was")
            return 0
        maps["costs"] = fit_costs(days, a.as_of, window_days=a.window_days)
        if a.legs == "v6":
            try:
                maps["selection_k"] = fit_selection_k(days, sel_days, a.as_of, window_days=a.window_days)
            except ImportError as err:      # slip builders missing: no correction, maps still written
                print(f"selection_k skipped: {err}")
        save_maps(maps, a.out)
        print(f"wrote {a.out} ({maps['n_days']} days, {len(maps['families'])} families, costs)")
    else:
        days, _ = load_days(a.data_root)
        res = evaluate(days)
        if a.out:
            os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
            with open(a.out, "w", encoding="utf-8") as fh:
                json.dump(res, fh, indent=1)
            print(f"wrote {a.out}")
        else:
            json.dump(res, sys.stdout, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
