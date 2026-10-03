"""Definitive recommendation pack with break-even robustness."""
import io, json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import oracle_goals_mustbet2 as m2

rows = m2.rows
tierA = [x for x in m2.out if not x[3]]


def kelly(p, o, frac=0.25, cap=0.02):
    b = o - 1.0
    return max(0.0, min(cap, ((p * b - (1 - p)) / b) * frac)) if b > 0 else 0.0


print("=== OVER 2.5 MUST-BETS: break-even test ===")
print(f"{'fixture':38s} {'odds':>5} {'break-even':>10} {'model':>6} {'history':>8} {'headroom':>9} {'EV':>7} {'stake':>6} {'q':>5}")
for ev, mk, r, mf, obs, n, hs, price in sorted(tierA, key=lambda x: -x[0]):
    be = 1.0 / price
    hist = obs["ge3"]
    print(f"{r['fixture'][:36]:38s} {price:5.2f} {be*100:9.1f}% {r['o25']:5.1f}% {hist*100:7.1f}% "
          f"{(r['o25']/100.0-be)*100:+8.1f}pp {ev*100:+6.1f}% {kelly(r['o25']/100.0, price)*100:5.2f}% {r['quality']:5.2f}")

print("\n=== ASIAN OVER 3.0: value with history support (thin predictor data) ===")
ao_take = []
for r in rows:
    if not r["price_ao3"] or r["ev_ao3"] is None or r["ev_ao3"] < 0.035:
        continue
    obs = r["observed"] or {}
    if not obs.get("n"):
        continue
    if obs["ge4"] < r["ao3_win"] / 100.0 - 0.06:
        continue
    ao_take.append(r)
print(f"{'fixture':38s} {'odds':>5} {'break-even':>10} {'modelW':>7} {'hist4+':>7} {'EV':>7} {'stake':>6} {'q':>5}")
for r in sorted(ao_take, key=lambda x: -x["ev_ao3"]):
    price = r["price_ao3"]
    be = (r["ao3_loss"] / 100.0) / (price - 1.0)   # break-even win prob for a push-adjusted bet
    obs = r["observed"]
    print(f"{r['fixture'][:36]:38s} {price:5.2f} {be*100:9.1f}% {r['ao3_win']:6.1f}% {100*obs['ge4']:6.1f}% "
          f"{r['ev_ao3']*100:+6.1f}% {kelly(r['ao3_win']/100.0, price)*100:5.2f}% {r['quality']:5.2f}")

print("\n=== OVER 1.5: best single candidate (gate-passers only) ===")
o15 = sorted([x for x in m2.out if x[1] == "O15"], key=lambda x: -x[0])
for ev, mk, r, mf, obs, n, hs, price in o15[:3]:
    be = 1.0 / price
    print(f"{r['fixture'][:38]:40s} @ {price:.2f}  break-even {be*100:.1f}%  model {r['o15']:.1f}%  "
          f"hist3+ {100*obs['ge3']:.1f}%  EV {ev*100:+.2f}%  {r['move']}  gates {mf}")

print("\n=== PORTFOLIO (sum of suggested stakes) ===")
tot = sum(kelly(r["o25"] / 100.0, p) for _, _, r, _, _, _, _, p in tierA)
tot += sum(kelly(r["ao3_win"] / 100.0, r["price_ao3"]) for r in ao_take)
print(f"6 x O2.5 + {len(ao_take)} x AO3.0 -> combined stake {tot*100:.2f}% of bank (quarter-Kelly, 2% cap per bet)")
print(f"blended expected return on turnover: {sum(ev for ev,*_ in tierA)/len(tierA)*100:+.1f}% (O2.5 sleeve)")
