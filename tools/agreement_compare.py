"""agreement_compare.py - read-only report: grade the old agreement shadow arm against the engine arm.

Owner directive 2026-11-29: the story-to-market selector books every slip; there is NO selection-arm switch. This
tool never changes what is booked: it writes no arm state, offers no switch and asks no question. It only grades any
<data-root>/learning/agreement_shadow/<date>.json files that exist (written by stats-v1 runs before 2026-11-29; the
engine no longer writes them) with tools/replay_stats_v1.grade_leg - decided legs only (won / lost); voids, half
results and unsettled legs are left out - and writes learning/agreement_compare.json plus one row per as-of date to
learning/agreement_compare.jsonl.

CLI: python -m tools.agreement_compare --data-root .tmp --as-of 2026-11-24 [--results-dir DIR] [--out-dir DIR]
Prints one line (the Telegram text). Exit 0.
"""
import argparse
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
CI_LEVEL = 0.90
N_BOOT, SEED = 2000, 7
SHADOW_SUBDIR = Path("learning") / "agreement_shadow"
JSON_NAME, JSONL_NAME = "agreement_compare.json", "agreement_compare.jsonl"
DATE_RX = re.compile(r"^(\d{4}-\d{2}-\d{2})\.json$")
LEG_KEYS = ("eventId", "key", "home", "away", "league", "ko", "kickoff_utc", "mid", "odds", "book_as", "story",
            "p_stats", "p_stats_win", "p_stats_raw", "p_fair", "p_mkt", "delta_p")


def _atomic_json(path, doc):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(doc, indent=1, default=str, allow_nan=False), encoding="utf-8")
    os.replace(tmp, path)


# ------------------------------------------------------------------ shadow file (old runs; tests)
def slim(leg):
    s = leg.get("stats") or {}
    out = {k: leg.get(k) for k in LEG_KEYS if leg.get(k) is not None}
    for k in ("p_stats", "p_stats_win", "p_stats_raw", "p_fair", "story", "delta_p"):
        if out.get(k) is None and s.get(k) is not None:
            out[k] = s[k]
    return out


