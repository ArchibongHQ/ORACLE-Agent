"""Is the team-total cross-check a real signal or a systematic offset?

The tt-implied total runs below the main-market lambda on almost every fixture.
That means the inversion itself is biased (the 0.5-line vig is not proportional,
and the NB k=15 shape differs from the shape the book used). A fixture is only a
genuine internal disagreement when its tt-gap is an outlier versus the slate's
own typical tt-gap.
"""
import io, json, os, sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

R = r"C:\Users\HP PC\Documents\ORACLE\oracle_goals_2026_09_22.json"
rows = json.load(io.open(R, encoding="utf-8"))

both = [r for r in rows if (r.get("tt_split") or {}).get("lam_total") and r["lam_mkt"]]
gap = np.array([r["tt_split"]["lam_total"] - r["lam_mkt"] for r in both])
mu, sd = gap.mean(), gap.std()
print(f"n={len(both)}  tt-total minus market-lambda: mean {mu:+.3f}  sd {sd:.3f}")
print("this offset is systematic (inversion bias), so flag only z <= -1.5 outliers\n")

print(f"{'fixture':40s} {'tt':>5} {'mkt':>5} {'gap':>6} {'z':>6}  verdict")
flagged = []
for r in both:
    g = r["tt_split"]["lam_total"] - r["lam_mkt"]
    z = (g - mu) / sd
    v = "OK"
    if z <= -1.5:
        v = "TT-LOW (market team totals unusually bearish)"
        flagged.append((r, g, z))
    elif z >= 1.5:
        v = "TT-HIGH (corroborates overs)"
    print(f"{r['fixture'][:38]:40s} {r['tt_split']['lam_total']:5.2f} {r['lam_mkt']:5.2f} {g:+5.2f} {z:+5.2f}  {v}"
          + ("   <-- " + r["move"] if r["move"] not in ("held",) else ""))

print(f"\ntrue internal disagreements (z <= -1.5): {len(flagged)}")
for r, g, z in flagged:
    print(f"   {r['fixture'][:40]:42s} z {z:+.2f}  lam {r['lam']:.2f} mkt {r['lam_mkt']:.2f} "
          f"O2.5 EV {r['ev_o25']} {r['move']}")
