"""Report generator: Markdown, HTML and CSV for the ORACLE goals scan."""
import csv, io, json, os, re, sys

P = r"C:\Users\HP PC\Documents\ORACLE\oracle_goals_2026_09_22.json"
F = r"C:\Users\HP PC\Documents\ORACLE\oracle_fixtures_2026_09_22.json"
MD = r"C:\Users\HP PC\Documents\ORACLE\oracle_goals_report_2026_09_22.md"
HT = r"C:\Users\HP PC\Documents\ORACLE\oracle_goals_report_2026_09_22.html"
CSV = r"C:\Users\HP PC\Documents\ORACLE\oracle_goals_2026_09_22.csv"

rows = json.load(io.open(P, encoding="utf-8"))
fx = {f["teams"]: f for f in json.load(io.open(F, encoding="utf-8"))}


def pct(x):
    return f"{x:.1f}%" if x is not None else "n/a"


def money(x):
    return f"{x*100:+.1f}%" if x is not None else "n/a"


def evidence(r):
    """Collect the strongest evidence items with their numbers."""
    f = fx[r["fixture"]]
    st = f["stats"]
    sc = st.get("scoringConceding") or {}
    items = []
    bt = [(sc.get(s) or {}).get("btts_rate") for s in ("home", "away")]
    bt = [b for b in bt if b is not None]
    if bt:
        items.append((("btts", sum(bt) / len(bt)), 0.9 if sum(bt) / len(bt) >= 0.6 else 0.3))
    ou = st.get("overunder") or {}
    o25 = [(ou.get(s) or {}).get("over25_pct") for s in ("home", "away")]
    o25 = [v for v in o25 if v is not None]
    if o25:
        items.append((("ou25_rate", sum(o25) / len(o25)), 0.8 * (sum(o25) / len(o25))))
    o35 = [(ou.get(s) or {}).get("over35_pct") for s in ("home", "away")]
    o35 = [v for v in o35 if v is not None]
    if o35:
        items.append((("ou35_rate", sum(o35) / len(o35)), 0.7 * (sum(o35) / len(o35))))
    obs = r["observed"] or {}
    if obs.get("n"):
        items.append((("recent", obs["mean"]), min(1.0, obs["mean"] / 4.0)))
        items.append((("recent_rate", obs["ge3"]), obs["ge3"]))
    rg = st.get("recentGoals") or {}
    gf = [(rg.get(s) or {}).get("scored_avg") for s in ("home", "away")]
    ga = [(rg.get(s) or {}).get("conceded_avg") for s in ("home", "away")]
    gf = [v for v in gf if v is not None]
    ga = [v for v in ga if v is not None]
    if len(gf) == 2 and len(ga) == 2:
        items.append((("team_goals", (sum(gf) + sum(ga)) / 2.0), min(1.0, (sum(gf) + sum(ga)) / 4.0)))
    if r["profile"]["ou25_obs"] is not None:
        items.append((("league_rate", r["profile"]["ou25_obs"]), 0.6 * r["profile"]["ou25_obs"]))
    return items, {"btts": sum(bt) / len(bt) if bt else None, "o25": sum(o25) / len(o25) if o25 else None,
                   "o35": sum(o35) / len(o35) if o35 else None, "gf": gf, "ga": ga}


def ou_sample(f):
    """Home/away sample sizes that back the payload's O/U hit-rates."""
    txt = (f.get("stats_rows") or {}).get("sample") or ""
    vals = []
    for x in re.findall(r"n=([0-9?]+)", txt):
        vals.append(int(x) if x.isdigit() else 0)
    return vals


def signals(r):
    """Compact signal string."""
    f = fx[r["fixture"]]
    st = f["stats"]
    sc = st.get("scoringConceding") or {}
    parts = []
    bt = [(sc.get(s) or {}).get("btts_rate") for s in ("home", "away")]
    bt = [b for b in bt if b is not None]
    if bt:
        parts.append(f"BTTS {sum(bt)/len(bt):.2f}")
    obs = r["observed"] or {}
    if obs.get("n"):
        parts.append(f"recent {obs['mean']:.2f} gpg")
    h = (st.get("h2h") or {}).get("matches") or []
    tot = [(m.get("home_goals") or 0) + (m.get("away_goals") or 0) for m in h[:5]]
    if len(tot) >= 3:
        parts.append(f"H2H {sum(tot)/len(tot):.1f} gpg")
    ou = st.get("overunder") or {}
    o25 = [(ou.get(s) or {}).get("over25_pct") for s in ("home", "away")]
    o25 = [v for v in o25 if v is not None]
    samp = ou_sample(f)
    if o25 and len(o25) == 2 and len(samp) == 2 and min(samp) >= 3:
        parts.append(f"O2.5rate {100*sum(o25)/len(o25):.0f}% (n{min(samp)})")
    if r["profile"]["n"] > 1:
        parts.append(f"comp λ {r['profile']['market_lam_raw']:.2f}")
    parts.append(f"mkt λ {r['lam_mkt']:.2f}")
    if r["clamp"]:
        parts.append("model clamped")
    if r["hist_gap"]:
        parts.append(f"history gap +{r['hist_gap']}")
    if r["var_mult"] > 1.0:
        parts.append("high variance")
    if r["price_ao3"]:
        parts.append(f"AO3 {r['price_ao3']:.2f}")
    if obs.get("n"):
        parts.append(f"emp 3+ {obs['hits3']}/{obs['n']} · 4+ {obs['hits4']}")
    rec = r.get("rec") or {}
    recs = "+".join(nm for nm, k in (("O1.5", "o15"), ("O2.5", "o25"), ("AO3", "ao3")) if rec.get(k))
    if recs:
        parts.append(f"REC {recs}")
    return " · ".join(parts)
