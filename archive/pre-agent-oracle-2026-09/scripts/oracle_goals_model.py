"""ORACLE goals-market engine for the 2026-09-22 slate.

Step 1  fit the market's own (lambda, dispersion) to every de-vigged total line
Step 2  build a rolling competition profile and a market-derived home share
Step 3  estimate an independent lambda from team data (venue splits, season
        rows, shot tempo, H2H, competition type, rest days)
Step 4  blend, widen variance for women / youth, and price O1.5, O2.5, AO3.0
Step 5  compare with the market, price the EV, assign a move tag
"""
import io, json, math, os, sys
from collections import defaultdict

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from oracle_goals_lib import (MAXN, devig_over, fit_ladder, ladder_points,
                              nb_probs, nb_survival, price_over)
from oracle_goals_lib2 import observed_over, team_rates, venue_samples, weighted_rate, _num
from oracle_goals_lib3 import (comp_type, dead_rubber_or_sixpointer, devig_1x2,
                               supremacy, team_is_women)

FIX = r"C:\Users\HP PC\Documents\ORACLE\oracle_fixtures_2026_09_22.json"
OUT = r"C:\Users\HP PC\Documents\ORACLE\oracle_goals_2026_09_22.json"

LAM_GRID = np.arange(0.40, 8.01, 0.02)
K_GRID = np.array([3, 4, 5, 6, 8, 10, 12, 15, 18, 22, 28, 35, 45, 60, 80, 110, 150, 200, 300], dtype=float)
PRIOR_N = 4.0      # competition shrinkage strength (in fixtures)
SHRINK_M = 5.0     # team-index shrinkage strength (in matches)


def enrich(fx):
    """Pass 1: market fit, home share, competition type, observed totals."""
    pts = ladder_points(fx["odds"])
    lam_mkt, k_mkt, sse = fit_ladder(pts, LAM_GRID, K_GRID)
    p1x2 = devig_1x2(fx["odds"])
    sup = supremacy(lam_mkt, p1x2) if lam_mkt else None
    share = None
    if sup is not None and lam_mkt:
        share = (lam_mkt + sup) / 2.0 / lam_mkt
    ct = comp_type(fx["competition"])
    ct["women"] = ct["women"] or team_is_women(fx, "home") or team_is_women(fx, "away")
    return {
        "points": pts,
        "lam_mkt": lam_mkt, "k_mkt": k_mkt, "sse": sse,
        "p1x2": p1x2, "supremacy": sup, "home_share": share,
        "ctype": ct, "observed": observed_over(fx),
        "motiv": dead_rubber_or_sixpointer(fx),
        "p_mkt_o15": devig_over(1.5, *[(p[1], p[2]) for p in pts if abs(p[0] - 1.5) < 1e-9][0]) if any(abs(p[0] - 1.5) < 1e-9 for p in pts) else None,
        "p_mkt_o25": devig_over(2.5, *[(p[1], p[2]) for p in pts if abs(p[0] - 2.5) < 1e-9][0]) if any(abs(p[0] - 2.5) < 1e-9 for p in pts) else None,
    }


def main():
    fixtures = json.load(io.open(FIX, encoding="utf-8"))
    for f in fixtures:
        f["_e"] = enrich(f)

    lam_all = [f["_e"]["lam_mkt"] for f in fixtures if f["_e"]["lam_mkt"]]
    slate_lam = float(np.median(lam_all))
    shares = [f["_e"]["home_share"] for f in fixtures if f["_e"]["home_share"]]
    slate_share = float(np.median(shares))
    ks = [f["_e"]["k_mkt"] for f in fixtures if f["_e"]["k_mkt"]]
    slate_k = float(np.median(ks))
    print(f"slate median lambda={slate_lam:.3f}  home_share={slate_share:.4f}  k={slate_k:.1f}  n_lam={len(lam_all)}")

    # ---- competition profiles --------------------------------------------
    comp = defaultdict(list)
    for f in fixtures:
        comp[f["competition"]].append(f)
    profile = {}
    for name, group in comp.items():
        lams = [g["_e"]["lam_mkt"] for g in group if g["_e"]["lam_mkt"]]
        shs = [g["_e"]["home_share"] for g in group if g["_e"]["home_share"]]
        kk = [g["_e"]["k_mkt"] for g in group if g["_e"]["k_mkt"]]
        n = len(lams)
        base = float(np.median(lams)) if lams else slate_lam
        prof = {
            "n": len(group),
            "lam": (n * base + PRIOR_N * slate_lam) / (n + PRIOR_N),
            "share": (len(shs) * float(np.median(shs)) + PRIOR_N * slate_share) / (len(shs) + PRIOR_N) if shs else slate_share,
            "k": float(np.median(kk)) if kk else slate_k,
            "market_lam_raw": base,
        }
        # rolling over hit-rates from the payload's own team splits
        o25, o35, btts, n_ou = [], [], [], 0
        for g in group:
            ou = g["stats"].get("overunder") or {}
            for side in ("home", "away"):
                d = ou.get(side) or {}
                if _num(d.get("over25_pct")) is not None:
                    o25.append(_num(d["over25_pct"]))
                    o35.append(_num(d.get("over35_pct")) or 0.0)
                    n_ou += 1
            for side in ("home", "away"):
                sc = (g["stats"].get("scoringConceding") or {}).get(side) or {}
                if _num(sc.get("btts_rate")) is not None:
                    btts.append(_num(sc["btts_rate"]))
        prof["ou25_obs"] = float(np.mean(o25)) if o25 else None
        prof["ou35_obs"] = float(np.mean(o35)) if o35 else None
        prof["btts_obs"] = float(np.mean(btts)) if btts else None
        prof["ou_samples"] = n_ou
        profile[name] = prof
    print("competitions:", len(profile))
    json.dump({"slate_lam": slate_lam, "slate_share": slate_share, "slate_k": slate_k,
               "profile": profile},
              io.open(r"C:\Users\HP PC\Documents\ORACLE\oracle_league_profile_2026_09_22.json", "w", encoding="utf-8"),
              indent=1)
    json.dump(fixtures, io.open(r"C:\Users\HP PC\Documents\ORACLE\tmp_enriched.json", "w", encoding="utf-8"), default=str)
    print("wrote league profile")


if __name__ == "__main__":
    main()
