"""Validation and report generation for the ORACLE goals engine."""
import io, json, sys
from collections import Counter

import numpy as np

P = r"C:\Users\HP PC\Documents\ORACLE\oracle_goals_2026_09_22.json"
rows = json.load(io.open(P, encoding="utf-8"))

print("n =", len(rows))
lm = np.array([r["lam"] for r in rows])
lmk = np.array([r["lam_mkt"] for r in rows])
mod = np.array([r["lam_model"] for r in rows])
w = np.array([r["w_model"] for r in rows])
d = lm - lmk
print(f"lambda final : mean {lm.mean():.2f}  median {np.median(lm):.2f}  min {lm.min():.2f}  max {lm.max():.2f}")
print(f"lambda market: mean {lmk.mean():.2f}  median {np.median(lmk):.2f}")
print(f"lambda model : mean {mod.mean():.2f}  median {np.median(mod):.2f}")
print(f"delta(final-mkt): mean {d.mean():+.2f}  sd {d.std():.2f}  min {d.min():+.2f}  max {d.max():+.2f}")
print(f"corr(model, market) lambda: {np.corrcoef(mod, lmk)[0,1]:.3f}")
print(f"blend weight w: mean {w.mean():.2f}  min {w.min():.2f}  max {w.max():.2f}")
print("MOVE distribution:", Counter(r["move"].split(" / ")[0] for r in rows))
print("quality q:", Counter(r["quality"] for r in rows))

# probability coherence checks
bad = [r for r in rows if abs(r["ao3_win"] + r["ao3_push"] + r["ao3_loss"] - 100) > 0.35]
print("W+P+L sum failures:", len(bad))
mono = [r for r in rows if not (r["o15"] >= r["o25"] >= r["ao3_win"])]
print("monotonicity failures (O1.5>=O2.5>=AO3win):", len(mono))
print("min O1.5:", min(r["o15"] for r in rows), " max O1.5:", max(r["o15"] for r in rows))

# calibration: model O2.5 vs empirical pooled >=3 rate
pairs = [(r["o25"] / 100.0, r["observed"]["ge3"], r["observed"]["n"]) for r in rows if r["observed"]]
if pairs:
    mp = np.array([p[0] for p in pairs]); ob = np.array([p[1] for p in pairs]); nn = np.array([p[2] for p in pairs])
    print(f"\nmodel O2.5 mean {mp.mean():.3f} vs pooled empirical ge3 mean {ob.mean():.3f}  (n={len(pairs)})")
    print(f"model AO3 win mean {np.mean([r['ao3_win']/100 for r in rows if r['observed']]):.3f} "
          f"vs empirical ge4 {np.mean([r['observed']['ge4'] for r in rows if r['observed']]):.3f}")
    hi = mp >= 0.75
    if hi.sum():
        print(f"high-confidence bucket (model O2.5>=75%): n={hi.sum()} empirical ge3 mean={ob[hi].mean():.3f}")

print("\n-- biggest model-over-market gaps --")
for r in sorted(rows, key=lambda x: -(x["lam"] - x["lam_mkt"]))[:10]:
    print(f"{r['lam']-r['lam_mkt']:+.2f} {r['fixture'][:44]:46s} {r['competition'][:22]:24s} "
          f"lam {r['lam']:.2f}/{r['lam_mkt']:.2f} O25 {r['o25']:.1f}/{r['mk_o25']:.1f} {r['move']}")
print("\n-- biggest model-under-market gaps --")
for r in sorted(rows, key=lambda x: (x["lam"] - x["lam_mkt"]))[:10]:
    print(f"{r['lam']-r['lam_mkt']:+.2f} {r['fixture'][:44]:46s} {r['competition'][:22]:24s} "
          f"lam {r['lam']:.2f}/{r['lam_mkt']:.2f} O25 {r['o25']:.1f}/{r['mk_o25']:.1f} {r['move']}")

# ---- dynamic thresholds / recommendation invariants -------------------------
thr_path = P.replace("oracle_goals_", "oracle_thresholds_")
try:
    thr = json.load(io.open(thr_path, encoding="utf-8"))
except FileNotFoundError:
    print("\nthresholds file missing - run the driver first")
    thr = None
if thr:
    g = thr["global"]
    no_rec = [r for r in rows if not r.get("rec")]
    print(f"\nrec coverage: {len(rows) - len(no_rec)}/{len(rows)} "
          f"(floors O1.5 {g['o15']} O2.5 {g['o25']} AO3win {g['ao3_win']})")
    bad_rec = []
    for r in rows:
        rec = r.get("rec") or {}
        e = rec.get("edges") or {}
        fl = rec.get("floors") or {}
        for key, pk, evk in (("o15", "o15", "ev_o15"), ("o25", "o25", "ev_o25"),
                             ("ao3", "ao3_win", "ev_ao3")):
            expect = (e.get(pk, -99) > thr["edge_pp"] and r[pk] >= fl.get(pk, 1e9)
                      and r[evk] is not None and r[evk] > 0)
            if bool(rec.get(key)) != expect:
                bad_rec.append((r["fixture"], key))
    print("rec gate inconsistencies:", len(bad_rec))
    for fx_, k in bad_rec[:5]:
        print("  MISMATCH:", fx_, k)
    no_flags = [r for r in rows if "flags_green" not in r or "flags_red" not in r]
    print("rows missing flag inventory:", len(no_flags))
