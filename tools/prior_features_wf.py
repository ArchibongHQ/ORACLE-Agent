"""prior_features_wf.py - walk-forward replay test of each prior-engine source against the acceptance bar (issue 16).

Diagnostic only: reads a tools.replay_stats_v1 output folder (<replay-dir>/<date>/method_<date>.json), the results
files and the read-only data root; writes <out>/prior_features_wf.json and <out>/prior_features_wf.md.

Population: every decided (won / lost) priced leg of every STATS_<STORY> slip (deduped by eventId + type_key), the
same population as tools.stats_v1_calibration_wf. Baseline chance = the shipped blend p_blend (stats.p_blend, or
0.2 x p_stats_raw + 0.8 x p_fair when a replay predates PR 3).

Per test day D, fitted only on decided legs dated before D (L2 ridge, tools.hfpts_model_v7.fit_weights_arrays, l2=50):
  baseline   p0 = sigmoid(a + b logit p_blend)
  candidate  p  = sigmoid(a + b logit p_blend + c x feature)   (a, b from the baseline; feature scaled by its train
             RMS; a leg without the feature gets exactly p0, so an absent source changes nothing)

Acceptance bar (a source passes only if ALL hold):
  1. out-of-sample log-loss gain (baseline - candidate) >= 0.002 AND the fixture-bootstrap interval lower bound > 0
     (95%; 99% when more than 5 sources are tested together)
  2. Brier not worse; ECE not worse beyond sampling noise (fixture-bootstrap test)
  3. each half of the scored window (first / second half of the days) not worse
  4. coverage >= 60% of scored fixtures, and legs without the feature unchanged
  5. >= 800 decided scored legs; weights L2-shrunk (l2 = 50)
  6. behind its own flag (default off) and no look-ahead (every value stamped before kickoff)
CLV (log of taken odds / closing odds, tools.stats_clv's definition) is reported as an evaluation column only.

CLI: python -m tools.prior_features_wf --replay-dir DIR --results-dir DIR --out DIR [--data-root .tmp]
         [--sources odds_move,spi,...] [--min-train 300] [--n-boot 2000]
"""
import argparse
import json
import math
import os
import sys
from pathlib import Path

import numpy as np

from tools import prior_features as PF
from tools.hfpts_model_v7 import fit_weights_arrays
from tools.replay_stats_v1 import grade_leg, load_results

EPS = 1e-6
L2 = 50.0
MIN_GAIN, MIN_COVERAGE, MIN_LEGS = 0.002, 0.60, 800
N_BOOT_ECE = 500  # fixture-bootstrap resamples for the ECE-not-worse test
BINS = 10


def _clip(p):
    return np.clip(np.asarray(p, float), EPS, 1 - EPS)


def _logit(p):
    p = _clip(p)
    return np.log(p / (1 - p))


def _sig(z):
    return 1 / (1 + np.exp(-np.asarray(z, float)))


def _ll(q, y):
    q = _clip(q)
    return -(y * np.log(q) + (1 - y) * np.log(1 - q))


def ece(p, y):
    p, y = np.asarray(p, float), np.asarray(y, float)
    idx = np.minimum((p * BINS).astype(int), BINS - 1)
    return float(sum((idx == b).mean() * abs(y[idx == b].mean() - p[idx == b].mean())
                     for b in range(BINS) if (idx == b).any()))


