"""REFERENCE ORACLE (audit 2026-10-02) — not production code. Run: python reference_model.py <outdir>; then reference_select.py in <outdir>.

Independent re-analysis of the 2026-10-02 ORACLE slate.

lambda_final = w * lambda_market + (1-w) * lambda_data  (Benter-style shrink to the book)
Probabilities from a Dixon-Coles grid; halves split 43/57 (empirical from the slate's own boxes).
Corners/SOT: negative-binomial on blended means. Every candidate also gets empirical
corroboration counts that do NOT depend on lambda.
"""
import json, math, sys
import numpy as np
from scipy.optimize import minimize
from scipy.stats import nbinom, poisson

import gzip, os
HERE = os.path.dirname(os.path.abspath(__file__))
SP = sys.argv[1] if len(sys.argv) > 1 else HERE  # output dir for cands.json / fx.json
_side = json.loads(gzip.decompress(open(os.path.join(HERE, "sportybet_sidecar_2026-10-02.trimmed.json.gz"), "rb").read()))
objs = _side["events"]
meta = [{"hdr": f"{e['home']} v {e['away']}{e.get('league') or ''}",
         "ko": (e.get("kickoff_utc") or "").replace("T", " ")[:16],
         "status": "ANALYZED"} for e in objs]
RHO = -0.10
FH_SHARE = 0.431
N = 12


def grid(lh, la, rho=RHO):
    ph = poisson.pmf(np.arange(N), lh)
    pa = poisson.pmf(np.arange(N), la)
    m = np.outer(ph, pa)
    m[0, 0] *= 1 - lh * la * rho
    m[0, 1] *= 1 + lh * rho
    m[1, 0] *= 1 + la * rho
    m[1, 1] *= 1 - rho
    return m / m.sum()


I, J = np.meshgrid(np.arange(N), np.arange(N), indexing="ij")


def P(m, cond):
    return float(m[cond].sum())


def f(x):
    try:
        v = float(x)
        return v if v > 1 else None
    except (TypeError, ValueError):
        return None


def catalogue(o):
    d = {}
    for mk in (o.get("odds") or {}).get("allMarkets") or []:
        key = (mk["desc"], mk.get("specifier"))
        d.setdefault(key, {})
        for oc in mk.get("outcomes", []):
            v = f(oc.get("odds"))
            if v:
                d[key][oc["desc"]] = v
    return d


def devig(prices):
    inv = [1 / p for p in prices]
    s = sum(inv)
    return [x / s for x in inv]


def fit_market_lambda(c, home, away):
    """Fit (lh, la) to de-vigged 1X2 + total/team-total O/U lines."""
    targets = []
    x = c.get(("1X2", None), {})
    if all(k in x for k in ("Home", "Draw", "Away")):
        ph, pd, pa = devig([x["Home"], x["Draw"], x["Away"]])
        targets += [("H", ph, 2.0), ("D", pd, 1.0), ("A", pa, 2.0)]
    for line in ("1.5", "2.5", "3.5"):
        y = c.get(("Over/Under", f"total={line}"), {})
        if f"Over {line}" in y and f"Under {line}" in y:
            po, _ = devig([y[f"Over {line}"], y[f"Under {line}"]])
            targets.append((f"O{line}", po, 2.0 if line == "2.5" else 1.0))
    for side, nm in (("h", home), ("a", away)):
        for line in ("0.5", "1.5"):
            y = c.get((f"{nm} Over/Under", f"total={line}"), {})
            if f"Over {line}" in y and f"Under {line}" in y:
                po, _ = devig([y[f"Over {line}"], y[f"Under {line}"]])
                targets.append((f"{side}O{line}", po, 1.0))
    if len(targets) < 3:
        return None

    def loss(v):
        lh, la = np.exp(v)
        m = grid(lh, la)
        e = 0
        for k, t, w in targets:
            if k == "H": p = P(m, I > J)
            elif k == "D": p = P(m, I == J)
            elif k == "A": p = P(m, I < J)
            elif k.startswith("O"): p = P(m, I + J > float(k[1:]))
            elif k.startswith("hO"): p = P(m, I > float(k[2:]))
            else: p = P(m, J > float(k[2:]))
            e += w * (p - t) ** 2
        return e

    r = minimize(loss, np.log([1.4, 1.1]), method="Nelder-Mead", options={"xatol": 1e-4, "fatol": 1e-8})
    return tuple(np.exp(r.x))


