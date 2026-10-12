"""§18 (METHOD_VERSION 2026-10-12.2): the eleven daily booking slips and the DC12 draw-risk screen.

Written from docs/method/ORACLE_METHOD.md §18.1–§18.5 and contract/method_params.json only.
"""

from __future__ import annotations

import hashlib
import math

from . import method as mt
from .data import num, parse_iso
from .devig import shin_two_way, fair_two_way

KINDS_DEFAULT = ("ELITE", "GOALS_RICH", "OVER15", "AH", "INSURANCE", "MORNING", "EVENING", "LONGSHOTS",
                 "RANDOM", "GOALS_FAV", "DC12")
LOW_FLOOR_KINDS = ("OVER15", "GOALS_FAV")      # §18.1 / §18.3: odds floor slips10.low_odds_floor
CAP_FREE_KINDS = ("OVER15", "GOALS_FAV")        # §18.1: single-market-family slips, no per-type cap
G_ZERO_KINDS = ("OVER15", "RANDOM", "GOALS_FAV")  # §18.1: only g >= 0 (DC12: dc12.g_min)

# §18.2 market sets by universe row id
OVER15_IDS = frozenset({"ou_o15", "ou_o2", "bhu15_no"})
INSURANCE_IDS = frozenset({"shdc_12", "shdc_1x", "shdc_x2", "sh_d", "bhu15_no", "orh25", "ora25",
                           "dc_1x", "dc_x2", "dc_12", "dnb_h", "dnb_a", "x12_h", "x12_d"})
# §18.2 slip 3 / slip 10 markets that the low-odds extension scores below gates.odds_min.
EXTENSION_IDS = ("ou_o15", "ou_o2", "bhu15_no", "tth_o05", "tta_o05", "ou_o05")

DESCRIPTIONS = {
    "ELITE": "Elite Gate: every applicable group green, p_vote >= 0.70, g >= 0.05, odds <= 1.65",
    "GOALS_RICH": "Goal markets (Over 2.5/3/3.5, team-total Overs) in goal-rich fixtures",
    "OVER15": "Over 1.5 / Asian Over 2.0 / Both Halves Under 1.5 - No in goal-rich fixtures (floor 1.01)",
    "AH": "Asian Handicap rungs",
    "INSURANCE": "Double-chance style cover: DC, DNB, 1X2, 2nd-half DC/1X2 Draw, BHU1.5 No, X or Over Yes",
    "MORNING": "Kick-off 10:00-14:00 UTC",
    "EVENING": "Kick-off from 14:00 UTC",
    "LONGSHOTS": "Odds 1.60 and above",
    "RANDOM": "Deterministic weighted random draw (sha256)",
    "GOALS_FAV": "Low-odds goal legs (< 1.20) where the favourite or the match is expected to score",
    "DC12": "Double Chance Home or Away after the draw-risk screen",
}


def kinds(P):
    """§18.2 slip keys in params order; the §20 CORNERS key only when `slips.twelve` is on."""
    S = P.get("slips") or {}
    return tuple(k for k in (S.get("kinds") or KINDS_DEFAULT) if k != "CORNERS" or S.get("twelve"))


# ---------------------------------------------------------------------------
# Fixture-level helpers
# ---------------------------------------------------------------------------

def fixture_lambdas(r, disp):
    """§18.2 slip 10 / §18.5 C2: λ = mean of the applicable (voting) families' calibrated λ."""
    fams = [f for n, f in r["fams"].items() if n not in disp and n != "Context"]
    if not fams:
        return None, None
    return sum(f["lh"] for f in fams) / len(fams), sum(f["la"] for f in fams) / len(fams)


def _x12_shin(mk, P):
    x = mk.get(("1X2", "")) or {}
    if not all(x.get(d) for d in ("Home", "Draw", "Away")):
        return None
    return {d: mt._shin_n_way(x, d, P) for d in ("Home", "Draw", "Away")}


def fair_draw(r, P):
    f = _x12_shin(r["mk"], P)
    return None if f is None else f["Draw"]


