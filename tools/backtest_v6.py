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
      python -m tools.backtest_v6 --prob v6 [--routing] [--slips v6] [--out FILE]
          (v6 pool: every pool market graded from book_as, walk-forward maps; see run_v6)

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


# =====================================================================  v6 pool replay (--prob v6)
# Every v6-pool market (tools/hfpts_pool_v6), graded from its booked book_as through
# tools/settlement/book_as_grade (a refund returns 0), with walk-forward calibration maps and cost
# tables fitted only on earlier days. --routing applies best-price routing; --slips v6 builds the
# Set 2 slips (tools/hfpts_slips_v6) when that module imports.


def _match_result(r):
    """results_<D>.json row -> grading.MatchResult with every count stat (corners, cards, shots, shots on target,
    fouls, offsides) and player shots, so stats-v1 count and player legs settle too (tools/v6_shadow.match_result)."""
    from tools.v6_shadow import match_result
    return match_result(r)


def grade_v6(leg, mr):
    """'win' / 'loss' / 'push' / 'half-win' / 'half-loss', or None when book_as_grade cannot settle it."""
    from tools.settlement.book_as_grade import grade_book_as
    g, _ = grade_book_as(leg["book_as"], mr, leg["odds"])
    return None if g is None else str(g.outcome).replace("_", "-")


def leg_mult(outcome, odds):
    """Stake multiplier of one settled leg: win = odds, refund = 1, half-win = (odds + 1) / 2,
    half-loss = 0.5, loss = 0; None for an unsettled leg."""
    return {"win": float(odds), "half-win": (float(odds) + 1) / 2, "push": 1.0, "half-loss": 0.5,
            "loss": 0.0}.get(outcome)


def _day_files(data_root, d_from=None, d_to=None, skipped=None):
    """[(date, first snapshot of the date, results file)] for dates that have both, in date order. A date
    with a snapshot but no results file is left out; pass a dict as `skipped` to get {date: reason}."""
    first = {}
    for p in sorted(glob.glob(os.path.join(data_root, "fixtures", "archive", "sportybet_*.json.gz"))):
        m = re.match(r"sportybet_(\d{4}-\d{2}-\d{2})", os.path.basename(p))
        if m:
            first.setdefault(m.group(1), p)
    out = []
    for date in sorted(first):
        if (d_from and date < d_from) or (d_to and date > d_to):
            continue
        rp = os.path.join(data_root, "results", f"results_{date}.json")
        if os.path.exists(rp):
            out.append((date, first[date], rp))
        elif skipped is not None:
            skipped[date] = "no results file"
    return out


def _day_candidates(date, snap, rp):
    """[(event, result)] of one date: graded fixtures kicking off that date after the snapshot (the load_days
    rules, before the across-dates 'first date only' rule)."""
    with open(rp, encoding="utf-8") as f:
        results = {r["event_id"]: r for r in json.load(f).get("results", [])
                   if r.get("home_goals") is not None and r.get("away_goals") is not None}
    events, scraped = _read_snapshot(snap)
    pairs, seen = [], set()
    for ev in events:
        eid = ev.get("eventId")
        if eid in seen or eid not in results:
            continue
        ko = ev.get("kickoff_utc")
        if ko and (str(ko)[:10] != date or (scraped and str(ko) <= str(scraped))):
            continue
        seen.add(eid)
        pairs.append((ev, results[eid]))
    return pairs


def _regex_senior(ev):
    return not SENIOR_EXCLUDE.search(f"{ev.get('home')} {ev.get('away')} {ev.get('league')}")


def _v6_days(data_root, d_from=None, d_to=None, skipped=None):
    """Yield (date, [(event, result)]) with the load_days date and fixture rules, keeping non-senior fixtures;
    a day counts only with >= MIN_FIXTURES graded senior fixtures (the same days as load_days). Pass a dict as
    `skipped` to get {date: reason} for every archived date in range that is not yielded."""
    taken = set()
    for date, snap, rp in _day_files(data_root, d_from, d_to, skipped):
        pairs = [(ev, r) for ev, r in _day_candidates(date, snap, rp) if ev.get("eventId") not in taken]
        taken |= {ev.get("eventId") for ev, _ in pairs}
        n = sum(_regex_senior(ev) for ev, _ in pairs)
        if n >= MIN_FIXTURES:
            yield date, pairs
        elif skipped is not None:
            skipped[date] = f"only {n} graded senior fixtures (needs {MIN_FIXTURES})"


def _slim(leg, outcome):
    m = leg_mult(outcome, leg["odds"])
    return {"eid": leg["eventId"], "mid": leg["mid"], "family": leg["family"], "p": leg["p_mkt"],
            "won": {"win": True, "loss": False}.get(outcome), "odds": leg["odds"],
            "ret": None if m is None else m - 1, "senior": leg["senior"]}


def _graded_pool(pairs, maps=None, costs=None):
    """[(legs, members, Counter)] per fixture; every leg / member carries its settled 'outcome'."""
    from tools.hfpts_pool_v6 import pool_event_v6
    out = []
    for ev, res in pairs:
        legs, members, exc = pool_event_v6(ev, None, maps, None, costs=costs)
        mr = _match_result(res)
        for x in legs + members:
            x["outcome"] = grade_v6(x, mr) if mr is not None else None
        out.append((legs, members, exc))
    return out


#: Per-day cache of graded v6 legs (nightly refit): only days not yet cached (or whose snapshot, results file or
#: pool / grader / push code changed) are graded again. Bump CACHE_FORMAT when the cached fields change.
CACHE_FORMAT = 3   # 2026-11-22: count stats + player shots now graded
_CACHE_SOURCES = ("hfpts_pool_v6.py", "hfpts_selection_engine.py", "hfpts_push.py", "hfpts_market_model.py",
                  "hfpts_families.py", "hfpts_devig.py", "hfpts_routing.py", "hfpts_flags.py",
                  os.path.join("settlement", "book_as_grade.py"), os.path.join("settlement", "grading.py"))
