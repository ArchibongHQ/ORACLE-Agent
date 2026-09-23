"""Post-mortem for the ORACLE goals scan (directive P-8).

Canonical vendored copy for the ORACLE Agent repo — keep in sync with the
per-slate runtime copy in Documents/ORACLE/scripts/oracle_goals_postmortem.py.

Reads the results file for the slate date, scores every modelled fixture, and
feeds threshold recalibration back into the next matchday's floors.

Usage:
    python oracle_goals_postmortem.py [results.json] [rows.json] [out.md] [floors.json]

Results schema (one entry per played fixture):
    [{"fixture": "Home Team v Away Team", "home_goals": 2, "away_goals": 1}]
    ("score": "2-1" is also accepted; unmatched fixtures are skipped with a note)

When no results file exists the script prints the schema and exits 0, so the
pipeline step is safe before results are available. The floors it writes
(oracle_floor_updates_*.json) are consumed by oracle_goals_thresholds.py on
the next run, closing the directive's calibration loop.
"""
import io, json, os, re, sys

import numpy as np

# Slate artifacts live outside this repo. Point ORACLE_GOALS_DIR at the slate
# folder to use its path defaults; all four paths are overridable via argv.
SLATE_DIR = os.environ.get("ORACLE_GOALS_DIR", "")
RESULTS = os.path.join(SLATE_DIR, "oracle_results_2026_09_22.json") if SLATE_DIR else ""
OUT = os.path.join(SLATE_DIR, "oracle_goals_2026_09_22.json") if SLATE_DIR else ""
OUT_MD = os.path.join(SLATE_DIR, "oracle_postmortem_2026_09_22.md") if SLATE_DIR else ""
FLOORS_OUT = os.path.join(SLATE_DIR, "oracle_floor_updates_2026_09_22.json") if SLATE_DIR else ""
THRESH = os.path.join(SLATE_DIR, "oracle_thresholds_2026_09_22.json") if SLATE_DIR else ""
WIN_MIN = 8  # winners needed before a floor is recalibrated


def _num(x):
    try:
        v = float(x)
        return v if np.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def _score(entry):
    hg, ag = _num(entry.get("home_goals")), _num(entry.get("away_goals"))
    if hg is None or ag is None:
        m = re.match(r"(\d+)\s*[-:]\s*(\d+)", str(entry.get("score") or ""))
        if m:
            hg, ag = float(m.group(1)), float(m.group(2))
    return hg, ag