def season_n(st):
    sd = st.get("standings") or {}
    p = [((sd.get(k) or {}).get("played")) or 0 for k in ("home", "away")]
    return min(p)


def data_lambda(st):
    """(lh, la, n_sources, notes) from sidecar stats only."""
    srcs = []
    g = st.get("goals") or {}
    gh, ga = g.get("home") or {}, g.get("away") or {}
    vals = [gh.get("avg_scored"), gh.get("avg_conceded"), ga.get("avg_scored"), ga.get("avg_conceded")]
    if season_n(st) < 5 or all(v == 0 for v in vals if v is not None):
        gh = ga = {}
    if gh.get("avg_scored") is not None and ga.get("avg_conceded") is not None and ga.get("avg_scored") is not None and gh.get("avg_conceded") is not None:
        srcs.append(("season", 0.35, (gh["avg_scored"] + ga["avg_conceded"]) / 2, (ga["avg_scored"] + gh["avg_conceded"]) / 2))
    rg = st.get("recentGoals") or {}
    rh, ra = rg.get("home") or {}, rg.get("away") or {}
    if rh.get("scored_avg") is not None and ra.get("scored_avg") is not None:
        srcs.append(("recent5", 0.20, (rh["scored_avg"] + ra["conceded_avg"]) / 2, (ra["scored_avg"] + rh["conceded_avg"]) / 2))
    xg = st.get("xg") or {}
    xh, xa = xg.get("home") or {}, xg.get("away") or {}
    if xh.get("xgf") is not None and xa.get("xgf") is not None:
        srcs.append(("xg", 0.45, (xh["xgf"] + xa["xga"]) / 2, (xa["xgf"] + xh["xga"]) / 2))
    if not srcs:
        return None
    w = sum(s[1] for s in srcs)
    lh = sum(s[1] * s[2] for s in srcs) / w * 1.10
    la = sum(s[1] * s[3] for s in srcs) / w * 0.90
    return max(0.15, min(lh, 4.0)), max(0.15, min(la, 4.0)), [s[0] for s in srcs]


def boxes(st, side):
    out = []
    for m in (st.get("recentMatchDetails") or {}).get(side) or []:
        gf, ga = m.get("gf"), m.get("ga")
        if gf is None or ga is None or gf + ga > 12:
            continue
        out.append(m)
    return out


def rate(xs):
    return (sum(xs) / len(xs), len(xs)) if xs else (None, 0)


def nb_over(mean, line, disp=1.3):
    # NB with variance = disp*mean
    if mean <= 0:
        return None
    var = disp * mean
    p = mean / var
    n = mean * p / (1 - p)
    return float(1 - nbinom.cdf(math.floor(line), n, p))


def fit_count_mean(c, desc, disp=1.3):
    """Market-implied mean of a count market from its O/U ladder."""
    lines = []
    for (d, spec), y in c.items():
        if d == desc and spec and spec.startswith("total="):
            L = spec.split("=")[1]
            if f"Over {L}" in y and f"Under {L}" in y:
                lines.append((float(L), devig([y[f"Over {L}"], y[f"Under {L}"]])[0]))
    if not lines:
        return None
    r = minimize(lambda v: sum((nb_over(math.exp(v[0]), L, disp) - p) ** 2 for L, p in lines), [math.log(max(1, lines[0][0]))], method="Nelder-Mead")
    return math.exp(r.x[0])