def write_shadow(path, date, engine_legs, agreement_legs, arm, rule):
    """learning/agreement_shadow/<date>.json: both arms side by side (same day's fixtures, one leg per fixture)."""
    doc = {"date": date, "selection_arm": arm, "rule": rule,
           "engine_arm": [slim(r) for r in engine_legs], "agreement_arm": [slim(r) for r in agreement_legs],
           "written_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    _atomic_json(path, doc)
    return doc


def shadow_days(shadow_dir, as_of=None):
    """{date: path} of the shadow files dated on or before as_of."""
    out = {}
    d = Path(shadow_dir)
    if not d.is_dir():
        return out
    for p in sorted(d.iterdir()):
        m = DATE_RX.match(p.name)
        if m and (as_of is None or m.group(1) <= as_of):
            out[m.group(1)] = p
    return out


# ------------------------------------------------------------------ grading and statistics
def grade_arm(legs, results, date):
    """Counts plus [(fixture code, 1 won / 0 lost)] of the decided legs; voids / half results / unsettled left out."""
    from tools.replay_stats_v1 import grade_leg
    c = {"legs": len(legs), "won": 0, "lost": 0, "void": 0, "unsettled": 0, "expected": 0.0}
    pairs = []
    for leg in legs:
        try:
            c["expected"] += float(leg.get("p_stats_win") if leg.get("p_stats_win") is not None else leg["p_stats"])
        except (KeyError, TypeError, ValueError):
            pass
        out = grade_leg(leg, results)[0] if results else None
        if out == "win":
            c["won"] += 1
            pairs.append((f"{date}|{leg.get('eventId')}", 1))
        elif out == "loss":
            c["lost"] += 1
            pairs.append((f"{date}|{leg.get('eventId')}", 0))
        elif out is None:
            c["unsettled"] += 1
        else:
            c["void"] += 1
    c["settled"] = c["won"] + c["lost"]
    c["hit"] = c["won"] / c["settled"] if c["settled"] else None
    c["expected"] = round(c["expected"], 2)
    return c, pairs


def boot_diff(eng, agr, n_boot=N_BOOT, seed=SEED, level=CI_LEVEL):
    """(lo, hi) of the level interval of (agreement hit rate - engine hit rate), resampling fixtures: each fixture's
    engine and agreement legs move together (the multinomial resampler of tools/hfpts_calibration._boot_fixtures).
    None when either arm has no decided leg."""
    if not eng or not agr:
        return None
    codes = sorted({c for c, _ in eng} | {c for c, _ in agr})
    ix = {c: i for i, c in enumerate(codes)}
    k = len(codes)
    sums = np.zeros((4, k))                    # engine won, engine n, agreement won, agreement n
    for c, y in eng:
        sums[0, ix[c]] += y
        sums[1, ix[c]] += 1
    for c, y in agr:
        sums[2, ix[c]] += y
        sums[3, ix[c]] += 1
    rng, stats = np.random.default_rng(seed), []
    for i in range(0, n_boot, 200):
        w = rng.multinomial(k, np.full(k, 1.0 / k), size=min(200, n_boot - i)).astype(float)
        t = w @ sums.T
        with np.errstate(invalid="ignore", divide="ignore"):
            stats.append(t[:, 2] / t[:, 3] - t[:, 0] / t[:, 1])
    s = np.concatenate(stats)
    s = s[np.isfinite(s)]
    if not len(s):
        return None
    a = (1 - level) / 2 * 100
    lo, hi = np.percentile(s, [a, 100 - a])
    return float(lo), float(hi)


def _cum(pairs):
    n = len(pairs)
    w = sum(y for _, y in pairs)
    return {"settled": n, "won": w, "hit": (w / n) if n else None}


def _pct(x):
    return "n/a" if x is None else f"{x * 100:.1f}%"


def daily_line(n_days, eng, agr, ci):
    if not eng["settled"] and not agr["settled"]:
        line = f"AGREEMENT vs ENGINE d{n_days}: no settled legs yet"
    else:
        diff = (agr["hit"] - eng["hit"]) * 100 if eng["hit"] is not None and agr["hit"] is not None else None
        ci_txt = "CI n/a" if ci is None else f"90% CI {ci[0] * 100:+.1f}..{ci[1] * 100:+.1f}"
        line = (f"AGREEMENT vs ENGINE d{n_days}: {agr['won']}/{agr['settled']} {_pct(agr['hit'])} vs "
                f"{eng['won']}/{eng['settled']} {_pct(eng['hit'])}, diff "
                f"{'n/a' if diff is None else f'{diff:+.1f}'} ({ci_txt})")
    return line + " (read-only report; the story selector books every slip)"


# ------------------------------------------------------------------ run
def run(data_root, as_of, results_dir=None, out_dir=None, shadow_dir=None, n_boot=N_BOOT, seed=SEED, write=True):
    """Grade every shadow day up to as_of and write the report. Never touches selection. Returns the summary."""
    from tools.replay_stats_v1 import load_results
    data_root = Path(data_root)
    out_dir = Path(out_dir) if out_dir else data_root / "learning"
    shadow_dir = Path(shadow_dir) if shadow_dir else data_root / SHADOW_SUBDIR
    results_dir = str(results_dir or data_root / "results")
    days, eng_all, agr_all = [], [], []
    for date, p in shadow_days(shadow_dir, as_of).items():
        row = {"date": date}
        try:
            doc = json.loads(Path(p).read_text(encoding="utf-8"))
            res, files = load_results(date, results_dir, {}, None)
            row["results_files"] = [os.path.basename(f) for f in files]
            ce, pe = grade_arm(doc.get("engine_arm") or [], res, date)
            ca, pa = grade_arm(doc.get("agreement_arm") or [], res, date)
            row.update(engine=ce, agreement=ca, selection_arm=doc.get("selection_arm"),
                       overlap=len({str(r.get("eventId")) for r in doc.get("engine_arm") or []}
                                   & {str(r.get("eventId")) for r in doc.get("agreement_arm") or []}))
            eng_all += pe
            agr_all += pa
        except Exception as e:                 # one bad file is recorded, never fatal
            row["error"] = f"{type(e).__name__}: {e}"
        days.append(row)
    settled_days = sum(1 for d in days if (d.get("engine") or {}).get("settled") or (d.get("agreement") or {}).get("settled"))
    eng, agr = _cum(eng_all), _cum(agr_all)
    ci = boot_diff(eng_all, agr_all, n_boot, seed)
    text = daily_line(settled_days, eng, agr, ci)
    diff = (agr["hit"] - eng["hit"]) if eng["hit"] is not None and agr["hit"] is not None else None
    summary = {"as_of": as_of, "days": len(days), "settled_days": settled_days,
               "engine": eng, "agreement": agr, "diff": diff, "ci90": list(ci) if ci else None,
               "arm": "engine", "text": text}
    if write:
        _atomic_json(out_dir / JSON_NAME, dict(summary, per_day=days))
        jl = out_dir / JSONL_NAME
        seen = set()
        if jl.exists():
            for ln in jl.read_text(encoding="utf-8").splitlines():
                try:
                    seen.add(json.loads(ln).get("as_of"))
                except ValueError:
                    continue
        if as_of not in seen:
            with open(jl, "a", encoding="utf-8") as f:
                f.write(json.dumps({k: v for k, v in summary.items() if k != "text"}, default=str) + "\n")
    summary["per_day"] = days
    return summary


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--data-root", default=str(ROOT / ".tmp"))
    ap.add_argument("--as-of", required=True)
    ap.add_argument("--results-dir")
    ap.add_argument("--out-dir", help="where the json / jsonl go (default <data-root>/learning)")
    ap.add_argument("--shadow-dir", help="default <data-root>/learning/agreement_shadow")
    ap.add_argument("--table", action="store_true", help="also print the per-day table")
    a = ap.parse_args(argv)
    s = run(a.data_root, a.as_of, a.results_dir, a.out_dir, a.shadow_dir)
    if a.table:
        for d in s["per_day"]:
            if d.get("error"):
                print(f"{d['date']}: ERROR {d['error']}")
                continue
            e, g = d["engine"], d["agreement"]
            print(f"{d['date']}: engine {e['won']}/{e['settled']} {_pct(e['hit'])} exp {e['expected']} of {e['legs']} | "
                  f"agreement {g['won']}/{g['settled']} {_pct(g['hit'])} exp {g['expected']} of {g['legs']} | "
                  f"overlap {d['overlap']} | results {','.join(d['results_files']) or 'none'}")
    print(s["text"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
