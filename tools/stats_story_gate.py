"""stats-v1 per-story gate (plan PR 4b, owner decision 11): metrics, suspension state and recalibration maps.

Nightly, after settlement, past data only (method files dated strictly before --as-of):

1. Settled legs. Every leg of every STATS_<STORY> slip (all chosen legs of that story, booked or not) and of the
   TOP39 price-only benchmark in <data-root>/oracle_engine/method_<date>.json, graded from its booked market text
   (tools/settlement/book_as_grade) against <data-root>/results/results_<date>.json (and the next day's file) with
   every count stat (tools/v6_shadow.match_result). "Decided" = won or lost outright; refunds and half results
   count as settled but stay out of the chance metrics (the stats chance is P(win | no refund)).
2. Per-story metrics over its decided legs: n, log-loss of p_stats vs log-loss of the de-vigged book p_fair on the
   same legs, ECE (10 equal-width bins), real hit rate vs mean claimed chance (p_stats), flat return per settled leg
   vs TOP39 on the same days with a 95% interval that resamples whole days (tools/backtest_v6._cmp_block).
3. Suspension: a story with >= 100 decided legs is SUSPENDED when, over its last 100 decided legs, ECE > 0.06 or
   the hit rate is more than 5 pts below the mean claimed chance. Fewer than 100 decided legs = LIVE (not
   evaluated). Each night re-evaluates, so a story that recovers goes live again. Written to
   <data-root>/stats_story_state.json; the engine subtracts `suspended` from slips.stats.live_stories (the
   checked-in contract is never edited).
4. Recalibration maps per story on the raw stats chance (p_stats_raw, else p_stats): isotonic (pool adjacent
   violators) for two-way legs, one-vs-rest temperature scaling sigmoid(logit(p) / T) for 1X2 (three-way) legs.
   Written to <data-root>/stats_calibration.json with each component's n; tools/hfpts_stats_story.calibrate applies
   a component only when its n >= 300 (CAL_MIN_N). A missing, unreadable, stale (> 3 days) or future map changes
   nothing.

Run:  python -m tools.stats_story_gate --data-root .tmp --as-of YYYY-MM-DD [--lookback-days 365] [--n-boot 2000]
Prints the Telegram summary (one line per story) on stdout; writes only the two JSON files.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
from pathlib import Path

import numpy as np

from tools.hfpts_slips_stats import KIND_OF
from tools.hfpts_stats_story import CAL_MIN_N, STORIES, three_way

ROOT = Path(__file__).resolve().parents[1]
STATE_PATH = ROOT / ".tmp" / "stats_story_state.json"
CALIB_PATH = ROOT / ".tmp" / "stats_calibration.json"
VERSION = 1
ECE_MAX = 0.06           # suspend above this ECE (last WINDOW decided legs)
HIT_GAP_MAX = 0.05       # suspend when claimed - hit rate is more than this (last WINDOW decided legs)
MIN_EVAL = 100           # a story is evaluated only from this many decided legs
WINDOW = 100
ECE_BINS = 10
MAX_AGE_DAYS = 3         # a calibration map older than this is stale (no change)
DECIDED = ("win", "loss")


# ------------------------------------------------------------------ settled legs
def _f(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _grade(leg, results):
    """(outcome, odds) of one slip leg, or (None, odds) when it cannot be settled."""
    from tools.settlement.book_as_grade import grade_book_as
    from tools.v6_shadow import match_result
    odds = _f(leg.get("odds"))
    res = results.get(leg.get("eventId")) or results.get(str(leg.get("eventId")))
    mr = match_result(res) if res else None
    if odds is None or odds <= 1 or mr is None:
        return None, odds
    g, _ = grade_book_as(leg.get("book_as") or {}, mr, odds)
    return (None if g is None else str(g.outcome).replace("_", "-")), odds


def settled_legs(data_root, as_of, lookback_days=None):
    """({story: [row]}, [TOP39 row]) for method files dated before `as_of` (and within lookback_days of it)."""
    from tools.backtest_v6 import leg_mult
    from tools.scoreboard import load_results, method_files
    end = (dt.date.fromisoformat(as_of) - dt.timedelta(days=1)).isoformat()
    lo = (dt.date.fromisoformat(as_of) - dt.timedelta(days=lookback_days)).isoformat() if lookback_days else None
    by_story, top = {s: [] for s in STORIES}, []
    for d, p in method_files(data_root, lo, end):
        try:
            with open(p, encoding="utf-8") as fh:
                slips = json.load(fh).get("slips") or {}
        except (OSError, ValueError):
            continue
        todo = [(s, slips.get(k)) for s, k in KIND_OF.items() if slips.get(k)]
        if not todo:
            continue                                  # not a stats-v1 day: its TOP39 is not a comparison day
        results = load_results(data_root, d)
        for story, legs in todo:
            for rank, leg in enumerate(legs, 1):
                st = leg.get("stats") if isinstance(leg, dict) else None
                if not st or _f(st.get("p_stats")) is None:
                    continue
                outcome, odds = _grade(leg, results)
                if outcome is None:
                    continue
                by_story[story].append({
                    "date": d, "eventId": str(leg.get("eventId")), "rank": rank, "outcome": outcome, "odds": odds,
                    "ret": leg_mult(outcome, odds) - 1, "p_stats": _f(st["p_stats"]),
                    "p_raw": _f(st.get("p_stats_raw")) if st.get("p_stats_raw") is not None else _f(st["p_stats"]),
                    "p_win": _f(st.get("p_stats_win")), "p_push": _f(st.get("p_stats_push")) or 0.0,
                    "p_fair": _f(st.get("p_fair")), "three_way": three_way(leg)})
        for rank, leg in enumerate(slips.get("TOP39") or [], 1):
            if not isinstance(leg, dict):
                continue
            outcome, odds = _grade(leg, results)
            if outcome is None:
                continue
            v6 = leg.get("v6") or {}
            q = _f(v6.get("q")) if v6.get("q") is not None else _f(leg.get("p"))
            top.append({"date": d, "eventId": str(leg.get("eventId")), "rank": rank, "outcome": outcome,
                        "odds": odds, "ret": leg_mult(outcome, odds) - 1, "q": q or 0.0,
                        "p_push": _f(v6.get("p_push")) or 0.0})
    return by_story, top


# ------------------------------------------------------------------ metrics
def _ll(p, y):
    p = min(max(float(p), 1e-9), 1 - 1e-9)
    return -math.log(p) if y else -math.log(1 - p)


def ece(p, y, bins=ECE_BINS):
    """Expected calibration error: sum over equal-width bins of (bin share) x |hit rate - mean chance|."""
    p, y = np.asarray(p, float), np.asarray(y, float)
    if not len(p):
        return None
    idx = np.minimum((p * bins).astype(int), bins - 1)
    tot = 0.0
    for b in range(bins):
        m = idx == b
        if m.any():
            tot += m.sum() / len(p) * abs(y[m].mean() - p[m].mean())
    return float(tot)


def _decided(rows):
    return sorted((r for r in rows if r["outcome"] in DECIDED), key=lambda r: (r["date"], r["rank"], r["eventId"]))


def chance_metrics(rows):
    """n / hit / claimed / ECE / log-loss vs book over the decided legs of `rows`."""
    dec = _decided(rows)
    p = [r["p_stats"] for r in dec]
    y = [r["outcome"] == "win" for r in dec]
    both = [r for r in dec if r.get("p_fair") is not None]
    yb = [r["outcome"] == "win" for r in both]
    ll_m = sum(_ll(r["p_stats"], w) for r, w in zip(both, yb)) / len(both) if both else None
    ll_b = sum(_ll(r["p_fair"], w) for r, w in zip(both, yb)) / len(both) if both else None
    return {"n": len(dec), "hit": sum(y) / len(y) if y else None, "claimed": sum(p) / len(p) if p else None,
            "ece": ece(p, y), "ll_n": len(both), "log_loss": ll_m, "log_loss_book": ll_b,
            "log_loss_minus_book": None if ll_m is None else ll_m - ll_b}


def return_vs_top(rows, top, n_boot=2000, seed=7):
    """Flat return per settled leg of the story minus TOP39's on the days both settled legs, 95% day bootstrap."""
    from tools.backtest_v6 import _cmp_block
    dates = sorted({r["date"] for r in rows} & {r["date"] for r in top})
    if not dates:
        return {"days": 0, "return": None, "return_top39": None, "diff": None, "ci95": [None, None]}
    shape = lambda rs, q: [(r["date"], r["eventId"], r["rank"], r[q] or 0.0, r["p_push"], r["odds"], r["outcome"],
                            r[q] or 0.0) for r in rs]
    blk = _cmp_block(shape(rows, "p_win"), shape(top, "q"), dates, 0.0, math.inf, n_boot, seed)
    if blk is None:
        return {"days": len(dates), "return": None, "return_top39": None, "diff": None, "ci95": [None, None]}
    d = blk["arm_minus_base"]["return_per_leg"]
    return {"days": len(dates), "return": blk["arm"]["return_per_leg"], "return_top39": blk["base"]["return_per_leg"],
            "diff": d["diff"], "ci95": d["ci95_by_day"]}