def _h2h_meetings(ev, P, now_ts):
    """§3.6 window + §16.8 orientation: meetings that count for H2H, newest first."""
    F = P["families"]
    stop = set(P["labels"]["h2h_name_stopwords"])
    home, away = ev.get("home") or "", ev.get("away") or ""
    window = F["h2h_max_years"] * 365 * 86400
    out = []
    for m in mt._g(ev, "stats", "h2h", "matches") or []:
        uts = num(m.get("uts"))
        if uts is None or now_ts - uts > window:
            continue
        hg, ag = num(m.get("home_goals")), num(m.get("away_goals"))
        if hg is None or ag is None:
            continue
        if mt.h2h_orient(m.get("home_team"), m.get("away_team"), home, away, stop) == 0:
            continue
        out.append((uts, hg, ag))
    out.sort(key=lambda t: -t[0])
    return out


def dc12_screen(r, P, now_ts, disp, devig="shin"):
    """§18.5 C1..C5. Each check is 'pass' | 'fail' | 'na' (not evaluable); passed = no evaluable
    check fails and >= min_evaluable are evaluable. score = number of passing checks."""
    D = P["dc12"]
    ev, mk = r["ev"], r["mk"]
    chk = {}
    x = mk.get(("1X2", "")) or {}
    od = x.get("Draw")
    chk["C1"] = "na" if not od else ("pass" if od >= D["draw_odds_min"] else "fail")
    lh, la = fixture_lambdas(r, disp)
    ou = mk.get(("Over/Under", "total=2.5")) or {}
    if devig == "shin":
        fo = shin_two_way(ou.get("Over 2.5"), ou.get("Under 2.5"), P["devig"]["z_tol"], P["devig"]["max_iter"])
    else:
        fo = fair_two_way(ou.get("Over 2.5"), ou.get("Under 2.5"))
    if lh is None and fo is None:
        chk["C2"] = "na"
    else:
        hi = (lh is not None and lh + la > D["total_lambda_min"]) or (fo is not None and fo >= D["fair_over25_min"])
        chk["C2"] = "pass" if hi else "fail"
    meet = _h2h_meetings(ev, P, now_ts)
    if len(meet) < D.get("h2h_min_meetings", P["families"]["h2h_min_meetings"]):
        chk["C3"] = "na"
    else:
        draws = sum(1 for _, hg, ag in meet[: D["h2h_last_n"]] if hg == ag)
        chk["C3"] = "pass" if draws <= D["h2h_draws_max"] else "fail"
    rn, rmin = P["families"]["recent_n"], P["minimums"]["recent_records_min"]
    c4 = "pass"
    for side in ("home", "away"):
        rows = [(num(x_.get("gf")), num(x_.get("ga"))) for x_ in mt.recent_rows(ev, side, rn)]
        rows = [t for t in rows if t[0] is not None and t[1] is not None]
        if len(rows) < rmin:
            c4 = "na"
            break
        if sum(1 for a, b in rows if a == b) > D["recent_draws_max"]:
            c4 = "fail"
    chk["C4"] = c4
    f = _x12_shin(mk, P)
    chk["C5"] = "na" if f is None else ("pass" if max(f["Home"], f["Away"]) >= D["favourite_fair_min"] else "fail")
    ev_n = sum(1 for v in chk.values() if v != "na")
    passed = ev_n >= D["min_evaluable"] and not any(v == "fail" for v in chk.values())
    return {"checks": chk, "score": sum(1 for v in chk.values() if v == "pass"), "passed": passed}


def draw_vote(screen) -> str:
    """§18.5 evidence group "Draw": GREEN iff the screen passes, OPPOSING iff any evaluable check
    among C1–C4 fails, else NEUTRAL."""
    if screen["passed"]:
        return "green"
    if any(screen["checks"].get(k) == "fail" for k in ("C1", "C2", "C3", "C4")):
        return "opposing"
    return "neutral"


# ---------------------------------------------------------------------------
# Slips (§18.1 / §18.2)
# ---------------------------------------------------------------------------

def _tier_rank(c):
    return 2 if c.get("strong") else (1 if c.get("supported") else 0)


def t_key(r, c):
    """§18.1 tie-break chain T (ascending sort key)."""
    gr = {"A": 2, "B": 1}.get(r.get("goal_rich_tier"), 0)
    return (-c["vg"], c["odds"], -gr, -(1 if r.get("senior") else 0), -c["edge_vote"], -c["ev"], -_tier_rank(c),
            str(r["eventId"]))


def random_u(date, eid, type_key):
    h = hashlib.sha256(f"{date}|{eid}|{type_key}".encode("utf-8")).hexdigest()[:13]
    u = int(h, 16) / 16 ** 13
    return min(1 - 1e-12, max(1e-12, u))


