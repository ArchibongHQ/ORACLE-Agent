"""Directive green/red flag inventory for the ORACLE goals engine.

Canonical vendored copy for the ORACLE Agent repo — keep in sync with the
per-slate runtime copy in Documents/ORACLE/scripts/oracle_goals_flags.py.

Evaluates the quant directive's flag lists against the data actually present
in the payload. Anything the payload cannot carry (weather, pitch, referee
tendency, opening-line drift) is reported as missing, never invented, per the
directive guardrails. Flags are evidence strings with their numbers so the
rationale stays verifiable.
"""
import math

import numpy as np


def _num(x):
    try:
        v = float(x)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def team_rates_pg(fx):
    """Per-team goals-for / goals-against per game, best available source."""
    out = {}
    for side in ("home", "away"):
        gf = ga = None
        rg = (fx["stats"].get("recentGoals") or {}).get(side) or {}
        n = _num(rg.get("n")) or 0
        if n >= 3:
            gf, ga = _num(rg.get("scored_avg")), _num(rg.get("conceded_avg"))
        if gf is None:
            sd = (fx["stats"].get("standings") or {}).get(side) or {}
            pl = _num(sd.get("played")) or 0
            if pl >= 5:
                gf = (_num(sd.get("gf")) or 0) / pl
                ga = (_num(sd.get("ga")) or 0) / pl
        out[side] = (gf, ga)
    return out


def slate_percentiles(fixtures):
    """Slate-wide attack/defence distribution for the quartile/decile flags."""
    att, dfn = [], []
    for fx in fixtures:
        for gf, ga in team_rates_pg(fx).values():
            if gf is not None:
                att.append(gf)
            if ga is not None:
                dfn.append(ga)

    def pct(a, q):
        return float(np.percentile(a, q)) if len(a) >= 8 else None

    return {"att_p75": pct(att, 75), "att_p90": pct(att, 90),
            "def_p75": pct(dfn, 75), "def_p90": pct(dfn, 90),
            "n_teams": len(att)}


def _last5_totals(fx, side, cap=6):
    rmd = (fx["stats"].get("recentMatchDetails") or {}).get(side) or []
    out = []
    for m in rmd[:5]:
        gf, ga = _num(m.get("gf")), _num(m.get("ga"))
        if gf is None or ga is None:
            continue
        out.append(min(gf, cap) + min(ga, cap))
    return out


def _h2h_totals(fx, last=5, cap=6):
    ms = ((fx["stats"].get("h2h") or {}).get("matches") or [])[:last]
    out = []
    for m in ms:
        hg, ag = _num(m.get("home_goals")), _num(m.get("away_goals"))
        if hg is None or ag is None:
            continue
        out.append(min(hg, cap) + min(ag, cap))
    return out


def _both_sc(fx, key):
    sc = fx["stats"].get("scoringConceding") or {}
    return [_num((sc.get(s) or {}).get(key)) for s in ("home", "away")]


def _xg(fx):
    xg = fx["stats"].get("xg") or {}
    h, a = xg.get("home") or {}, xg.get("away") or {}
    return _num(h.get("xgf")), _num(h.get("xga")), _num(a.get("xgf")), _num(a.get("xga"))