def main():
    argv = sys.argv[1:]
    results_path = argv[0] if len(argv) > 0 else RESULTS
    rows_path = argv[1] if len(argv) > 1 else OUT
    out_md = argv[2] if len(argv) > 2 else OUT_MD
    floors_out = argv[3] if len(argv) > 3 else FLOORS_OUT

    try:
        results = json.load(io.open(results_path, encoding="utf-8"))
    except FileNotFoundError:
        print(f"no results file at {results_path} - post-mortem skipped")
        print('schema: [{"fixture": "Home v Away", "home_goals": 2, "away_goals": 1}] '
              '(or "score": "2-1")')
        return

    rows = json.load(io.open(rows_path, encoding="utf-8"))
    by_fx = {r["fixture"]: r for r in rows}
    try:
        thr = json.load(io.open(THRESH, encoding="utf-8")) if THRESH else {}
        old_floors = thr.get("global") or {}
    except (OSError, ValueError):
        old_floors = {"o15": 80.0, "o25": 75.0, "ao3_win": 60.0}

    matched, unmatched = [], []
    for entry in results:
        r = by_fx.get((entry.get("fixture") or "").strip())
        hg, ag = _score(entry)
        if r is None or hg is None or ag is None:
            unmatched.append(entry.get("fixture"))
            continue
        total = int(hg + ag)
        matched.append({
            "r": r, "hg": int(hg), "ag": int(ag), "total": total,
            "o15": total >= 2, "o25": total >= 3,
            "ao3": "WIN" if total >= 4 else ("PUSH" if total == 3 else "LOSS"),
            "error": round(r["lam"] - total, 2),
        })

    L = []
    w = L.append
    date = os.path.basename(results_path).replace("oracle_results_", "").replace(".json", "")
    w(f"# ORACLE Goals Post-Mortem - {date}")
    w("")
    w(f"Results matched: **{len(matched)}/{len(rows)}** modelled fixtures"
      + (f"; unmatched: {len(unmatched)}" if unmatched else "") + ".")
    w("")
    w("| # | Fixture | Score | Total | O1.5? | O2.5? | AO3.0 W/P/L? | Error | Tag |")
    w("|---|---|---|---|---|---|---|---|---|")
    for i, m in enumerate(matched, 1):
        r = m["r"]
        rec = "+".join(nm for nm, k in (("O1.5", "o15"), ("O2.5", "o25"), ("AO3", "ao3"))
                       if (r.get("rec") or {}).get(k)) or "-"
        w(f"| {i} | {r['fixture']} | {m['hg']}-{m['ag']} | {m['total']} | "
          f"{'HIT' if m['o15'] else 'MISS'} | {'HIT' if m['o25'] else 'MISS'} | {m['ao3']} | "
          f"{m['error']:+.2f} | {r['move']} - rec {rec} |")
    w("")

    n = len(matched)
    if n == 0:
        w("No matched results - nothing to calibrate.")
        io.open(out_md, "w", encoding="utf-8").write("\n".join(L))
        print("wrote", out_md, "(0 matched)")
        return

    def rate(sel, pred):
        sub = [m for m in matched if sel(m)]
        if not sub:
            return None, 0
        return sum(1 for m in sub if pred(m)) / len(sub), len(sub)

    h15, _ = rate(lambda m: True, lambda m: m["o15"])
    h25, _ = rate(lambda m: True, lambda m: m["o25"])
    hw, _ = rate(lambda m: True, lambda m: m["ao3"] == "WIN")
    hp, _ = rate(lambda m: True, lambda m: m["ao3"] == "PUSH")
    hwp, _ = rate(lambda m: True, lambda m: m["ao3"] in ("WIN", "PUSH"))
    r15, n15 = rate(lambda m: (m["r"].get("rec") or {}).get("o15"), lambda m: m["o15"])
    r25, n25 = rate(lambda m: (m["r"].get("rec") or {}).get("o25"), lambda m: m["o25"])
    rw, nw = rate(lambda m: (m["r"].get("rec") or {}).get("ao3"), lambda m: m["ao3"] in ("WIN", "PUSH"))
    rp, _ = rate(lambda m: (m["r"].get("rec") or {}).get("ao3"), lambda m: m["ao3"] == "PUSH")

    def fmt(x, k):
        return f"{100*x:.0f}% (n={k})" if x is not None else "no recs"

    w("## Hit rates")
    w("")
    w(f"- Market landed: O1.5 {100*h15:.0f}% - O2.5 {100*h25:.0f}% - "
      f"AO3.0 win {100*hw:.0f}% / win+push {100*hwp:.0f}%")
    w(f"- AO3.0 push rate: {100*hp:.0f}% of matches ({sum(1 for m in matched if m['ao3']=='PUSH')}/{n})")
    w(f"- Recommended-market hit rate: O1.5 {fmt(r15, n15)} - O2.5 {fmt(r25, n25)} - "
      f"AO3.0 win+push {fmt(rw, nw)}"
      + (f" - rec push rate {100*rp:.0f}%" if rp is not None else ""))
    w("")

    def bucket(pick):
        sub = [m for m in matched if pick(m)]
        if not sub:
            return None, 0
        return sum(1 for m in sub if m["o25"]) / len(sub), len(sub)

    g2, ng2 = bucket(lambda m: len(m["r"].get("flags_green") or []) >= 2)
    r2, nr2 = bucket(lambda m: len(m["r"].get("flags_red") or []) >= 2)
    mid, nmid = bucket(lambda m: len(m["r"].get("flags_green") or []) < 2
                       and len(m["r"].get("flags_red") or []) < 2)
    w("## Signals")
    w("")
    w(f"- Green-flag-heavy (>=2 green): O2.5 hit {fmt(g2, ng2)}")
    w(f"- Red-flag-heavy (>=2 red): O2.5 hit {fmt(r2, nr2)}")
    w(f"- Mixed/neutral: O2.5 hit {fmt(mid, nmid)}")
    cl = [m for m in matched if m["r"].get("clamp")]
    hgap = [m for m in matched if m["r"].get("hist_gap")]
    if cl:
        w(f"- Clamped rows (n={len(cl)}): mean error {np.mean([m['error'] for m in cl]):+.2f} goals")
    if hgap:
        w(f"- History-gap rows (n={len(hgap)}): mean error {np.mean([m['error'] for m in hgap]):+.2f} goals")
    w("")
    w("## Blindspots (largest lambda errors)")
    w("")
    for m in sorted(matched, key=lambda x: -abs(x["error"]))[:3]:
        r = m["r"]
        extra = ""
        if r.get("clamp"):
            extra += f" - clamped {r['clamp']}"
        if r.get("hist_gap"):
            extra += f" - hist gap {r['hist_gap']}"
        if (r.get("var_mult") or 1.0) > 1.0:
            extra += " - variance band"
        w(f"- {r['fixture']}: lam {r['lam']:.2f} vs actual {m['total']} ({m['error']:+.2f}){extra}")
    w("")
    w("## Variance adjustment review")
    w("")
    base = h25 if h25 is not None else 0.0
    var_found = False
    for label, pick in (("Women's", lambda r: (r.get("ctype") or {}).get("women")),
                        ("U19/youth", lambda r: (r.get("ctype") or {}).get("youth"))):
        sub = [m for m in matched if pick(m["r"])]
        if sub:
            var_found = True
            hr = sum(1 for m in sub if m["o25"]) / len(sub)
            verdict = "over-performed" if hr > base else ("under-performed" if hr < base else "in line")
            w(f"- {label}: n={len(sub)}, O2.5 hit {100*hr:.0f}% vs slate {100*base:.0f}% - {verdict}")
    if not var_found:
        w("- No women's or youth fixtures in the results sample.")
    w("")

    w("## Threshold recalibration")
    w("")
    floors = {}
    targets = {"o15": (lambda m: m["o15"], "O1.5"),
               "o25": (lambda m: m["o25"], "O2.5"),
               "ao3_win": (lambda m: m["ao3"] == "WIN", "AO3.0 win")}
    for mk, (pred, label) in targets.items():
        old = old_floors.get(mk)
        if old is None:
            continue
        winners = [m["r"][mk] for m in matched if pred(m)]
        if len(winners) >= WIN_MIN:
            new = round(0.5 * old + 0.5 * float(np.percentile(winners, 50)), 1)
            floors[mk] = new
            w(f"- {label}: floor {old}% -> {new}% (50th percentile of {len(winners)} winners, 50/50 blend)")
        else:
            floors[mk] = old
            w(f"- {label}: floor held at {old}% (only {len(winners)} winners < {WIN_MIN} - insufficient)")
    io.open(floors_out, "w", encoding="utf-8").write(json.dumps(floors, indent=1))
    print("wrote", floors_out)
    w("")

    w("## Adjustments for the next matchday")
    w("")
    if r25 is not None and n25 >= 5:
        if r25 < 0.60:
            w("- Over 2.5 recommendations under-performed: raise the O2.5 floor by 2pp next run.")
        elif r25 >= 0.75:
            w("- Over 2.5 recommendations performed: floors hold.")
    if rp is not None and rp > 0.30:
        w(f"- AO3.0 rec push rate {100*rp:.0f}% is high: widen the push-zone band beyond |lambda-3.0|<0.35.")
    if hw is not None and hw < 0.40:
        w("- AO3.0 win rate is low: keep the AO3 floor at the directive default until the sample grows.")
    if unmatched:
        w(f"- {len(unmatched)} results could not be matched to modelled fixtures - check team naming.")
    w("- Floors feed oracle_floor_updates_*.json, blended in by the thresholds module on the next run.")
    io.open(out_md, "w", encoding="utf-8").write("\n".join(L))
    print("wrote", out_md, f"({n} matched)")


if __name__ == "__main__":
    main()

