import re, json, ast, html as H, math, sys
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PATH = r"C:\Users\HP PC\Downloads\oracle-top39-bets-2026-09-23.html"
raw = open(PATH, encoding="utf-8").read()
txt = H.unescape(raw)

# Split fixture blocks
blocks = re.split(r'<details class="fr" id="fxr-', txt)[1:]
print("fixture blocks:", len(blocks))
# Merge tail fragments (nested tier-details without a fixture name) into the preceding real block
merged = []
for b in blocks:
    nm = re.match(r'^[^"]+"><summary>([^<]+)<span class="fr-tier">([^<]*)</span>', b)
    if merged and nm and re.match(r'^T\d', nm.group(2)):
        merged[-1] = merged[-1] + "\n@@TAIL@@\n" + b
    else:
        merged.append(b)
blocks = merged
print("merged blocks:", len(blocks))

def find(pat, s, default=""):
    m = re.search(pat, s)
    return m.group(1).strip() if m else default

rows = []
for b in blocks:
    name = find(r'^[^"]+"><summary>([^<]+)<span class="fr-tier">', b)
    league = find(r'<span class="fr-tier">([^<]*)</span>', b)
    metas = re.findall(r'<span class="fr-meta">([^<]*)</span>', b)
    ko = metas[0] if metas else ""
    status = find(r'<span class="fr-status">([^<]*)</span>', b)

    def row(label):
        m = re.search(r'<span>' + label + r':</span>(.*?)</div>', b)
        return m.group(1).strip() if m else ""

    form = row(r"Form \(last 5\)")
    season = row(r"Season goals scored/conceded")
    scoreconc = row(r"Scoring/conceding")
    rg = row(r"Recent goals")
    ou15 = row(r"O/U 1\.5")
    ou25 = row(r"O/U 2\.5")
    ou35 = row(r"O/U 3\.5")
    onetwo = row(r"1X2")
    btts = row(r"BTTS")
    corners = row(r"Recent corners")
    commentary = row(r"Commentary")
    home_tot = row(r"Home total O/U 0\.5")
    away_tot = row(r"Away total O/U 0\.5")
    fh_ou = row(r"1st-half O/U")

    # Recent goals dict
    rgd = {}
    try:
        rgd = ast.literal_eval(rg)
    except Exception:
        pass

    # recentMatchDetails JSON
    rmd = {}
    m = re.search(r'<summary>recentMatchDetails</summary><pre class="fr-extra-pre">(.*?)</pre>', b, re.S)
    if m:
        try:
            rmd = json.loads(m.group(1).strip())
        except Exception:
            pass

    # engine text (full, through the merged tail)
    eng_full = ""
    m = re.search(r'Engine analysis(.*?)(?:<details class="fr-qc|@@TAIL@@)', b, re.S)
    if m:
        eng_full = re.sub(r'<[^>]+>', ' ', m.group(1))
        eng_full = re.sub(r'\s+', ' ', eng_full).strip()
    if '@@TAIL@@' in b:
        tail_plain = re.sub(r'<[^>]+>', ' ', b.split('@@TAIL@@', 1)[1])
        eng_full = (eng_full + ' ' + re.sub(r'\s+', ' ', tail_plain)).strip()

    # h2h text
    h2h = ""
    m = re.search(r'<div class="fr-h2h">(.*?)</div>', b, re.S)
    if m:
        h2h = re.sub(r'<[^>]+>', ' ', m.group(1)).strip()

    # news
    news = ""
    m = re.search(r'<div class="fr-news">(.*?)</div>', b, re.S)
    if m:
        news = re.sub(r'<[^>]+>', ' ', m.group(1)).strip()[:200]

    # engine-derived signals
    best_bet = ""; best_alt = ""; h2h_n = None; corner_rate = None; card_rate = None
    m = re.search(r'BEST BET: (.+?) — EV ([+\-\d.]+)%, model ([\d.]+)%', eng_full)
    if m: best_bet = f"{m.group(1)} EV {m.group(2)}% model {m.group(3)}%"
    m = re.search(r'BEST ALTERNATIVE: (.+?) — EV ([+\-\d.]+)%', eng_full)
    if m: best_alt = f"{m.group(1)} EV {m.group(2)}%"
    m = re.search(r'H2H meetings: (\d+)', eng_full)
    if m: h2h_n = int(m.group(1))
    cm = re.findall(r'\(([\d.]+)/match\)', eng_full)
    if len(cm) >= 2:
        corner_rate = float(cm[0]) + float(cm[1])
        card_rate = float(cm[1])  # second is cards in some layouts
    # scoring/conceding granular: FTS, BTTS, 1H
    fts = btts_r = one_h = None
    m = re.search(r'(\d+) matches: scored (\d+), conceded (\d+), BTTS (\d+), failed-to-score (\d+), 1H scoring (\d+), 1H goals ([\d.]+)', scoreconc)
    if m:
        fts = int(m.group(5)); btts_r = int(m.group(4)); one_h = int(m.group(6))

    rows.append(dict(name=name, league=league, ko=ko, status=status, form=form,
                     season=season, scoreconc=scoreconc, rgd=rgd, rmd=rmd,
                     ou15=ou15, ou25=ou25, ou35=ou35, onetwo=onetwo, btts=btts,
                     corners=corners, commentary=commentary, engine=eng_full, h2h=h2h, news=news,
                     has_engine='fr-engine' in b, best_bet=best_bet, best_alt=best_alt,
                     h2h_n=h2h_n, corner_rate=corner_rate, card_rate=card_rate,
                     fts=fts, btts_r=btts_r, one_h=one_h,
                     home_tot=home_tot, away_tot=away_tot, fh_ou=fh_ou))

