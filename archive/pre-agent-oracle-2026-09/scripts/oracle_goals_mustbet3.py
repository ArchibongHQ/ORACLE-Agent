"""Must-bet classification, tier A (all gates) and tier B (one named caveat).

A 'clamped' model is only a warning when history does NOT support it. When the
pooled match sample is at least as hot as the model, the clamp is a safety cap,
not a red flag.

Cross-checks added after the granular-data audit:
  - the market's own team-total 0.5 lines invert to (lam_home, lam_away)
  - the market's BTTS price against the model BTTS
"""
import io, json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import oracle_goals_mustbet as mb

rows = mb.rows
MIN_EV = 0.035
PUSH_BAND = 0.35
TT_TOL = 0.30   # team-total implied total may not disagree by more than this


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
    tts = r.get("tt_split") or {}
    if tts.get("lam_total") and r["lam_mkt"] and abs(tts["lam_total"] - r["lam"]) > TT_TOL:
        fails.append(f"team-total-disagrees({tts['lam_total']:.2f}v{r['lam']:.2f})")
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
        out.append((ev, mk, r, sorted(set(mf)), obs, n, hs, price))

tierA = [x for x in out if not x[3]]
tierB = [x for x in out if x[3] == ["clamp-unsupported"] or x[3] == ["weak-tag"]]

print(f"Tier A (all gates + team-total cross-check): {len(tierA)}   Tier B: {len(tierB)}\n")

hdr = (f"{'EV':>7} {'mkt':4} {'fixture':42s} {'league':24s} {'odds':>5} {'lam':>10} "
       f"{'tt-lam':>6} {'btts':>10} {'tag':14s}")
print("=== TIER A ===")
print(hdr)
for ev, mk, r, mf, obs, n, hs, price in sorted(tierA, key=lambda x: -x[0]):
    tts = r.get("tt_split") or {}
    bt = f"{r['btts_mkt']:.2f}/{r['btts_model']:.2f}" if r.get("btts_mkt") and r.get("btts_model") else "n/a"
    print(f"{ev*100:+6.1f}% {mk:4} {r['fixture'][:40]:42s} {r['competition'][:22]:24s} {price:5.2f} "
          f"{r['lam']:.2f}/{r['lam_mkt']:.2f} {tts.get('lam_total') or 0:6.2f} {bt:>10} {r['move'][:13]:14s}")

print("\n=== TIER B ===")
print(hdr)
for ev, mk, r, mf, obs, n, hs, price in sorted(tierB, key=lambda x: -x[0]):
    tts = r.get("tt_split") or {}
    bt = f"{r['btts_mkt']:.2f}/{r['btts_model']:.2f}" if r.get("btts_mkt") and r.get("btts_model") else "n/a"
    print(f"{ev*100:+6.1f}% {mk:4} {r['fixture'][:40]:42s} {r['competition'][:22]:24s} {price:5.2f} "
          f"{r['lam']:.2f}/{r['lam_mkt']:.2f} {tts.get('lam_total') or 0:6.2f} {bt:>10} {r['move'][:13]:14s} [{','.join(mf)}]")

print("\n=== CANDIDATES KILLED BY THE NEW TEAM-TOTAL CROSS-CHECK ===")
for ev, mk, r, mf, obs, n, hs, price in out:
    if any(f.startswith("team-total-disagrees") for f in mf):
        tts = r["tt_split"]
        print(f"{ev*100:+6.1f}% {mk:4} {r['fixture'][:40]:42s} model lam {r['lam']:.2f} vs "
              f"team-total implied {tts['lam_total']:.2f}  [{','.join(mf)}]")
