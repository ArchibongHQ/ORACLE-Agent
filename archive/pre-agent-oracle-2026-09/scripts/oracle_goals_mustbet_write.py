"""Write the must-bet pack to Markdown."""
import io, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import oracle_goals_mustbet4 as m4
from oracle_goals_report import fx
from oracle_goals_report2 import rationale
from oracle_goals_stakes import kelly2, kelly3

rows = m4.rows
tierA = sorted([x for x in m4.out if not x[3]], key=lambda x: -x[0])
ao_take = []
for r in rows:
    if not r["price_ao3"] or r["ev_ao3"] is None or r["ev_ao3"] < 0.035:
        continue
    obs = r["observed"] or {}
    if not obs.get("n") or obs["ge4"] < r["ao3_win"] / 100.0 - 0.06 or abs(r["lam"] - 3.0) < 0.35:
        continue
    tf, z = m4.tt_flag(r)
    if tf == "tt-bearish":
        continue
    ao_take.append(r)
ao_take.sort(key=lambda x: -x["ev_ao3"])

L = []
w = L.append
w("# ORACLE Must-Bet Pack - 2026-09-22 (v3, after the full granular-data audit)")
w("")
w("Strict gate set. A candidate passes only if ALL of these hold:")
w("EV >= +3.5% at the price in the payload; data quality >= 0.50; no history gap; no unsupported clamp;")
w("move tag `=core` or `steam`; pooled match sample present; history not more than 6pp below the model;")
w("team-total 0.5 lines not unusually bearish (z > -1.5 against the slate's own -0.15 inversion offset);")
w("and for Asian Over 3.0, lambda at least 0.35 away from the 3.0 push line.")
w("")
w("Granular-data audit: the first pass used 8 of 17 stat blocks and 5 of 13 odds blocks. This version adds the")
w("market's team-total 0.5 lines (56 fixtures), the BTTS price (58), corner expectation (68) and the commentary")
w("streak feed (34). Blocks with no goals content (squad age/height/weight, card counts, venue name, jerseys)")
w("and blocks that are empty in the payload (xG in 132 fixtures, availability in 141, Asian handicap in all 143)")
w("remain unused because there is nothing in them to use.")
w("")
w(f"143 fixtures scanned -> **{len(tierA)} Over 2.5 must-bets** and **{len(ao_take)} Asian Over 3.0 value plays**.")
w("No Over 1.5 bet clears the bar.")
w("")
w("## Over 2.5 Goals - must-bets")
w("")
w("| # | Fixture | League | KO | Odds | Break-even | Model P(O2.5) | Pooled history 3+ | Season goals/match | EV | Stake |")
w("|---|---|---|---|---|---|---|---|---|---|---|")
for i, (ev, mk, r, mf, obs, n, hs, price, tf, z) in enumerate(tierA, 1):
    st = fx[r["fixture"]]["stats"].get("standings") or {}
    ssn = []
    for side in ("home", "away"):
        d = st.get(side) or {}
        pl, gf, ga = d.get("played") or 0, d.get("gf") or 0, d.get("ga") or 0
        ssn.append(f"{(gf+ga)/pl:.2f}" if pl else "n/a")
    k = kelly2(r["o25"] / 100.0, price, q=r["quality"])
    w(f"| {i} | {r['fixture']} | {r['competition']} | {(r['kickoff'] or '')[-5:]} | {price:.2f} | "
      f"{100/price:.1f}% | {r['o25']:.1f}% | {obs['hits3']}/{n} ({100*obs['ge3']:.0f}%) | "
      f"{ssn[0]} / {ssn[1]} | {ev*100:+.1f}% | {k*100:.2f}% |")
