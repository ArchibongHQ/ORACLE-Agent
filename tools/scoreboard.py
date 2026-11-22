"""Nightly scoreboard: how well ORACLE's picks actually did, in plain numbers.

Reads the learning store (one row per priced market candidate per fixture per
day, with the real outcome filled in later) and the nightly method files, and
reports hit rate, flat-stake return, calibration, verifier (KEEP/REMOVE/MODIFY)
value, slip results, price-vs-closing-line and statistical power.

Traps handled: "hfpts1" rows store p/fair as unconditional win probabilities
(already times (1 - push)), so they are divided by (1 - push) to match older
rows; duplicate (eventId, type_key) pairs keep the later date; sfpt_1up rows
are graded with a bias, so headline numbers appear for "all" and
"excluding_1up".

Run:  python -m tools.scoreboard --data-root DIR [--store FILE]
          [--from DATE] [--to DATE] [--out FILE]
      python -m tools.scoreboard --data-root DIR --booked [--from DATE] [--to DATE] [--out FILE]
          (live booked slips graded from book_as: claimed win chance vs actual, by price band and market)
      python -m tools.scoreboard --data-root DIR --slip-file FILE [--date DATE] [--out FILE]
          (the same for any slip file, e.g. tools/fixtures/session_slips_2026-11-15.json)
      A stats-v1 method file also gets `all_days.stats`: by story and by badge (+EV / +VALUE / none), with TOP39
      (the price-only benchmark) beside them: legs, wins, hit rate, mean claimed chance, flat return, mean CLV.
Writes nothing except --out. Output is deterministic (fixed seeds).
"""
import argparse
import gc
import json
import math
import random
from collections import Counter, defaultdict
from pathlib import Path

HFPTS1 = "2026-10-29.hfpts1"
GRADED = (1, 0, "push")
BANDS = [1, 1.2, 1.3, 1.5, 1.8, 2.2, 3, math.inf]
PBINS = [0, .3, .4, .5, .6, .7, .8, .9, 1.0000001]
CBINS = [-math.inf, -.03, -.005, .005, .03, math.inf]


def R(x):
    return None if x is None else round(x, 4)


def is_graded(r):
    return r.get("outcome") in GRADED


def profit(r):
    o = r["outcome"]
    return r["odds"] - 1 if o == 1 else (-1 if o == 0 else 0)


def is_hfpts(r):
    return "hfpts" in (r.get("method_version") or "")


def cond(r, key):
    """Probability conditional on no refund (hfpts1 rows store it unconditional)."""
    v = r.get(key)
    push = r.get("push") or 0
    if v is None:
        return None
    if is_hfpts(r) and 0 < push < 1:
        return v / (1 - push)
    return v


def noref(r):
    return r.get("outcome") in (0, 1)


def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def boot_ci(pairs, n_boot=300, seed=1):
    """95% interval of the mean profit, resampling whole fixtures."""
    by = defaultdict(lambda: [0.0, 0])
    for eid, p in pairs:
        by[eid][0] += p
        by[eid][1] += 1
    if not by:
        return None
    sums, cnts = zip(*by.values())
    rng, m, out = random.Random(seed), len(sums), []
    for _ in range(n_boot):
        idx = rng.choices(range(m), k=m)
        out.append(sum(sums[i] for i in idx) / sum(cnts[i] for i in idx))
    out.sort()
    return [R(out[int(0.025 * n_boot)]), R(out[n_boot - 1 - int(0.025 * n_boot)])]


def stats(rows, boot=True):
    g = [r for r in rows if is_graded(r)]
    wins = sum(r["outcome"] == 1 for r in g)
    losses = sum(r["outcome"] == 0 for r in g)
    prof = [profit(r) for r in g]
    out = {"n": len(g), "hit": R(wins / (wins + losses)) if wins + losses else None,
           "mean_odds": R(mean(r["odds"] for r in g)), "return": R(mean(prof))}
    if boot:
        out["return_ci95"] = boot_ci([(r["eventId"], p) for r, p in zip(g, prof)])
    return out


def mkt(rows):
    return R(mean(cond(r, "fair") for r in rows if is_graded(r) and r["outcome"] != "push"))


def groups(rows):
    return {"all": rows, "picks": [r for r in rows if r.get("is_pick")],
            "hfpts_all": [r for r in rows if is_hfpts(r)],
            "hfpts_picks": [r for r in rows if is_hfpts(r) and r.get("is_pick")],
            "older_all": [r for r in rows if not is_hfpts(r)],
            "older_picks": [r for r in rows if not is_hfpts(r) and r.get("is_pick")]}