out = []
for r in rows:
    h = r["rgd"].get("home", {}); a = r["rgd"].get("away", {})
    r["hs"] = h.get("scored_avg"); r["hc"] = h.get("conceded_avg"); r["hn"] = h.get("n")
    r["as_"] = a.get("scored_avg"); r["ac"] = a.get("conceded_avg"); r["an"] = a.get("n")
    # empirical over rates from last-5 details
    def rates(d):
        if not d: return None
        tot = [m.get("gf",0)+m.get("ga",0) for m in d]
        n = len(tot)
        return (sum(1 for t in tot if t>=3), sum(1 for t in tot if t>=4), n,
                round(sum(tot)/max(n,1),2))
    r["h_rates"] = rates(r["rmd"].get("home"))
    r["a_rates"] = rates(r["rmd"].get("away"))
    out.append(r)

with open(r"C:\Users\HP PC\Documents\ORACLE\fixtures_raw.json", "w", encoding="utf-8") as f:
    json.dump(out, f, indent=1, ensure_ascii=False)

# ORACLE goals-market model — independent Poisson analysis of 2026-09-23 slate
import json, math, re, csv, sys
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

fx = json.load(open(r"C:\Users\HP PC\Documents\ORACLE\fixtures_raw.json", encoding="utf-8"))

def pois(k, lam):
    return math.exp(-lam + k*math.log(lam) - math.lgamma(k+1))

def totals_dist(lh, la, kmax=14):
    ph = [pois(k, lh) for k in range(kmax+1)]
    pa = [pois(k, la) for k in range(kmax+1)]
    d = [0.0]*(2*kmax+1)
    for i, x in enumerate(ph):
        for j, y in enumerate(pa):
            d[i+j] += x*y
    return d

def parse_odds(s):
    # "O 1.33 / U 3.25"
    m = re.match(r'O ([\d.]+) / U ([\d.]+)', s or "")
    return (float(m.group(1)), float(m.group(2))) if m else (None, None)

def totals_dist_dc(lh, la, kmax=14, rho=0.12):
    # Dixon-Coles low-score dependence adjustment
    ph = [pois(k, lh) for k in range(kmax+1)]
    pa = [pois(k, la) for k in range(kmax+1)]
    d = [0.0]*(2*kmax+1)
    for i in range(kmax+1):
        for j in range(kmax+1):
            p = ph[i]*pa[j]
            if i == 0 and j == 0: p *= 1 - lh*la*rho
            elif i == 0 and j == 1: p *= 1 + lh*rho
            elif i == 1 and j == 0: p *= 1 + la*rho
            elif i == 1 and j == 1: p *= 1 - rho
            d[i+j] += p
    s = sum(d)
    return [x/s for x in d]

def devig3(h, d_, a):
    sh, sd, sa = 1/h, 1/d_, 1/a
    t = sh+sd+sa
    return sh/t, sd/t, sa/t

