"""Show why each high-EV candidate failed the must-bet gates."""
import io, json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import oracle_goals_mustbet as mb

rows = mb.rows
scored = []
for r in rows:
    obs = r["observed"] or {}
    best = max(r["ev_o25"] or -9, r["ev_ao3"] or -9, r["ev_o15"] or -9)
    if best < 0.0:
        continue
    scored.append((best, r, mb.gates(r)))

scored.sort(key=lambda x: -x[0])
print(f"fixtures with any positive EV: {len(scored)}\n")
print(f"{'EV':>7}  {'fixture':44s} {'league':26s} {'lam m/k':11s} {'tag':16s} gates-failed")
for ev, r, f in scored[:28]:
    obs = r["observed"] or {}
    print(f"{ev*100:+6.1f}%  {r['fixture'][:42]:44s} {r['competition'][:24]:26s} "
          f"{r['lam']:.2f}/{r['lam_mkt']:.2f}  {r['move'][:15]:16s} {','.join(f) if f else 'PASS'}")

print("\n--- detail on the 8 highest-EV fixtures ---")
for ev, r, f in scored[:8]:
    obs = r["observed"] or {}
    print(f"\n{r['fixture']} | {r['competition']} | {r['move']}")
    print(f"   best EV {ev*100:+.1f}% | O1.5 {r['ev_o15']} O2.5 {r['ev_o25']} AO3 {r['ev_ao3']} | "
          f"prices {r['price_o15']}/{r['price_o25']}/{r['price_ao3']}")
    print(f"   lam {r['lam']:.2f} (mkt {r['lam_mkt']:.2f}, team-data {r['lam_model']:.2f}) clamp={r['clamp']} "
          f"hist_gap={r['hist_gap']} quality={r['quality']} w={r['w_model']}")
    print(f"   model O2.5 {r['o25']:.0f}% vs empirical {100*obs.get('ge3',0):.0f}% (n={obs.get('n')}) | "
          f"model AO3win {r['ao3_win']:.0f}% vs empirical {100*obs.get('ge4',0):.0f}%")
    print(f"   gates failed: {f if f else 'NONE'}")
    print(f"   adj {r['adj']} ctype {r['ctype']}")
