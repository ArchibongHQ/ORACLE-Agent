"""Final stake sizing: three-outcome Kelly for Asian totals, quality-damped."""
import io, json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import oracle_goals_mustbet2 as m2
from oracle_goals_report import fx

rows = m2.rows
tierA = [x for x in m2.out if not x[3]]


def kelly3(w, pu, l, o, frac=0.25, cap=0.02, q=1.0):
    """Kelly for a whole-line Asian total: win, push (stake back), loss."""
    mu = w * (o - 1.0) - l
    ex2 = w * (o - 1.0) ** 2 + l
    var = max(1e-9, ex2 - mu * mu)
    f = mu / var
    damp = min(1.0, q / 0.70)
    return max(0.0, min(cap, frac * f * damp))


def kelly2(p, o, frac=0.25, cap=0.02, q=1.0):
    b = o - 1.0
    f = (p * b - (1 - p)) / b
    damp = min(1.0, q / 0.70)
    return max(0.0, min(cap, frac * f * damp))


print("=== MECHANISM CHECK: season table vs market ===")
for ev, mk, r, mf, obs, n, hs, price in sorted(tierA, key=lambda x: -x[0]):
    st = (fx[r["fixture"]]["stats"].get("standings") or {})
    line = []
    for side in ("home", "away"):
        d = st.get(side) or {}
        pl, gf, ga = d.get("played") or 0, d.get("gf") or 0, d.get("ga") or 0
        if pl:
            line.append(f"{'H' if side=='home' else 'A'} {gf+ga}/{pl}g = {(gf+ga)/pl:.2f} gpg")
        else:
            line.append(f"{'H' if side=='home' else 'A'} no table")
    print(f"  {r['fixture'][:36]:38s} market lam {r['lam_mkt']:.2f} | model {r['lam']:.2f} | "
          f"pooled {obs['mean']:.2f} gpg | {' ; '.join(line)}")

print("\n=== FINAL STAKES: Over 2.5 sleeve ===")
tot25 = 0.0
for ev, mk, r, mf, obs, n, hs, price in sorted(tierA, key=lambda x: -x[0]):
    k = kelly2(r["o25"] / 100.0, price, q=r["quality"])
    tot25 += k
    print(f"  {r['fixture'][:36]:38s} @ {price:.2f}  EV {ev*100:+5.1f}%  q {r['quality']:.2f}  stake {k*100:.2f}%")
print(f"  sleeve total: {tot25*100:.2f}% of bank")

print("\n=== FINAL STAKES: Asian Over 3.0 sleeve ===")
tot_ao = 0.0
for r in rows:
    if not r["price_ao3"] or r["ev_ao3"] is None or r["ev_ao3"] < 0.035:
        continue
    obs = r["observed"] or {}
    if not obs.get("n") or obs["ge4"] < r["ao3_win"] / 100.0 - 0.06:
        continue
    if abs(r["lam"] - 3.0) < 0.35:
        continue
    k = kelly3(r["ao3_win"] / 100.0, r["ao3_push"] / 100.0, r["ao3_loss"] / 100.0, r["price_ao3"], q=r["quality"])
    tot_ao += k
    print(f"  {r['fixture'][:36]:38s} @ {r['price_ao3']:.2f}  EV {r['ev_ao3']*100:+5.1f}%  W/P/L "
          f"{r['ao3_win']:.0f}/{r['ao3_push']:.0f}/{r['ao3_loss']:.0f}  hist4+ {100*obs['ge4']:.0f}%  "
          f"q {r['quality']:.2f}  stake {k*100:.2f}%")
print(f"  sleeve total: {tot_ao*100:.2f}% of bank")
print(f"\n  COMBINED EXPOSURE: {(tot25+tot_ao)*100:.2f}% of bank")