#: Routed, graded, flagged legs a slip builder can select (Top best band, not underdog/draw), kept per day for the
#: walk-forward selection correction (decision 46). p_hat / cost are NOT cached: the fit re-applies its own maps.
SEL_FIELDS = ("eventId", "key", "mid", "fam", "theme_fam", "family", "odds", "p_mkt", "p_push", "push_capable",
              "senior", "outcome", "d", "r", "n_agree", "n_red", "rep_key")


@lru_cache(maxsize=None)
def cache_version():
    """Format number + a hash of the pool / grader / push sources: any code change rebuilds the cache."""
    import hashlib
    h = hashlib.sha256(str(CACHE_FORMAT).encode())
    here = os.path.dirname(os.path.abspath(__file__))
    for name in _CACHE_SOURCES:
        try:
            with open(os.path.join(here, name), "rb") as f:
                h.update(f.read())
        except OSError:
            h.update(b"missing:" + name.encode())
    return h.hexdigest()[:16]


def _file_sig(path):
    st = os.stat(path)
    return [st.st_size, st.st_mtime_ns]


def _day_entry(date, snap, rp):
    """One date, compact: graded senior pool legs before routing ('legs', for the maps and costs) and the routed,
    flagged legs inside the Top best band ('sel', for the selection correction)."""
    from tools.hfpts_routing import route
    pairs = _day_candidates(date, snap, rp)
    legs, routed = [], []
    for lg, members, _ in _graded_pool(pairs):
        for l in lg:
            if l["senior"] and l["outcome"] is not None:
                g = _slim(l, l["outcome"])
                legs.append([g["eid"], g["mid"], g["family"], g["p"], g["won"], g["odds"], g["ret"]])
        routed += [r for r in route(lg, members) if r["outcome"] is not None and not r["dog_or_draw"]
                   and TOP_BAND[0] <= r["odds"] <= TOP_BAND[1]]
    _add_flags(routed, {str(ev.get("eventId")): ev for ev, _ in pairs})
    sel = [[(r.get("route") or {}).get("rep_key") if f == "rep_key" else r.get(f) for f in SEL_FIELDS] for r in routed]
    return {"fixtures": [[ev.get("eventId"), _regex_senior(ev)] for ev, _ in pairs], "legs": legs, "sel": sel}


def _cached_entry(date, snap, rp, cache_dir):
    """The date's entry from <cache_dir>/<date>.json.gz when its key matches, else graded now and written
    atomically (temp file + os.replace). No cache_dir: always graded, nothing written."""
    key = {"version": cache_version(), "snapshot": os.path.basename(snap), "results": _file_sig(rp)}
    path = os.path.join(cache_dir, f"{date}.json.gz") if cache_dir else None
    if path and os.path.exists(path):
        try:
            with gzip.open(path, "rt", encoding="utf-8") as f:
                doc = json.load(f)
            if doc.get("key") == key:
                return doc
        except (OSError, ValueError, EOFError):
            pass
    doc = dict(_day_entry(date, snap, rp), key=key)
    if path:
        import tempfile
        os.makedirs(cache_dir, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=cache_dir, suffix=".tmp")
        try:
            with gzip.open(os.fdopen(fd, "wb"), "wt", encoding="utf-8") as f:
                json.dump(doc, f)
            os.replace(tmp, path)
        except BaseException:
            if os.path.exists(tmp):
                os.remove(tmp)
            raise
    return doc


def load_days_v6(data_root, d_from=None, d_to=None, cache_dir=None, sel=None):
    """{date: [slim leg]} of senior v6-pool legs (before routing) with a settled outcome; 'won' is None
    for a refund (no conditional outcome), 'ret' is the flat return (refund = 0). With cache_dir each date's
    graded legs are read from / written to <cache_dir>/<date>.json.gz (see _cached_entry). Pass a dict as
    `sel` to also receive {date: [routed, flagged band legs]} (SEL_FIELDS) for the selection correction."""
    days, taken = {}, set()
    for date, snap, rp in _day_files(data_root, d_from, d_to):
        doc = _cached_entry(date, snap, rp, cache_dir)
        fresh = [f for f in doc["fixtures"] if f[0] not in taken]
        taken |= {f[0] for f in fresh}
        if sum(1 for f in fresh if f[1]) < MIN_FIXTURES:
            continue
        keep = {f[0] for f in fresh}
        days[date] = [{"eid": e, "mid": m, "family": fam, "p": p, "won": w, "odds": o, "ret": r, "senior": True}
                      for e, m, fam, p, w, o, r in doc["legs"] if e in keep]
        if sel is not None:
            sel[date] = []
            for row in doc.get("sel") or []:
                x = dict(zip(SEL_FIELDS, row))
                if x["eventId"] in keep:
                    rk = x.pop("rep_key")
                    x.update(route={"rep_key": rk} if rk else None, dog_or_draw=False)
                    sel[date].append(x)
    return days


def _top_key(r):
    # owner decision 44: Top best ranks by the chance to win outright (p_win; a refund is not a win)
    return (-round(r.get("p_win", r["p_hat"]), 3), -r["odds"], str(r["eventId"]), r["key"])


#: Top best price band (decision 42): legs priced 1.20-3.00 only.
TOP_BAND = (1.20, 3.00)


def _top_legs(legs, n=40, band=TOP_BAND):
    """The Top 40 shape: best senior, non-underdog/draw, settled leg per fixture priced inside the Top best
    band, most likely first (the price-only ranking)."""
    best = {}
    for r in legs:
        if (r["senior"] and not r["dog_or_draw"] and r["outcome"] is not None
                and band[0] <= r["odds"] <= band[1]):
            e = str(r["eventId"])
            if e not in best or _top_key(r) < _top_key(best[e]):
                best[e] = r
    return sorted(best.values(), key=_top_key)[:n]


