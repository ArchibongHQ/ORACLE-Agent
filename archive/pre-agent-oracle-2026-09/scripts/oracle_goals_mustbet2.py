"""Must-bet classification, tier A (all gates) and tier B (one named caveat).

A 'clamped' model is only a warning when history does NOT support it. When the
pooled match sample is at least as hot as the model, the clamp is a safety cap,
not a red flag.
"""
import io, json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import oracle_goals_mustbet as mb

rows = mb.rows
MIN_EV = 0.035
PUSH_BAND = 0.35


def analyse(r):
    obs = r["observed"] or {}
    n = obs.get("n") or 0
    hist_supports = n > 0 and obs["ge3"] >= r["o25"] / 100.0
    fails = []
    if r["quality"] < 0.50:
        fails.append("thin-data")
    if r["hist_gap"] is not None:
        fails.append("history-gap")
    if r["clamp"] and not hist_supports:
        fails.append("clamp-unsupported")
    if n == 0:
        fails.append("no-sample")
    if not (r["move"].startswith("=core") or r["move"].startswith("steam")):
        fails.append("weak-tag")
    return fails, obs, n, hist_supports


out = []
for r in rows:
    fails, obs, n, hs = analyse(r)
    for mk, ev, price in (("AO3", r["ev_ao3"], r["price_ao3"]),
                          ("O25", r["ev_o25"], r["price_o25"]),
                          ("O15", r["ev_o15"], r["price_o15"])):
        if ev is None or ev < MIN_EV or not price:
            continue
        mf = list(fails)
        if mk == "AO3" and abs(r["lam"] - 3.0) < PUSH_BAND:
            mf.append("push-zone")
        if n:
            if obs["ge3"] < r["o25"] / 100.0 - 0.06:
                mf.append("history-below-O25")
            if mk == "AO3" and obs["ge4"] < r["ao3_win"] / 100.0 - 0.06:
                mf.append("history-below-AO3")
        if n and mk in ("AO3", "O25") and obs["ge4"] < r["ao3_win"] / 100.0 - 0.06 and mk == "AO3":
            pass
        out.append((ev, mk, r, sorted(set(mf)), obs, n, hs, price))

tierA = [x for x in out if not x[3]]
tierB = [x for x in out if x[3] == ["clamp-unsupported"] or x[3] == ["weak-tag"]]

print(f"Tier A (all gates): {len(tierA)}   Tier B (single named caveat): {len(tierB)}\n")

hdr = f"{'EV':>7} {'mkt':4} {'fixture':42s} {'league':24s} {'odds':>5} {'lam':>10} {'tag':14s} {'model vs history'}"
print("=== TIER A ===")
print(hdr)
for ev, mk, r, mf, obs, n, hs, price in sorted(tierA, key=lambda x: -x[0]):
    print(f"{ev*100:+6.1f}% {mk:4} {r['fixture'][:40]:42s} {r['competition'][:22]:24s} {price:5.2f} "
          f"{r['lam']:.2f}/{r['lam_mkt']:.2f} {r['move'][:13]:14s} "
          f"O2.5 {r['o25']:.0f}% vs {100*obs['ge3']:.0f}% (n{n}) | AO3win {r['ao3_win']:.0f}% vs {100*obs['ge4']:.0f}%")

print("\n=== TIER B ===")
print(hdr)
for ev, mk, r, mf, obs, n, hs, price in sorted(tierB, key=lambda x: -x[0]):
    print(f"{ev*100:+6.1f}% {mk:4} {r['fixture'][:40]:42s} {r['competition'][:22]:24s} {price:5.2f} "
          f"{r['lam']:.2f}/{r['lam_mkt']:.2f} {r['move'][:13]:14s} "
          f"O2.5 {r['o25']:.0f}% vs {100*obs['ge3']:.0f}% (n{n}) | AO3win {r['ao3_win']:.0f}% vs {100*obs['ge4']:.0f}%  [{','.join(mf)}]")

print("\n=== NEAR MISSES (blocked by 2+ real gates, listed for completeness) ===")
for ev, mk, r, mf, obs, n, hs, price in sorted([x for x in out if len(x[3]) >= 2], key=lambda x: -x[0])[:14]:
    print(f"{ev*100:+6.1f}% {mk:4} {r['fixture'][:40]:42s} {r['competition'][:22]:24s} q{r['quality']:.2f} "
          f"{r['move'][:14]:15s} [{','.join(mf)}]")