w("")
w("## Asian Over 3.0 - value plays, thin predictor data")
w("")
w("| # | Fixture | League | KO | Odds | Win / Push / Loss | History 4+ | EV | Stake | Caveat |")
w("|---|---|---|---|---|---|---|---|---|---|")
for i, r in enumerate(ao_take, 1):
    obs = r["observed"]
    k = kelly3(r["ao3_win"] / 100.0, r["ao3_push"] / 100.0, r["ao3_loss"] / 100.0, r["price_ao3"], q=r["quality"])
    w(f"| {i} | {r['fixture']} | {r['competition']} | {(r['kickoff'] or '')[-5:]} | {r['price_ao3']:.2f} | "
      f"{r['ao3_win']:.1f} / {r['ao3_push']:.1f} / {r['ao3_loss']:.1f} | "
      f"{obs['hits4']}/{obs['n']} ({100*obs['ge4']:.0f}%) | {r['ev_ao3']*100:+.1f}% | {k*100:.2f}% | "
      f"quality {r['quality']:.2f} - no season table |")
w("")
w("## Rationale for each must-bet")
w("")
for ev, mk, r, mf, obs, n, hs, price, tf, z in tierA:
    w(f"- **{r['fixture']}** ({r['competition']}, {r['kickoff']}) - Over 2.5 @ {price:.2f}. {rationale(r)}")
w("")
w("## Do not bet")
w("")
traps = sorted([r for r in rows if "trap" in r["move"]], key=lambda x: (x["ev_o25"] or 0))
for r in traps:
    w(f"- {r['fixture']} ({r['competition']}) - model O2.5 {r['o25']:.1f}% vs market {r['mk_o25']:.1f}%, "
      f"EV {r['ev_o25']*100:+.1f}%" if r["ev_o25"] is not None else
      f"- {r['fixture']} ({r['competition']}) - model O2.5 {r['o25']:.1f}% vs market {r['mk_o25']:.1f}%")
w("")
w(f"- Asian Over 3.0 push zone: {sum(1 for r in rows if abs(r['lam'] - 3.0) < 0.30)} fixtures sit within 0.30 of the 3.0 line.")
w("- Gainsborough Trinity v Leamington FC - only 3/20 pooled matches reached 4 goals; team totals also bearish. Hard pass.")
w("- EVV Echt v Rksv Halsteren - Asian Over 3.0 EV +4.0% on the first pass. REMOVED: team-total lines imply lambda")
w("  3.39 against a main market of 3.70 (z -1.6). Two market families disagree inside the same book.")
w("")
w("## Cross-checks from the newly used granular blocks")
w("")
w("1. Team-total 0.5 inversion vs the main market (56 fixtures): systematic offset -0.15, sd 0.10. Only 3")
w("   fixtures are true outliers. EVV Echt v Rksv Halsteren is one (z -1.6): its team-total lines imply lambda")
w("   3.39 against a main market of 3.70. Removed from the pack. Risk, not edge.")
w("2. BTTS price vs model BTTS (11 fixtures): mean gap -0.023, sd 0.008, max 0.04. The lambda split reproduces")
w("   the book's own both-teams-score price almost exactly. This validates the split mechanism.")
w("3. Corner expectation (68 fixtures): median 9.7. Chichester City v Chertsey Town is highest at 14.0, in line")
w("   with its 4.20 pooled goals per match.")
w("4. Commentary streak feed (34 fixtures): every streak fact agrees with the goals profile. No contradiction.")
w("")
w("## Standing caveats")
w("")
w("1. Every must-bet sits in a lower-tier league. Book limits are low and prices move fast.")
w("2. The edge comes from books regressing lambda toward the league average while these teams' current-season")
w("   totals run 3.1 to 4.2 goals per match.")
w("3. xG is absent for these fixtures, so finishing quality is unverified.")
w("4. Academico Viseu v Estoril Praia is a U23 fixture; the variance band is 8% wider.")
w("5. Staphorst v SC Genemuiden is a cup tie with no season table; data quality is 0.55.")
w("6. Bet only at or above the listed price. Below the break-even figure the bet has no value.")

OUT = r"C:\Users\HP PC\Documents\ORACLE\oracle_mustbets_2026_09_22.md"
io.open(OUT, "w", encoding="utf-8").write("\n".join(L))
print("wrote", OUT, len(tierA), "O2.5 +", len(ao_take), "AO3")