def by_band(rows):
    out = {}
    for lo, hi in zip(BANDS, BANDS[1:]):
        sel = [r for r in rows if is_graded(r) and lo <= r["odds"] < hi]
        s = stats(sel, boot=False)
        out[f"[{lo},{hi})"] = {"n": s["n"], "hit": s["hit"], "mean_market_p": mkt(sel), "return": s["return"]}
    return out


def by_market(rows):
    bym = defaultdict(list)
    for r in rows:
        if is_graded(r):
            bym[str(r.get("market_type"))].append(r)
    out = {}
    for m, sel in sorted(bym.items()):
        if len(sel) < 400:
            continue
        s, nr = stats(sel, boot=False), [r for r in sel if noref(r)]
        out[m] = {"n": s["n"], "hit": s["hit"], "mean_market_p": R(mean(cond(r, "fair") for r in nr)),
                  "mean_engine_p": R(mean(cond(r, "p") for r in nr)),
                  "mean_odds": s["mean_odds"], "return": s["return"]}
    return out


def calib(rows):
    out = {}
    for name, sel in (("hfpts", [r for r in rows if is_hfpts(r)]), ("older", [r for r in rows if not is_hfpts(r)])):
        sel = [r for r in sel if noref(r) and r.get("p") is not None]
        b = {}
        for lo, hi in zip(PBINS, PBINS[1:]):
            x = [r for r in sel if lo <= cond(r, "p") < hi]
            b[f"[{lo:g},{min(hi, 1):g}{']' if hi > 1 else ')'}"] = {
                "n": len(x), "mean_engine_p": R(mean(cond(r, "p") for r in x)),
                "mean_market_p": R(mean(cond(r, "fair") for r in x)),
                "actual": R(mean(r["outcome"] for r in x))}
        out[name] = b
    return out


def price_vs_close(rows):
    rc = [(r, r["odds"] / r["closing_odds"] - 1) for r in rows if (r.get("closing_odds") or 0) > 0]
    out = {"buckets": {}}
    for lo, hi in zip(CBINS, CBINS[1:]):
        s = stats([r for r, x in rc if lo <= x < hi])
        out["buckets"][f"[{lo},{hi})"] = {k: s[k] for k in ("n", "return", "return_ci95")}
    pk = [x for r, x in rc if r.get("is_pick")]
    n = len(pk)
    out["picks"] = {"n": n, "beat": R(sum(x > 0.0005 for x in pk) / n) if n else None,
                    "equal": R(sum(abs(x) <= 0.0005 for x in pk) / n) if n else None,
                    "worse": R(sum(x < -0.0005 for x in pk) / n) if n else None, "mean_x": R(mean(pk))}
    return out


def power(rows):
    p = [profit(r) for r in rows if is_hfpts(r) and r.get("is_pick") and is_graded(r)]
    n = len(p)
    if n < 2:
        return {"n": n}
    m = sum(p) / n
    sd = math.sqrt(sum((x - m) ** 2 for x in p) / (n - 1))
    return {"n": n, "sd": R(sd), "se": R(sd / math.sqrt(n)),
            "n_needed_80pct_power_5pt": math.ceil(((1.96 + 0.8416) * sd / 0.05) ** 2)}


def daily(rows):
    byd = defaultdict(list)
    for r in rows:
        if is_hfpts(r) and r.get("is_pick"):
            byd[r["date"]].append(r)
    return {d: {k: v for k, v in stats(x, boot=False).items() if k in ("n", "hit", "return")}
            for d, x in sorted(byd.items())}


def store_sections(rows):
    return {"flat": {k: stats(v) for k, v in groups(rows).items()}, "by_odds_band": by_band(rows),
            "by_market": by_market(rows), "calibration": calib(rows),
            "price_vs_close": price_vs_close(rows), "power": power(rows), "daily": daily(rows)}


def read_store(path, lo, hi, bad=None):
    """Rows in [lo, hi]; lines that fail to parse are skipped and counted in bad["n"]."""
    rows = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except ValueError:
                if bad is not None:
                    bad["n"] = bad.get("n", 0) + 1
                continue
            if not isinstance(r, dict):
                if bad is not None:
                    bad["n"] = bad.get("n", 0) + 1
                continue
            d = r.get("date") or ""
            if (lo and d < lo) or (hi and d > hi):
                continue
            rows.append(r)
    return rows


