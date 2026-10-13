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
GROUPS = ("Recent5", "SeasonTable")  # §20.2 table order
# §20.4 (market name, subject, market_id prefix, line list key)
MARKETS = (("Corners - Over/Under", "T", "cor_t_o", "total_lines"),
           ("Home Team Total Corners", "H", "cor_h_o", "team_lines"),
           ("Away Team Total Corners", "A", "cor_a_o", "team_lines"))
DESCRIPTION = "Corners Only: corners-rich fixtures, the corner Over (total / home / away) with the most green groups"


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
    """§20.2: {group: {lh, la, lt, w, n_home, n_away}} for the applicable groups only."""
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
    ch, ca = num(mt._g(st, "possessionValue", "home", "corners_avg")), num(mt._g(st, "possessionValue", "away", "corners_avg"))
    ph, pa = num(mt._g(st, "standings", "home", "played")), num(mt._g(st, "standings", "away", "played"))
    if ch is not None and ca is not None and ph is not None and pa is not None and ph >= ms and pa >= ms:
        lh, la = clamp(ch), clamp(ca)
        out["SeasonTable"] = {"lh": lh, "la": la, "lt": lh + la, "w": S["season_weight"], "n_home": ph, "n_away": pa}
    return out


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


def _nearest_total(qs, line):
    """§20.8 WP6 (mirror): the qualifying total-line Over at the same line when
    offered, else the nearest line (ties by K_c, canonical first)."""
    tots = [c for c in qs if c.get("subject") == "T"]
    if not tots:
        return None
    try:
        base = float(line)
    except (TypeError, ValueError):
        return choose(tots)
    gap = min(abs(float(c.get("line")) - base) for c in tots)
    return choose([c for c in tots if abs(float(c.get("line")) - base) == gap])


def _lam(g, subj):
    return {"T": g["lt"], "H": g["lh"], "A": g["la"]}[subj]


def score_fixture(r, P, devig, recal, w_c):
    """§20.3–§20.7 for one analysed fixture. `recal` = the class-C vote map (§16.4/§19.1),
    `w_c` = the class-C shrink weight (§17.2) or None (p_val = p_raw)."""
    S = P["corners"]["slip"]
    G_ = P["gates"]
    Fl = P["flags"]
    ev, mk = r["ev"], r["mk"]
    grp = corner_groups(ev, P)
    app = [k for k in GROUPS if k in grp]
    E = (sum(grp[k]["lt"] for k in app) / len(app)) if app else None
    eligible = len(app) >= S["min_groups"] and E >= S["rich_min_total"]
    if not app:
        reason = "no corner data"
    elif len(app) < S["min_groups"]:
        reason = "corner data incomplete"
    elif not eligible:
        reason = "not corners rich"
    else:
        reason = None
    cands = []
    if app:
        for order, row in enumerate(candidate_rows(P)):
            m = mk.get((row["name"], row["spec"])) or {}
            o, ou = m.get(row["sel"]), m.get(row["partner"])
            if not o or not ou:
                continue
            fair_prop = fair_two_way(o, ou)
            fair = shin_two_way(o, ou, P["devig"]["z_tol"], P["devig"]["max_iter"]) if devig == "shin" else fair_prop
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
            elif not (S["odds_min"] <= o <= G_["odds_max"]):
                why = "b"
            elif not (len(green) >= S["min_green_groups"] and len(opp) <= S["max_opposing"]):
                why = "c"
            elif not g >= S["g_min"]:
                why = "d"
            elif not abs(g) <= G_["veto_abs_gap"]:
                why = "e"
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
                "group_share": len(green) / len(app), "qualifies": why is None, "why_not": why})
    if eligible and not cands:
        reason = "no corner market"
    fh, fa = _fav_fairs(mk, P)
    return {"eligible": eligible, "reason": reason, "expected_total": E, "groups": grp, "candidates": cands,
            "fav_fair_home": fh, "fav_fair_away": fa}


def k_c(c):
    """§20.8 (descending): most green groups, share, lowest odds, p_vote."""
    return (len(c["green_groups"]), c["group_share"], -c["odds"], c["p_vote"])


def choose(cands):
    """§20.8: max K_c over the qualifying candidates; ties -> earlier canonical row."""
    best = None
    for c in cands:
        if c["qualifies"] and (best is None or k_c(c) > k_c(best)):
            best = c
    return best


def leg_record(r, c, E):
    return {"eventId": r["eventId"], "type_key": c["type_key"], "market_id": c["market_id"], "cap_type": c["cap_type"],
            "tier": "STRONG", "odds": c["odds"], "fair": c["fair"], "p": c["p"], "p_vote": c["p_vote"], "g": c["g"],
            "kickoff_utc": r["ev"].get("kickoff_utc"), "book_as": dict(c["book_as"]),
            "green_groups": list(c["green_groups"]), "expected_total": E}


def slip_order_key(eid, c):
    """§20.9 ascending."""
    return (-len(c["green_groups"]), -c["group_share"], c["odds"], -c["g"], -c["p_vote"], str(eid))


def build_slip(analysed, P):
    """§20.8–§20.10 -> (legs, slips_meta). WP6 (mirror): a favorite-backed team
    line reroutes to the qualifying total-line Over (same line when offered,
    else nearest); a favorite with no qualifying total yields no leg
    (`team_vs_total.reason = GAME_STATE` on the corners block). Missing 1X2
    book = rule na."""
    maxf = _fav_max(P)
    chosen = []
    for r in analysed:
        cr = r.get("corners")
        if not cr or not cr["eligible"]:
            continue
        c = choose(cr["candidates"])
        if c is None:
            continue
        rerouted_from = None
        if c.get("subject") in ("H", "A"):
            fav = cr.get("fav_fair_home") if c["subject"] == "H" else cr.get("fav_fair_away")
            if fav is not None and fav >= maxf:
                qs = [x for x in cr["candidates"] if x.get("qualifies")]
                alt = _nearest_total(qs, c.get("line"))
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
            chosen.append((slip_order_key(r["eventId"], c), r, c, rerouted_from))
        else:
            chosen.append((slip_order_key(r["eventId"], c), r, c, None))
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