#: Selection arms the walk-forward replay scores: (slip kind, builder name in tools.hfpts_slips_v6). A builder
#: is called as builder(legs) with ONE day's routed, flagged legs, whose chances and costs were fitted on
#: earlier days only, and returns (legs, reason) - so an arm cannot see results from its own day or later.
#: To score a new selector (v7's EVIDENCE40), add its row here and its kind to AUDIT_KINDS: the audit and the
#: paired comparison against BASE_ARM then include it with no other change.
ARMS = (("TOP39", "build_top_price_only"), ("PATTERN40", "build_top"), ("LOTTERY", "build_lottery"),
        ("ODDS3", "build_odds3"), ("MULTISCORE", "build_multiscore"), ("NONSENIOR", "build_nonsenior"))
#: The arm every other audited arm is compared with: the price-only Top 40 (owner decision D1, 16 Nov 2026).
BASE_ARM = "TOP39"


def _slips_hook(mod, legs):
    """{kind: (legs, reason)} from tools.hfpts_slips_v6 for one day (each builder guarded)."""
    out = {}
    for kind, name in ARMS:
        try:
            out[kind] = getattr(mod, name)(legs)
        except Exception as err:          # Set 2 may still be finishing the module: never kill the replay
            out[kind] = ([], f"error {type(err).__name__}: {err}")
    return out


def _add_flags(legs, events):
    """Section-9 data fields (d, r, flags, n_agree, n_red) for legs PATTERN40 can take (Top best band, not
    underdog/draw), from tools.hfpts_flags on the pre-match snapshot event (~1 ms a leg). Missing module: none."""
    try:
        from tools.hfpts_flags import flags_for_leg
    except ImportError:
        return
    for l in legs:
        if l.get("dog_or_draw") or not TOP_BAND[0] <= l["odds"] <= TOP_BAND[1]:
            continue
        ev = events.get(str(l["eventId"]))
        try:
            f = flags_for_leg(ev, l) if ev is not None else None
        except Exception:
            f = None
        if f:
            l.update(d=f.get("d"), r=f.get("r"), flags=f.get("flags"), n_agree=f.get("n_agree"), n_red=f.get("n_red"))


#: v7 arm: the Evidence Top 40 (tools.hfpts_slips_v7) on legs annotated by the v7 model (tools.hfpts_model_v7). Run
#: with run_v6(v7=True) / --v7. Not in FLAG_FITTED_ARMS: the model's weights, reliability and selection correction are
#: refitted each day from earlier days only. Its design constants (priors, caps, k_required) were chosen while looking
#: at this same archive, which the report states as a caveat.
V7_ARMS = (("EVIDENCE40", "build_evidence40"),)
V7_CAVEAT = ("caveat: the v7 model's design constants (prior weights, caps, k_required) were chosen while looking at "
             "these archive days; its fitted parts are walk-forward")


class _V7:
    """Phase 3's walk-forward state, rebuilt once: model_for(D) is the model fitted on dates before D only (the same
    fit_model call tools.hfpts_model_v7.walk makes for D, so it reproduces the model walk applied that day)."""

    def __init__(self, data_root, cache_dir, window_days=60, log=None):
        from tools import hfpts_model_v7 as M
        from tools import hfpts_slips_v7 as S7
        self.M, self.S7 = M, S7
        quiet = log or (lambda *_a, **_k: None)
        self.days = M.history(data_root, None, None, cache_dir, log=quiet)
        _, self.applied = M.walk(self.days, window_days=window_days, log=quiet)
        self.dates = sorted(self.days)
        self.window_days = window_days
        self.cfg = _contract_v7_cfg()

    def model_for(self, d):
        if d not in self.days:
            return None
        train = self.M._train_window(self.dates, d, self.window_days)
        return self.M.fit_model(self.days, self.applied, train, self.days[d]["params"], d)

    def annotate(self, pairs, legs, model):
        """Annotate each fixture's legs in place (annotate_legs never raises); count the modelled legs."""
        by = defaultdict(list)
        for l in legs:
            by[str(l["eventId"])].append(l)
        for ev, _ in pairs:
            ls = by.get(str(ev.get("eventId")))
            if ls:
                self.M.annotate_legs(ev, ls, model)
        return sum(1 for l in legs if l.get("fair_chance") is not None)

    def hook(self, legs):
        out = {}
        for kind, name in V7_ARMS:
            try:
                out[kind] = getattr(self.S7, name)(legs, self.cfg)
            except Exception as err:
                out[kind] = ([], f"error {type(err).__name__}: {err}")
        return out


def _contract_v7_cfg():
    """The Evidence Top 40 settings the engine reads (contract slips.v7, without _doc); {} when absent."""
    p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "contract", "method_params.json")
    try:
        with open(p, encoding="utf-8") as f:
            v7 = (json.load(f).get("slips") or {}).get("v7") or {}
    except (OSError, ValueError):
        v7 = {}
    return {k: v for k, v in v7.items() if k != "_doc"}