def random_key(date, r, c):
    w = c["fair"] * (1 + c["vg"] / c["va"])
    u = random_u(date, r["eventId"], c["type_key"])
    return math.log(u) / w, u, w


def kickoff_hm(ev):
    """Minutes after 00:00 UTC of the kickoff (time of day), or None."""
    try:
        t = parse_iso(ev.get("kickoff_utc"))
    except (TypeError, ValueError, AttributeError):
        return None
    return t.hour * 60 + t.minute + t.second / 60


def _hm(s):
    h, m = s.split(":")
    return int(h) * 60 + int(m)


def is_goal_over(c) -> bool:
    """§18.1 goal markets: Over/Under Over lines and Home/Away team-total Over lines."""
    return c["cat"] in mt.GOAL_TOTAL_CATS and str(c["side"]).startswith("Over")


def _line(side):
    try:
        return float(str(side).split()[-1])
    except ValueError:
        return None


def qualifies(kind, r, c, P, ctx) -> bool:
    """Slip-specific rule (§18.2) on top of the shared pool rules (§18.1)."""
    G_ = P["gates"]
    S = P["slips"]
    o, g = c["odds"], c["edge_vote"]
    gmin = S.get("gate_g_min", G_["edge_min"])
    lo = S["low_odds_floor"] if kind in LOW_FLOOR_KINDS else G_["odds_min"]
    if not (lo <= o <= G_["odds_max"]):
        return False
    if kind == "ELITE":
        E = S["elite"]
        return (c["va"] >= E["min_applicable"] and c["vg"] == c["va"] and c["vo"] == 0
                and c["p_vote"] >= E["p_vote_min"] and g >= E["g_min"] and g >= gmin and o <= E["odds_max"])
    if kind == "GOALS_RICH":
        if not r.get("goal_rich") or g < gmin or not is_goal_over(c):
            return False
        if c["cat"] == "Over/Under":
            return _line(c["side"]) in [float(x) for x in S["goals_rich"]["over_lines"]]
        return True  # team-total Over, any offered line
    if kind == "OVER15":
        return bool(r.get("goal_rich")) and c["market_id"] in OVER15_IDS and g >= S["over15"]["g_min"]
    if kind == "AH":
        return c["cat"] == "Asian Handicap" and g >= gmin
    if kind == "INSURANCE":
        return c["market_id"] in INSURANCE_IDS and g >= gmin
    if kind in ("MORNING", "EVENING"):
        hm = ctx["hm"]
        if hm is None or g < gmin:
            return False
        if kind == "MORNING":
            return _hm(S["morning"]["start_utc"]) <= hm < _hm(S["morning"]["end_utc"])
        return hm >= _hm(S["evening"]["start_utc"])
    if kind == "LONGSHOTS":
        return o >= S["longshots"]["odds_min"] and g >= gmin
    if kind == "RANDOM":
        return g >= S["random"]["g_min"]
    if kind == "GOALS_FAV":
        GF = S["goals_fav"]
        lh, la = ctx["lam"]
        if lh is None or g < GF["g_min"] or o >= GF["odds_max_exclusive"]:
            return False
        if not (max(lh, la) > GF["lambda_fav_min"] or lh + la > GF["lambda_total_min"]):
            return False
        fav = "tth_o05" if lh > la else "tta_o05"  # spec: the side with the larger λ (a tie -> away)
        return c["market_id"] in ("ou_o15", "ou_o05", fav)
    if kind == "DC12":
        D = P["dc12"]
        sc = c.get("dc12_screen")
        return (c["market_id"] == "dc_12" and sc is not None and sc["passed"] and o > D["odds_min_exclusive"]
                and g >= D["g_min"])
    raise ValueError(kind)


def rank_key(kind, r, c, ctx):
    T = t_key(r, c)
    g = c["edge_vote"]
    if kind == "ELITE":
        return (c["odds"], -g) + T
    if kind in ("GOALS_RICH", "OVER15", "GOALS_FAV"):
        return T
    if kind == "AH":
        return (-g, c["odds"], str(r["eventId"]))
    if kind == "INSURANCE":
        return (c["odds"], -g, str(r["eventId"]))
    if kind in ("MORNING", "EVENING", "LONGSHOTS"):
        return (-g,) + T
    if kind == "RANDOM":
        return (-random_key(ctx["date"], r, c)[0], str(r["eventId"]))
    if kind == "DC12":
        fd = ctx["fair_draw"]
        return (math.inf if fd is None else fd,) + T
    raise ValueError(kind)