def directive_flags(fx, prof, slate, a_h, d_h, a_a, d_a, lam_mkt, motiv):
    """Return {"green": [...], "red": [...], "missing": [...]} per the directive."""
    green, red, missing = [], [], []

    combo = None
    if all(v is not None for v in (a_h, d_h, a_a, d_a)):
        combo = (a_h + d_h + a_a + d_a) / 2.0
    if combo is not None:
        if combo >= 2.5:
            green.append(f"O1.5 combined {combo:.2f}>=2.5")
        if combo >= 3.0:
            green.append(f"O2.5 combined {combo:.2f}>=3.0")
        if combo >= 3.5:
            green.append(f"O3.5 combined {combo:.2f}>=3.5")
        if combo <= 2.2:
            red.append(f"combined {combo:.2f}<=2.2")

    btts = _both_sc(fx, "btts_rate")
    if all(v is not None for v in btts):
        if min(btts) >= 0.70:
            green.append(f"O1.5 btts>=70% ({btts[0]:.2f}/{btts[1]:.2f})")
        if min(btts) >= 0.60:
            green.append(f"O2.5 btts>=60% ({btts[0]:.2f}/{btts[1]:.2f})")
        if max(btts) <= 0.40:
            red.append(f"btts<=40% ({btts[0]:.2f}/{btts[1]:.2f})")

    if d_h is not None and d_a is not None and min(d_h, d_a) >= 1.0:
        green.append(f"O1.5 both concede>=1.0 ({d_h:.2f}/{d_a:.2f})")

    pv = fx["stats"].get("possessionValue") or {}
    sot = [_num((pv.get(s) or {}).get("shots_on_target_avg")) for s in ("home", "away")]
    if len([v for v in sot if v is not None]) == 2 and slate.get("sot_median"):
        ratio = (sum(sot) / 2.0) / slate["sot_median"]
        if ratio >= 1.05:
            green.append(f"tempo SOT {ratio:.2f}x slate")

    if motiv.get("relegation_battle"):
        green.append("both-need-points (six-pointer)")
    if motiv.get("dead_rubber_risk"):
        red.append("dead-rubber")

    if lam_mkt and lam_mkt >= 2.5:
        green.append(f"mkt line>=2.5 ({lam_mkt:.2f})")

    hxgf, hxga, axgf, axga = _xg(fx)
    if None not in (hxgf, hxga, axgf, axga):
        if min(hxgf, axgf) >= 1.5 and min(hxga, axga) >= 1.3:
            green.append(f"O2.5 xG xgf>=1.5/xga>=1.3 ({hxgf:.1f}/{axgf:.1f})")
        if min(hxgf, axgf) >= 1.8 and min(hxga, axga) >= 1.5:
            green.append(f"O3.5 xG xgf>=1.8/xga>=1.5 ({hxgf:.1f}/{axgf:.1f})")
        if max(hxgf, axgf) <= 1.1 and max(hxga, axga) <= 1.0:
            red.append(f"xG xgf<=1.1/xga<=1.0 ({hxgf:.1f}/{axgf:.1f})")
    else:
        missing.append("xG")

    pg = team_rates_pg(fx)
    (hgf, hga), (agf, aga) = pg["home"], pg["away"]
    if slate.get("att_p75") and slate.get("def_p75") and None not in (hgf, agf, hga, aga):
        if (hgf >= slate["att_p75"] and aga >= slate["def_p75"]) or \
           (agf >= slate["att_p75"] and hga >= slate["def_p75"]):
            green.append("O2.5 topQ-att vs botQ-def")
        if slate.get("att_p90") and slate.get("def_p90"):
            if (hgf >= slate["att_p90"] and aga >= slate["def_p90"]) or \
               (agf >= slate["att_p90"] and hga >= slate["def_p90"]):
                green.append("O3.5 top10-att vs bot10-def")

    for tag, l5 in (("home", _last5_totals(fx, "home")), ("away", _last5_totals(fx, "away"))):
        if len(l5) >= 4:
            hot = sum(1 for t in l5 if t >= 4)
            cold = sum(1 for t in l5 if t <= 1)
            if hot >= 3:
                green.append(f"O1.5/2.5 last5 4+ {hot}/5 ({tag})")
            if hot >= 4:
                green.append(f"O3.5 last5 4+ {hot}/5 ({tag})")
            if cold >= 3:
                red.append(f"last5 0-1 {cold}/5 ({tag})")

    h2h = _h2h_totals(fx)
    if len(h2h) >= 4:
        h3 = sum(1 for t in h2h if t >= 3)
        h4 = sum(1 for t in h2h if t >= 4)
        cold = sum(1 for t in h2h if t <= 1)
        if h3 >= 3:
            green.append(f"O2.5 h2h 3+ {h3}/5")
        if h4 >= 3:
            green.append(f"O3.5 h2h 4+ {h4}/5")
        if cold >= 3:
            red.append(f"h2h 0-1 {cold}/5")

    ou25, ou35 = prof.get("ou25_obs"), prof.get("ou35_obs")
    if ou25 is not None:
        if ou25 >= 0.60:
            green.append(f"league O2.5>=60% ({100*ou25:.0f}%)")
        if ou25 <= 0.45:
            red.append(f"league O2.5<=45% ({100*ou25:.0f}%)")
    if ou35 is not None and ou35 >= 0.45:
        green.append(f"O3.5 league O3.5>=45% ({100*ou35:.0f}%)")

    av = fx["stats"].get("availability") or {}
    kps = [_num((av.get(s) or {}).get("keyPlayerPresent")) for s in ("home", "away")]
    kps = [v for v in kps if v is not None]
    if len(kps) == 2:
        if min(kps) == 0:
            red.append("key-player-out")
    else:
        missing.append("injuries")

    # the payload cannot carry these at all - declared missing, never invented
    missing.extend(["weather", "referee-tendency", "line-drift"])
    return {"green": green, "red": red, "missing": missing}