def run_v6(data_root, d_from=None, d_to=None, routing=False, slips=False, min_train_days=7, window_days=120,
           top_k=40, n_boot=2000, seed=7, v7=False, v7_cache_dir=None):
    """Walk-forward replay of the v6 pool: maps and costs for day D are fitted on earlier days only. v7=True (needs
    slips) also builds the Evidence Top 40 from legs annotated by the v7 model fitted on earlier days only, and audits
    it against the price-only Top 40 like every other arm."""
    from tools import hfpts_calibration as hc
    from tools.hfpts_pool_v6 import reprice
    from tools.hfpts_routing import route

    smod = None
    if slips:
        try:
            from tools import hfpts_slips_v6 as smod
        except ImportError:
            smod = None
    v7s, audited, v7_days = None, AUDIT_KINDS, {}
    if v7 and smod is not None:
        cache = v7_cache_dir or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".tmp",
                                             "v7_replay_cache")
        v7s = _V7(data_root, cache)
        audited = AUDIT_KINDS + tuple(k for k, _ in V7_ARMS)
    train, per_day, rows, tops, rstat, pushes, slip_rows = {}, {}, [], [], [], [], defaultdict(list)
    audit = {"legs": defaultdict(list), "slips": defaultdict(list), "band": []}
    skipped = {}
    for date, pairs in _v6_days(data_root, d_from, d_to, skipped):
        tdates = hc._train_dates(train, date, window_days)
        maps = costs = None
        if len(tdates) >= min_train_days:
            tr = {d: train[d] for d in tdates}
            maps = hc.fit_from_days({d: [g for g in v if g["won"] is not None] for d, v in tr.items()}, date)
            costs = hc.fit_costs(tr, date)
        exc, pre, final = Counter(), [], []
        for legs, members, e in _graded_pool(pairs):
            exc.update(e)
            pre += legs
            for l in legs:
                reprice(l, maps, costs)
            final += route(legs, members, maps=maps, costs=costs) if routing else legs
        train[date] = [_slim(l, l["outcome"]) for l in pre if l["senior"] and l["outcome"] is not None]
        per_day[date] = {"fixtures": len(pairs), "legs_pool": len(pre), "legs_final": len(final),
                         "senior_legs": sum(1 for l in final if l["senior"]),
                         "nonsenior_legs": sum(1 for l in final if not l["senior"]),
                         "ungraded_legs": sum(1 for l in final if l["outcome"] is None),
                         "excluded": dict(sorted(exc.items())), "test_day": maps is not None}
        if maps is None:
            continue
        for l in final:
            if l["outcome"] is None:
                continue
            if l.get("push_capable"):
                pushes.append((l["family"], l["outcome"], l["odds"], l.get("p_push", 0.0)))
            if l["senior"] and l["outcome"] in ("win", "loss"):
                rows.append((l["family"], l["p_mkt"], l["p_hat"], l["outcome"] == "win", str(l["eventId"])))
            rt = l.get("route")
            if rt and l["senior"]:
                rstat.append((rt["chosen_key"] != rt["rep_key"], rt["odds_gain"], l["outcome"], l["odds"]))
        band = [l for l in final if l["senior"] and not l["dog_or_draw"] and l["outcome"] is not None
                and TOP_BAND[0] <= l["odds"] <= TOP_BAND[1]]
        if band:
            audit["band"].append((date, sum(l.get("p_win", l["p_hat"]) for l in band),
                                  sum(l["outcome"] == "win" for l in band), len(band)))
        top = _top_legs(final, top_k)
        if top:
            tops.append((date, _mean([r.get("p_win", r["p_hat"]) for r in top]),
                         _mean([1.0 if r["outcome"] == "win" else 0.0 for r in top]), len(top)))
        if smod is not None:
            _add_flags(final, {str(ev.get("eventId")): ev for ev, _ in pairs})
            hooks = _slips_hook(smod, final)
            if v7s is not None:
                model = v7s.model_for(date)
                v7_days[date] = {"model": model is not None, "modelled_legs": v7s.annotate(pairs, final, model)}
                hooks.update(v7s.hook(final))
            for kind, (sl, reason) in hooks.items():
                if kind in audited:
                    _cmp_rows(audit, smod, kind, date, sl)
                if not sl:
                    slip_rows[kind].append({"date": date, "legs": 0, "reason": reason})
                    continue
                mult = [leg_mult(r["outcome"], r["odds"]) for r in sl]
                pay = None if None in mult else math.prod(mult)
                slip_rows[kind].append({"date": date, "legs": len(sl), "total_odds": math.prod(r["odds"] for r in sl),
                                        "payout": pay, "won": None if pay is None else pay > 0})
                if kind in audited and pay is not None:
                    _audit_slip(audit, smod, kind, date, sl, pay)
    rep = _v6_report(per_day, rows, tops, rstat, pushes, slip_rows, smod, slips, routing, n_boot, seed)
    rep["meta"]["skipped_days"] = dict(sorted(skipped.items()))
    rep["meta"]["warmup_days"] = [d for d in sorted(per_day) if not per_day[d]["test_day"]]
    if v7s is not None:
        rep["meta"]["v7"] = {"days": v7_days, "cfg": v7s.cfg}
        rep["meta"]["caveats"].append(V7_CAVEAT)
    if smod is not None:
        rep["slip_audit"] = _audit_report(audit, n_boot, seed, kinds=audited)
        rep["arm_comparison"] = _paired_report(audit, n_boot=n_boot, seed=seed, kinds=audited)
    return rep


#: Price bands the arm comparison is split by (legs of each slip inside the band; "all" = the whole slip).
CMP_BANDS = (("all", 0.0, math.inf), ("1.20-1.50", 1.20, 1.50), ("1.50-3.00", 1.50, 3.0001))
#: Owner decision D1: archived days an arm needs before it may replace the price-only Top 40.
D1_MIN_ARCHIVED_DAYS = 20


def _fit_last_day():
    """Last day the flag rule's constants (tools.hfpts_flags BLEND / weights) were fitted on: replay days up
    to it are in-sample for any arm that uses those constants."""
    try:
        from tools.hfpts_flags import BLEND
        return (BLEND.get("fit") or {}).get("last_day")
    except ImportError:
        return None


#: Arms whose selection rule uses constants fitted on archive days (tools.hfpts_flags BLEND / weights): for
#: these only days AFTER the fit count toward the D1 gate. An arm fitted walk-forward only is not listed.
FLAG_FITTED_ARMS = frozenset({"PATTERN40"})


