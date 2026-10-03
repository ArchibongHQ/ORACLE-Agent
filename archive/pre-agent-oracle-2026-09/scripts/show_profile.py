import io, json
d = json.load(io.open(r"C:\Users\HP PC\Documents\ORACLE\oracle_league_profile_2026_09_22.json", encoding="utf-8"))
print("slate lambda", round(d["slate_lam"], 3), "home share", round(d["slate_share"], 4), "k", d["slate_k"])
p = d["profile"]
for k, v in list(p.items())[:14]:
    print(f"{k[:44]:46s} n={v['n']:3d} lam={v['lam']:.2f} share={v['share']:.3f} k={v['k']:.0f} "
          f"O2.5obs={v['ou25_obs']} O3.5obs={v['ou35_obs']} BTTS={v['btts_obs']} nsamp={v['ou_samples']}")
