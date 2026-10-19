"""§20 (METHOD_VERSION 2026-10-12.3): the Corners Only slip (key CORNERS).

Written from docs/method/ORACLE_METHOD.md §20.1–§20.11 and contract/method_params.json
(`corners.slip`, `slips.twelve`, `reference_profile.corners_slip`) only.
WP6 team-vs-total game-state rule (§20.8, `corners.fav_fair_max`) is mirrored
from tools/oracle_engine/corners_slip.py in `build_slip` only.
"""

from __future__ import annotations

from . import grid as gr
from . import method as mt
from .data import num
from .devig import fair_two_way, shin_book, shin_two_way

KIND = "CORNERS"
GROUPS = ("Recent5", "Recent10", "SeasonTable")  # §20.2 table order (+ §23.12 Recent10)
RECENT10_N = 10  # §23.12: Recent10 window (newest rows with corner counts)
# §20.4 (market name, subject, market_id prefix, line list key)
MARKETS = (("Corners - Over/Under", "T", "cor_t_o", "total_lines"),
           ("Home Team Total Corners", "H", "cor_h_o", "team_lines"),
           ("Away Team Total Corners", "A", "cor_a_o", "team_lines"))
DESCRIPTION = "Corners Only: corners-rich fixtures, the corner Over (total / home / away) with the most green groups"

# §23.11 D3 (2026-10-16.1) mirrors of engine constants: the league-average
# total-corner prior (``oracle_indep_model.CORNER_MU``) and the empirical-Bayes
# shrink K (``directive.SMALL_SAMPLE_K``) that a thin season table is shrunk with.
CORNER_MU = 9.5
SMALL_SAMPLE_K = 4


def g_fmt(L) -> str:
    return "%g" % L


def digits(L) -> str:
    return g_fmt(L).replace(".", "")


def candidate_rows(P) -> list:
    """§20.4 canonical order: total lines, then Home team lines, then Away team lines (each ascending)."""
    S = P["corners"]["slip"]
    out = []
    for name, subj, pfx, key in MARKETS:
        for L in sorted(float(x) for x in S[key]):
            out.append({"name": name, "subject": subj, "line": L, "market_id": pfx + digits(L),
                        "spec": "total=" + g_fmt(L), "sel": "Over " + g_fmt(L), "partner": "Under " + g_fmt(L),
                        "type_key": name + " Over " + g_fmt(L), "cap_type": name + "|total=" + g_fmt(L)})
    return out