def _cmp_rows(audit, smod, kind, date, sl):
    """Record one arm's slip of one day for the paired comparison: every graded leg (also when another leg of
    the slip is ungraded, and with zero legs when the arm built nothing) plus the day's built / ungraded counts.
    Row = (date, eid, rank, q, p_push, odds, outcome, q) - the _audit_slip row shape."""
    rows = audit.setdefault("cmp", defaultdict(list))[kind]
    n_un = 0
    for rank, r in enumerate(sl, 1):
        if r.get("outcome") is None:
            n_un += 1
            continue
        q = _pred_win(smod, kind, r)
        rows.append((date, str(r["eventId"]), rank, q, float(r.get("p_push") or 0.0), float(r["odds"]),
                     r["outcome"], q))
    audit.setdefault("built", defaultdict(dict))[kind][date] = (len(sl), n_un)


def _arm_day_sums(rows, dates, lo, hi):
    """Per date (in `dates` order): [legs, won, sum q, sum return, lost, decided, sum 1/odds over decided] of an
    arm's legs priced in [lo, hi). 'decided' = won or lost outright: 1/odds is the break-even rate only for a
    leg that did not refund or half-settle, so the price comparison uses decided legs alone."""
    import numpy as np
    idx = {d: i for i, d in enumerate(dates)}
    s = np.zeros((len(dates), 7))
    for x in rows:
        i = idx.get(x[0])
        if i is None or not lo <= x[5] < hi:
            continue
        dec = x[6] in ("win", "loss")
        s[i] += (1.0, x[6] == "win", x[3], leg_mult(x[6], x[5]) - 1, x[6] in ("loss", "half-loss"), dec,
                 1.0 / x[5] if dec else 0.0)
    return s


def _cmp_stats(s, n_days):
    """Pooled figures of one arm from per-day sums (or a resample of them). win_rate and
    won_minus_price_needs are over decided legs; won_minus_q is over all legs (q is the chance to win
    outright, a refund included as 'not a win'); return_per_leg counts every settled leg."""
    n, dec = s[:, 0].sum(), s[:, 5].sum()
    if not n or not dec:
        return None
    return {"legs": float(n), "decided": float(dec), "win_rate": s[:, 1].sum() / dec,
            "won_minus_q": (s[:, 1].sum() - s[:, 2].sum()) / n,
            "won_minus_price_needs": (s[:, 1].sum() - s[:, 6].sum()) / dec, "return_per_leg": s[:, 3].sum() / n,
            "legs_lost_per_day": s[:, 4].sum() / n_days, "mean_price_needs": s[:, 6].sum() / dec}


_CMP_KEYS = ("win_rate", "won_minus_q", "won_minus_price_needs", "return_per_leg", "legs_lost_per_day")


def _cmp_block(arm_rows, base_rows, dates, lo, hi, n_boot, seed):
    """Arm minus base on the same days, with 95% intervals that resample whole days (both arms together)."""
    import numpy as np
    if not dates:
        return None
    a, b = _arm_day_sums(arm_rows, dates, lo, hi), _arm_day_sums(base_rows, dates, lo, hi)
    sa, sb = _cmp_stats(a, len(dates)), _cmp_stats(b, len(dates))
    if sa is None or sb is None:
        return None
    draws = np.random.default_rng(seed).integers(0, len(dates), (n_boot, len(dates)))
    boots = {k: [] for k in _CMP_KEYS}
    for dr in draws:
        xa, xb = _cmp_stats(a[dr], len(dates)), _cmp_stats(b[dr], len(dates))
        if xa is None or xb is None:
            continue
        for k in _CMP_KEYS:
            boots[k].append(xa[k] - xb[k])
    usable = len(boots[_CMP_KEYS[0]])
    diff = {}
    for k in _CMP_KEYS:
        # too few resamples with legs of both arms (a thin price band): no interval, not a falsely narrow one
        ci = ([float(v) for v in np.percentile(boots[k], [2.5, 97.5])] if usable and usable >= 0.9 * n_boot
              else [None, None])
        diff[k] = {"diff": sa[k] - sb[k], "ci95_by_day": ci}
    return {"days": len(dates), "arm": sa, "base": sb, "arm_minus_base": diff, "usable_resamples": usable}


def _paired_report(audit, base=BASE_ARM, n_boot=2000, seed=7, kinds=None):
    """Every audited arm against the price-only arm, on days when both built a slip: win rate, wins against
    the predicted chance (q) and against what the price needs (1/odds), flat return per leg and legs lost per
    day, by price band. Also the archived-days half of owner decision D1 (the arm may replace the price-only
    Top 40 only if it wins at least as often for its prices and returns more, with the interval excluding
    'worse', over at least D1_MIN_ARCHIVED_DAYS days; 10 live days are checked separately)."""
    src = audit.get("cmp") or audit["legs"]
    built = audit.get("built") or {}
    base_rows = src.get(base) or []
    last_fit = _fit_last_day()
    out = {"base": base, "flag_rule_fitted_through": last_fit,
           "note": "paired on every day the price-only arm had a graded leg; a day the arm built nothing counts "
                   "as zero legs. Days up to flag_rule_fitted_through are in-sample for arms that use the fitted "
                   "flag rule and do not count toward the D1 gate."}
    for kind in kinds or AUDIT_KINDS:
        rows = src.get(kind) or []
        if kind == base or not base_rows:
            continue                    # an arm that never built a leg is still reported (and fails the gate)
        dates = sorted({x[0] for x in base_rows})
        fitted = kind in FLAG_FITTED_ARMS
        after = [d for d in dates if last_fit and d > last_fit]
        gate_dates = after if fitted else dates
        arm_days = {x[0] for x in rows}
        bk, bb = built.get(kind) or {}, built.get(base) or {}
        r = {"days": len(dates), "first_day": dates[0] if dates else None, "last_day": dates[-1] if dates else None,
             "days_after_fit": len(after), "uses_fitted_flag_rule": fitted,
             "arm_days_without_a_graded_leg": [d for d in dates if d not in arm_days],
             "ungraded_legs": {"arm": sum(bk[d][1] for d in dates if d in bk),
                               "base": sum(bb[d][1] for d in dates if d in bb)},
             "bands": {name: _cmp_block(rows, base_rows, dates, lo, hi, n_boot, seed) for name, lo, hi in CMP_BANDS},
             "after_fit_only": _cmp_block(rows, base_rows, after, 0.0, math.inf, n_boot, seed)}
        blk = _cmp_block(rows, base_rows, gate_dates, 0.0, math.inf, n_boot, seed)
        reasons = []
        if fitted and not last_fit:
            reasons.append("the flag rule's fit date is unknown, so no day can be shown to be out of sample")
        n_gate = sum(1 for d in gate_dates if d in arm_days)       # a day the arm built nothing is not evidence
        if n_gate < D1_MIN_ARCHIVED_DAYS:
            reasons.append(f"{n_gate} countable paired days, needs {D1_MIN_ARCHIVED_DAYS}")
        if blk is None:
            reasons.append("no graded legs of both arms on the countable days")
        else:
            d = blk["arm_minus_base"]
            ret, wp = d["return_per_leg"], d["won_minus_price_needs"]
            if wp["diff"] < 0:
                reasons.append("wins less often than its prices need, compared with price-only")
            if not (ret["diff"] > 0 and ret["ci95_by_day"][0] is not None and ret["ci95_by_day"][0] >= 0):
                reasons.append("return per leg is not higher with the interval excluding 'worse'")
        r["d1_archived_gate"] = {"passes": not reasons, "reasons": reasons, "countable_days": n_gate,
                                 "in_sample_days_excluded": len(dates) - len(gate_dates)}
        out[kind] = r
    return out