def gate(rows):
    """('LIVE' | 'SUSPENDED', reason, window metrics). Evaluated only from MIN_EVAL decided legs."""
    dec = _decided(rows)
    if len(dec) < MIN_EVAL:
        return "LIVE", f"not evaluated: {len(dec)} decided legs (needs {MIN_EVAL})", None
    w = chance_metrics(dec[-WINDOW:])
    why = []
    if round(w["ece"], 9) > ECE_MAX:
        why.append(f"ECE {w['ece']:.3f} > {ECE_MAX:.2f}")
    gap = round(w["claimed"] - w["hit"], 9)
    if gap > HIT_GAP_MAX:
        why.append(f"hit {100 * w['hit']:.1f}% is {100 * gap:.1f} pts below claimed {100 * w['claimed']:.1f}%")
    reason = f"last {WINDOW} legs: " + ("; ".join(why) if why else "within limits")
    return ("SUSPENDED" if why else "LIVE"), reason, w


# ------------------------------------------------------------------ recalibration maps
def fit_isotonic(p, y):
    """Pool-adjacent-violators fit -> {'kind': 'isotonic', 'knots': [x, y]} (hfpts_calibration knot format)."""
    p, y = np.asarray(p, float), np.asarray(y, float)
    if len(p) < 2 or y.min() == y.max():
        return {"kind": "identity"}
    xs, inv = np.unique(p, return_inverse=True)
    w = np.bincount(inv).astype(float)
    m = np.bincount(inv, weights=y) / w
    blocks = []                                        # [sum_w, mean, x_lo, x_hi]
    for x, wi, mi in zip(xs, w, m):
        blocks.append([wi, mi, x, x])
        while len(blocks) > 1 and blocks[-2][1] >= blocks[-1][1]:
            b = blocks.pop()
            a = blocks[-1]
            a[1] = (a[0] * a[1] + b[0] * b[1]) / (a[0] + b[0])
            a[0] += b[0]
            a[3] = b[3]
    kx, ky = [], []
    for _, mi, lo, hi in blocks:
        for x in ((lo,) if lo == hi else (lo, hi)):
            kx.append(float(x))
            ky.append(float(mi))
    return {"kind": "isotonic", "knots": [kx, ky]}


