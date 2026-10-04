"""Diagnostics for tag thresholds and the qualifying sets."""
import io, json

import numpy as np

P = r"C:\Users\HP PC\Documents\ORACLE\oracle_goals_2026_09_22.json"
rows = json.load(io.open(P, encoding="utf-8"))

d25 = np.array([r["o25"] - r["mk_o25"] for r in rows])
dwin = np.array([r["ao3_win"] - r["mk_win"] for r in rows])
d15 = np.array([r["o15"] - r["mk_o15"] for r in rows])
for nm, a in (("d15", d15), ("d25", d25), ("dwin", dwin)):
    print(f"{nm}: mean {a.mean():+.2f}  median {np.median(a):+.2f}  sd {a.std():.2f}  "
          f"p05 {np.percentile(a,5):+.1f}  p95 {np.percentile(a,95):+.1f}")

print("\ntriple-qualified (O1.5>=75 & O2.5>=75 & AO3 W+P>=75):",
      sum(1 for r in rows if r["o15"] >= 75 and r["o25"] >= 75 and r["ao3_win"] + r["ao3_push"] >= 75))
print("O2.5>=75:", sum(1 for r in rows if r["o25"] >= 75))
print("AO3 W>=50:", sum(1 for r in rows if r["ao3_win"] >= 50))
print("AO3 W+P>=80:", sum(1 for r in rows if r["ao3_win"] + r["ao3_push"] >= 80))
print("O1.5>=75:", sum(1 for r in rows if r["o15"] >= 75))

# EV availability
print("\nfixtures with an AO3.0 (whole line 3) price:", sum(1 for r in rows if r["price_ao3"]))
print("fixtures with O1.5 price:", sum(1 for r in rows if r["price_o15"]),
      " O2.5 price:", sum(1 for r in rows if r["price_o25"]))
pos = [r for r in rows if (r["ev_o25"] or -1) > 0]
print("positive EV on O2.5:", len(pos))
posa = [r for r in rows if (r["ev_ao3"] or -1) > 0]
print("positive EV on AO3.0:", len(posa), "of", sum(1 for r in rows if r["price_ao3"]))

print("\n--- strict triple list ---")
for r in sorted([r for r in rows if r["o15"] >= 75 and r["o25"] >= 75 and r["ao3_win"] + r["ao3_push"] >= 75],
                key=lambda x: -x["lam"]):
    obs = r["observed"] or {}
    print(f"{r['fixture'][:42]:44s} | {r['competition'][:26]:28s} | lam {r['lam']:.2f} "
          f"(mkt {r['lam_mkt']:.2f}) | O15 {r['o15']:5.1f} | O25 {r['o25']:5.1f} | "
          f"W/P/L {r['ao3_win']:4.1f}/{r['ao3_push']:4.1f}/{r['ao3_loss']:4.1f} | "
          f"obs {obs.get('hits3')}/{obs.get('n')},{obs.get('hits4')}/{obs.get('n')} | "
          f"ev25 {r['ev_o25']} evao3 {r['ev_ao3']} | {r['move']}")