#: Slips whose predicted maths are checked against the realised result (coordinator request 2026-11-14).
AUDIT_KINDS = ("TOP39", "PATTERN40")


def _pred_win(smod, kind, r):
    """The slip's own predicted WIN chance of a leg: the blended p for slips whose maths read 'p'
    (decision 44), else p_win."""
    if getattr(smod, "MATHS_P_FIELD", {}).get(kind) == "p" and r.get("p") is not None:
        return float(r["p"])
    return float(r.get("p_win", r["p_hat"]))


def _walk_k(rows, prior_n=200):
    """Decision 46 factor from earlier days' selected legs only: 1 + (k_raw - 1) * n / (n + prior_n); 1.0 with none."""
    n = len(rows)
    if not n:
        return 1.0
    raw = sum(0.0 if x[6] == "win" else 1.0 for x in rows) / max(sum(1.0 - x[3] for x in rows), 1e-12)
    return 1 + (raw - 1) * n / (n + prior_n)


def _audit_slip(audit, smod, kind, date, sl, pay):
    """Logs the slip's legs and maths twice: as built (raw) and with the walk-forward selection factor k (from
    this kind's selected legs on EARLIER days only, as the nightly fit computes it), so before / after compare."""
    k = _walk_k([x for x in audit["legs"][kind] if x[0] < date])
    for rank, r in enumerate(sl, 1):
        q, pp = _pred_win(smod, kind, r), float(r.get("p_push") or 0.0)
        qc = min(1.0, max(0.0, 1.0 - k * (1.0 - q)))
        audit["legs"][kind].append((date, str(r["eventId"]), rank, q, pp, float(r["odds"]), r["outcome"], qc))
    pf = getattr(smod, "MATHS_P_FIELD", {}).get(kind, "p_notlose")
    try:
        m = smod.slip_maths_v6(sl, pf)
    except Exception:
        m = {}
    try:
        mc = smod.slip_maths_v6(sl, pf, selection_k=k)
    except Exception:
        mc = {}
    all_win = all(r["outcome"] == "win" for r in sl)
    bonus = float(m.get("bonus_multiplier") or 1.0)
    audit["slips"][kind].append((date, m.get("p_joint"), m.get("avg_return"), m.get("avg_return_with_bonus"),
                                 pay, pay * bonus if all_win else pay, len(sl), k, mc.get("p_joint"),
                                 mc.get("avg_return"), mc.get("avg_return_with_bonus")))


def _boot_days(dates, num, den, n_boot, seed):
    """Ratio-of-sums 95% interval resampling whole days."""
    import numpy as np
    ud = sorted(set(dates))
    if not ud:
        return [None, None]
    idx = {d: i for i, d in enumerate(ud)}
    di = np.array([idx[d] for d in dates])
    sn = np.bincount(di, weights=np.asarray(num, float), minlength=len(ud))
    sd = np.bincount(di, weights=np.asarray(den, float), minlength=len(ud))
    b = np.random.default_rng(seed).integers(0, len(ud), (n_boot, len(ud)))
    lo, hi = np.percentile(sn[b].sum(axis=1) / sd[b].sum(axis=1), [2.5, 97.5])
    return [float(lo), float(hi)]


