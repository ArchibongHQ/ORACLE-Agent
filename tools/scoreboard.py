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
Writes nothing except --out. Output is deterministic (fixed seeds).
"""
import argparse
import gc
import json
import math
import random
from collections import defaultdict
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
    a = ap.parse_args(argv)
    store = a.store or str(Path(a.data_root) / "learning" / "outcomes.jsonl")
    res = build(a.data_root, store, a.lo, a.hi)
    print(summary(res))
    if a.out:
        Path(a.out).write_text(json.dumps(res, sort_keys=True, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