def main():
    rows, fx_out = [], []
    for o, mt in zip(objs, meta):
        st, c = (o.get("stats") or {}), catalogue(o)
        fm = st.get("form") or {}
        home = (fm.get("home") or {}).get("name") or ((st.get("teamProfiles") or {}).get("home") or {}).get("name")
        away = (fm.get("away") or {}).get("name") or ((st.get("teamProfiles") or {}).get("away") or {}).get("name")
        fixture = mt["hdr"]
        mkt = fit_market_lambda(c, home, away)
        dat = data_lambda(st)
        bh, ba = boxes(st, "home"), boxes(st, "away")
        if not mkt:
            fx_out.append({"fixture": fixture, "ko": mt["ko"], "status": mt["status"], "skip": "no market lambda"})
            continue
        nsrc = len(dat[2]) if dat else 0
        w = 1.0 if not dat else (0.55 if nsrc >= 2 and len(bh) >= 4 and len(ba) >= 4 else 0.75)
        lh = w * mkt[0] + (1 - w) * (dat[0] if dat else mkt[0])
        la = w * mkt[1] + (1 - w) * (dat[1] if dat else mkt[1])
        G = grid(lh, la)
        G1 = grid(lh * FH_SHARE, la * FH_SHARE)
        G2 = grid(lh * (1 - FH_SHARE), la * (1 - FH_SHARE))
        # half outcome probabilities
        h1 = (P(G1, I > J), P(G1, I == J), P(G1, I < J))
        h2 = (P(G2, I > J), P(G2, I == J), P(G2, I < J))
        # empirical corroboration pools
        tot = [m["gf"] + m["ga"] for m in bh + ba]
        h2h = [(m["home_goals"], m["away_goals"]) for m in (st.get("h2h") or {}).get("matches") or [] if m.get("home_goals") is not None]
        ou = st.get("overunder") or {}
        sc = st.get("scoringConceding") or {}
        hb = [m for m in bh + ba if m.get("htGf") is not None and m.get("htGa") is not None and m["htGf"] <= m["gf"] and m["htGa"] <= m["ga"]]
        rc, rca, pv = st.get("recentCorners") or {}, st.get("recentCornersAgainst") or {}, st.get("possessionValue") or {}

        def emp_total(line):
            ev = []
            r1 = rate([t > line for t in tot]);  ev.append(("last-5 boxes", *r1))
            k = {1.5: "over15_pct", 2.5: "over25_pct", 3.5: "over35_pct"}.get(line)
            if k and season_n(st) >= 5 and (ou.get("home") or {}).get(k) is not None and (ou.get("away") or {}).get(k) is not None:
                ev.append(("season O/U%", (ou["home"][k] + ou["away"][k]) / 2, 2))
            if len(h2h) >= 3:
                ev.append(("H2H", *rate([a + b > line for a, b in h2h])))
            return ev

        cand = []

        def add(market, odds, p, fair, emp, push=0.0, family="", note=""):
            if odds is None or p is None:
                return
            ev = p * odds + push - 1
            cand.append(dict(fixture=fixture, ko=mt["ko"], status=mt["status"], market=market, family=family,
                             odds=odds, p=p, fair=fair, edge=(p - fair) if fair is not None else None, ev=ev,
                             emp=[(a, round(b, 3), n) for a, b, n in emp if b is not None], note=note))

        def pair(desc, spec, a, b):
            y = c.get((desc, spec), {})
            if a in y and b in y:
                dv = devig([y[a], y[b]])
                return y[a], y[b], dv[0], dv[1]
            return None

        # --- match totals (half and integer lines)
        for L in (1.5, 2.5, 3.5):
            q = pair("Over/Under", f"total={L}", f"Over {L}", f"Under {L}")
            if q:
                po = P(G, I + J > L); e = emp_total(L)
                add(f"Over {L}", q[0], po, q[2], e, family="totals")
                add(f"Under {L}", q[1], 1 - po, q[3], [(n, 1 - r if r is not None else None, k) for n, r, k in e], family="totals_under")
        for L in (2, 3):
            q = pair("Over/Under", f"total={L}", f"Over {L}", f"Under {L}")
            if q:
                pw, pp = P(G, I + J > L), P(G, I + J == L)
                fw = q[2]  # approximate fair from pair (push-neutral)
                add(f"Asian Over {L}.0", q[0], pw, None, emp_total(L + 0.5), push=pp, family="totals",
                    note=f"push {pp:.0%}")
        # --- team totals
        for side, nm, cond_scored, opp_conc in (("Home", home, lambda L: I > L, None), ("Away", away, lambda L: J > L, None)):
            for L in (0.5, 1.5):
                q = pair(f"{nm} Over/Under", f"total={L}", f"Over {L}", f"Under {L}")
                if not q:
                    continue
                po = P(G, cond_scored(L))
                own, opp = (bh, ba) if side == "Home" else (ba, bh)
                e = [("own scored last-5", *rate([m["gf"] > L for m in own])), ("opp conceded last-5", *rate([m["ga"] > L for m in opp]))]
                s_own = sc.get(side.lower()) or {}
                if L == 0.5 and s_own.get("failed_to_score_rate") is not None:
                    e.append(("venue FTS (inv)", 1 - s_own["failed_to_score_rate"], s_own.get("matches", 0)))
                add(f"{side} Over {L}", q[0], po, q[2], e, family="team_total")
                add(f"{side} Under {L}", q[1], 1 - po, q[3], [(n, 1 - r if r is not None else None, k) for n, r, k in e], family="team_total_under")
        # --- BTTS
        q = pair("GG/NG", None, "Yes", "No")
        if q:
            py = P(G, (I > 0) & (J > 0))
            e = [("last-5 boxes", *rate([m["gf"] > 0 and m["ga"] > 0 for m in bh + ba]))]
            for s in ("home", "away"):
                if (sc.get(s) or {}).get("btts_rate") is not None:
                    e.append((f"{s} venue BTTS", sc[s]["btts_rate"], sc[s].get("matches", 0)))
            if len(h2h) >= 3:
                e.append(("H2H", *rate([a > 0 and b > 0 for a, b in h2h])))
            add("BTTS Yes", q[0], py, q[2], e, family="btts")
            add("BTTS No", q[1], 1 - py, q[3], [(n, 1 - r if r is not None else None, k) for n, r, k in e], family="btts_no")
        # --- 1X2-derived
        pH, pD, pA = P(G, I > J), P(G, I == J), P(G, I < J)
        x = c.get(("1X2", None), {})
        fH = fD = fA = None
        if all(k in x for k in ("Home", "Draw", "Away")):
            fH, fD, fA = devig([x["Home"], x["Draw"], x["Away"]])
        hw = [m["gf"] > m["ga"] for m in bh]; hd = [m["gf"] == m["ga"] for m in bh + ba]; aw = [m["gf"] > m["ga"] for m in ba]
        hl = [m["gf"] < m["ga"] for m in bh]; al = [m["gf"] < m["ga"] for m in ba]
        dcx = c.get(("Double Chance", None), {})
        if len(dcx) == 3:
            inv = {k: 1 / v for k, v in dcx.items()}; s = sum(inv.values())
            for lab, p, emp in (("Home or Draw", pH + pD, [("home not-lost last-5", *rate([not v for v in hl])), ("away lost last-5", *rate(al))]),
                                ("Home or Away", pH + pA, [("draw-free last-5 boxes", *rate([not v for v in hd]))] + ([("H2H no-draw", *rate([a != b for a, b in h2h]))] if len(h2h) >= 3 else [])),
                                ("Draw or Away", pD + pA, [("away not-lost last-5", *rate([not v for v in al])), ("home lost last-5", *rate(hl))])):
                if lab in dcx:
                    add(f"DC {lab}", dcx[lab], p, 2 * inv[lab] / s, emp, family="dc")
        dnb = c.get(("Draw No Bet", None), {})
        if "Home" in dnb and "Away" in dnb:
            dv = devig([dnb["Home"], dnb["Away"]])
            add("DNB Home", dnb["Home"], pH, dv[0], [("home win last-5", *rate(hw)), ("away loss last-5", *rate(al))], push=pD, family="dnb")
            add("DNB Away", dnb["Away"], pA, dv[1], [("away win last-5", *rate(aw)), ("home loss last-5", *rate(hl))], push=pD, family="dnb")
        # --- Asian handicap ladder
        for hcp in ("-1", "-0.5", "0.5", "1"):
            y = c.get((f"Asian Handicap {hcp}", f"hcp={hcp}"), {})
            if len(y) != 2:
                continue
            (hk, hv), (ak, av) = list(y.items())
            hd_ = float(hcp)
            dv = devig([hv, av])
            d = I - J + hd_  # home margin incl. handicap
            hwin, hpush = P(G, d > 0), P(G, d == 0)
            awin = P(G, d < 0)
            add(f"AH {hk}", hv, hwin, dv[0], [], push=hpush * 1.0, family="ah", note=f"push {hpush:.0%}")
            add(f"AH {ak}", av, awin, dv[1], [], push=hpush * 1.0, family="ah", note=f"push {hpush:.0%}")
        # --- either half
        for side, mid, idx in (("Home", "Home Team to Win Either Half", 0), ("Away", "Away Team to Win Either Half", 2)):
            y = c.get((mid, None), {})
            if "Yes" in y and "No" in y:
                p = 1 - (1 - h1[idx]) * (1 - h2[idx])
                dv = devig([y["Yes"], y["No"]])
                add(f"{side} Win Either Half", y["Yes"], p, dv[0], [], family="either_half")
        # --- half totals
        for half, Gh, desc, htkey in (("1H", G1, "1st Half - Over/Under", "ht"), ("2H", G2, "2nd Half - Over/Under", "sh")):
            for L in (0.5, 1.5):
                q = pair(desc, f"total={L}", f"Over {L}", f"Under {L}")
                if not q:
                    continue
                po = P(Gh, I + J > L)
                if half == "1H":
                    e = [("last-5 1H", *rate([m["htGf"] + m["htGa"] > L for m in hb]))]
                    k = {0.5: "ht_over05_pct", 1.5: "ht_over15_pct"}[L]
                    if season_n(st) >= 5 and (ou.get("home") or {}).get(k) is not None and (ou.get("away") or {}).get(k) is not None:
                        e.append(("season HT O/U%", (ou["home"][k] + ou["away"][k]) / 2, 2))
                else:
                    e = [("last-5 2H", *rate([(m["gf"] - m["htGf"]) + (m["ga"] - m["htGa"]) > L for m in hb]))]
                add(f"{half} Over {L}", q[0], po, q[2], e, family="half_total")
                add(f"{half} Under {L}", q[1], 1 - po, q[3], [(n, 1 - r if r is not None else None, k) for n, r, k in e], family="half_total_under")
        # --- 2H double chance (engine favourite)
        y = c.get(("2nd Half - Double Chance", None), {})
        if len(y) == 3:
            inv = {k: 1 / v for k, v in y.items()}; s = sum(inv.values())
            emp2 = [("last-5 2H draw-free", *rate([(m["gf"] - m["htGf"]) != (m["ga"] - m["htGa"]) for m in hb]))]
            for lab, p in (("Home or Draw", h2[0] + h2[1]), ("Home or Away", h2[0] + h2[2]), ("Draw or Away", h2[1] + h2[2])):
                if lab in y:
                    add(f"2H DC {lab}", y[lab], p, 2 * inv[lab] / s, emp2 if lab == "Home or Away" else [], family="sh_dc")
        # --- both halves under 1.5 -> No
        y = c.get(("Both Halves Under 1.5", "total=1.5"), {})
        if "Yes" in y and "No" in y:
            p_yes = P(G1, I + J <= 1) * P(G2, I + J <= 1)
            dv = devig([y["Yes"], y["No"]])
            e = [("last-5 boxes", *rate([not ((m["htGf"] + m["htGa"] <= 1) and ((m["gf"] - m["htGf"]) + (m["ga"] - m["htGa"]) <= 1)) for m in hb]))]
            add("Both Halves U1.5: No", y["No"], 1 - p_yes, dv[1], e, family="bh")
        # --- X or Over 2.5
        po25 = P(G, I + J > 2.5)
        for lab, desc, cond in (("Home or Over 2.5", "Home Team or Over 2.5", (I > J) | (I + J > 2.5)), ("Away or Over 2.5", "Away or Over 2.5", (I < J) | (I + J > 2.5))):
            y = c.get((desc, "total=2.5"), {})
            if "Yes" in y and "No" in y:
                dv = devig([y["Yes"], y["No"]])
                add(lab, y["Yes"], P(G, cond), dv[0], emp_total(2.5)[:1], family="or_over")
        # --- 12 & Over 2.5
        y = c.get(("Double Chance & Over/Under 2.5", "total=2.5"), {}) or c.get(("Double Chance & Over/Under 2.5", None), {})
        for k, v in y.items():
            if "Home or Away" in k and "Over" in k:
                add("Home or Away & Over 2.5", v, P(G, (I != J) & (I + J > 2.5)), None, emp_total(2.5)[:1], family="combo")
        # --- corners
        cm = fit_count_mean(c, "Corners - Over/Under")
        if cm and rc.get("home") is not None and rca.get("away") is not None and rc.get("away") is not None and rca.get("home") is not None:
            dh = (rc["home"] + rca["away"]) / 2; da = (rc["away"] + rca["home"]) / 2
            cmean = 0.6 * cm + 0.4 * (dh + da)
            for L in (6.5, 7.5, 8.5, 9.5, 10.5, 11.5):
                q = pair("Corners - Over/Under", f"total={L}", f"Over {L}", f"Under {L}")
                if q:
                    po = nb_over(cmean, L)
                    e = [("data mean corners", 1.0 if dh + da > L else 0.0, 1)]
                    add(f"Corners Over {L}", q[0], po, q[2], e, family="corners", note=f"mkt mean {cm:.1f} / data {dh+da:.1f}")
                    add(f"Corners Under {L}", q[1], 1 - po, q[3], [(n, 1 - r if r is not None else None, k) for n, r, k in e], family="corners_under", note=f"mkt mean {cm:.1f} / data {dh+da:.1f}")
            for side, desc, dmean in (("Home", "Home Team Total Corners", dh), ("Away", "Away Team Total Corners", da)):
                tm = fit_count_mean(c, desc)
                if not tm:
                    continue
                mean = 0.6 * tm + 0.4 * dmean
                for (d, spec), yy in c.items():
                    if d != desc or not spec:
                        continue
                    L = float(spec.split("=")[1])
                    if f"Over {spec.split('=')[1]}" in yy and f"Under {spec.split('=')[1]}" in yy:
                        ov, un = yy[f"Over {spec.split('=')[1]}"], yy[f"Under {spec.split('=')[1]}"]
                        dv = devig([ov, un]); po = nb_over(mean, L)
                        e = [("data mean", 1.0 if dmean > L else 0.0, 1)]
                        add(f"{side} Corners Over {L}", ov, po, dv[0], e, family="team_corners", note=f"mkt {tm:.1f} / data {dmean:.1f}")
                        add(f"{side} Corners Under {L}", un, 1 - po, dv[1], [(n, 1 - r if r is not None else None, k) for n, r, k in e], family="team_corners_under", note=f"mkt {tm:.1f} / data {dmean:.1f}")
        # --- shots on target (total)
        sm = fit_count_mean(c, "Shots on Target Over/Under", disp=1.4)
        ph_, pa_ = pv.get("home") or {}, pv.get("away") or {}
        if sm and (ph_.get("shots_on_target_avg") or 0) > 0 and (pa_.get("shots_on_target_avg") or 0) > 0:
            ds = ph_["shots_on_target_avg"] + pa_["shots_on_target_avg"]
            smean = 0.6 * sm + 0.4 * ds
            for (d, spec), yy in c.items():
                if d != "Shots on Target Over/Under" or not spec:
                    continue
                Ls = spec.split("=")[1]
                if f"Over {Ls}" in yy and f"Under {Ls}" in yy:
                    dv = devig([yy[f"Over {Ls}"], yy[f"Under {Ls}"]]); po = nb_over(smean, float(Ls), 1.4)
                    e = [("data SOT mean", 1.0 if ds > float(Ls) else 0.0, 1)]
                    add(f"SOT Over {Ls}", yy[f"Over {Ls}"], po, dv[0], e, family="sot", note=f"mkt {sm:.1f} / data {ds:.1f}")
                    add(f"SOT Under {Ls}", yy[f"Under {Ls}"], 1 - po, dv[1], [(n, 1 - r if r is not None else None, k) for n, r, k in e], family="sot_under", note=f"mkt {sm:.1f} / data {ds:.1f}")
        fx_out.append({"fixture": fixture, "home": home, "away": away, "ko": mt["ko"], "status": mt["status"],
                       "lam_mkt": [round(mkt[0], 2), round(mkt[1], 2)], "lam_data": [round(dat[0], 2), round(dat[1], 2)] if dat else None,
                       "data_src": dat[2] if dat else [], "w_mkt": w, "lam": [round(lh, 2), round(la, 2)],
                       "boxes": [len(bh), len(ba)], "fair1x2": [fH, fD, fA], "model1x2": [pH, pD, pA]})
        rows += cand
    json.dump(rows, open(f"{SP}/cands.json", "w"))
    json.dump(fx_out, open(f"{SP}/fx.json", "w"))
    print(len(rows), "candidates over", len(fx_out), "fixtures")


main()