def _audit_report(audit, n_boot, seed, kinds=None):
    out = {}
    bd = audit["band"]
    if bd:
        out["band_baseline"] = {"days": len(bd), "legs": sum(x[3] for x in bd),
                                "mean_pred_win": sum(x[1] for x in bd) / sum(x[3] for x in bd),
                                "win_rate": sum(x[2] for x in bd) / sum(x[3] for x in bd),
                                "won_minus_pred_ci95": _boot_days([x[0] for x in bd], [x[2] - x[1] for x in bd],
                                                                  [x[3] for x in bd], n_boot, seed)}
    for kind in kinds or AUDIT_KINDS:
        L = audit["legs"].get(kind) or []
        if not L:
            continue
        dates = [x[0] for x in L]
        won = [1.0 if x[6] == "win" else 0.0 for x in L]
        pred = [x[3] for x in L]
        pret = [x[3] * x[5] + x[4] - 1 for x in L]
        rret = [leg_mult(x[6], x[5]) - 1 for x in L]
        predc = [x[7] for x in L]
        pretc = [x[7] * x[5] + x[4] - 1 for x in L]
        ones = [1.0] * len(L)
        k = sum(1 - w for w in won) / max(sum(1 - q for q in pred), 1e-12)
        legs = {"n_legs": len(L), "days": len(set(dates)),
                "mean_pred_win": _mean(pred), "win_rate": _mean(won),
                "won_minus_pred": _mean(won) - _mean(pred),
                "won_minus_pred_ci95_by_day": _boot_days(dates, [w - q for w, q in zip(won, pred)], ones, n_boot, seed),
                "mean_pred_leg_return": _mean(pret), "realised_leg_return": _mean(rret),
                "realised_minus_pred_return_ci95_by_day": _boot_days(dates, [r - p for r, p in zip(rret, pret)], ones,
                                                                     n_boot, seed),
                "corrected": {"mean_pred_win": _mean(predc), "won_minus_pred": _mean(won) - _mean(predc),
                              "won_minus_pred_ci95_by_day": _boot_days(dates, [w - q for w, q in zip(won, predc)],
                                                                       ones, n_boot, seed),
                              "mean_pred_leg_return": _mean(pretc),
                              "realised_minus_pred_return_ci95_by_day": _boot_days(
                                  dates, [r - p for r, p in zip(rret, pretc)], ones, n_boot, seed)},
                "loss_rate_ratio_actual_over_pred": k,
                "loss_rate_ratio_ci95_by_day": _boot_days(dates, [1 - w for w in won], [1 - q for q in pred],
                                                          n_boot, seed),
                "by_rank": {}}
        for lo, hi in ((1, 10), (11, 20), (21, 30), (31, 40)):
            sub = [(q, w) for x, q, w in zip(L, pred, won) if lo <= x[2] <= hi]
            if sub:
                legs["by_rank"][f"{lo}-{hi}"] = {"n": len(sub), "mean_pred_win": _mean([q for q, _ in sub]),
                                                 "win_rate": _mean([w for _, w in sub])}
        S = audit["slips"].get(kind) or []
        slips = {"n_slips": len(S), "mean_legs": _mean([x[6] for x in S]),
                 "mean_pred_p_joint": _mean([x[1] for x in S if x[1] is not None]),
                 "slips_won": sum(1 for x in S if x[4] > 0),
                 "mean_pred_avg_return": _mean([x[2] - 1 for x in S if x[2] is not None]),
                 "mean_pred_avg_return_with_bonus": _mean([x[3] - 1 for x in S if x[3] is not None]),
                 "walk_forward_k": [round(x[7], 4) for x in S],
                 "corrected_mean_pred_p_joint": _mean([x[8] for x in S if x[8] is not None]),
                 "corrected_mean_pred_avg_return": _mean([x[9] - 1 for x in S if x[9] is not None]),
                 "corrected_mean_pred_avg_return_with_bonus": _mean([x[10] - 1 for x in S if x[10] is not None]),
                 "realised_return": _mean([x[4] - 1 for x in S]),
                 "realised_return_with_bonus": _mean([x[5] - 1 for x in S])}
        out[kind] = {"legs": legs, "slips": slips}
    return out


def _fam_report(sub, n_boot, seed):
    import numpy as np
    from tools import hfpts_calibration as hc
    _, pm, ph, y, eid = zip(*sub)
    pm, ph, y = np.asarray(pm, float), np.asarray(ph, float), np.asarray(y, float)
    codes = np.unique(np.asarray(eid, object).astype(str), return_inverse=True)[1]
    ll_m, ll_h = hc._ll(pm, y), hc._ll(ph, y)
    return {"n_legs": int(len(y)), "n_fixtures": int(codes.max() + 1),
            "log_loss": {"proportional": float(ll_m.mean()), "p_hat": float(ll_h.mean())},
            "paired_p_hat_minus_proportional": hc._boot_fixtures(ll_h - ll_m, codes, n_boot, seed),
            "mean_pred": {"proportional": float(pm.mean()), "p_hat": float(ph.mean())}, "win_rate": float(y.mean()),
            "calibration": {"proportional": hc._calib_table(pm, y), "p_hat": hc._calib_table(ph, y)}}


def _v6_report(per_day, rows, tops, rstat, pushes, slip_rows, smod, slips, routing, n_boot, seed):
    import numpy as np
    dates = sorted(per_day)
    tests = [d for d in dates if per_day[d]["test_day"]]
    fams = defaultdict(list)
    for r in rows:
        fams[r[0]].append(r)
    cal = {"overall": _fam_report(rows, n_boot, seed)} if rows else {}
    for f in sorted(fams):
        cal[f] = _fam_report(fams[f], n_boot, seed)
    top = {}
    if tops:
        diff = np.array([t[2] - t[1] for t in tops])
        b = np.random.default_rng(seed).integers(0, len(diff), (n_boot, len(diff)))
        lo, hi = np.percentile(diff[b].mean(axis=1), [2.5, 97.5])
        top = {"n_days": len(tops), "mean_legs": _mean([t[3] for t in tops]), "mean_pred": _mean([t[1] for t in tops]),
               "win_rate": _mean([t[2] for t in tops]), "won_minus_pred": float(diff.mean()),
               "ci95": [float(lo), float(hi)]}
    routed = [r for r in rstat if r[0]]
    with_rep = [r for r in routed if r[1] is not None]
    n_senior = sum(per_day[d]["senior_legs"] for d in tests)
    rout = {"enabled": routing, "class_legs": len(rstat), "routed": len(routed),
            "share_of_class_legs": len(routed) / len(rstat) if rstat else None,
            "share_of_senior_legs": len(routed) / n_senior if n_senior else None,
            "mean_odds_gain_routed": _mean([r[1] for r in with_rep]),
            "mean_odds_gain_all_class": _mean([r[1] for r in rstat if r[1] is not None]),
            "flat_return_routed_at_chosen": _mean([(r[3] - 1) if r[2] == "win" else -1.0 for r in with_rep]),
            "flat_return_routed_at_rep": _mean([(r[3] / (1 + r[1]) - 1) if r[2] == "win" else -1.0
                                                for r in with_rep])}
    ph = defaultdict(list)
    for f, o, odds, pp in pushes:
        ph[f].append((o, odds, pp))
    push = {f: {"n": len(v), "outcomes": dict(Counter(o for o, _, _ in v)),
                "flat_return": _mean([leg_mult(o, x) - 1 for o, x, _ in v]),
                "mean_p_push": _mean([pp for _, _, pp in v])} for f, v in sorted(ph.items())}
    sl = {"status": "not requested"}
    if slips:
        sl = {"status": "tools.hfpts_slips_v6 not importable"} if smod is None else {"status": "ok"}
        for kind, v in sorted(slip_rows.items()):
            got = [x for x in v if x.get("payout") is not None]
            sl[kind] = {"days": len(v), "built": len(got), "won": sum(1 for x in got if x["won"]),
                        "median_total_odds": statistics.median([x["total_odds"] for x in got]) if got else None,
                        "return": (sum(x["payout"] for x in got) / len(got) - 1) if got else None,
                        "reasons": dict(Counter(x["reason"][:80] for x in v if x.get("reason")))}
    return {"meta": {"prob": "v6", "routing": routing, "days": len(dates), "test_days": len(tests),
                     "top_band": list(TOP_BAND), "caveats": [PUSH_LEAK_NOTE],
                     "first_date": dates[0] if dates else None, "last_date": dates[-1] if dates else None},
            "pool_per_day": per_day, "calibration": cal, "top40": top, "routing": rout, "push_legs": push,
            "slips": sl}