def dedup(rows):
    """Among graded rows keep, per (eventId, type_key), the one with the later date."""
    best = {}
    for r in rows:
        if is_graded(r):
            k = (r["eventId"], r["type_key"])
            if k not in best or r["date"] >= best[k]["date"]:
                best[k] = r
    keep = {id(r) for r in best.values()}
    return [r for r in rows if not is_graded(r) or id(r) in keep]


def verifier_stats(rows):
    g = [r for r in rows if is_graded(r)]
    s = stats(g, boot=False)
    return {"n": s["n"], "hit": s["hit"], "mean_market_p": mkt(g),
            "return": s["return"], "n_ungraded": len(rows) - len(g)}


def method_files(root, lo, hi):
    for p in sorted(Path(root, "oracle_engine").glob("method_*.json")):
        d = p.stem[len("method_"):]
        if not ((lo and d < lo) or (hi and d > hi)):
            yield d, p


def slip_row(legs, idx, date):
    c = {"won": 0, "lost": 0, "push": 0, "ungraded": 0}
    prof = []
    for leg in legs:
        r = idx.get((date, leg.get("eventId"), leg.get("type_key")))
        if r is None or not is_graded(r):
            c["ungraded"] += 1
            continue
        o = r["outcome"]
        c[{1: "won", 0: "lost", "push": "push"}[o]] += 1
        prof.append(((leg.get("odds") or r["odds"]) - 1) if o == 1 else (-1 if o == 0 else 0))
    c["legs"] = len(legs)
    c["all_won"] = False if c["lost"] else (True if not c["ungraded"] else None)
    return c, prof


def method_sections(root, lo, hi, idx, variants):
    """One pass over the hfpts method files (one loaded at a time): verifier and slips."""
    vg = {v: defaultdict(list) for v in variants}
    repl = {v: [] for v in variants}
    slips = {}
    tot = defaultdict(lambda: {"slips": 0, "lost_slips": 0, "all_won_slips": 0, "undecided": 0, "p": [], "w": 0, "l": 0})
    used = []
    for d, p in method_files(root, lo, hi):
        with open(p, encoding="utf-8") as f:
            m = json.load(f)
        if "hfpts" not in (m.get("METHOD_VERSION") or ""):
            del m
            continue
        used.append(d)
        for key, v in ((m.get("analyst") or {}).get("verdicts") or {}).items():
            eid, _, tk = key.partition("|")
            row = idx.get((d, eid, tk))
            rep = idx.get((d, eid, v.get("to"))) if v.get("verdict") == "MODIFY" and v.get("to") else None
            for var in variants:
                if var == "all" or (row or {}).get("market_type") != "sfpt_1up":
                    vg[var][(v.get("verdict"), v.get("source"))].append(row or {})
                if rep is not None and (var == "all" or rep.get("market_type") != "sfpt_1up"):
                    repl[var].append(rep)
        meta = m.get("slips_meta") or {}
        for kind, legs in (m.get("slips") or {}).items():
            c, prof = slip_row(legs, idx, d)
            sm = meta.get(kind) or {}
            c["p_joint"], c["total_odds"] = sm.get("p_joint"), sm.get("total_odds")  # unrounded: joint p is tiny
            slips.setdefault(d, {})[kind] = c
            t = tot[kind]
            t["slips"] += 1
            t["lost_slips"] += c["all_won"] is False
            t["all_won_slips"] += c["all_won"] is True
            t["undecided"] += c["all_won"] is None
            t["p"] += prof
            t["w"] += c["won"]
            t["l"] += c["lost"]
        del m
        gc.collect()
    ver = {}
    for var in variants:
        ver[var] = {f"{k[0]}/{k[1]}": verifier_stats(v) for k, v in sorted(vg[var].items(), key=lambda kv: str(kv[0]))}
        rs = stats(repl[var], boot=False)
        ver[var]["modify_replacements"] = {k: rs[k] for k in ("n", "hit", "mean_odds", "return")}
    totals = {}
    for kind, t in sorted(tot.items()):
        w, l = t["w"], t["l"]
        totals[kind] = {"slips": t["slips"], "lost_slips": t["lost_slips"], "all_won_slips": t["all_won_slips"],
                        "undecided": t["undecided"], "graded_legs": len(t["p"]),
                        "leg_hit": R(w / (w + l)) if w + l else None, "leg_return": R(mean(t["p"]))}
    return ver, {"by_date": slips, "totals": totals}, used


SHADOW_FD = ("gf", "shots_for", "sot_for", "corners_for", "xg_for")


def _won(r):
    return r.get("outcome") in (0, 1)


def _ll(p, y):
    p = min(max(p, 1e-9), 1 - 1e-9)
    return -(y * math.log(p) + (1 - y) * math.log(1 - p))


