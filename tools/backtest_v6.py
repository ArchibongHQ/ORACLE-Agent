"""Backtest of probability rules and slip rules on raw daily SportyBet snapshots.

What it measures: for every gradeable market outcome ("leg") offered on past days,
how often the leg really won, what a flat 1-unit stake on it would have returned,
how well a probability rule (default: the bookmaker's de-vigged price) is
calibrated, and what happens if each day you build one slip from the N most
probable legs (at most one leg per fixture, above an odds floor).

Inputs (under --data-root, default <repo>/.tmp):
  fixtures/archive/sportybet_<date>*.json.gz  raw odds snapshots (first file per date)
  results/results_<date>.json                 final scores / half-time / corners

Run:  python -m tools.backtest_v6 --data-root DIR [--from D] [--to D]
          [--prob market] [--floors 1.0,1.05,...] [--sizes 40,20,...] [--out FILE]
      python -m tools.backtest_v6 --compare-devig [--out FILE]   (de-vig methods per family)

Add a market: one entry in MARKETS. Add a probability rule: one entry in PROB_FNS.
"""
import argparse
import glob
import gzip
import json
import math
import os
import re
import statistics
from collections import Counter, defaultdict
from functools import lru_cache

from tools.hfpts_devig import devig
from tools.hfpts_families import family_of_mid

SENIOR_EXCLUDE = re.compile(
    r"\bU-?(1[5-9]|2[0-3])\b|Reserve|Youth|Women|Femen|Frauen|Ladies|Primavera|Juvenil|Academy",
    re.IGNORECASE,
)
MIN_FIXTURES = 60
BANDS = [(0.5, 0.7), (0.7, 0.8), (0.8, 0.9), (0.9, 0.95), (0.95, 0.98), (0.98, 1.01)]
LINE_RE = re.compile(r"total=(-?\d+(?:\.\d+)?)")


def _pair(a, b):
    return None if a is None or b is None else (a, b)


def _tot(r):
    return _pair(r.get("home_goals"), r.get("away_goals"))


def _sum(r, keys):
    p = _pair(r.get(keys[0]), r.get(keys[1]))
    return None if p is None else p[0] + p[1]


def _corner(r, side):
    return (r.get("corners") or {}).get(side)


def _over_under(value_fn):
    def grade(r, line, desc):
        v = value_fn(r)
        if v is None or line is None or line % 1 != 0.5:
            return None
        if desc.startswith("Over"):
            return v > line
        if desc.startswith("Under"):
            return v < line
        return None
    return grade


def _second_half(r):
    ht = _pair(r.get("home_goals_ht"), r.get("away_goals_ht"))
    ft = _tot(r)
    return None if ht is None or ft is None else ft[0] + ft[1] - ht[0] - ht[1]


def _total_corners(r):
    h, a = _corner(r, "home"), _corner(r, "away")
    return None if h is None or a is None else h + a


def _yes_no(cond_fn):
    def grade(r, line, desc):
        c = cond_fn(r)
        if c is None or desc not in ("Yes", "No"):
            return None
        return c if desc == "Yes" else not c
    return grade


def _g1x2(r, line, desc):
    t = _tot(r)
    if t is None or desc not in ("Home", "Draw", "Away"):
        return None
    return {"Home": t[0] > t[1], "Draw": t[0] == t[1], "Away": t[0] < t[1]}[desc]


def _gdc(r, line, desc):
    t = _tot(r)
    if t is None:
        return None
    return {"Home or Draw": t[0] >= t[1], "Home or Away": t[0] != t[1],
            "Draw or Away": t[0] <= t[1]}.get(desc)


# market id -> grader(result, line, outcome_desc) -> True/False, or None if ungradeable
MARKETS = {
    "1": _g1x2,
    "10": _gdc,
    "18": _over_under(lambda r: _sum(r, ("home_goals", "away_goals"))),
    "19": _over_under(lambda r: r.get("home_goals")),
    "20": _over_under(lambda r: r.get("away_goals")),
    "68": _over_under(lambda r: _sum(r, ("home_goals_ht", "away_goals_ht"))),
    "90": _over_under(_second_half),
    "166": _over_under(_total_corners),
    "900300": _over_under(lambda r: _corner(r, "home")),
    "900301": _over_under(lambda r: _corner(r, "away")),
    "29": _yes_no(lambda r: _tot(r) and _tot(r)[0] > 0 and _tot(r)[1] > 0),
    "31": _yes_no(lambda r: _tot(r) and _tot(r)[1] == 0),
    "32": _yes_no(lambda r: _tot(r) and _tot(r)[0] == 0),
}