#: Printed with every v6 replay. Owner directive 2026-11-29: the refund model no longer uses any constant fitted on the
#: archive (every family priced, corners plain Poisson, no measured push-rate table).
PUSH_LEAK_NOTE = ("note: tools.hfpts_push prices every refund-capable family from each fixture's own goals grid / "
                  "corner prices; no constant fitted on the archive days is used")


def _print_v6(rep):
    m = rep["meta"]
    print(f"v6 replay: days {m['days']} ({m['first_date']}..{m['last_date']}), test days {m['test_days']}, "
          f"routing {m['routing']}")
    print(PUSH_LEAK_NOTE)
    for f, r in rep["calibration"].items():
        d = r["paired_p_hat_minus_proportional"]
        print(f"{f}: legs {r['n_legs']} ll_prop {r['log_loss']['proportional']:.5f} "
              f"ll_phat {r['log_loss']['p_hat']:.5f} diff {d['mean']:+.5f} [{d['lo']:+.5f},{d['hi']:+.5f}]")
    if rep["top40"]:
        t = rep["top40"]
        print(f"top40: pred {t['mean_pred']:.4f} won {t['win_rate']:.4f} diff {t['won_minus_pred']:+.4f} {t['ci95']}")
    print(f"routing: {rep['routing']}")
    for kind, a in (rep.get("slip_audit") or {}).items():
        print(f"audit {kind}: {a}")
    for d, why in (m.get("skipped_days") or {}).items():
        print(f"skipped {d}: {why}")
    cmp_ = rep.get("arm_comparison") or {}
    for kind, r in cmp_.items():
        if not isinstance(r, dict) or "bands" not in r:
            continue
        print(f"{kind} vs {cmp_['base']}: {r['days']} paired days ({r['days_after_fit']} after the flag-rule fit, "
              f"through {cmp_['flag_rule_fitted_through']})")
        for band, b in r["bands"].items():
            if not b:
                continue
            d = b["arm_minus_base"]
            print(f"  {band}: legs {b['arm']['legs']:.0f} vs {b['base']['legs']:.0f} | win rate "
                  f"{b['arm']['win_rate']:.3f} vs {b['base']['win_rate']:.3f} | lost/day "
                  f"{b['arm']['legs_lost_per_day']:.1f} vs {b['base']['legs_lost_per_day']:.1f} | won-q diff "
                  f"{d['won_minus_q']['diff']:+.4f} {d['won_minus_q']['ci95_by_day']} | return/leg diff "
                  f"{d['return_per_leg']['diff']:+.4f} {d['return_per_leg']['ci95_by_day']}")
        g = r.get("d1_archived_gate")
        if g:
            print(f"  D1 archived-days gate: {'PASS' if g['passes'] else 'FAIL'} {g['reasons']}")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Replay daily snapshots against results.")
    ap.add_argument("--data-root", default=os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), ".tmp"))
    ap.add_argument("--from", dest="d_from")
    ap.add_argument("--to", dest="d_to")
    ap.add_argument("--prob", default="market", choices=sorted(PROB_FNS) + ["v6"])
    ap.add_argument("--routing", action="store_true", help="--prob v6: best-price routing (tools/hfpts_routing)")
    ap.add_argument("--slips", choices=["v6"], help="--prob v6: build the tools/hfpts_slips_v6 slips if it imports")
    ap.add_argument("--v7", action="store_true",
                    help="--prob v6 --slips v6: also build the Evidence Top 40 from v7-model legs (walk-forward)")
    ap.add_argument("--v7-cache-dir", help="--v7: per-day model-row cache (default <repo>/.tmp/v7_replay_cache)")
    ap.add_argument("--min-train-days", type=int, default=7,
                    help="--prob v6: earlier days needed before a day is scored (default 7)")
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
    if a.prob == "v6":
        rep = run_v6(a.data_root, a.d_from, a.d_to, routing=a.routing, slips=a.slips == "v6",
                     min_train_days=a.min_train_days, v7=a.v7, v7_cache_dir=a.v7_cache_dir)
        if a.out:
            os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
            with open(a.out, "w", encoding="utf-8") as f:
                json.dump(rep, f, indent=1, sort_keys=True)
        _print_v6(rep)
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
