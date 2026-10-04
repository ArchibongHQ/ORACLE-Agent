import io, json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from oracle_goals_market import (btts_market, corner_expectation, commentary_signals,
                                 devig_two_way, model_btts, p_ge1, team_total_split)

fx = json.load(io.open(r"C:\Users\HP PC\Documents\ORACLE\oracle_fixtures_2026_09_22.json", encoding="utf-8"))
ok = 0
for f in fx:
    lh, la, tot, info = team_total_split(f["odds"], 15.0)
    if lh is None:
        continue
    ok += 1
    if ok <= 8:
        b = btts_market(f["odds"])
        m = model_btts(lh, la, 15.0) if b else None
        print(f"{f['teams'][:40]:42s} ttH_p={info['p_home']:.3f} ttA_p={info['p_away']:.3f} "
              f"-> lamH {lh:.2f} lamA {la:.2f} sum {tot:.2f} | BTTS mkt {b if b is None else round(b,3)} "
              f"model {None if m is None else round(m,3)} | corners {corner_expectation(f['stats'])} "
              f"| commentary {len(commentary_signals(f))}")
print("fixtures with a solvable team-total split:", ok, "of", len(fx))