def fit_temperature(p, y):
    """One-vs-rest temperature T of sigmoid(logit(p) / T), maximum likelihood over T in [0.2, 5]."""
    from scipy.optimize import minimize_scalar
    p, y = np.clip(np.asarray(p, float), 1e-6, 1 - 1e-6), np.asarray(y, float)
    if len(p) < 2 or y.min() == y.max():
        return {"kind": "identity"}
    z = np.log(p / (1 - p))

    def nll(lt):
        q = np.clip(1 / (1 + np.exp(-z / math.exp(lt))), 1e-9, 1 - 1e-9)
        return -float(np.sum(y * np.log(q) + (1 - y) * np.log(1 - q)))
    r = minimize_scalar(nll, bounds=(math.log(0.2), math.log(5.0)), method="bounded")
    return {"kind": "temperature", "T": round(math.exp(float(r.x)), 6)}


def fit_story_map(rows):
    """{'n', 'two_way': {...}, 'three_way': {...}} on the raw stats chance of the decided legs."""
    dec = _decided(rows)
    out = {"n": len(dec)}
    for key, fit, pick in (("two_way", fit_isotonic, False), ("three_way", fit_temperature, True)):
        sub = [r for r in dec if bool(r["three_way"]) == pick and r["p_raw"] is not None]
        comp = fit([r["p_raw"] for r in sub], [r["outcome"] == "win" for r in sub])
        out[key] = dict(comp, n=len(sub))
    return out


# ------------------------------------------------------------------ loaders (the engine reads these)
def _read(path):
    try:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError, TypeError):
        return None
    return doc if isinstance(doc, dict) and doc.get("version") == VERSION else None


def load_state(path=STATE_PATH, today=None):
    """The suspension state, or None when missing / unreadable / dated after `today` (never a future state)."""
    doc = _read(path)
    if doc is None or (today and str(doc.get("as_of") or "") > str(today)):
        return None
    return doc