def corner_groups(ev, P) -> dict:
    """§20.2: {group: {lh, la, lt, w, n_home, n_away}} for the applicable groups only.

    §23.11 D3 (2026-10-16.1): a thin season table (``min(played)`` below
    ``min_samples`` but at/above ``season_shrink_min_played``) is shrunk toward
    the per-team league mean ``CORNER_MU / 2`` with ``mt.shrink`` and
    down-weighted by ``n / min_samples`` (``shrunk=True``); at/above
    ``min_samples`` it keeps the raw averages at full weight; below
    ``season_shrink_min_played`` it still does not vote.
    """
    C = P["corners"]
    S = C["slip"]
    lo, hi = C["lambda_clamp"]
    ms = S["min_samples"]

    def clamp(x):
        return min(hi, max(lo, x))

    st = ev.get("stats") if isinstance(ev.get("stats"), dict) else {}
    out = {}
    rc, rca = mt._g(st, "recentCorners") or {}, mt._g(st, "recentCornersAgainst") or {}
    v = [num(rc.get("home")), num(rc.get("away")), num(rca.get("home")), num(rca.get("away"))]
    nh, na = num(mt._g(st, "recentGoals", "home", "n")), num(mt._g(st, "recentGoals", "away", "n"))
    if None not in v and nh is not None and na is not None and nh >= ms and na >= ms:
        lh, la = clamp((v[0] + v[3]) / 2), clamp((v[1] + v[2]) / 2)
        out["Recent5"] = {"lh": lh, "la": la, "lt": lh + la, "w": P["families"]["recent_weight"],
                          "n_home": nh, "n_away": na}
    # §23.12 (WS8) Recent10: the first RECENT10_N rows with numeric cf/ca of
    # stats.recentMatchDetails_long (lastx matches 6-30; the newest 5 belong to Recent5
    # and are skipped by the scraper), BOTH teams; same lambda convention as Recent5.
    means = []
    for side in ("home", "away"):
        rows_ = [(num(r.get("cf")), num(r.get("ca")))
                 for r in (mt._g(st, "recentMatchDetails_long", side) or []) if isinstance(r, dict)]
        rows_ = [r for r in rows_ if r[0] is not None and r[1] is not None][:RECENT10_N]
        if len(rows_) < RECENT10_N:
            means = None
            break
        means.append((sum(r[0] for r in rows_) / RECENT10_N, sum(r[1] for r in rows_) / RECENT10_N))
    if means:
        lh, la = clamp((means[0][0] + means[1][1]) / 2), clamp((means[1][0] + means[0][1]) / 2)
        out["Recent10"] = {"lh": lh, "la": la, "lt": lh + la, "w": S["recent10_weight"],
                           "n_home": RECENT10_N, "n_away": RECENT10_N}
    ch, ca = num(mt._g(st, "possessionValue", "home", "corners_avg")), num(mt._g(st, "possessionValue", "away", "corners_avg"))
    # §23.12 (E4): true corner sample is possessionValue.matches, standings.played the fallback.
    ph, pa = num(mt._g(st, "possessionValue", "home", "matches")), num(mt._g(st, "possessionValue", "away", "matches"))
    if ph is None or pa is None:
        ph, pa = num(mt._g(st, "standings", "home", "played")), num(mt._g(st, "standings", "away", "played"))
    if ch is not None and ca is not None and ph is not None and pa is not None:
        n = min(ph, pa)
        if n >= ms:
            lh, la, w, shr = clamp(ch), clamp(ca), S["season_weight"], False
        elif n >= S["season_shrink_min_played"]:
            lg = league_corners_avg(ev)                         # §23.12 (E4) shrink target
            mu = (lg if lg is not None and lg > 0 else CORNER_MU) / 2   # per-team mean; lg <= 0 = missing
            lh, la = clamp(mt.shrink(ch, ph, mu, SMALL_SAMPLE_K)), clamp(mt.shrink(ca, pa, mu, SMALL_SAMPLE_K))
            w, shr = S["season_weight"] * n / ms, True
        else:
            lh = None
        if lh is not None:
            out["SeasonTable"] = {"lh": lh, "la": la, "lt": lh + la, "w": w, "n_home": ph, "n_away": pa, "shrunk": shr}
    return out


def league_corners_avg(ev):
    """§23.12 (E4) the LEAGUE corner average per match (``stats.league.corners_avg``), or None."""
    blk = mt._g(ev, "stats", "league")
    if not isinstance(blk, dict):
        return None
    return num(blk.get("corners_avg"))


def _fav_fairs(mk, P):
    """§20.8 WP6 (mirror): (home, away) 1X2 Shin fairs, or (None, None) when the
    1X2 book is missing a priced outcome (rule na)."""
    b = mk.get(("1X2", "")) or {}
    r = shin_book([b.get("Home"), b.get("Draw"), b.get("Away")],
                  P["devig"]["z_tol"], P["devig"]["max_iter"])
    if r is None:
        return None, None
    return r[0][0], r[0][2]


def _fav_max(P):
    try:
        return float((P.get("corners") or {}).get("fav_fair_max", 0.60))
    except (TypeError, ValueError):
        return 0.60


def _nearest_total(qs, line, seven=False):
    """§20.8 WP6 (mirror): the qualifying total-line Over at the same line when
    offered, else the nearest line (ties by K_c, canonical first)."""
    tots = [c for c in qs if c.get("subject") == "T"]
    if not tots:
        return None
    try:
        base = float(line)
    except (TypeError, ValueError):
        return choose(tots, seven)
    gap = min(abs(float(c.get("line")) - base) for c in tots)
    return choose([c for c in tots if abs(float(c.get("line")) - base) == gap], seven)


