"""Must-bet v3: z-scored team-total cross-check (the raw-gap version was biased).

The tt-0.5 inversion runs a systematic -0.15 below the main market lambda on this
slate, so a fixture is only a genuine internal disagreement when its own gap is
an outlier (z <= -1.5) relative to that systematic offset.
"""
import io, json, os, re, sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import oracle_goals_mustbet as mb
from oracle_goals_thresholds import rec_str

rows = mb.rows
MIN_EV = 0.035
PUSH_BAND = 0.35
Z_LOW = -1.5
Z_HIGH = 1.5

both = [r for r in rows if (r.get("tt_split") or {}).get("lam_total") and r["lam_mkt"]]
gaps = np.array([r["tt_split"]["lam_total"] - r["lam_mkt"] for r in both])
MU, SD = gaps.mean(), gaps.std()


def tt_flag(r):
    tts = r.get("tt_split") or {}
    if not tts.get("lam_total") or not r["lam_mkt"]:
        return None, 0.0
    z = (tts["lam_total"] - r["lam_mkt"] - MU) / SD
    if z <= Z_LOW:
        return "tt-bearish", z
    if z >= Z_HIGH:
        return "tt-bullish", z
    return None, z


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
    tag0 = r["move"].split(" / ")[0]
    strong = tag0.startswith("=core") or tag0.startswith("steam")
    plus_ok = bool(re.match(r"^\+\d", tag0)) and r["quality"] >= 0.50
    if not (strong or plus_ok):
        fails.append("weak-tag")
    tf, z = tt_flag(r)
    if tf == "tt-bearish":
        fails.append(f"tt-bearish(z{z:+.1f})")
    return fails, obs, n, hist_supports, tf, z


out = []
for r in rows:
    fails, obs, n, hs, tf, z = analyse(r)
    for mk, ev, price in (("O15", r["ev_o15"], r["price_o15"]),
                          ("O25", r["ev_o25"], r["price_o25"]),
                          ("AO3", r["ev_ao3"], r["price_ao3"])):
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
        out.append((ev, mk, r, sorted(set(mf)), obs, n, hs, price, tf, z))

tierA = [x for x in out if not x[3]]
tierB = [x for x in out if x[3] == ["clamp-unsupported"] or x[3] == ["weak-tag"]]

print(f"tt-offset mean {MU:+.3f} sd {SD:.3f} (n={len(both)}) | Tier A {len(tierA)} | Tier B {len(tierB)}\n")

hdr = (f"{'EV':>7} {'mkt':4} {'fixture':40s} {'league':24s} {'odds':>5} {'lam':>10} "
       f"{'tt-z':>6} {'btts':>10} {'tag':14s}")
print("=== TIER A ===")
print(hdr)
for ev, mk, r, mf, obs, n, hs, price, tf, z in sorted(tierA, key=lambda x: -x[0]):
    bt = f"{r['btts_mkt']:.2f}/{r['btts_model']:.2f}" if r.get("btts_mkt") and r.get("btts_model") else "n/a"
    print(f"{ev*100:+6.1f}% {mk:4} {r['fixture'][:38]:40s} {r['competition'][:22]:24s} {price:5.2f} "
          f"{r['lam']:.2f}/{r['lam_mkt']:.2f} {z:+5.1f} {bt:>10} {r['move'][:13]:14s} rec {rec_str(r)}")
print("\n=== TIER B ===")
print(hdr)
for ev, mk, r, mf, obs, n, hs, price, tf, z in sorted(tierB, key=lambda x: -x[0]):
    bt = f"{r['btts_mkt']:.2f}/{r['btts_model']:.2f}" if r.get("btts_mkt") and r.get("btts_model") else "n/a"
    print(f"{ev*100:+6.1f}% {mk:4} {r['fixture'][:38]:40s} {r['competition'][:22]:24s} {price:5.2f} "
          f"{r['lam']:.2f}/{r['lam_mkt']:.2f} {z:+5.1f} {bt:>10} {r['move'][:13]:14s} [{','.join(mf)}]")

print("\n=== CHANGES FROM THE RAW-GAP GATE ===")
print("REINSTATED (tt-check was an offset artefact):")
for rname in ("Staphorst v SC Genemuiden", "Bromley FC v Brentford U21",
              "ZSV Sportlust 46 v Excelsior Maassluis", "US Biskra v JS Saoura"):
    r = next((x for x in rows if rname in x["fixture"]), None)
    if r:
        tf, z = tt_flag(r)
        print(f"   {r['fixture'][:38]:40s} tt-z {z:+.2f} -> {tf or 'no flag'}")
print("CONFIRMED REMOVED (genuine internal disagreement):")
for rname in ("EVV Echt v Rksv Halsteren",):
    r = next((x for x in rows if rname in x["fixture"]), None)
    if r:
        tf, z = tt_flag(r)
        print(f"   {r['fixture'][:38]:40s} tt-z {z:+.2f} -> {tf}")
