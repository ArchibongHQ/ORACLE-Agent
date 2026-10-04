"""Cross-check: the newly used market blocks against the model."""
import io, json, os, sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

R = r"C:\Users\HP PC\Documents\ORACLE\oracle_goals_2026_09_22.json"
rows = json.load(io.open(R, encoding="utf-8"))

# --- 1. team-total split vs the model's lambda split -----------------------
both = [r for r in rows if r["tt_split"]["lam_total"] and r["lam_mkt"]]
print(f"team-total split available on {len(both)} fixtures")
dt = np.array([r["tt_split"]["lam_total"] - r["lam_mkt"] for r in both])
sh = np.array([r["tt_split"]["lam_h"] / r["tt_split"]["lam_total"] - r["lam"] / max(r["lam"], 1e-9) * 0 for r in both])
sh2 = np.array([r["tt_split"]["lam_h"] / r["tt_split"]["lam_total"] for r in both])
shM = np.array([(r["lam_h"] / r["lam"]) if r["lam"] else 0.5 for r in both])
print(f"lambda total: mean gap {dt.mean():+.3f}  sd {dt.std():.3f}  max {np.abs(dt).max():.2f}")
print(f"home share  : mean model {shM.mean():.3f} vs mean team-total {sh2.mean():.3f}  "
      f"mean |diff| {np.abs(shM-sh2).mean():.3f}")
big = [(r, a, b) for r, a, b in zip(both, sh2, shM) if abs(a - b) > 0.10]
print(f"fixtures where team-total share disagrees with the model by more than 10pp: {len(big)}")
for r, a, b in big[:10]:
    print(f"   {r['fixture'][:38]:40s} tt-share {a:.3f} model-share {b:.3f} lam {r['lam']:.2f}/{r['lam_mkt']:.2f}")

# --- 2. model BTTS vs market BTTS ------------------------------------------
bb = [r for r in rows if r["btts_mkt"] is not None and r["btts_model"] is not None]
if bb:
    dm = np.array([r["btts_model"] - r["btts_mkt"] for r in bb])
    print(f"\nBTTS cross-check on {len(bb)} fixtures: mean model-market gap {dm.mean():+.3f}  "
          f"sd {dm.std():.3f}  max {np.abs(dm).max():.2f}")
    worst = sorted(bb, key=lambda r: -abs(r["btts_model"] - r["btts_mkt"]))[:8]
    for r in worst:
        print(f"   {r['fixture'][:38]:40s} mkt {r['btts_mkt']:.3f} model {r['btts_model']:.3f}")

# --- 3. commentary signals --------------------------------------------------
nc = sum(1 for r in rows if r["commentary"])
print(f"\ncommentary intel present on {nc} fixtures")
for r in rows:
    if r["commentary"] and r["lam_mkt"] and r["lam_mkt"] > 3.4:
        print(f"   {r['fixture'][:36]:38s} lam {r['lam']:.2f} | {r['commentary'][:2]}")

# --- 4. corners -------------------------------------------------------------
cc = [r for r in rows if r["corners_exp"]]
print(f"\ncorner expectation present on {len(cc)} fixtures, median {np.median([r['corners_exp'] for r in cc]):.1f}")
hi = sorted(cc, key=lambda r: -r["corners_exp"])[:6]
for r in hi:
    print(f"   {r['fixture'][:38]:40s} corners {r['corners_exp']:.1f} lam {r['lam']:.2f} O25 {r['o25']:.0f}%")
