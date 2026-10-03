"""Spot-check the model against the raw evidence for chosen fixtures."""
import io, json, sys

P = r"C:\Users\HP PC\Documents\ORACLE\oracle_goals_2026_09_22.json"
F = r"C:\Users\HP PC\Documents\ORACLE\oracle_fixtures_2026_09_22.json"
rows = json.load(io.open(P, encoding="utf-8"))
fix = {f["teams"]: f for f in json.load(io.open(F, encoding="utf-8"))}

print("mean market AO3 win:", round(sum(r["mk_win"] for r in rows) / len(rows), 3),
      " mean model AO3 win:", round(sum(r["ao3_win"] for r in rows) / len(rows), 3),
      " mean empirical ge4:", round(sum((r["observed"] or {}).get("ge4", 0) for r in rows) / len(rows), 3))
print("mean market O2.5:", round(sum(r["mk_o25"] for r in rows) / len(rows), 3),
      " mean model O2.5:", round(sum(r["o25"] for r in rows) / len(rows), 3),
      " mean empirical ge3:", round(sum((r["observed"] or {}).get("ge3", 0) for r in rows) / len(rows), 3))

keys = sys.argv[1:] or ["Wigan Athletic U21 v Coventry City U21", "Skjetten v Skjervoey"]
for k in keys:
    r = next((x for x in rows if k.lower() in x["fixture"].lower()), None)
    f = fix.get(r["fixture"]) if r else None
    if not r or not f:
        print("NOT FOUND", k)
        continue
    st = f["stats"]
    print("\n" + "=" * 100)
    print(f"{r['fixture']} | {r['competition']} | KO {r['kickoff']} | status {r['status']}")
    print(f"venue {r['venue'].get('name')} {r['venue'].get('city')} cap {r['venue'].get('capacity')} | tier {r['ctype']}")
    print(f"MODEL  lam {r['lam']:.2f}  (market {r['lam_mkt']:.2f}, team-data {r['lam_model']:.2f}, calib x{r['calib']:.3f}, w={r['w_model']})")
    print(f"       lam_h {r['lam_h']:.2f} lam_a {r['lam_a']:.2f} | k {r['k']} | var_mult {r['var_mult']} | quality {r['quality']}")
    print(f"OUT    O1.5 {r['o15']}% (mkt {r['mk_o15']}%) | O2.5 {r['o25']}% (mkt {r['mk_o25']}%) | "
          f"AO3 W/P/L {r['ao3_win']}/{r['ao3_push']}/{r['ao3_loss']} (mkt {r['mk_win']}/{r['mk_push']}/{r['mk_loss']})")
    print(f"PRICE  O1.5 {r['price_o15']} | O2.5 {r['price_o25']} | AO3 {r['price_ao3']} | "
          f"EV {r['ev_o15']} / {r['ev_o25']} / {r['ev_ao3']} | MOVE {r['move']}")
    print(f"PROFILE n={r['profile']['n']} lam={r['profile']['lam']:.2f} share={r['profile']['share']:.3f} "
          f"ou25obs={r['profile']['ou25_obs']} ou35obs={r['profile']['ou35_obs']} btts={r['profile']['btts_obs']}")
    print(f"FORM   {st.get('form')}")
    print(f"GOALS  {st.get('recentGoals')}")
    print(f"OU     {st.get('overunder')}")
    print(f"SC     {st.get('scoringConceding')}")
    print(f"SHOTS  {st.get('possessionValue')}  corners {st.get('recentCorners')} vs {st.get('recentCornersAgainst')}")
    h = st.get("h2h") or {}
    print(f"H2H    n={h.get('total')} matches={[ (m.get('home_goals'), m.get('away_goals')) for m in (h.get('matches') or []) ]}")
    print(f"STAND  {st.get('standings')}  rest {st.get('congestion')}  xg {st.get('xg')} avail {st.get('availability')}")
    print(f"ADJ    {r['adj']}  motiv {r['motiv']}  observed {r['observed']}")
    print(f"LADDER {r['ladder']}")