def cap_exempt(kind, c, P) -> bool:
    """§18.1: slips 3 and 10 have no per-type cap; goal markets and DC 'Home or Away' (FT) never count."""
    if kind in CAP_FREE_KINDS:
        return True
    if kind == "AH" and (P["slips"].get("ah") or {}).get("uncapped"):  # §18.1: the AH slip fills up to 39
        return True
    if P["caps"].get("goal_markets_uncapped") and mt.is_goal_market(c["cat"], c["side"], c.get("market_id"),
                                                                     (c.get("book_as") or {}).get("market_name")):
        return True
    return bool(P["caps"].get("dc12_uncapped")) and c["cat"] == "Double Chance" and c["side"] == "Home or Away"


def in_pool(c, P) -> bool:
    """§18.1 shared pool rules (odds window is slip-specific, in `qualifies`)."""
    return (not c["restricted"]) and c["selectable"] and abs(c["edge_vote"]) <= P["gates"]["veto_abs_gap"]


def leg_record(kind, r, c, ctx):
    leg = {"eventId": r["eventId"], "type_key": c["type_key"], "cat": c["cat"], "side": c["side"],
           "market_id": c["market_id"], "cap_type": c["cap_type"], "odds": c["odds"], "fair": c["fair"],
           "p": c["p"], "p_vote": c["p_vote"], "g": c["edge_vote"], "ev": c["ev"],
           "tier": "STRONG" if c.get("strong") else ("SUPPORTED" if c.get("supported") else None),
           "green_groups": c["vg"], "applicable_groups": c["va"], "kickoff_utc": r["ev"].get("kickoff_utc")}
    if kind == "RANDOM":
        k, u, w = random_key(ctx["date"], r, c)
        leg.update(random_u=u, random_weight=w, random_key=k)
    if kind == "DC12":
        leg.update(fair_draw=ctx["fair_draw"], dc12_screen=c.get("dc12_screen"))
    return leg


def build_eleven(analysed, P, prof, now_iso, disp):
    """§18.2: -> (slips {kind: [leg]}, slips_meta {kind: {...}})."""
    lim = P["caps"]["max_picks"]
    cmax = P["caps"]["max_same_market_per_slip"]
    caps_on = prof["type_caps"]
    date = now_iso[:10]
    ctxs = {}
    for r in analysed:
        ctxs[r["eventId"]] = {"date": date, "hm": kickoff_hm(r["ev"]), "lam": fixture_lambdas(r, disp),
                              "fair_draw": fair_draw(r, P)}
    slips, meta = {}, {}
    for kind in kinds(P):
        if kind == "CORNERS":  # §20: its own candidates (r["corners"]), ranking and leg record
            from .slips20 import build_slip
            slips[kind], meta[kind] = build_slip(analysed, P)
            continue
        best = []
        for r in analysed:
            ctx = ctxs[r["eventId"]]
            cs = [c for c in list(r["cands"]) + list(r.get("xcands") or [])
                  if in_pool(c, P) and qualifies(kind, r, c, P, ctx)]
            if not cs:
                continue
            c = min(cs, key=lambda c_: rank_key(kind, r, c_, ctx))
            best.append((rank_key(kind, r, c, ctx), r, c))
        best.sort(key=lambda t: t[0])
        out, counts = [], {}
        for _, r, c in best:
            if len(out) >= lim:
                break
            if caps_on and not cap_exempt(kind, c, P):
                ct = c["cap_type"]
                if counts.get(ct, 0) >= cmax:
                    continue
                counts[ct] = counts.get(ct, 0) + 1
            out.append(leg_record(kind, r, c, ctxs[r["eventId"]]))
        slips[kind] = out
        meta[kind] = slip_meta(kind, out, P)
    return slips, meta


def slip_meta(kind, legs, P):
    """§18.4 {max_legs, legs, fair_joint, p_joint, total_odds, description}; products None when empty."""
    fj = pj = to = None
    if legs:
        fj = pj = to = 1.0
        for leg in legs:
            fj *= leg["fair"]
            pj *= leg["p"]
            to *= leg["odds"]
    return {"max_legs": P["caps"]["max_picks"], "legs": len(legs), "fair_joint": fj, "p_joint": pj,
            "total_odds": to, "description": DESCRIPTIONS.get(kind, kind)}
