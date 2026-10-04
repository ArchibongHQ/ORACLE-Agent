"""Rationale, empirical and row builders for the ORACLE goals report."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from oracle_goals_report import fx, money, ou_sample, pct, rows, signals



def rationale(r):
    """Two short evidence sentences in ASD-STE100 style."""
    f = fx[r["fixture"]]
    st = f["stats"]
    sc = st.get("scoringConceding") or {}
    s1 = ""
    bt = [(sc.get(s) or {}).get("btts_rate") for s in ("home", "away")]
    bt = [b for b in bt if b is not None]
    ou = st.get("overunder") or {}
    o25 = [(ou.get(s) or {}).get("over25_pct") for s in ("home", "away")]
    o25 = [v for v in o25 if v is not None]
    o35 = [(ou.get(s) or {}).get("over35_pct") for s in ("home", "away")]
    o35 = [v for v in o35 if v is not None]
    obs = r["observed"] or {}
    h = (st.get("h2h") or {}).get("matches") or []
    ht = [(m.get("home_goals") or 0) + (m.get("away_goals") or 0) for m in h[:5]]

    cands = []
    samp = ou_sample(f)
    reliable_ou = bool(len(samp) == 2 and min(samp) >= 3)
    if bt:
        cands.append((sum(bt) / len(bt), f"Both teams scored in {100*sum(bt)/len(bt):.0f}% of the recent matches."))
    if o35 and reliable_ou:
        cands.append((sum(o35) / len(o35), f"The two teams played over 3.5 goals in {100*sum(o35)/len(o35):.0f}% of their matches."))
    if o25 and reliable_ou:
        cands.append((0.9 * sum(o25) / len(o25), f"The two teams played over 2.5 goals in {100*sum(o25)/len(o25):.0f}% of their matches."))
    if obs.get("n"):
        cands.append((obs["mean"] / 4.5, f"The recent {obs['n']} matches of both teams gave {obs['mean']:.2f} goals per match."))
        cands.append((obs["ge4"], f"{obs['hits4']} of {obs['n']} recent matches gave 4 goals or more."))
    if len(ht) >= 3:
        cands.append((sum(ht) / len(ht) / 4.5, f"The last {len(ht)} head-to-head matches gave {sum(ht)/len(ht):.1f} goals per match."))
    if r["profile"]["btts_obs"]:
        cands.append((0.7 * r["profile"]["btts_obs"], f"The competition gives both teams a goal in {100*r['profile']['btts_obs']:.0f}% of the matches."))
    if cands:
        s1 = max(cands, key=lambda x: x[0])[1]
    else:
        s1 = "The payload has no team samples for this fixture."

    d25 = r["o25"] - r["mk_o25"]
    tag = r["move"].split(" / ")[0]
    if tag == "=core":
        s2 = f"The model gives {r['lam']:.2f} goals against the market line of {r['lam_mkt']:.2f}, so this is a core selection."
    elif tag == "steam":
        s2 = (f"The model gives {r['lam']:.2f} goals against the market line of {r['lam_mkt']:.2f}, and the price is above "
              f"the competition level, so this is a steam move.")
    elif tag == "trap":
        s2 = f"The market makes the over cheap, but the model is {abs(d25):.0f} points lower, so avoid this over."
    elif tag == "push-risk":
        s2 = f"The model gives {r['lam']:.2f} goals near the 3.0 line, so a push is possible."
    elif tag.startswith("-"):
        s2 = f"The model is {round(abs(d25))} points below the market on Over 2.5, so the over has no value."
    elif tag.startswith("+"):
        s2 = f"The model is {round(d25)} points above the market on Over 2.5, so the over has value."
    else:
        s2 = f"The model and the market agree at about {r['lam']:.2f} goals, so bet only at the best price."
    if r["ctype"]["youth"]:
        s2 = s2[:-1] + "; it is a youth match, so use a smaller stake."
    elif r["ctype"]["women"]:
        s2 = s2[:-1] + "; it is a women's match, so use a smaller stake."
    return s1 + " " + s2


def emp(r):
    o = r["observed"] or {}
    if not o.get("n"):
        return "no sample"
    return f"{o['hits3']}/{o['n']} · {o['hits4']}/{o['n']}"


def ev_str(r):
    a = f"O1.5 {money(r['ev_o15'])}" if r["ev_o15"] is not None else "O1.5 n/a"
    b = f"O2.5 {money(r['ev_o25'])}" if r["ev_o25"] is not None else "O2.5 n/a"
    c = f"AO3 {money(r['ev_ao3'])}" if r["ev_ao3"] is not None else "AO3 n/a"
    return f"{a} · {b} · {c}"


def row_md(r, i):
    return ("| {i} | {fx} <br>`{lg}` | {ko} | {lam:.2f} | {o15} | {o25} | {w}/{p}/{l} | {sig} | `{mv}` | {ev} | {rat} |"
            .format(i=i, fx=r["fixture"], lg=r["competition"], ko=r["kickoff"][-5:] if r["kickoff"] else "n/a",
                    lam=r["lam"], o15=pct(r["o15"]), o25=pct(r["o25"]),
                    w=pct(r["ao3_win"]), p=pct(r["ao3_push"]), l=pct(r["ao3_loss"]),
                    sig=signals(r), mv=r["move"], ev=ev_str(r), rat=rationale(r)))


HEAD = ("| # | Fixture & League | KO | λ | P(O1.5) | P(O2.5) | AO3.0 W/P/L | Signals | Move | EV | Rationale |\n"
        "|---|---|---|---|---|---|---|---|---|---|---|\n")