def _lam(g, subj):
    return {"T": g["lt"], "H": g["lh"], "A": g["la"]}[subj]


def default_phi(P) -> float:
    """§23.6 dispersion: corners.slip.var_ratio clamped to var_ratio_clamp."""
    S = P["corners"]["slip"]
    try:
        phi = float(S.get("var_ratio", 1.20))
    except (TypeError, ValueError):
        phi = 1.20
    try:
        lo, hi = S.get("var_ratio_clamp", [1.0, 2.0])
        return min(float(hi), max(float(lo), phi))
    except (TypeError, ValueError):
        return phi


def corner_phi(P, state) -> float:
    """§23.6 phi: method_state corners_var_ratio.phi when its n >=
    var_ratio_fit_min_n, else the params default (clamped)."""
    S = P["corners"]["slip"]
    try:
        need = int(S.get("var_ratio_fit_min_n", 200))
    except (TypeError, ValueError):
        need = 200
    try:
        fit = (state or {}).get("corners_var_ratio") or {}
        n = fit.get("n")
        if n is not None and float(n) >= need and fit.get("phi") is not None:
            phi = float(fit["phi"])
            lo, hi = S.get("var_ratio_clamp", [1.0, 2.0])
            return min(float(hi), max(float(lo), phi))
    except (TypeError, ValueError, AttributeError):
        pass
    return default_phi(P)


