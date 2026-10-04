import json, csv, re, sys, statistics as st
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
fx = json.load(open(r"C:\Users\HP PC\Documents\ORACLE\fixtures_raw.json", encoding="utf-8"))
rows = list(csv.DictReader(open(r"C:\Users\HP PC\Documents\ORACLE\model_outputs.csv", encoding="utf-8")))

print("=== SLATE COMPOSITION ===")
from collections import Counter
print("status:", Counter(r["status"] for r in fx))
lg = Counter((r["league"] or "?") for r in fx)
print("distinct leagues:", len(lg))
print("top leagues:", lg.most_common(8))
women = sum(1 for r in fx if "Women" in (r["league"] or "") or re.search(r'\bW v |WFC v ', r["name"]))
youth = sum(1 for r in fx if re.search(r'U1[4-9]|U20|U21|youth', r["league"] or "", re.I))
print("women:", women, "youth:", youth)

print("\n=== DATA GAPS ===")
for f in ["ou15","ou25","ou35","btts","onetwo","corners"]:
    miss = sum(1 for r in fx if not r[f] or r[f].strip() in ("—",""))
    print(f, "missing:", miss, "/", len(fx))
xg_null = sum(1 for r in fx if '"xg":{"home":null' in json.dumps(r.get("rmd","")) or True)
# xg from raw block check
import re as R
xg_have = 0
for r in fx:
    eng = r.get("engine","")
    if "xG for/against: H —" in eng or "xG for/against: H —/—" in eng: continue
    if "xG" in eng and "—/—" not in eng: xg_have += 1
print("engine rows WITH xG values:", xg_have, "of", len(fx))
standings = sum(1 for r in fx if "Standings P/Pts: H —" not in (r.get("engine","") or ""))
print("engine rows WITH standings:", standings)

print("\n=== BOOK MARGIN (O/U pairs, devig overhead) ===")
def pair(s):
    m = R.match(r'O ([\d.]+) / U ([\d.]+)', s or "")
    return (float(m.group(1)), float(m.group(2))) if m else None
for mk in ["ou15","ou25","ou35"]:
    margins = []
    for r in fx:
        p = pair(r[mk])
        if p:
            margins.append(100*(1/p[0]+1/p[1]) - 100)
    if margins:
        print(f"{mk}: n={len(margins)} median margin {st.median(margins):.1f}% min {min(margins):.1f} max {max(margins):.1f}")
        arbs = [x for x in margins if x < 0]
        print(f"   negative-margin (arb-like) pairs: {len(arbs)}")

print("\n=== MODEL vs MARKET DIVERGENCE ===")
div = [abs(float(r["lam_data"]) - float(r["lam_mkt"])) for r in rows if r["lam_mkt"] not in ("", "None")]
print("n with both:", len(div), "| median |Δλ|:", round(st.median(div),2), "| p90:", round(sorted(div)[int(.9*len(div))],2))
big = [(r["name"], r["lam_data"], r["lam_mkt"]) for r in rows if r["lam_mkt"] not in ("","None") and abs(float(r["lam_data"])-float(r["lam_mkt"])) > 1.2]
print("divergence > 1.2 λ:", len(big))
for b in big[:8]: print("  ", b)

print("\n=== EV DISTRIBUTION (O2.5 priced) ===")
evs = [(r["name"], float(r["ev25"]), float(r["p25"])) for r in rows if r["ev25"] not in ("","None")]
evs.sort(key=lambda x: -x[1])
print("positive EV O2.5:", sum(1 for e in evs if e[1] > 0), "of", len(evs))
for e in evs[:8]: print(f"   {e[0][:40]:40} EV {e[1]:+.3f} P {e[2]}")
print("worst 3:")
for e in evs[-3:]: print(f"   {e[0][:40]:40} EV {e[1]:+.3f} P {e[2]}")

print("\n=== EMPIRICAL OVER RATES vs MARKET LAMB (value pockets) ===")
pock = []
for r in rows:
    if r["obs"] in ("","None") or r["lam_mkt"] in ("","None"): continue
    c2, n, c3 = eval(r["obs"])
    if n >= 8:
        pock.append((r["name"], c2/n, float(r["lam_mkt"]), float(r["lam"])))
pock.sort(key=lambda x: -(x[1] - 0.5))
for p in pock[:6]: print(f"   {p[0][:40]:40} obs2+ {p[1]:.0%} mktλ {p[2]} modλ {p[3]}")
pock.sort(key=lambda x: (x[1]))
for p in pock[:4]: print(f"   UNDER side: {p[0][:36]:36} obs2+ {p[1]:.0%} mktλ {p[2]} modλ {p[3]}")
