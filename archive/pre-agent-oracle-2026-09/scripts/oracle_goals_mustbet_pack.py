"""Final must-bet pack: stakes, market coverage, and raw-evidence spot check."""
import io, json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import oracle_goals_mustbet2 as m2
from oracle_goals_report import fx
from oracle_goals_report2 import rationale

rows = m2.rows
tierA = [x for x in m2.out if not x[3]]


def kelly(p, o, frac=0.25, cap=0.02):
    b = o - 1.0
    if b <= 0:
        return 0.0
    f = (p * b - (1 - p)) / b
    return max(0.0, min(cap, f * frac))


print("=== TIER A: FULL MUST-BET PACK (quarter-Kelly, capped at 2% of bank) ===")
for ev, mk, r, mf, obs, n, hs, price in sorted(tierA, key=lambda x: -x[0]):
    p = r["o25"] / 100.0 if mk == "O25" else (r["o15"] / 100.0 if mk == "O15" else r["ao3_win"] / 100.0)
    k = kelly(p, price)
    print(f"\n{r['fixture']}  |  {r['competition']}  |  KO {r['kickoff']}")
    print(f"   BET      : Over 2.5 Goals @ {price:.2f}   EV {ev*100:+.1f}%   stake {k*100:.2f}% of bank")
    print(f"   MODEL    : lambda {r['lam']:.2f} (market {r['lam_mkt']:.2f}, team-data {r['lam_model']:.2f})")
    print(f"   PROB     : P(O1.5) {r['o15']:.0f}%  P(O2.5) {r['o25']:.0f}%  AO3.0 win/push/loss "
          f"{r['ao3_win']:.1f}/{r['ao3_push']:.1f}/{r['ao3_loss']:.1f}")
    print(f"   HISTORY  : 3+ goals in {obs['hits3']}/{n} pooled matches ({100*obs['ge3']:.0f}%), "
          f"4+ in {obs['hits4']}/{n} ({100*obs['ge4']:.0f}%), mean {obs['mean']:.2f} goals")
    print(f"   DATA     : quality {r['quality']:.2f}, blend weight {r['w_model']:.2f}, tag {r['move']}")
    print(f"   RATIONALE: {rationale(r)}")

print("\n\n=== OVER 1.5 - best available among gate-passers ===")
best15 = sorted([x for x in m2.out if x[1] == "O15"], key=lambda x: -x[0])[:4]
for ev, mk, r, mf, obs, n, hs, price in best15:
    print(f"  {ev*100:+5.2f}%  {r['fixture'][:40]:42s} O1.5 @ {price:.2f}  P={r['o15']:.0f}%  "
          f"lam {r['lam']:.2f}  {r['move']}  gates {mf}")

print("\n=== ASIAN OVER 3.0 - full picture on the 44 priced fixtures ===")
ao = [r for r in rows if r["price_ao3"]]
print(f"priced: {len(ao)}  |  positive EV: {sum(1 for r in ao if r['ev_ao3'] > 0)}  |  "
      f"EV >= 3.5%: {sum(1 for r in ao if r['ev_ao3'] >= 0.035)}")
for r in sorted(ao, key=lambda x: -x["ev_ao3"])[:8]:
    obs = r["observed"] or {}
    print(f"  EV {r['ev_ao3']*100:+5.1f}%  {r['fixture'][:38]:40s} @ {r['price_ao3']:.2f}  "
          f"lam {r['lam']:.2f} (mkt {r['lam_mkt']:.2f})  q{r['quality']:.2f}  W/P/L "
          f"{r['ao3_win']:.0f}/{r['ao3_push']:.0f}/{r['ao3_loss']:.0f}  hist4+ {100*obs.get('ge4',0):.0f}%  {r['move']}")

print("\n\n=== RAW EVIDENCE CHECK: top pick ===")
top = sorted(tierA, key=lambda x: -x[0])[0][2]
f = fx[top["fixture"]]
st = f["stats"]
print(f"{top['fixture']} | {top['competition']} | KO {top['kickoff']} | status {top['status']}")
print("form        :", st.get("form"))
print("recentGoals :", st.get("recentGoals"))
print("overunder   :", st.get("overunder"))
print("scoringConc :", st.get("scoringConceding"))
print("shots       :", st.get("possessionValue"))
print("standings   :", st.get("standings"))
print("rest        :", st.get("congestion"))
print("h2h         :", [(m.get("home_goals"), m.get("away_goals")) for m in ((st.get("h2h") or {}).get("matches") or [])])
print("observed    :", top["observed"])
print("adjustments :", top["adj"])
print("sample mark :", (f.get("stats_rows") or {}).get("sample"))
print("ladder      :", [(p[0], p[1], p[2]) for p in sorted(top["ladder"], key=lambda x: x[0])] if "ladder" in top else "n/a")
