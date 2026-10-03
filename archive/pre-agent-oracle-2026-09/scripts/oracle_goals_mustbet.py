"""Strict must-bet filter for the ORACLE goals scan.

A candidate must pass EVERY gate. No exceptions, no discretionary overrides.
"""
import io, json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from oracle_goals_report import fx, ou_sample

P = r"C:\Users\HP PC\Documents\ORACLE\oracle_goals_2026_09_22.json"
rows = json.load(io.open(P, encoding="utf-8"))

# ---- gates -----------------------------------------------------------------
MIN_EV = 0.04          # +4% expected value after the real book price
MIN_QUALITY = 0.50     # team-data coverage score
MIN_EMP_GAP = -0.06    # history may not sit more than 6pp below the model
PUSH_BAND = 0.35       # keep clear of the 3.0 line for Asian totals


def gates(r):
    """Return the list of failed gates for one fixture."""
    obs = r["observed"] or {}
    fail = []
    if r["quality"] < MIN_QUALITY:
        fail.append("data")
    if r["hist_gap"] is not None:
        fail.append("history-gap")
    if r["clamp"]:
        fail.append("clamped")
    if not (r["move"].startswith("=core") or r["move"].startswith("steam")):
        fail.append("move-tag")
    if not obs.get("n"):
        fail.append("no-sample")
    else:
        if r["o25"] / 100.0 - obs["ge3"] > -MIN_EMP_GAP and obs["ge3"] < r["o25"] / 100.0 - 0.06:
            fail.append("hist-vs-O25")
        if r["ao3_win"] / 100.0 - obs["ge4"] > -MIN_EMP_GAP and obs["ge4"] < r["ao3_win"] / 100.0 - 0.06:
            fail.append("hist-vs-AO3")
    return fail


def market_ev(r, market):
    if market == "O15":
        return r["ev_o15"] if r["price_o15"] else None
    if market == "O25":
        return r["ev_o25"] if r["price_o25"] else None
    return r["ev_ao3"] if r["price_ao3"] else None


def push_ok(r, market):
    if market == "AO3":
        return abs(r["lam"] - 3.0) >= PUSH_BAND
    return True


cands = []
for r in rows:
    fail = gates(r)
    for mk in ("O15", "O25", "AO3"):
        ev = market_ev(r, mk)
        if ev is None or ev < MIN_EV:
            continue
        if not push_ok(r, mk):
            continue
        if fail:
            continue
        obs = r["observed"]
        emp_ok = (obs["ge3"] >= r["o25"] / 100.0 - 0.06) if mk != "AO3" else (obs["ge4"] >= r["ao3_win"] / 100.0 - 0.06)
        if not emp_ok:
            continue
        cands.append({"market": mk, "ev": ev, "r": r})

print(f"fixtures: {len(rows)}   must-bet candidates: {len(cands)}\n")
order = {"AO3": 0, "O25": 1, "O15": 2}
cands.sort(key=lambda c: (-c["ev"], order[c["market"]]))

seen = set()
print("=== ALL PASSING CANDIDATES (every gate) ===")
for c in cands:
    r = c["r"]
    obs = r["observed"]
    mk = c["market"]
    tag = r["move"]
    print(f"[{mk:3s}] EV {c['ev']*100:+5.1f}%  {r['fixture'][:40]:42s} {r['competition'][:24]:26s} "
          f"lam {r['lam']:.2f}/{r['lam_mkt']:.2f} q{r['quality']:.2f} {tag:8s} "
          f"O25 {r['o25']:.0f}% (emp {100*obs['ge3']:.0f}%) AO3win {r['ao3_win']:.0f}% (emp {100*obs['ge4']:.0f}%) "
          f"n={obs['n']} price {r['price_o15'] if mk=='O15' else r['price_o25'] if mk=='O25' else r['price_ao3']}")

print("\n=== FIXTURES PASSING THE BASE GATES, BLOCKED ONLY BY MISSING PRICE OR SMALL EV ===")
for r in sorted(rows, key=lambda x: -max(x["ev_o25"] or -9, x["ev_ao3"] or -9)):
    fail = gates(r)
    if fail:
        continue
    best = max(r["ev_o25"] or -9, r["ev_ao3"] or -9, r["ev_o15"] or -9)
    if best >= 0.02 and best < MIN_EV:
        print(f"  EV {best*100:+.1f}%  {r['fixture'][:42]:44s} {r['competition'][:24]:26s} lam {r['lam']:.2f} "
              f"O25 {r['o25']:.0f}% AO3 {r['ao3_win']}/{r['ao3_push']}/{r['ao3_loss']} {r['move']}")

print("\n=== BASE-GATE PASSERS WITH NO PRICE (unmeasurable EV) ===")
for r in rows:
    if gates(r):
        continue
    if not (r["price_o25"] or r["price_ao3"] or r["price_o15"]):
        print(f"  {r['fixture'][:42]:44s} {r['competition'][:24]:26s} lam {r['lam']:.2f} {r['move']}")