def load_calibration(path=CALIB_PATH, today=None, max_age_days=MAX_AGE_DAYS):
    """{story: map} or None when missing, unreadable, stale (older than max_age_days) or dated after `today`."""
    doc = _read(path)
    if doc is None or not isinstance(doc.get("stories"), dict):
        return None
    if today:
        try:
            age = (dt.date.fromisoformat(str(today)) - dt.date.fromisoformat(str(doc.get("as_of")))).days
        except ValueError:
            return None
        if age < 0 or age > max_age_days:
            return None
    return doc["stories"]


# ------------------------------------------------------------------ the nightly run
def _pct(x):
    return "n/a" if x is None else f"{100 * x:.1f}%"


def _sgn(x, d=3):
    return "n/a" if x is None else f"{x:+.{d}f}"


def summary_line(story, s):
    m, rv, w = s["metrics"], s["return_vs_top39"], s.get("window") or {}
    ll = ("n/a" if m["log_loss"] is None else
          f"{m['log_loss']:.3f} vs book {m['log_loss_book']:.3f}")
    ci = rv["ci95"]
    cis = f" [{_sgn(ci[0])},{_sgn(ci[1])}]" if ci and ci[0] is not None else ""
    gate_part = (f" | last{WINDOW} hit {_pct(w.get('hit'))} vs {_pct(w.get('claimed'))}, ECE "
                 f"{w['ece']:.3f}" if w else "")
    return (f"{story} {s['status']} n={m['n']} | hit {_pct(m['hit'])} vs claimed {_pct(m['claimed'])} | ECE "
            f"{'n/a' if m['ece'] is None else format(m['ece'], '.3f')} | LL {ll} | ret vs TOP39 {_sgn(rv['diff'])}{cis}"
            f"{gate_part}")


def summary_text(state):
    sus = sorted(state["suspended"])
    head = (f"ORACLE stats stories {state['as_of']} (settled legs before today): "
            f"{len(STORIES) - len(sus)} live, {len(sus)} suspended" + (f" ({', '.join(sus)})" if sus else ""))
    return "\n".join([head] + [summary_line(s, state["stories"][s]) for s in STORIES])


def run(data_root, as_of, lookback_days=None, n_boot=2000, seed=7, state_out=None, calib_out=None, now=None):
    """Evaluate every story, write the state and calibration files, return (state, calibration)."""
    from tools.hfpts_selection_engine import _atomic_write
    by_story, top = settled_legs(data_root, as_of, lookback_days)
    stories, suspended, maps = {}, {}, {}
    for story in STORIES:
        rows = by_story[story]
        status, reason, window = gate(rows)
        stories[story] = {"status": status, "reason": reason, "settled": len(rows), "metrics": chance_metrics(rows),
                          "window": window, "return_vs_top39": return_vs_top(rows, top, n_boot, seed)}
        if status == "SUSPENDED":
            suspended[story] = {"reason": reason, "metrics": window}
        maps[story] = fit_story_map(rows)
    stamp = (now or dt.datetime.now(dt.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    rules = {"ece_max": ECE_MAX, "hit_gap_max": HIT_GAP_MAX, "min_eval": MIN_EVAL, "window": WINDOW,
             "ece_bins": ECE_BINS, "cal_min_n": CAL_MIN_N}
    state = {"version": VERSION, "as_of": as_of, "generated_at": stamp, "rules": rules, "suspended": suspended,
             "stories": stories, "top39_settled": len(top)}
    calib = {"version": VERSION, "as_of": as_of, "generated_at": stamp, "min_n": CAL_MIN_N,
             "method": {"two_way": "isotonic (PAV) on p_stats_raw", "three_way": "temperature sigmoid(logit(p)/T)"},
             "stories": maps}
    root = Path(data_root)
    for doc, out in ((state, state_out or root / "stats_story_state.json"),
                     (calib, calib_out or root / "stats_calibration.json")):
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        _atomic_write(Path(out), doc)
    return state, calib


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--data-root", default=os.path.join(ROOT, ".tmp"))
    ap.add_argument("--as-of", required=True, help="YYYY-MM-DD; only method files dated before it are read")
    ap.add_argument("--lookback-days", type=int, default=365)
    ap.add_argument("--n-boot", type=int, default=2000)
    ap.add_argument("--state-out")
    ap.add_argument("--calib-out")
    a = ap.parse_args(argv)
    state, _ = run(a.data_root, a.as_of, a.lookback_days, a.n_boot, state_out=a.state_out, calib_out=a.calib_out)
    print(summary_text(state))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