BASE = 1.35  # men's baseline per-team goals
CAP = 4.0    # per-match per-team goals cap (tames friendly blowouts)

def devig(o, u):
    po, pu = 1/o, 1/u
    return po/(po+pu)

def market_lambda(o25, u25):
    # solve P(N>=3) = devig(O2.5) for symmetric Poisson
    if not o25 or not u25: return None
    p = devig(o25, u25)
    lo, hi = 0.3, 8.0
    for _ in range(60):
        mid = (lo+hi)/2
        d = totals_dist(mid/2, mid/2)
        pv = sum(d[3:])
        if pv > p: hi = mid
        else: lo = mid
    return (lo+hi)/2

def estimate_lambda(r, att, dfn):
    league = (r["league"] or "")
    women = ("Women" in league) or bool(re.search(r'\bW v |WFC v ', r["name"]))
    youth = bool(re.search(r'U1[4-9]|U20|U21|youth', league, re.I))
    base = 1.35
    if women: base = 1.55   # women's game baseline
    if youth: base = 1.45   # youth baseline
    hn = att["h"]["n"]; an = att["a"]["n"]
    def shrink(x, n):
        if x is None: return base
        w = 0.7 if (n or 0) >= 5 else (0.6 if (n or 0) >= 3 else 0.5)
        return w*x + (1-w)*base
    lh = (shrink(att["h"]["gf"], hn) + shrink(dfn["a"]["ga"], an)) / 2
    la = (shrink(att["a"]["gf"], an) + shrink(dfn["h"]["ga"], hn)) / 2
    lh, la = min(lh, 3.4), min(la, 3.4)
    lh, la = max(lh, 0.25), max(la, 0.25)
    # home advantage: shift ~8% of total between sides
    tot = lh + la
    lh2, la2 = lh*1.08, la*0.92
    scale = tot / (lh2 + la2)
    lh2, la2 = lh2*scale, la2*scale
    lam_data = lh2 + la2
    # market anchor with class-gap reweighting from 1X2
    o25, u25 = parse_odds(r["ou25"])
    lam_mkt = market_lambda(o25, u25)
    m1 = re.match(r'H ([\d.]+) / D ([\d.]+) / A ([\d.]+)', r["onetwo"] or "")
    fav_p = None
    w_data = 0.65
    if m1 and lam_mkt:
        ph_, pd_, pa_ = devig3(float(m1.group(1)), float(m1.group(2)), float(m1.group(3)))
        fav_p = max(ph_, pa_)
        if fav_p >= 0.75: w_data = 0.35   # cross-class mismatch: trust the market
        elif fav_p >= 0.65: w_data = 0.50
    if lam_mkt:
        lam = w_data*lam_data + (1-w_data)*lam_mkt
        src = f"blend w_data={w_data}"
        anchor = lam_mkt
    else:
        lam = lam_data
        src = "data only (no O2.5 odds)"
        anchor = None
    # corners regression (tempo scales lambda)
    if r.get("corner_rate") is not None:
        cf = 1 + 0.025*(r["corner_rate"] - 10.4)
        cf = max(0.94, min(1.08, cf))
        lam *= cf
        src += f" x corners {cf:.2f}"
    # split by data shares
    sh = lh2/lam_data if lam_data > 0 else 0.5
    lh_f, la_f = lam*sh, lam*(1-sh)
    adj = []
    if re.search(r'cup|beker|copa|cupa|taça|pokal', league, re.I):
        lh_f *= 0.9; la_f *= 0.9; adj.append("cup -10% lam")
    return lh_f, la_f, adj, round(lam_data,2), (round(anchor,2) if anchor else None), src, women, youth, fav_p