def score_fixture(r, P, devig, recal, w_c, phi=None, seven=False):
    """§20.3–§20.7 for one analysed fixture. `recal` = the class-C vote map (§16.4/§19.1),
    `w_c` = the class-C shrink weight (§17.2) or None (p_val = p_raw).

    §23.6 (seven=True): negative-binomial Overs (phi = `phi` or the params
    default), NO odds floor, per-candidate game_state_ok flag (team lines fail
    it when the backed 1X2 Shin fair >= corners.fav_fair_max; missing book =
    na/ok). seven=False keeps the pre-2026-10-15.1 Poisson + odds floor so the
    engine parity test (pre-WS3 engine) still compares like with like."""
    S = P["corners"]["slip"]
    G_ = P["gates"]
    Fl = P["flags"]
    ev, mk = r["ev"], r["mk"]
    grp = corner_groups(ev, P)
    app = [k for k in GROUPS if k in grp]
    E = (sum(grp[k]["lt"] for k in app) / len(app)) if app else None
    eligible = len(app) >= S["min_groups"] and E >= S["rich_min_total"]
    # §23.12 (E4): the reason text also shows the league corner average when D4 provides it.
    lg = league_corners_avg(ev)
    suffix = f" (league corners/match {lg:g})" if lg is not None else ""
    if not app:
        reason = "no corner data" + suffix
    elif len(app) < S["min_groups"]:
        reason = "corner data incomplete" + suffix
    elif S.get("require_non_recent_group", True) and "SeasonTable" not in app:
        # D4 (2026-10-19.3): a Recent5/Recent10-only sample cannot carry a pick.
        reason = "needs a season-level corner group" + suffix
    elif not eligible:
        reason = "not corners rich" + suffix
    else:
        reason = None
    phi_eff = None
    negbin = False
    if seven:
        # §23.6 / P.corners.slip.distribution: "poisson" prices the Overs with
        # Poisson; anything else (default "negbin") with the negative binomial.
        negbin = str(S.get("distribution", "negbin")).lower() != "poisson"
        phi_eff = (default_phi(P) if phi is None else phi) if negbin else None
    fh, fa = _fav_fairs(mk, P)
    maxf = _fav_max(P)
    cands = []
    if app:
        # Pre-2026-10-15.1 (seven=False) the odds floor/ceiling was 1.25..3.20
        # (corners.slip.odds_min / gates.odds_max, both retired); the frozen
        # copies live at reference_profile.odds_min/odds_max. Seven: no floor.
        floor = ceil = None
        if not seven:
            floor, ceil = P["reference_profile"]["odds_min"], P["reference_profile"]["odds_max"]
        for order, row in enumerate(candidate_rows(P)):
            m = mk.get((row["name"], row["spec"])) or {}
            o, ou = m.get(row["sel"]), m.get(row["partner"])
            if not o or not ou:
                continue
            fair_prop = fair_two_way(o, ou)
            fair = shin_two_way(o, ou, P["devig"]["z_tol"], P["devig"]["max_iter"]) if devig == "shin" else fair_prop
            if negbin:
                per = {k: gr.nb_corners_over(max(_lam(grp[k], row["subject"]), 1e-6), row["line"], phi_eff)
                       for k in app}
            else:
                per = {k: gr.corners_over(max(_lam(grp[k], row["subject"]), 1e-6), row["line"]) for k in app}
            den = sum(grp[k]["w"] for k in app)
            p_raw = sum(grp[k]["w"] * per[k] for k in app) / den
            p_vote = recal(p_raw)
            pv = {k: recal(per[k]) for k in app}
            votes = {}
            for k in app:
                if pv[k] >= fair + Fl["green_margin"]:
                    votes[k] = "green"
                elif pv[k] <= fair - Fl["oppose_margin"]:
                    votes[k] = "opposing"
                else:
                    votes[k] = "neutral"
            green = [k for k in app if votes[k] == "green"]
            opp = [k for k in app if votes[k] == "opposing"]
            p_val = p_raw if w_c is None else mt.shrink_value(p_raw, fair, w_c, P)
            g = p_vote - fair
            why = None
            if not eligible:
                why = "a"
            elif not seven and not (floor <= o <= ceil):
                why = "b"
            elif not (len(green) >= S["min_green_groups"] and len(opp) <= S["max_opposing"]):
                why = "c"
            elif not g >= S["g_min"]:
                why = "d"
            elif not abs(g) <= G_["veto_abs_gap"]:
                why = "e"
            if seven and row["subject"] in ("H", "A"):
                fav = fh if row["subject"] == "H" else fa
                gs_ok = fav is None or fav < maxf
            else:
                gs_ok = True
            cands.append({
                "order": order, "market_id": row["market_id"], "cat": row["name"], "side": row["sel"],
                "subject": row["subject"], "line": row["line"], "type_key": row["type_key"],
                "cap_type": row["cap_type"], "market_name": row["name"], "specifier": row["spec"],
                "selection_desc": row["sel"],
                "book_as": {"market_name": row["name"], "specifier": row["spec"], "selection_desc": row["sel"], "odds": o},
                "odds": o, "fair": fair, "fair_prop": fair_prop, "p_raw": p_raw, "p_vote": p_vote, "p": p_val,
                "g": g, "ev": p_val * o - 1,
                "per_group": {k: {"p_raw": per[k], "p_vote": pv[k], "vote": votes[k]} for k in app},
                "groups": votes, "green_groups": green, "opposing_groups": opp,
                "group_share": len(green) / len(app), "qualifies": why is None, "why_not": why,
                "game_state_ok": gs_ok,
                "game_state_reason": None if gs_ok else "GAME_STATE"})
    if eligible and not cands:
        reason = "no corner market"
    return {"eligible": eligible, "reason": reason, "expected_total": E, "groups": grp, "candidates": cands,
            "fav_fair_home": fh, "fav_fair_away": fa}


def k_c(c, seven=False):
    """Corner choice key (descending).

    Pre-2026-10-15.1 (§20.8): most green groups, share, lowest odds, p_vote.
    Seven (§23.6 / A3 — odds appear in no live key): most green groups, share,
    g, p_vote. (On the seven path eligible corners all carry 2 green groups at
    share 1.0, so the seven form orders by g then p_vote — the same order the
    within-fixture R key gives corner candidates.)
    """
    if seven:
        return (len(c["green_groups"]), c["group_share"], c["g"], c["p_vote"])
    return (len(c["green_groups"]), c["group_share"], -c["odds"], c["p_vote"])


def choose(cands, seven=False):
    """§20.8: max K_c over the qualifying candidates; ties -> earlier canonical row."""
    best = None
    for c in cands:
        if c["qualifies"] and (best is None or k_c(c, seven) > k_c(best, seven)):
            best = c
    return best