@lru_cache(maxsize=None)
def _devig_cached(grp, k, method):
    p = devig(grp, method, k)
    return None if p is None else tuple(p)


def _devig_p(method):
    """Probability rule: the leg's market de-vigged by `method`, else its proportional p."""
    def fn(leg):
        p = _devig_cached(leg["grp"], leg["k"], method)
        return leg["p"] if p is None else p[leg["i"]]
    return fn


# probability rule name -> fn(leg) -> probability
PROB_FNS = {"market": lambda leg: leg["p"], "power": _devig_p("power"), "shin": _devig_p("shin")}


def _float(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def event_legs(ev, res):
    """All gradeable legs of one event, each with its de-vigged market probability."""
    legs = []
    for m in (ev.get("odds") or {}).get("allMarkets") or []:
        grade = MARKETS.get(str(m.get("id")))
        if grade is None:
            continue
        spec = m.get("specifier")
        line = None
        if spec:
            mt = LINE_RE.search(spec)
            line = float(mt.group(1)) if mt else None
        outs = [(o, _float(o.get("odds"))) for o in m.get("outcomes") or []]
        if len(outs) < 2 or any(x is None or x <= 1.0 for _, x in outs):
            continue
        k = 2 if str(m.get("id")) == "10" else 1
        s = sum(1 / x for _, x in outs)
        if not (1.0 * k < s <= 1.25 * k):
            continue
        grp = tuple(x for _, x in outs)
        for i, (o, x) in enumerate(outs):
            desc = o.get("desc") or ""
            won = grade(res, line, desc)
            if won is None:
                continue
            legs.append({"eid": ev["eventId"], "mid": str(m["id"]), "spec": spec, "desc": desc,
                         "odds": x, "p": (1 / x) / s * k, "won": bool(won),
                         "grp": grp, "i": i, "k": k, "fam": family_of_mid(m["id"])})
    return legs


def _read_snapshot(path):
    """(events, scraped_at or None) of one raw snapshot."""
    with gzip.open(path, "rt", encoding="utf-8") as f:
        d = json.load(f)
    return (d["events"], d.get("scraped_at")) if isinstance(d, dict) else (d, None)


def load_days(data_root, d_from=None, d_to=None):
    """({date: [legs]}, {date: graded fixtures}) for days with >= MIN_FIXTURES graded senior fixtures."""
    first = {}
    for p in sorted(glob.glob(os.path.join(data_root, "fixtures", "archive", "sportybet_*.json.gz"))):
        m = re.match(r"sportybet_(\d{4}-\d{2}-\d{2})", os.path.basename(p))
        if m:
            first.setdefault(m.group(1), p)
    days, counts = {}, {}
    taken = set()  # a rescheduled fixture appears on several dates: only its first date counts
    for date in sorted(first):
        if (d_from and date < d_from) or (d_to and date > d_to):
            continue
        rp = os.path.join(data_root, "results", f"results_{date}.json")
        if not os.path.exists(rp):
            continue
        with open(rp, encoding="utf-8") as f:
            results = {r["event_id"]: r for r in json.load(f).get("results", [])
                       if r.get("home_goals") is not None and r.get("away_goals") is not None}
        legs, seen = [], set()
        events, scraped = _read_snapshot(first[date])
        for ev in events:
            eid = ev.get("eventId")
            if eid in seen or eid in taken or eid not in results:
                continue
            ko = ev.get("kickoff_utc")
            # rescheduled fixtures re-appear on a later date, and started games carry live prices:
            # keep only fixtures that kick off on this date, after the snapshot was taken
            if ko and (str(ko)[:10] != date or (scraped and str(ko) <= str(scraped))):
                continue
            if SENIOR_EXCLUDE.search(f"{ev.get('home')} {ev.get('away')} {ev.get('league')}"):
                continue
            seen.add(eid)
            legs += event_legs(ev, results[eid])
        taken |= seen
        if len(seen) >= MIN_FIXTURES:
            days[date], counts[date] = legs, len(seen)
    return days, counts


def _ret(leg):
    return leg["odds"] - 1 if leg["won"] else -1.0


def _mean(xs):
    return sum(xs) / len(xs) if xs else None


def _scores(legs, prob_fn):
    ll = br = 0.0
    for g in legs:
        p = min(max(prob_fn(g), 1e-9), 1 - 1e-9)
        y = 1.0 if g["won"] else 0.0
        ll -= y * math.log(p) + (1 - y) * math.log(1 - p)
        br += (p - y) ** 2
    n = len(legs)
    return {"n": n, "log_loss": ll / n if n else None, "brier": br / n if n else None}


def calibration(legs, prob_fn):
    bands = {}
    for lo, hi in BANDS:
        b = [g for g in legs if lo <= prob_fn(g) < hi]
        bands[f"[{lo},{hi})"] = {
            "n": len(b), "mean_implied": _mean([prob_fn(g) for g in b]),
            "win_rate": _mean([1.0 if g["won"] else 0.0 for g in b]),
            "mean_odds": _mean([g["odds"] for g in b]), "flat_return": _mean([_ret(g) for g in b])}
    by_m = defaultdict(list)
    for g in legs:
        by_m[g["mid"]].append(g)
    return {"bands": bands, "overall": _scores(legs, prob_fn),
            "by_market": {m: _scores(v, prob_fn) for m, v in sorted(by_m.items())}}


def _key(prob_fn):
    return lambda g: (-prob_fn(g), -g["odds"], g["eid"], g["mid"], g["spec"] or "", g["desc"])


def top_n(days, prob_fn, floors, sizes):
    key = _key(prob_fn)
    out = {}
    for floor in floors:
        slates = []
        for legs in days.values():
            best = {}
            for g in legs:
                if g["odds"] >= floor and (g["eid"] not in best or key(g) < key(best[g["eid"]])):
                    best[g["eid"]] = g
            slates.append(sorted(best.values(), key=key))
        for n in sizes:
            slips = [s[:n] for s in slates if len(s) >= n]
            if not slips:
                out[f"{floor}|{n}"] = {"days": 0}
                continue
            allegs = [g for s in slips for g in s]
            payouts = [math.prod(g["odds"] for g in s) for s in slips]
            won = [all(g["won"] for g in s) for s in slips]
            row = {
                "days": len(slips),
                "leg_win_rate": _mean([1.0 if g["won"] else 0.0 for g in allegs]),
                "mean_leg_odds": _mean([g["odds"] for g in allegs]),
                "median_leg_odds": statistics.median(g["odds"] for g in allegs),
                "mean_lost_legs": _mean([sum(not g["won"] for g in s) for s in slips]),
                "slips_won": f"{sum(won)}/{len(slips)}",
                "median_payout": statistics.median(payouts),
                "mean_pred_p_all": _mean([math.prod(prob_fn(g) for g in s) for s in slips]),
                "return": sum(p for p, w in zip(payouts, won) if w) / len(slips) - 1,
            }
            if n == 40 and floor in (1.0, 1.20):
                c = Counter((g["mid"], g["spec"], g["desc"]) for g in allegs)
                top = sorted(c.items(), key=lambda kv: (-kv[1], kv[0][0], kv[0][1] or "", kv[0][2]))[:8]
                row["most_picked"] = [{"market": k[0], "specifier": k[1], "desc": k[2], "count": v}
                                      for k, v in top]
            out[f"{floor}|{n}"] = row
    return out


def _leg_ll(p, won):
    p = min(max(p, 1e-9), 1 - 1e-9)
    return -math.log(p) if won else -math.log(1 - p)


def compare_devig(days, methods=("power", "shin"), n_boot=2000, seed=7):
    """Per family (and overall): proportional log-loss and each method's paired difference
    (method - proportional; negative = method better) with a 95% bootstrap interval that
    resamples whole fixtures. `selected` = best method whose interval is entirely below 0."""
    import numpy as np

    legs = [g for v in days.values() for g in v]
    groups = defaultdict(list)
    for g in legs:
        groups[g["fam"]].append(g)
    groups["overall"] = legs
    out = {}
    for fam in sorted(groups):
        gl = groups[fam]
        eids = sorted({g["eid"] for g in gl})
        col = {e: j for j, e in enumerate(eids)}
        idx = np.array([col[g["eid"]] for g in gl])
        base = np.array([_leg_ll(g["p"], g["won"]) for g in gl])
        cnt = np.bincount(idx, minlength=len(eids)).astype(float)
        row = {"n_legs": len(gl), "n_fixtures": len(eids), "log_loss_proportional": float(base.mean())}
        rng = np.random.default_rng(seed)
        draws = rng.integers(0, len(eids), size=(n_boot, len(eids)))
        best, best_mean = "proportional", 0.0
        for m in methods:
            fn = PROB_FNS[m]
            d = np.array([_leg_ll(fn(g), g["won"]) for g in gl]) - base
            fsum = np.bincount(idx, weights=d, minlength=len(eids))
            boots = np.empty(n_boot)
            for a in range(0, n_boot, 250):
                dr = draws[a:a + 250]
                boots[a:a + 250] = fsum[dr].sum(axis=1) / cnt[dr].sum(axis=1)
            lo, hi = np.percentile(boots, [2.5, 97.5])
            mean = float(d.mean())
            row[m] = {"diff": mean, "ci95": [float(lo), float(hi)]}
            if hi < 0 and mean < best_mean:
                best, best_mean = m, mean
        row["selected"] = best
        out[fam] = row
    return out


def run(data_root, d_from=None, d_to=None, prob="market", floors=(1.0, 1.05, 1.10, 1.15, 1.20, 1.30),
        sizes=(40, 20, 10, 5, 3)):
    prob_fn = PROB_FNS[prob]
    days, counts = load_days(data_root, d_from, d_to)
    legs = [g for v in days.values() for g in v]
    dates = sorted(days)
    return {
        "meta": {"days": len(dates), "first_date": dates[0] if dates else None,
                 "last_date": dates[-1] if dates else None,
                 "median_graded_fixtures": statistics.median(counts.values()) if counts else None,
                 "candidates": len(legs), "prob": prob},
        "flat_return": _mean([_ret(g) for g in legs]),
        "calibration": calibration(legs, prob_fn),
        "top_n": top_n(days, prob_fn, floors, sizes),
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="Replay daily snapshots against results.")
    ap.add_argument("--data-root", default=os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), ".tmp"))
    ap.add_argument("--from", dest="d_from")
    ap.add_argument("--to", dest="d_to")
    ap.add_argument("--prob", default="market", choices=sorted(PROB_FNS))
    ap.add_argument("--floors", default="1.0,1.05,1.10,1.15,1.20,1.30")
    ap.add_argument("--sizes", default="40,20,10,5,3")
    ap.add_argument("--out")
    ap.add_argument("--compare-devig", action="store_true",
                    help="compare de-vig methods per market family instead of the default report")
    a = ap.parse_args(argv)
    if a.compare_devig:
        rep = compare_devig(load_days(a.data_root, a.d_from, a.d_to)[0])
        if a.out:
            os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
            with open(a.out, "w", encoding="utf-8") as f:
                json.dump(rep, f, indent=1, sort_keys=True)
        for fam, r in rep.items():
            diffs = " ".join(f"{m} {v['diff']:+.5f} [{v['ci95'][0]:+.5f},{v['ci95'][1]:+.5f}]"
                             for m, v in r.items() if isinstance(v, dict))
            print(f"{fam}: legs {r['n_legs']} fixtures {r['n_fixtures']} "
                  f"ll_prop {r['log_loss_proportional']:.5f} {diffs} -> {r['selected']}")
        return rep
    rep = run(a.data_root, a.d_from, a.d_to, a.prob,
              [float(x) for x in a.floors.split(",")], [int(x) for x in a.sizes.split(",")])
    if a.out:
        os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(rep, f, indent=1, sort_keys=True)
    m = rep["meta"]
    if not m["days"]:
        print("no usable days")
        return rep
    print(f"days {m['days']} ({m['first_date']}..{m['last_date']}) median fixtures/day "
          f"{m['median_graded_fixtures']} candidates {m['candidates']} flat return "
          f"{rep['flat_return']:.4f}")
    for k, r in rep["top_n"].items():
        if r["days"]:
            print(f"floor|N {k}: days {r['days']} leg_win {r['leg_win_rate']:.3f} "
                  f"slips {r['slips_won']} median_payout {r['median_payout']:.2f} return {r['return']:+.3f}")
    return rep


if __name__ == "__main__":
    main()