rows = []
for r in fx:
    if r["status"] not in ("ANALYZED", "GATE_VETOED"):
        continue
    rmd = r["rmd"]
    if not rmd or not rmd.get("home") or not rmd.get("away"):
        continue
    def capped(d):
        gf = [min(m.get("gf",0), CAP) for m in d]
        ga = [min(m.get("ga",0), CAP) for m in d]
        n = len(d)
        return dict(gf=sum(gf)/n, ga=sum(ga)/n, n=n,
                    raw_gf=sum(m.get("gf",0) for m in d)/n,
                    raw_ga=sum(m.get("ga",0) for m in d)/n)
    att = {"h": capped(rmd["home"]), "a": capped(rmd["away"])}
    dfn = {"h": {"ga": att["h"]["ga"], "n": att["h"]["n"]},
           "a": {"ga": att["a"]["ga"], "n": att["a"]["n"]}}
    lh, la, adj, lam_data, lam_mkt, src, women, youth, fav_p = estimate_lambda(r, att, dfn)
    # granular gates from remaining JSON fields
    gates = []
    msc = re.search(r'(\d+) matches: scored (\d+), conceded (\d+), BTTS (\d+), failed-to-score (\d+), 1H scoring (\d+)', r["scoreconc"])
    if msc:
        n_matches = int(msc.group(1)); fts = int(msc.group(5)); one_h = int(msc.group(6))
        if n_matches >= 3 and fts / n_matches >= 0.5:
            la *= 0.93; gates.append(f"FTS {fts}/{n_matches}")
        if n_matches >= 3 and one_h / n_matches <= 0.2:
            lh *= 0.97; la *= 0.97; gates.append("low 1H tempo")
    if r.get("h2h_n") is not None:
        gates.append(f"H2H n={r['h2h_n']}")
    if lh is None:
        continue
    d = totals_dist_dc(lh, la)
    p1 = sum(d[2:])          # >=2
    p2 = sum(d[3:])          # >=3
    p3w = sum(d[4:])         # >=4
    p3push = d[3]            # ==3
    p3l = sum(d[:3])         # <=2
    o15, u15 = parse_odds(r["ou15"]); o25, u25 = parse_odds(r["ou25"]); o35, u35 = parse_odds(r["ou35"])
    # half-time and team-total markets
    def _s(seq, key):
        return sum((m.get(key) or 0) for m in seq)
    ht_g = _s(rmd["home"],"htGf") + _s(rmd["home"],"htGa") + _s(rmd["away"],"htGf") + _s(rmd["away"],"htGa")
    ft_g = _s(rmd["home"],"gf") + _s(rmd["home"],"ga") + _s(rmd["away"],"gf") + _s(rmd["away"],"ga")
    fh_share = min(0.55, max(0.38, ht_g/max(ft_g,1)))
    lam_fh = (lh+la)*fh_share
    pfh = 1 - math.exp(-lam_fh)
    mfh = re.search(r'0\.5: O ([\d.]+) / U ([\d.]+)', r["fh_ou"] or "")
    o_fh, u_fh = (float(mfh.group(1)), float(mfh.group(2))) if mfh else (None, None)
    ev_fh = round(pfh*(o_fh-1) - (1-pfh), 3) if o_fh else None
    p_home05 = 1 - math.exp(-lh); p_away05 = 1 - math.exp(-la)
    ht_h = parse_odds(r["home_tot"]); ht_a = parse_odds(r["away_tot"])
    ev_h05 = round(p_home05*(ht_h[0]-1) - (1-p_home05), 3) if ht_h[0] else None
    ev_a05 = round(p_away05*(ht_a[0]-1) - (1-p_away05), 3) if ht_a[0] else None
    def rates(d):
        tot = [m.get("gf",0)+m.get("ga",0) for m in d]
        n = len(tot)
        return (sum(1 for t in tot if t>=3), sum(1 for t in tot if t>=4), n,
                round(sum(tot)/max(n,1),2))
    hr, ar = rates(rmd["home"]), rates(rmd["away"])
    obs = None
    if hr and ar:
        comb2 = hr[0]+ar[0]; comb3 = hr[1]+ar[1]; n = hr[2]+ar[2]
        obs = (comb2, n, comb3)
    ev15 = round(p1*(o15-1) - (1-p1), 3) if o15 else None
    ev25 = round(p2*(o25-1) - (1-p2), 3) if o25 else None
    ev35 = round(p3w*(o35-1) - p3l, 3) if o35 else None
    pu25 = 1 - p2
    ev_u25 = round(pu25*(u25-1) - (1-pu25), 3) if u25 else None
    def imp_devig(o, u):
        if not o: return None
        if not u: return round(100/o, 1)
        return round(100*devig(o, u), 1)
    imp15 = imp_devig(o15, u15); imp25 = imp_devig(o25, u25); imp35 = imp_devig(o35, u35)
    imp_u25 = imp_devig(u25, o25) if u25 else None
    league = r["league"] or ""
    lam = lh + la
    env = "high" if lam >= 3.2 else ("medium" if lam >= 2.4 else "low")
    conf = 5 - (0 if (hr[2]+ar[2]) >= 10 else (1 if (hr[2]+ar[2]) >= 6 else 2))
    if not lam_mkt: conf -= 1
    if r["status"] == "GATE_VETOED": conf -= 1
    if youth: conf -= 1
    # move tag
    tag = "held"
    if lam_mkt and abs(lam - 3.0) <= 0.3:
        tag = "push-risk"
    elif imp25 and p2*100 - imp25 <= -12:
        tag = "trap"
    elif (x_ev := (ev15 or 0)) >= 0.05 and obs and obs[0]/obs[1] >= 0.7 and conf >= 4:
        tag = "steam"
    elif (ev15 and ev15 >= 0.02) or (ev35 and ev35 >= 0.05):
        tag = "+N"
    rows.append(dict(
        name=r["name"], league=r["league"], ko=r["ko"], status=r["status"],
        lam=round(lam, 2), lam_data=lam_data, lam_mkt=(round(lam_mkt,2) if lam_mkt else None),
        src=src, env=env, lh=round(lh, 2), la=round(la, 2),
        p15=round(100*p1, 1), p25=round(100*p2, 1),
        w35=round(100*p3w, 1), push35=round(100*p3push, 1), l35=round(100*p3l, 1),
        o15=o15, o25=o25, o35=o35, imp15=imp15, imp25=imp25, imp35=imp35,
        ev15=ev15, ev25=ev25, ev35=ev35, obs=obs, adj=adj, tag=tag, conf=conf,
        women=women, youth=youth, gates=gates, best_bet=r["best_bet"], best_alt=r["best_alt"],
        fav_p=(round(100*fav_p,1) if fav_p else None),
        pu25=round(100*pu25,1), ev_u25=ev_u25, imp_u25=imp_u25, u25=u25,
        pfh=round(100*pfh,1), ev_fh=ev_fh, o_fh=o_fh, fh_share=round(fh_share,2),
        p_h05=round(100*p_home05,1), ev_h05=ev_h05,
        p_a05=round(100*p_away05,1), ev_a05=ev_a05,
        h5=f"{hr[0]}/{hr[2]} o2, {hr[1]}/{hr[2]} o3, avg {hr[3]}" if hr else "",
        a5=f"{ar[0]}/{ar[2]} o2, {ar[1]}/{ar[2]} o3, avg {ar[3]}" if ar else "",
        capavg=f"H {att['h']['gf']:.1f}/{att['h']['ga']:.1f} A {att['a']['gf']:.1f}/{att['a']['ga']:.1f}",
        commentary=r["commentary"][:180],
    ))