def leg_record(r, c, E):
    return {"eventId": r["eventId"], "type_key": c["type_key"], "market_id": c["market_id"], "cap_type": c["cap_type"],
            "tier": "STRONG", "odds": c["odds"], "fair": c["fair"], "p": c["p"], "p_vote": c["p_vote"], "g": c["g"],
            "kickoff_utc": r["ev"].get("kickoff_utc"), "book_as": dict(c["book_as"]),
            "green_groups": list(c["green_groups"]), "expected_total": E}


def slip_order_key(eid, c, seven=False):
    """§20.9 ascending (seven: no odds leg, g decides after share)."""
    if seven:
        return (-len(c["green_groups"]), -c["group_share"], -c["g"], -c["p_vote"], str(eid))
    return (-len(c["green_groups"]), -c["group_share"], c["odds"], -c["g"], -c["p_vote"], str(eid))


def build_slip(analysed, P, seven=False):
    """§20.8–§20.10 -> (legs, slips_meta). WP6 (mirror): a favorite-backed team
    line reroutes to the qualifying total-line Over (same line when offered,
    else nearest); a favorite with no qualifying total yields no leg
    (`team_vs_total.reason = GAME_STATE` on the corners block). Missing 1X2
    book = rule na. seven=True threads the g-based choice/order (no odds)."""
    maxf = _fav_max(P)
    chosen = []
    for r in analysed:
        cr = r.get("corners")
        if not cr or not cr["eligible"]:
            continue
        c = choose(cr["candidates"], seven)
        if c is None:
            continue
        rerouted_from = None
        if c.get("subject") in ("H", "A"):
            fav = cr.get("fav_fair_home") if c["subject"] == "H" else cr.get("fav_fair_away")
            if fav is not None and fav >= maxf:
                qs = [x for x in cr["candidates"] if x.get("qualifies")]
                alt = _nearest_total(qs, c.get("line"), seven)
                if alt is None:
                    cr["team_vs_total"] = {"decision": "GAME_STATE", "reason": "GAME_STATE",
                                           "backed": c["subject"], "fav_fair": fav,
                                           "fav_fair_max": maxf, "line": c.get("line")}
                    continue
                rerouted_from = c["type_key"]
                cr["team_vs_total"] = {"decision": "REROUTED_TO_TOTAL", "backed": c["subject"],
                                       "fav_fair": fav, "fav_fair_max": maxf,
                                       "from_type_key": rerouted_from, "to_type_key": alt["type_key"]}
                c = alt
        if rerouted_from is not None:
            chosen.append((slip_order_key(r["eventId"], c, seven), r, c, rerouted_from))
        else:
            chosen.append((slip_order_key(r["eventId"], c, seven), r, c, None))
    chosen.sort(key=lambda t: t[0])
    legs = []
    for _, r, c, rerouted_from in chosen[: P["caps"]["max_picks"]]:
        leg = leg_record(r, c, r["corners"]["expected_total"])
        if rerouted_from is not None:
            leg["rerouted_from"] = rerouted_from
        legs.append(leg)
    return legs, slip_meta(legs, P)


def slip_meta(legs, P):
    fj = pj = to = None
    if legs:
        fj = pj = to = 1.0
        for x in legs:
            fj *= x["fair"]
            pj *= x["p"]
            to *= x["odds"]
    return {"max_legs": P["caps"]["max_picks"], "legs": len(legs), "n_legs": len(legs), "fair_joint": fj,
            "p_joint": pj, "total_odds": to, "description": DESCRIPTION, "book_by_default": True}


def record_out(cr, include_candidates=True):
    """§20.10 per-record `corners` block (verifier's own output)."""
    out = {"eligible": cr["eligible"], "reason": cr["reason"], "expected_total": cr["expected_total"],
           "groups": cr["groups"]}
    for k in ("fav_fair_home", "fav_fair_away", "team_vs_total"):
        if k in cr:
            out[k] = cr[k]
    if include_candidates:
        out["candidates"] = [{k: v for k, v in c.items() if k != "order"} for c in cr["candidates"]]
    return out