# ------------------------------------------------------------------ data
def _f(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def collect(replay_dir, results_dir):
    """[row] decided priced story-slip legs; row['leg'] keeps the replay leg for the feature functions."""
    rows = []
    for day in sorted(os.listdir(replay_dir)):
        p = Path(replay_dir) / day / f"method_{day}.json"
        if not p.exists():
            continue
        slips = (json.loads(p.read_text(encoding="utf-8")).get("slips")) or {}
        res, _ = load_results(day, results_dir, {}, None)
        if not res:
            continue
        seen = set()
        for kind, legs in slips.items():
            if not kind.startswith("STATS_") or kind.startswith("STATS_BEST"):
                continue
            for leg in legs or []:
                key = (leg.get("eventId"), leg.get("type_key"))
                st = leg.get("stats") or {}
                pf = _f(st.get("p_fair"))
                pb = _f(st.get("p_blend"))
                if pb is None and pf is not None:
                    raw = _f(st.get("p_stats_raw")) or _f(st.get("p_stats"))
                    pb = None if raw is None else 0.2 * raw + 0.8 * pf
                if key in seen or pb is None or pf is None or _f(leg.get("odds")) is None:
                    continue
                seen.add(key)
                out, _, _ = grade_leg(leg, res)
                if out not in ("win", "loss"):
                    continue
                rows.append({"date": day, "event": str(leg.get("eventId")), "story": st.get("story"),
                             "p_blend": pb, "p_fair": pf, "odds": float(leg["odds"]),
                             "y": 1.0 if out == "win" else 0.0, "leg": leg})
    return rows


# ------------------------------------------------------------------ fit
def _fit_base(pb, y):
    X = np.column_stack([np.ones(len(pb)), _logit(pb)])
    w = fit_weights_arrays(pb, y, X, inputs=("a", "b"), l2=L2, prior={}, min_rows=1)["weights"]
    return w.get("a", 0.0), w.get("b", 0.0)


def _base_pred(pb, ab):
    z = _logit(pb)
    return _sig(z + ab[0] + ab[1] * z)


def walk_forward(rows, x, min_train=300):
    """x: feature per row (NaN = absent). Returns scored rows: (index, q_base, q_feat, c) per test leg."""
    days = sorted({r["date"] for r in rows})
    d_arr = np.array([r["date"] for r in rows])
    pb = np.array([r["p_blend"] for r in rows])
    y = np.array([r["y"] for r in rows])
    x = np.asarray(x, float)
    out, coefs = [], []
    for d in days:
        tr, te = np.flatnonzero(d_arr < d), np.flatnonzero(d_arr == d)
        if len(tr) < min_train or not len(te):
            continue
        ab = _fit_base(pb[tr], y[tr])
        p0_tr, p0_te = _base_pred(pb[tr], ab), _base_pred(pb[te], ab)
        have = x[tr][np.isfinite(x[tr])]
        scale = float(np.sqrt(np.mean(have ** 2))) if len(have) else 0.0
        c = 0.0
        if scale > 0:
            xt = np.nan_to_num(x[tr] / scale, nan=0.0)
            c = fit_weights_arrays(p0_tr, y[tr], xt[:, None], inputs=("c",), l2=L2, prior={})["weights"].get("c", 0.0)
        xs = np.nan_to_num(x[te] / scale, nan=0.0) if scale > 0 else np.zeros(len(te))
        q = _sig(_logit(p0_te) + c * xs)
        coefs.append({"date": d, "n_train": int(len(tr)), "a": ab[0], "b": 1 + ab[1], "c": c, "scale": scale})
        for j, i in enumerate(te):
            out.append((int(i), float(p0_te[j]), float(q[j])))
    return out, coefs


# ------------------------------------------------------------------ bar
def evaluate(rows, x, n_sources=1, min_train=300, n_boot=2000, seed=7, lookahead_dropped=0):
    """Walk-forward + the six bar lines for one feature vector. Returns a dict with 'pass' and per-line results."""
    scored, coefs = walk_forward(rows, x, min_train)
    level = 0.99 if n_sources > 5 else 0.95
    res = {"level": level, "n": len(scored), "coefs": coefs, "lookahead_dropped": lookahead_dropped}
    if not scored:
        res.update({"pass": False, "lines": {"1_logloss": False, "2_brier_ece": False, "3_halves": False,
                                             "4_coverage": False, "5_legs_l2": False, "6_flag_lookahead": True}})
        res["coverage"] = 0.0
        return res
    idx = np.array([s[0] for s in scored])
    qb, qf = np.array([s[1] for s in scored]), np.array([s[2] for s in scored])
    y = np.array([rows[i]["y"] for i in idx])
    xv = np.asarray(x, float)[idx]
    present = np.isfinite(xv)
    ev = np.array([rows[i]["event"] for i in idx])
    days = np.array([rows[i]["date"] for i in idx])
    gain_i = _ll(qb, y) - _ll(qf, y)
    gain = float(gain_i.mean())
    # fixture bootstrap
    uniq, inv = np.unique(ev, return_inverse=True)
    sums = np.bincount(inv, weights=gain_i)
    cnts = np.bincount(inv)
    rng = np.random.default_rng(seed)
    bs = []
    for _ in range(n_boot):
        k = rng.integers(0, len(uniq), len(uniq))
        bs.append(sums[k].sum() / cnts[k].sum())
    lo, hi = np.percentile(bs, [100 * (1 - level) / 2, 100 * (1 + level) / 2])
    brier_b, brier_f = float(np.mean((qb - y) ** 2)), float(np.mean((qf - y) ** 2))
    ece_b, ece_f = ece(qb, y), ece(qf, y)
    # ECE line = bootstrap test: fail only if the feature is worse than baseline beyond sampling noise
    groups = [np.flatnonzero(inv == g) for g in range(len(uniq))]
    ece_diffs = []
    for _ in range(N_BOOT_ECE):
        ix = np.concatenate([groups[g] for g in rng.integers(0, len(uniq), len(uniq))])
        ece_diffs.append(ece(qf[ix], y[ix]) - ece(qb[ix], y[ix]))
    ece_worse_lo = float(np.percentile(ece_diffs, 100 * (1 - level) / 2))
    ud = sorted(set(days))
    first = np.isin(days, ud[:len(ud) // 2])
    h1 = float(gain_i[first].mean()) if first.any() else 0.0
    h2 = float(gain_i[~first].mean()) if (~first).any() else 0.0
    fx_all = set(ev)
    fx_have = set(ev[present])
    coverage = len(fx_have) / len(fx_all) if fx_all else 0.0
    absent_max = float(np.max(np.abs(qf[~present] - qb[~present]))) if (~present).any() else 0.0
    lines = {
        "1_logloss": bool(gain >= MIN_GAIN and lo > 0),
        "2_brier_ece": bool(brier_f <= brier_b + 1e-12 and ece_worse_lo <= 0),
        "3_halves": bool(h1 >= -1e-12 and h2 >= -1e-12),   # float tolerance: an absent feature scores 0 gain
        "4_coverage": bool(coverage >= MIN_COVERAGE and absent_max < 1e-12),
        "5_legs_l2": bool(len(scored) >= MIN_LEGS),
        "6_flag_lookahead": True,  # default-off flag by construction; look-ahead values were dropped before fitting
    }
    res.update({"gain": gain, "ci": [float(lo), float(hi)], "brier_base": brier_b, "brier_feat": brier_f,
                "ece_base": ece_b, "ece_feat": ece_f, "ece_worse_lo": ece_worse_lo, "half1": h1, "half2": h2, "coverage": coverage,
                "legs_present": int(present.sum()), "fixtures": len(fx_all), "absent_max_change": absent_max,
                "ll_base": float(_ll(qb, y).mean()), "ll_feat": float(_ll(qf, y).mean()),
                "ll_raw_blend": float(_ll(np.array([rows[i]["p_blend"] for i in idx]), y).mean()),
                "lines": lines, "pass": all(lines.values()),
                "c_last": coefs[-1]["c"] if coefs else 0.0})
    return res


# ------------------------------------------------------------------ run
def features_for(rows, source, data_root):
    """(values, lookahead_dropped): NaN where the source has no value."""
    x = np.full(len(rows), np.nan)
    dropped = 0
    for i, r in enumerate(rows):
        try:
            raw = PF.FUNCS[source](r["leg"], data_root)
        except Exception:  # noqa: BLE001 - fail open
            raw = None
        v = PF.feature(source, r["leg"], data_root)
        if raw and raw.get("value") is not None and v is None:
            dropped += 1
        if v is not None:
            x[i] = v
    return x, dropped


def team_join_rate(rows, source, data_root):
    """Share of fixtures whose teams join the source at all (asked as a 1X2 Home leg, so a side-less leg type does not
    hide a working join). odds_move is keyed by selection, so this is its leg-level closing-sighting rate."""
    first = {}
    for r in rows:
        first.setdefault(r["event"], r["leg"])
    hit = 0
    for leg in first.values():
        probe = leg if source == "odds_move" else dict(leg, book_as={"market_name": "1X2", "selection_desc": "Home"})
        hit += PF.feature(source, probe, data_root) is not None
    return hit / len(first) if first else 0.0


def clv_column(rows, data_root):
    """Mean CLV (log taken odds / closing odds) over legs with a closing sighting: evaluation only."""
    v = []
    for r in rows:
        try:
            m = PF.odds_move(r["leg"], data_root)
        except Exception:  # noqa: BLE001
            m = None
        if m:
            v.append(m["value"])
    return {"n": len(v), "mean_clv": float(np.mean(v)) if v else None}


def _fmt(x, nd=4):
    return "-" if x is None else f"{x:+.{nd}f}"


def build_report(doc):
    L = ["# Prior-engine sources: walk-forward acceptance test (fix plan issue 16, PR 8)", "", doc["note"], "",
         f"Sources tested together: {doc['n_sources']} -> interval level {int(100 * doc['level'])}%.", "",
         "Coverage = share of scored fixtures with a value on at least one scored leg (the bar). Team join = share of "
         "all fixtures whose two teams join the source when asked as a 1X2 Home leg (rating sources give no value "
         "for side-less legs such as totals and BTTS).", "",
         "| source | flag (default off) | team join | coverage (fixtures) | legs with value | scored legs | log-loss gain [CI] | "
         "Brier base -> feat | ECE base -> feat | half 1 / half 2 gain | c (last day) | look-ahead dropped | verdict |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for s, r in doc["sources"].items():
        if "gain" not in r:
            L.append(f"| {s} | `{PF.flag_name(s)}` | {100 * r.get('team_join', 0):.1f}% | {100 * r.get('coverage', 0):.1f}% | 0 | {r['n']} | - | - | - | - | - | "
                     f"{r['lookahead_dropped']} | FAIL |")
            continue
        L.append(f"| {s} | `{PF.flag_name(s)}` | {100 * r.get('team_join', 0):.1f}% | {100 * r['coverage']:.1f}% of {r['fixtures']} | "
                 f"{r['legs_present']} | {r['n']} | {_fmt(r['gain'])} [{_fmt(r['ci'][0])}, {_fmt(r['ci'][1])}] | "
                 f"{r['brier_base']:.4f} -> {r['brier_feat']:.4f} | {r['ece_base']:.3f} -> {r['ece_feat']:.3f} | "
                 f"{_fmt(r['half1'])} / {_fmt(r['half2'])} | {r['c_last']:+.3f} | {r['lookahead_dropped']} | "
                 f"{'PASS' if r['pass'] else 'FAIL'} |")
    L += ["", "## Bar lines per source", ""]
    names = {"1_logloss": "1. log-loss gain >= 0.002 and CI lower bound > 0",
             "2_brier_ece": "2. Brier not worse, ECE not significantly worse (bootstrap)",
             "3_halves": "3. both half-windows not worse",
             "4_coverage": "4. coverage >= 60% of fixtures, absent = unchanged",
             "5_legs_l2": "5. >= 800 decided legs, L2-shrunk weights (l2 = 50)",
             "6_flag_lookahead": "6. own flag default off, no look-ahead"}
    for s, r in doc["sources"].items():
        L += [f"**{s}** - {'PASS' if r['pass'] else 'FAIL'}", ""]
        for k, t in names.items():
            L.append(f"- {t}: {'yes' if r['lines'][k] else 'NO'}")
        L.append("")
    L += ["## PR 9 hooks (stubs, not tested)", "", ", ".join(PF.PR9_HOOKS) + ": arrive with feature/sportybet-data-wiring.",
          "", f"CLV evaluation column (not a model input): {doc['clv']['n']} legs with a closing sighting, mean "
          f"log(taken / closing) {_fmt(doc['clv']['mean_clv'])}.", ""]
    return "\n".join(L) + "\n"


def run(replay_dir, results_dir, out_dir, data_root, sources=PF.SOURCES, min_train=300, n_boot=2000):
    rows = collect(replay_dir, results_dir)
    doc = {"note": (f"Replay dir {replay_dir}; data root {data_root}; {len(rows)} decided priced story-slip legs over "
                    f"{len({r['date'] for r in rows})} days ({len({r['event'] for r in rows})} fixtures). Baseline = "
                    "sigmoid(a + b logit p_blend) fitted on earlier days only."),
           "n_sources": len(sources), "level": 0.99 if len(sources) > 5 else 0.95, "sources": {},
           "clv": clv_column(rows, data_root)}
    for s in sources:
        x, dropped = features_for(rows, s, data_root)
        r = evaluate(rows, x, len(sources), min_train, n_boot, lookahead_dropped=dropped)
        r.pop("coefs", None)
        r["team_join"] = team_join_rate(rows, s, data_root)
        doc["sources"][s] = r
        print(f"[prior-wf] {s}: coverage {100 * r.get('coverage', 0):.1f}% gain {r.get('gain')} "
              f"{'PASS' if r['pass'] else 'FAIL'}", file=sys.stderr)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "prior_features_wf.json").write_text(json.dumps(doc, indent=1, default=float), encoding="utf-8")
    (out / "prior_features_wf.md").write_text(build_report(doc), encoding="utf-8")
    return doc


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--replay-dir", required=True)
    ap.add_argument("--results-dir", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--data-root", default=".tmp")
    ap.add_argument("--sources", default=",".join(PF.SOURCES))
    ap.add_argument("--min-train", type=int, default=300)
    ap.add_argument("--n-boot", type=int, default=2000)
    a = ap.parse_args(argv)
    run(a.replay_dir, a.results_dir, a.out, a.data_root, tuple(s for s in a.sources.split(",") if s),
        a.min_train, a.n_boot)
    print(f"wrote {Path(a.out) / 'prior_features_wf.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