rows.sort(key=lambda x: -x["lam"])
with open(r"C:\Users\HP PC\Documents\ORACLE\model_outputs.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
    w.writeheader(); w.writerows(rows)
print("model rows:", len(rows))

# ---------------- V3 candidate selection (Value Review rules) ----------------
def g(x, k):
    v = x.get(k)
    try: return float(v)
    except (TypeError, ValueError): return None

cands = []
for x in rows:
    lam, conf = g(x,"lam"), g(x,"conf")
    lam_mkt = g(x,"lam_mkt")
    def add(mkt, price, prob, ev, rule, extra=""):
        if price and ev is not None and prob is not None:
            cands.append(dict(name=x["name"], league=x["league"], ko=x["ko"][11:] if x["ko"] else "",
                              mkt=mkt, price=price, prob=prob, ev=ev, lam=lam, conf=conf,
                              rule=rule, extra=extra, tag=x["tag"],
                              bb=(x["best_bet"] or "")[:80]))
    # O1.5: odds >= 1.30 only
    if g(x,"o15") and g(x,"o15") >= 1.30 and g(x,"ev15") is not None and g(x,"ev15") > 0:
        add("O1.5", g(x,"o15"), g(x,"p15"), g(x,"ev15"), "o15>=1.30")
    # UNDER 2.5: lambda <= 2.45 and positive EV
    if g(x,"u25") and lam is not None and lam <= 2.45 and g(x,"ev_u25") is not None and g(x,"ev_u25") > 0:
        add("U2.5", g(x,"u25"), g(x,"pu25"), g(x,"ev_u25"), "lam<=2.45", x["capavg"])
    # O2.5: lambda band 2.8-3.5, EV > 0
    if g(x,"o25") and lam is not None and 2.8 <= lam <= 3.5 and g(x,"ev25") is not None and g(x,"ev25") > 0:
        add("O2.5", g(x,"o25"), g(x,"p25"), g(x,"ev25"), "lam 2.8-3.5")
    # FH Over 0.5: P >= 60, EV > 0
    if g(x,"o_fh") and g(x,"pfh") is not None and g(x,"pfh") >= 60 and g(x,"ev_fh") is not None and g(x,"ev_fh") > 0:
        add("FH O0.5", g(x,"o_fh"), g(x,"pfh"), g(x,"ev_fh"), "fh>=60%", f"fhshare {x['fh_share']}")
    # Team totals O0.5: P >= 72, EV > 0
    if g(x,"home_tot") and g(x,"p_h05") is not None and g(x,"p_h05") >= 72 and g(x,"ev_h05") is not None and g(x,"ev_h05") > 0:
        add("Home O0.5", g(x,"home_tot").split(" O ")[1].split(" /")[0] if " O " in x["home_tot"] else None, g(x,"p_h05"), g(x,"ev_h05"), "team>=72%")
    if g(x,"away_tot") and g(x,"p_a05") is not None and g(x,"p_a05") >= 72 and g(x,"ev_a05") is not None and g(x,"ev_a05") > 0:
        add("Away O0.5", g(x,"away_tot").split(" O ")[1].split(" /")[0] if " O " in x["away_tot"] else None, g(x,"p_a05"), g(x,"ev_a05"), "team>=72%")
    # Asian-style O3.0 (priced off European O3.5): P(win)>=40%, market lam >= 2.6, EV >= +10%
    ev35euro = None
    if g(x,"o35") and g(x,"w35") is not None:
        pw = g(x,"w35")/100
        ev35euro = round(pw*(g(x,"o35")-1) - (1-pw), 3)
    if g(x,"o35") and g(x,"ev35") is not None and g(x,"ev35") >= 0.10 and g(x,"conf") and g(x,"conf") >= 4 \
       and g(x,"w35") >= 40 and lam_mkt and lam_mkt >= 2.6:
        add("O3.5(as3.0)", g(x,"o35"), g(x,"w35"), g(x,"ev35"), "ev>=10% conf>=4",
            f"euroEV {ev35euro:+.0%} push {x['push35']}%")

cands.sort(key=lambda c: -c["ev"])
print(f"\n=== V3 CANDIDATES ({len(cands)}) ===")
for c in cands:
    big = c["mkt"].startswith("O3.5")
    stake = ("0.5u" if (c["ev"] >= 0.10 and c["conf"] and c["conf"] >= 4) else "0.25u") if big else \
            ("1.0u" if c["ev"] >= 0.10 and c["conf"] and c["conf"] >= 4 else ("0.5u" if c["ev"] >= 0.05 else "0.25u"))
    print(f"{c['name'][:40]:40} | {c['mkt']:11} @ {c['price'] if c['price'] else '?':<5} | P {c['prob']:>5}% | EV {c['ev']*100:+5.1f}% | lam {c['lam']} | conf {c['conf']} | {stake} | {c['rule']} | {c['extra']} | BB: {c['bb']}")

# AVOID list: O1.5 odds <= 1.15, or O2.5 odds <= 1.25 with negative EV, or trap tag
print("\n=== V3 AVOID ===")
for x in rows:
    o15, o25, tag = g(x,"o15"), g(x,"o25"), x["tag"]
    if (o15 and o15 <= 1.15) or (o25 and o25 <= 1.25 and g(x,"ev25") is not None and g(x,"ev25") < 0) or tag == "trap":
        why = []
        if o15 and o15 <= 1.15: why.append(f"O1.5 @{o15} EV {g(x,'ev15')}")
        if o25 and o25 <= 1.25 and g(x,"ev25") is not None and g(x,"ev25") < 0: why.append(f"O2.5 @{o25} EV {g(x,'ev25')}")
        if tag == "trap": why.append("trap tag")
        print(f"{x['name'][:40]:40} | lam {x['lam']} | {'; '.join(why)}")

# push-risk
print("\n=== PUSH-RISK (2.7<=lam<=3.3) ===")
for x in rows:
    lam = g(x,"lam")
    if lam and 2.7 <= lam <= 3.3:
        print(f"{x['name'][:40]:40} | lam {lam} | push3 {x['push35']}%")


# ---------- final markdown output ----------
def rationale(x):
    obs = x["obs"]
    parts = []
    if obs:
        parts.append(f"{obs[0]}/{obs[1]} recent games 2+ goals, {obs[2]}/{obs[1]} 3+")
    parts.append(f"capped rates {x['capavg']}")
    parts.append(f"market lam {x['lam_mkt']}" if x["lam_mkt"] else "no O2.5 price")
    if x["women"]: parts.append("women +5% variance")
    if x["youth"]: parts.append("youth +8% variance")
    if x["adj"]: parts.append("; ".join(x["adj"]))
    if x["commentary"]: parts.append(x["commentary"][:110].replace("|", ";"))
    if x.get("gates"): parts.append("; ".join(x["gates"]))
    if x.get("best_bet"): parts.append("engine best: " + x["best_bet"][:90].replace("|", "/"))
    return "; ".join(parts).replace("|", "/")

def md_table(q, sortv):
    q = sorted(q, key=sortv, reverse=True)
    hdr = "| # | Fixture & League | KO | P(O1.5) | P(O2.5) | O3.5 W/P/L | lam | Empirical obs | EV(O1.5) | Move | Rationale |\n"
    hdr += "|---|---|---|---|---|---|---|---|---|---|---|\n"
    body = ""
    for i, x in enumerate(q, 1):
        obs = x["obs"]
        obss = f"{obs[0]}/{obs[1]} & {obs[2]}/{obs[1]}" if obs else "n/a"
        body += (f"| {i} | {x['name']} — {x['league']} | {x['ko'][11:]} | {x['p15']}% | {x['p25']}% "
                 f"| {x['w35']}/{x['push35']}/{x['l35']} | {x['lam']} | {obss} "
                 f"| {x['ev15'] if x['ev15'] is not None else 'n/a'} | {x['tag']} | {rationale(x)} |\n")
    return hdr + body

def env_conf_sort(x):
    return (x["conf"], x["lam"])

out_md = "# ORACLE Goals-Market Report 2026-09-23\n\n"
out_md += f"Slate: 125 scraped fixtures, {len(rows)} with usable granular data.\n\n"
out_md += "## Over 1.5 > 80% (" + str(len(q15)) + " fixtures)\n\n"
out_md += md_table(q15, env_conf_sort)
out_md += "\n## Over 2.5 > 80% (" + str(len(q25)) + ")\n\n"
out_md += md_table(q25, env_conf_sort) if q25 else "None. Highest P(O2.5): " + ", ".join(f"{x['name']} {x['p25']}% (lam {x['lam']})" for x in rows[:5]) + "\n"
out_md += "\n## Over 3.5 win > 80% (" + str(len(q35)) + ")\n\n"
out_md += md_table(q35, env_conf_sort) if q35 else "None. Highest P(4+): " + ", ".join(f"{x['name']} {x['w35']}% (lam {x['lam']})" for x in rows[:5]) + "\n"
out_md += "\n## Full slate (top 25 by lam)\n\n"
hdr2 = "| Fixture | League | lam | lam data | lam mkt | P(O1.5) | P(O2.5) | O3.5 W/P/L | EV15 | EV25 | EV35 | tag | conf |\n"
hdr2 += "|---|---|---|---|---|---|---|---|---|---|---|---|---|\n"
out_md += hdr2
for x in rows[:25]:
    out_md += (f"| {x['name']} | {x['league']} | {x['lam']} | {x['lam_data']} | {x['lam_mkt']} | {x['p15']} | {x['p25']} "
               f"| {x['w35']}/{x['push35']}/{x['l35']} | {x['ev15']} | {x['ev25']} | {x['ev35']} | {x['tag']} | {x['conf']} |\n")

open(r"C:\Users\HP PC\Documents\ORACLE\report_output.md", "w", encoding="utf-8").write(out_md)
print("markdown report written")



