"""Independent lambda estimation and goals pricing for the ORACLE slate."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from oracle_goals_lib import nb_probs, price_over
from oracle_goals_lib2 import _num, team_rates, weighted_rate
from oracle_goals_flags import directive_flags

SHRINK_M = 5.0


def shrunk_index(rate, ref, n):
    if rate is None or ref <= 0:
        return None, 0.0
    raw = rate / ref
    return (n * raw + SHRINK_M) / (n + SHRINK_M), n


def h2h_rates(fx, recent_only=5, cap=5):
    """H2H goals per game; only the most recent meetings are used."""
    ms = ((fx["stats"].get("h2h") or {}).get("matches") or [])[:recent_only]
    tot, n = 0, 0
    for m in ms:
        g, a = _num(m.get("home_goals")), _num(m.get("away_goals"))
        if g is None or a is None:
            continue
        tot += min(g, cap) + min(a, cap)
        n += 1
    return (tot / n if n else None), n


def build(fx, e, prof, slate, calib=1.0, ci_widen=0.0):
    ct = e["ctype"]
    env = prof["lam"]
    share = prof["share"]
    lam_h_ref, lam_a_ref = env * share, env * (1 - share)

    rh, ra = team_rates(fx, "home"), team_rates(fx, "away")
    a_h, n_ah = weighted_rate(rh["scored"])
    d_h, n_dh = weighted_rate(rh["conceded"])
    a_a, n_aa = weighted_rate(ra["scored"])
    d_a, n_da = weighted_rate(ra["conceded"])

    IA, n1 = shrunk_index(a_h, lam_h_ref, n_ah)
    IDa, n2 = shrunk_index(d_a, lam_h_ref, n_da)
    IAa, n3 = shrunk_index(a_a, lam_a_ref, n_aa)
    IDh, n4 = shrunk_index(d_h, lam_a_ref, n_dh)

    have_team = all(x is not None for x in (IA, IDa, IAa, IDh))
    IA, IDa, IAa, IDh = [1.0 if x is None else x for x in (IA, IDa, IAa, IDh)]
    lh = lam_h_ref * IA * IDa
    la = lam_a_ref * IAa * IDh
    tot_raw = lh + la
    mod_share = lh / tot_raw if tot_raw > 0 else 0.5

    adj, notes = 1.0, []
    pv = fx["stats"].get("possessionValue") or {}
    sot = []
    for side in ("home", "away"):
        s = _num((pv.get(side) or {}).get("shots_on_target_avg"))
        if s is not None:
            sot.append(s)
    if len(sot) == 2 and slate["sot_median"]:
        ratio = (sum(sot) / 2.0) / slate["sot_median"]
        f = min(1.12, max(0.90, 1.0 + 0.10 * (ratio - 1.0)))
        adj *= f
        notes.append(["tempo", round(f, 3), round(sum(sot) / 2.0, 1)])

    h2h_gpg, h2h_n = h2h_rates(fx)
    if h2h_gpg is not None and h2h_n >= 3:
        f = min(1.12, max(0.90, 1.0 + 0.15 * (h2h_gpg / env - 1.0)))
        adj *= f
        notes.append(["h2h", round(f, 3), round(h2h_gpg, 2)])

    if ct["cup"]:
        adj *= 0.93
        notes.append(["cup_type", 0.93, None])
    if e["motiv"].get("dead_rubber_risk"):
        adj *= 0.89
        notes.append(["dead_rubber", 0.89, None])
    if e["motiv"].get("relegation_battle") and not e["motiv"].get("mismatch"):
        adj *= 0.94
        notes.append(["six_pointer", 0.94, None])
    cong = fx["stats"].get("congestion") or {}
    rests = [r for r in (_num((cong.get(s) or {}).get("rest_days")) for s in ("home", "away")) if r is not None]
    if rests and min(rests) <= 2:
        adj *= 0.97
        notes.append(["short_rest", 0.97, min(rests)])

    lam_model = tot_raw * adj * calib

    # guardrail 1: small samples can blow the multiplicative rating up.
    # the independent model may not move more than +38% / -28% from the market level.
    clamp = None
    lam_mkt0 = e["lam_mkt"] or slate["lam"]
    hi, lo = lam_mkt0 * 1.38, lam_mkt0 * 0.72
    if lam_model > hi:
        lam_model, clamp = hi, "hi"
    elif lam_model < lo:
        lam_model, clamp = lo, "lo"

    q = 0.0
    sd = fx["stats"].get("standings") or {}
    if all((_num((sd.get(s) or {}).get("played")) or 0) >= 5 for s in ("home", "away")):
        q += 0.30
    if have_team and min(n_ah, n_aa, n_dh, n_da) >= 3:
        q += 0.20
    if (fx["stats"].get("overunder") or {}).get("home"):
        q += 0.15
    if len(sot) == 2:
        q += 0.15
    if h2h_n >= 3:
        q += 0.10
    rg = fx["stats"].get("recentGoals") or {}
    if all((_num((rg.get(s) or {}).get("n")) or 0) >= 5 for s in ("home", "away")):
        q += 0.10
    w = min(0.70, max(0.25, 0.25 + 0.45 * q))
    if ci_widen:
        # directive: rolling data unavailable -> widen confidence intervals
        w = max(0.25, w - ci_widen)

    # guardrail 2: when the independent model sits far above the pooled history of
    # both teams, trust the team data less.
    obs = e.get("observed") or {}
    hist_gap = None
    if obs.get("mean") is not None and lam_model > obs["mean"] + 1.0:
        w = max(0.25, w - 0.10)
        hist_gap = round(lam_model - obs["mean"], 2)

    lam_mkt = e["lam_mkt"] or slate["lam"]
    lam_final = w * lam_model + (1 - w) * lam_mkt
    ratio = w * mod_share + (1 - w) * (e["home_share"] or slate["share"])

    k = e["k_mkt"] or prof["k"] or slate["k"]
    var_mult = 1.0
    if ct["women"]:
        var_mult *= 1.10
    if ct["youth"]:
        var_mult *= 1.18
    k_eff = max(2.5, k / var_mult)

    pm = nb_probs(lam_final, k_eff)
    pk = nb_probs(lam_mkt, k_eff)

    p15 = price_over(1.5, fx["odds"])
    p25 = price_over(2.5, fx["odds"])
    ao3 = price_over(3.0, fx["odds"])
    ev15 = round(pm["o15"] * (p15 - 1) - (1 - pm["o15"]), 4) if p15 else None
    ev25 = round(pm["o25"] * (p25 - 1) - (1 - pm["o25"]), 4) if p25 else None
    evao3 = round(pm["win"] * (ao3 - 1) - pm["loss"], 4) if ao3 else None

    fl = directive_flags(fx, prof, slate, a_h, d_h, a_a, d_a, lam_mkt, e["motiv"])

    return {
        "slug": fx["slug"], "fixture": fx["teams"], "competition": fx["competition"],
        "kickoff": fx["kickoff"], "status": fx["status"], "venue": (fx["stats"].get("venue") or {}),
        "lam_mkt": round(lam_mkt, 3), "lam_model": round(lam_model, 3), "lam": round(lam_final, 3),
        "lam_h": round(lam_final * ratio, 3), "lam_a": round(lam_final * (1 - ratio), 3),
        "w_model": round(w, 3), "k": round(k_eff, 1), "var_mult": var_mult, "quality": round(q, 2),
        "clamp": clamp, "hist_gap": hist_gap,
        "o15": round(pm["o15"] * 100, 1), "o25": round(pm["o25"] * 100, 1),
        "ao3_win": round(pm["win"] * 100, 1), "ao3_push": round(pm["push"] * 100, 1),
        "ao3_loss": round(pm["loss"] * 100, 1),
        "mk_o15": round(pk["o15"] * 100, 1), "mk_o25": round(pk["o25"] * 100, 1),
        "mk_win": round(pk["win"] * 100, 1), "mk_push": round(pk["push"] * 100, 1),
        "mk_loss": round(pk["loss"] * 100, 1),
        "price_o15": p15, "price_o25": p25, "price_ao3": ao3,
        "ev_o15": ev15, "ev_o25": ev25, "ev_ao3": evao3,
        "p_mkt_o15": round((e["p_mkt_o15"] or 0) * 100, 1), "p_mkt_o25": round((e["p_mkt_o25"] or 0) * 100, 1),
        "observed": e["observed"],
        "profile": {kk: prof[kk] for kk in ("n", "lam", "share", "k", "ou25_obs", "ou35_obs", "btts_obs", "ou_samples", "market_lam_raw")},
        "ctype": ct, "motiv": e["motiv"], "adj": notes,
        "supremacy": e["supremacy"], "home_share": e["home_share"],
        "flags_green": fl["green"], "flags_red": fl["red"], "flags_missing": fl["missing"],
    }