def _cluster(r):
    return f"{r['date']}|{r['eventId']}"


def shadow_fd(rows):
    """Elo 1X2 vs the market 1X2 (paired log-loss, fixture-clustered) and residual by football-data tercile."""
    idx = {"home": 0, "draw": 1, "away": 2}
    pairs = [(_cluster(r), _ll(r["fd"]["elo"][idx[r["x12"]]], r["outcome"]) - _ll(r["p_mkt"], r["outcome"]))
             for r in rows if _won(r) and r.get("x12") in idx and r.get("fd") and r.get("p_mkt") is not None
             and r["fd"]["elo"][idx[r["x12"]]] is not None]
    res = [r for r in rows if _won(r) and r.get("fd") and r.get("p_hat") is not None]
    out = {"elo_vs_market_1x2": {"n": len(pairs), "mean_ll_diff_elo_minus_market": R(mean(d for _, d in pairs)),
                                 "ci95": boot_ci(pairs)}, "n": len(res), "residual_by_tercile": {}}
    for k in SHADOW_FD:
        vals = [(r["fd"]["h"].get(k), r["fd"]["a"].get(k), r) for r in res]
        vals = sorted([(h + a, r) for h, a, r in vals if h is not None and a is not None], key=lambda t: t[0])
        n, t = len(vals), {}
        for i, name in enumerate(("low", "mid", "high")):
            seg = vals[i * n // 3:(i + 1) * n // 3]
            t[name] = {"n": len(seg), "mean_feature": R(mean(v for v, _ in seg)),
                       "mean_residual": R(mean(r["outcome"] - r["p_hat"] for _, r in seg))}
        out["residual_by_tercile"][k] = t
    return out


def shadow_devig(rows):
    """Paired log-loss of p_power / p_shin / p_hat against p_mkt per family, and calibration by band."""
    g = [r for r in rows if _won(r) and r.get("p_mkt") is not None]
    out = {"n": len(g), "by_family": {}, "calibration": {}}
    for fam in sorted({str(r.get("family")) for r in g}):
        sel, o = [r for r in g if str(r.get("family")) == fam], {}
        for name in ("p_power", "p_shin", "p_hat"):
            pr = [(_cluster(r), _ll(r[name], r["outcome"]) - _ll(r["p_mkt"], r["outcome"]))
                  for r in sel if r.get(name) is not None]
            o[name] = {"n": len(pr), "mean_ll_diff_minus_market": R(mean(d for _, d in pr)), "ci95": boot_ci(pr)}
        out["by_family"][fam] = o
    for name in ("p_mkt", "p_power", "p_shin", "p_hat"):
        b = {}
        for lo, hi in zip(PBINS, PBINS[1:]):
            x = [r for r in g if r.get(name) is not None and lo <= r[name] < hi]
            b[f"[{lo:g},{min(hi, 1):g}{']' if hi > 1 else ')'}"] = {
                "n": len(x), "mean_p": R(mean(r[name] for r in x)), "actual": R(mean(r["outcome"] for r in x))}
        out["calibration"][name] = b
    return out


def shadow_clv(rows):
    """Mean closing-line value (odds x close_fair - 1) by slip kind and by family."""
    c = [r for r in rows if r.get("clv") is not None]

    def agg(x):
        return {"n": len(x), "mean_clv": R(mean(r["clv"] for r in x)),
                "share_positive": R(sum(r["clv"] > 0 for r in x) / len(x)) if x else None}
    kinds = sorted({k for r in c for k in r.get("slips") or []})
    return {"n": len(c), "all": agg(c),
            "by_slip_kind": {k: agg([r for r in c if k in (r.get("slips") or [])]) for k in kinds},
            "by_family": {f: agg([r for r in c if str(r.get("family")) == f]) for f in sorted({str(r.get("family")) for r in c})}}


def shadow_sections(data_root, lo, hi):
    """Report-only sections from learning/v6_shadow.jsonl; a missing file gives n: 0 everywhere."""
    try:
        rows = read_store(Path(data_root) / "learning" / "v6_shadow.jsonl", lo, hi)
    except OSError:
        rows = []
    return {"fd": shadow_fd(rows), "devig": shadow_devig(rows), "clv": shadow_clv(rows)}


# ===================================================================== booked legs graded from book_as
# What was actually sent out, checked against what the report claimed. Legs are graded from their booked
# market text and the results files (not the learning store, which keeps only some rows), so a slip from
# any source - a method file or a hand-made slip file - gets the same treatment.
PRICE_BANDS = [1, 1.25, 1.5, 2, 3, math.inf]


def load_results(data_root, date, extra_days=1):
    """{event_id: result row with a final score} from results_<date>.json plus the next `extra_days` files
    (a slip can hold fixtures that end after midnight UTC). The earliest file that has the fixture wins."""
    from datetime import date as _date, timedelta
    out, d0 = {}, _date.fromisoformat(date)
    for i in range(extra_days + 1):
        p = Path(data_root, "results", f"results_{d0 + timedelta(days=i)}.json")
        if not p.exists():
            continue
        with open(p, encoding="utf-8") as f:
            for r in json.load(f).get("results", []):
                if r.get("home_goals") is not None and r.get("away_goals") is not None:
                    out.setdefault(r["event_id"], r)
    return out


def _odds(leg):
    try:
        o = float(leg.get("odds"))
    except (TypeError, ValueError):
        return None
    return o if o > 1 else None


def _leg_key(leg):
    """Same fixture, market, selection AND price = one bet. A leg with no book_as is keyed by its type_key so
    different markets on one fixture are never merged."""
    b = leg.get("book_as") or leg.get("bookAs") or {}
    if not b.get("market_name"):
        return (leg.get("eventId"), "type_key", leg.get("type_key") or leg.get("market_id") or id(leg), _odds(leg))
    return (leg.get("eventId"), b.get("market_name"), b.get("specifier") or "", b.get("selection_desc"), _odds(leg))


def _no_refund(p, push):
    """A stored win chance includes the chance of a refund as 'not a win'; the win rate over legs that won or
    lost does not. Divide the refund chance out so the two are comparable."""
    if p is None:
        return None
    push = push or 0.0
    return p / (1 - push) if 0 < push < 1 else p


def grade_leg(leg, results, claim_has_refund=True):
    """One booked leg -> row with 'outcome' (win / loss / push / half-win / half-loss) or None plus 'why'.
    'claimed' is the win chance printed for the leg (its `p`) and 'p_win' the engine's corrected chance if any,
    both given no refund (see _no_refund)."""
    from tools.backtest_v6 import _match_result, leg_mult
    from tools.settlement.book_as_grade import grade_book_as
    b = leg.get("book_as") or leg.get("bookAs") or {}
    v6 = leg.get("v6") or {}
    push = (v6.get("p_push") if v6.get("p_push") is not None else leg.get("push")) if claim_has_refund else 0.0
    row = {"eventId": leg.get("eventId"), "market": b.get("market_name"), "specifier": b.get("specifier") or "",
           "selection": b.get("selection_desc"), "odds": _odds(leg), "claimed": _no_refund(leg.get("p"), push),
           "p_win": _no_refund(v6.get("p_win"), push), "family": v6.get("family"), "tier": leg.get("tier"),
           "fixture": f"{leg.get('home')} v {leg.get('away')}", "outcome": None, "why": None, "ret": None}
    if row["odds"] is None:
        row["why"] = "no usable price on the leg"
        return row
    res = results.get(leg.get("eventId"))
    if res is None:
        row["why"] = "no final score in the results files"
        return row
    mr = _match_result(res)
    if mr is None:
        row["why"] = "no final score in the results files"
        return row
    g, why = grade_book_as(b, mr, row["odds"])
    if g is None:
        row["why"] = why
        return row
    row["outcome"] = str(g.outcome).replace("_", "-")
    row["ret"] = leg_mult(row["outcome"], row["odds"]) - 1
    return row


def claimed_vs_actual(rows):
    """Claimed against actual for graded leg rows. Win rate, the claimed means (given no refund) and what the
    price needs are over legs that won or lost outright; refunds and half results are counted separately and
    the flat return counts every settled leg (refund = 0, half results at half stake)."""
    s = [r for r in rows if r["outcome"] is not None]
    d = [r for r in s if r["outcome"] in ("win", "loss")]
    won = sum(r["outcome"] == "win" for r in d)
    hit = won / len(d) if d else None
    claimed = mean(r["claimed"] for r in d)
    dc = [r for r in d if r["claimed"] is not None]               # the gap is taken over legs that carry a claim
    gap = sum(r["outcome"] == "win" for r in dc) / len(dc) - claimed if dc else None
    return {"legs": len(rows), "settled": len(s), "unsettled": len(rows) - len(s), "decided": len(d), "won": won,
            "refunded": sum(r["outcome"] == "push" for r in s),
            "half_results": sum(r["outcome"] in ("half-win", "half-loss") for r in s), "win_rate": R(hit),
            "claimed": R(claimed), "claimed_p_win": R(mean(r["p_win"] for r in d)),
            "price_needs": R(mean(1 / r["odds"] for r in d)),
            "actual_minus_claimed": R(gap),
            "unsettled_why": dict(Counter((r["why"] or "")[:60] for r in rows if r["outcome"] is None)),
            "mean_odds": R(mean(r["odds"] for r in s)), "return": R(mean(r["ret"] for r in s)),
            "return_ci95": boot_ci([(r["eventId"], r["ret"]) for r in s])}


def _by(rows, key):
    g = defaultdict(list)
    for r in rows:
        k = key(r)
        if k is not None:
            g[str(k)].append(r)
    return {k: claimed_vs_actual(v) for k, v in sorted(g.items(), key=lambda kv: (-len(kv[1]), kv[0]))}


def _band(r):
    for lo, hi in zip(PRICE_BANDS, PRICE_BANDS[1:]):
        if r["odds"] is not None and lo <= r["odds"] < hi:
            return f"[{lo},{hi})"
    return None


def slips_report(slips, results, claim_has_refund=True):
    """{slip name: [leg]} -> claimed-vs-actual for the distinct legs (overall, by price band, market name,
    engine family and tier), one line per slip, and every unsettled leg with its reason."""
    seen, per_slip = {}, {}
    for name, legs in slips.items():
        if not isinstance(legs, list):
            continue
        rows = []
        for leg in legs:
            if not isinstance(leg, dict):
                continue
            k = _leg_key(leg)
            if k not in seen:
                seen[k] = grade_leg(leg, results, claim_has_refund)
            rows.append(seen[k])
        c = claimed_vs_actual(rows)
        lost = sum(r["outcome"] in ("loss", "half-loss") for r in rows)
        # a slip with no losing leg and every leg settled paid out (refunds and half-wins only shrink it)
        c["all_won"] = False if lost else (True if rows and not c["unsettled"] else None)
        per_slip[name] = c
    rows = list(seen.values())
    return {"distinct_legs": claimed_vs_actual(rows), "by_price_band": _by(rows, _band),
            "by_market": _by(rows, lambda r: r["market"]), "by_family": _by(rows, lambda r: r["family"]),
            "by_tier": _by(rows, lambda r: r["tier"]), "slips": per_slip,
            "unsettled": [{k: r[k] for k in ("eventId", "fixture", "market", "specifier", "selection", "why")}
                          for r in rows if r["outcome"] is None], "_rows": rows}


def booked_report(data_root, lo, hi):
    """Live booked slips of every method file in [lo, hi], graded from book_as: per day and all days pooled."""
    by_date, pooled, used = {}, [], []
    sp, tp = [], []                                              # stats-v1 days only: stats legs and TOP39 legs
    for d, p in method_files(data_root, lo, hi):
        with open(p, encoding="utf-8") as f:
            m = json.load(f)
        slips, layout = m.get("slips") or {}, m.get("slip_layout")
        hf = "hfpts" in (m.get("METHOD_VERSION") or "")       # older engines stored p given no refund already
        del m
        gc.collect()
        if not slips:
            continue
        results = load_results(data_root, d)
        rep = slips_report(slips, results, claim_has_refund=hf)
        if str(layout or "").startswith("stats-v"):
            from tools.settlement.closing_odds import latest_closing, read_rows
            cl = {k: float(r["odds_closing"]) for k, r in
                  latest_closing(read_rows(Path(data_root, "closing_odds", f"{d}.jsonl"))).items()}
            a, b = stats_rows(slips, results, cl, claim_has_refund=hf)
            sp += [dict(r, eventId=f"{d}|{r['eventId']}") for r in a]
            tp += [dict(r, eventId=f"{d}|{r['eventId']}") for r in b]
        for r in rep.pop("_rows"):
            pooled.append(dict(r, eventId=f"{d}|{r['eventId']}"))
        by_date[d] = dict(rep, slip_layout=layout)
        used.append(d)
    rep = {"meta": {"from": lo, "to": hi, "method_files_used": used,
                    "claimed": "leg p (the printed win chance), given no refund",
                    "source": "live booked slips, graded from book_as and the results files"},
           "all_days": {"distinct_legs": claimed_vs_actual(pooled), "by_price_band": _by(pooled, _band),
                        "by_market": _by(pooled, lambda r: r["market"]),
                        "by_family": _by(pooled, lambda r: r["family"])},
           "by_date": by_date}
    if sp or tp:
        rep["all_days"]["stats"] = stats_breakdown(sp, tp)
    return rep


# ===================================================================== stats-v1: by story and badge, TOP39 beside
def _badge(st):
    """+EV beats +VALUE: a leg with both badges counts once, under +EV."""
    return "+EV" if st.get("badge_ev") else ("+VALUE" if st.get("badge_value") else "none")


def stats_line(rows):
    """legs, wins, hit rate, mean claimed chance, flat return per settled leg, mean CLV (log, legs with a close)."""
    c = claimed_vs_actual(rows)
    clv = [r["clv"] for r in rows if r.get("clv") is not None]
    out = {k: c[k] for k in ("legs", "settled", "decided", "won", "win_rate", "claimed", "return")}
    out.update(mean_clv=R(mean(clv)), clv_n=len(clv))
    return out


def stats_rows(slips, results, closing, claim_has_refund=True):
    """(stats legs, TOP39 legs) of one stats-v1 day, each distinct and graded. A stats leg is a leg with a `stats`
    report in any slip but TOP39; TOP39 is every leg of that slip. `closing` is {(eventId, type_key): closing odds}."""
    from tools.settlement.clv import clv_log
    seen = {}

    def row(leg):
        k = _leg_key(leg)
        if k not in seen:
            r = grade_leg(leg, results, claim_has_refund)
            st = leg.get("stats") if isinstance(leg.get("stats"), dict) else {}
            r.update(story=st.get("story"), badge=_badge(st),
                     clv=clv_log(r["odds"], closing.get((str(leg.get("eventId")), str(leg.get("type_key"))))))
            seen[k] = r
        return seen[k]
    stats, top = {}, {}
    for name, legs in slips.items():
        if not isinstance(legs, list):
            continue
        for leg in legs:
            if not isinstance(leg, dict):
                continue
            if name == "TOP39":
                top[_leg_key(leg)] = row(leg)
            elif isinstance(leg.get("stats"), dict) and leg["stats"].get("story"):
                stats[_leg_key(leg)] = row(leg)
    return list(stats.values()), list(top.values())


def stats_breakdown(stats, top39):
    """Per story and per badge, with TOP39 (the price-only benchmark) and all stats legs beside them."""
    def grp(key):
        g = defaultdict(list)
        for r in stats:
            g[r[key]].append(r)
        return {k: stats_line(v) for k, v in sorted(g.items())}
    return {"all_stats": stats_line(stats), "top39": stats_line(top39), "by_story": grp("story"),
            "by_badge": grp("badge")}


def stats_summary(sb):
    named = [("stats legs", sb["all_stats"]), ("TOP39 (price-only benchmark)", sb["top39"])]
    named += [(f"story {k}", c) for k, c in sb["by_story"].items()]
    named += [(f"badge {k}", c) for k, c in sb["by_badge"].items()]
    return [f"{n}: legs {c['legs']} won {c['won']}/{c['decided']} hit {c['win_rate']} claimed {c['claimed']} "
            f"return/leg {c['return']} mean_clv {c['mean_clv']} (n={c['clv_n']})" for n, c in named]


def slip_file_report(data_root, path, date=None):
    """Grade a slip file: {"date": D, "slips": {name: [leg]}} or a bare {name: [leg]} with --date. A leg
    needs eventId, odds and book_as (or bookAs); `p` (claimed win chance) and `tier` are optional."""
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    slips = doc.get("slips") if isinstance(doc.get("slips"), dict) else doc
    date = date or doc.get("date")
    if not date:
        raise SystemExit("slip file has no date: pass --date")
    rep = slips_report(slips, load_results(data_root, date))
    rep.pop("_rows")
    rep["meta"] = {"file": str(path), "date": date, "source": "slip file, graded from book_as and the results files"}
    return rep


def _cva_line(name, c):
    return (f"{name}: legs {c['legs']} settled {c['settled']} won {c['won']}/{c['decided']} "
            f"win_rate {c['win_rate']} claimed {c['claimed']} price_needs {c['price_needs']} "
            f"return {c['return']} ci95 {c['return_ci95']}")


def booked_summary(rep):
    lines = []
    if "all_days" in rep:
        a = rep["all_days"]
        lines.append(f"booked legs, method files {rep['meta']['method_files_used']}")
    else:
        a = rep
        lines.append(f"slip file {rep['meta']['file']} ({rep['meta']['date']})")
    lines.append(_cva_line("distinct legs", a["distinct_legs"]))
    lines.append(f"refunded {a['distinct_legs']['refunded']} half results {a['distinct_legs']['half_results']} "
                 f"unsettled {a['distinct_legs']['unsettled_why']}")
    for sec in ("by_price_band", "by_market", "by_family", "by_tier"):
        for k, c in (a.get(sec) or {}).items():
            if c["decided"] >= 10 or sec in ("by_price_band", "by_tier"):
                lines.append(_cva_line(f"{sec[3:]} {k}", c))
    if a.get("stats"):
        lines += stats_summary(a["stats"])
    for k, c in (rep.get("slips") or {}).items():
        lines.append(_cva_line(f"slip {k}", c) + f" all_won {c['all_won']}")
    for u in rep.get("unsettled") or []:
        lines.append(f"unsettled: {u['fixture']} | {u['market']} {u['specifier']} {u['selection']} | {u['why']}")
    return "\n".join(lines)


def build(data_root, store, lo, hi):
    bad = {"n": 0}
    raw = read_store(store, lo, hi, bad)
    ded = dedup(raw)
    idx = {(r["date"], r["eventId"], r["type_key"]): r for r in raw}
    variants = {"all": lambda rs: rs, "excluding_1up": lambda rs: [r for r in rs if r.get("market_type") != "sfpt_1up"]}
    out = {v: store_sections(f(ded)) for v, f in variants.items()}
    ver, slips, used = method_sections(data_root, lo, hi, idx, list(variants))
    gate = {}
    for v, f in variants.items():
        gate[v] = {}
        for label, rs in (("deduplicated", f(ded)), ("not_deduplicated", f(raw))):
            gr = groups(rs)
            gate[v][label] = {k: {x: stats(gr[k], boot=False)[x] for x in ("n", "hit", "return")}
                              for k in ("all", "picks", "hfpts_picks")}
    dates = sorted({r["date"] for r in raw})
    result = {s: {v: out[v][s] for v in variants} for s in
              ("by_odds_band", "by_market", "calibration", "price_vs_close", "power", "daily")}
    result["flat"] = {k: {v: out[v]["flat"][k] for v in variants} for k in out["all"]["flat"]}
    result["verifier"] = ver
    result["slips"] = slips
    result["shadow"] = shadow_sections(data_root, lo, hi)
    result["meta"] = {"rows_read": len(raw), "malformed_lines_skipped": bad["n"], "graded": sum(map(is_graded, raw)),
                      "graded_after_dedup": sum(map(is_graded, ded)),
                      "duplicates_dropped": len(raw) - len(ded),
                      "date_range": [dates[0], dates[-1]] if dates else None, "store": str(store),
                      "method_files_used": used, "from": lo, "to": hi, "data_root": str(data_root),
                      "gate": gate}
    return result


def summary(res):
    m, f = res["meta"], res["flat"]
    lines = [f"rows {m['rows_read']}, graded {m['graded']}, duplicates dropped {m['duplicates_dropped']}, range {m['date_range']}"]
    for k in ("all", "picks", "hfpts_picks", "older_picks"):
        for v in ("all", "excluding_1up"):
            s = f[k][v]
            lines.append(f"flat {k:12s} {v:14s} n={s['n']:>7} hit={s['hit']} return={s['return']} ci95={s['return_ci95']}")
    for k, s in res["verifier"]["all"].items():
        lines.append(f"verifier {k}: " + json.dumps(s, sort_keys=True))
    for k, t in res["slips"]["totals"].items():
        lines.append(f"slips {k}: " + json.dumps(t, sort_keys=True))
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--data-root", default=str(Path(__file__).resolve().parent.parent / ".tmp"))
    ap.add_argument("--store")
    ap.add_argument("--from", dest="lo")
    ap.add_argument("--to", dest="hi")
    ap.add_argument("--out")
    ap.add_argument("--booked", action="store_true",
                    help="grade the live booked slips of the method files in range from book_as (claimed vs actual)")
    ap.add_argument("--slip-file", help="grade a slip file ({name: [leg]}) the same way")
    ap.add_argument("--date", help="--slip-file: the slip's date when the file does not carry one")
    a = ap.parse_args(argv)
    if a.booked or a.slip_file:
        res = (slip_file_report(a.data_root, a.slip_file, a.date) if a.slip_file
               else booked_report(a.data_root, a.lo, a.hi))
        print(booked_summary(res))
        if a.out:
            Path(a.out).write_text(json.dumps(res, sort_keys=True, indent=1), encoding="utf-8")
        return res
    store = a.store or str(Path(a.data_root) / "learning" / "outcomes.jsonl")
    res = build(a.data_root, store, a.lo, a.hi)
    print(summary(res))
    if a.out:
        Path(a.out).write_text(json.dumps(res, sort_keys=True, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
