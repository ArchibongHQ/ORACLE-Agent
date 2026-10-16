"""§18 (METHOD_VERSION 2026-10-12.2 + DC12 C6-C9): the eleven daily booking slips and the DC12 draw-risk screen.

Written from docs/method/ORACLE_METHOD.md §18.1–§18.5 and contract/method_params.json only.
DC12: C1-C9 screen (C6 recent combined goals, C7 scored/conceded 3/5, C8 combined draws + H2H
last5, C9 fair caps); Draw GREEN iff passed, OPPOSING iff C1-C4/C8 fails; slip ranks draw-fair
asc, 39 legs max, uncapped dc_12 type.

LEGACY (2026-10-15.1): the pre-§23 normative eleven-slip path. Neither live
profile reaches it (seven -> slips7/checks7; reference -> method.build_slips),
and the 2026-10-15.1 contract no longer carries the keys it reads (old `slips`
block, `dc12`, gates odds window, `caps.max_same_market_per_slip`); nothing here
runs at import time.
"""

from __future__ import annotations

import hashlib
import math

from . import method as mt
from .data import num, parse_iso
from .devig import shin_two_way, fair_two_way

KINDS_DEFAULT = ("ELITE", "GOALS_RICH", "OVER15", "AH", "INSURANCE", "MORNING", "EVENING", "LONGSHOTS",
                 "RANDOM", "GOALS_FAV", "DC12")
LOW_FLOOR_KINDS = ("OVER15", "GOALS_FAV", "DC12")      # §18.1 / §18.3: odds floor slips10.low_odds_floor; DC12 joins (two outcomes, natively short-priced, floor 1.01)
CAP_FREE_KINDS = ("OVER15", "GOALS_FAV")        # §18.1: single-market-family slips, no per-type cap
G_ZERO_KINDS = ("OVER15", "RANDOM", "GOALS_FAV")  # §18.1: only g >= 0 (DC12: dc12.g_min)

# §18.2 market sets by universe row id. WP1: OVER15 is Over 1.5 + Asian Over 2.0 only
# (BHU-No has its own slip); the low goal-rich Overs stay on GOALS_RICH only.
OVER15_IDS = frozenset({"ou_o15", "ou_o2"})
LOW_GOALRICH_OVER_IDS = frozenset({"ou_o05", "fh_o05"})
INSURANCE_IDS = frozenset({"shdc_12", "shdc_1x", "shdc_x2", "sh_d", "bhu15_no", "orh25", "ora25",
                           "dc_1x", "dc_x2", "dc_12", "dnb_h", "dnb_a", "x12_h", "x12_d"})
# §18.2 slip 3 / slip 10 markets that the low-odds extension scores below gates.odds_min.
# WP1: fh_o05 joins ou_o05 here (slip-pool-only below the single floor, unbounded above
# for non-goal-rich fixtures, mirroring the engine's generic low pool).
EXTENSION_IDS = ("ou_o15", "ou_o2", "bhu15_no", "tth_o05", "tta_o05", "ou_o05", "fh_o05", "dc_12")

DESCRIPTIONS = {
    "ELITE": "Elite Gate: every applicable group green, p_vote >= 0.70, g >= 0.05, odds <= 1.65, WP3 consistency pass, no cup fixtures; short or empty, never padded",
    "GOALS_RICH": "Goal markets (Over 2.5/3/3.5, team-total Overs) in goal-rich fixtures",
    "OVER15": "Over 1.5 / Asian Over 2.0 / Both Halves Under 1.5 - No in goal-rich fixtures (floor 1.01)",
    "AH": "Asian Handicap rungs",
    "INSURANCE": "Double-chance style cover: DC, DNB, 1X2, 2nd-half DC/1X2 Draw, BHU1.5 No, X or Over Yes",
    "MORNING": "Kick-off 10:00-14:00 UTC",
    "EVENING": "Kick-off from 14:00 UTC",
    "LONGSHOTS": "Odds 1.60-2.60, vote edge >= 5 pts, DQ >= 0.70; short or empty, never padded",
    "RANDOM": "Deterministic weighted random draw (sha256)",
    "GOALS_FAV": "Low-odds goal legs (< 1.20) where the favourite or the match is expected to score",
    "DC12": "Double Chance Home or Away after the draw-risk screen",
    "BHU15_NO": "Both Halves Under 1.5 - No with a vote edge >= 0.03",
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


def _dc12_raw_rows(ev, P):
    """Own recent-row reader for DC12 C6-C8: {side: [row dicts]} truncated to recent_n.
    Raw rows (missing gf/ga kept) for the row-count gate; valid pairs pooled for C6."""
    try:
        rn = int((P.get("families") or {}).get("recent_n", 5))
    except (TypeError, ValueError, AttributeError):
        rn = 5
    out = {}
    for side in ("home", "away"):
        try:
            rows = mt.recent_rows(ev, side, rn)
        except Exception:
            rows = []
        out[side] = list(rows or [])[:rn]
    return out


def _dc12_recent_pairs(ev, P):
    """Valid (gf, ga) pairs per side (numeric only), for the C6 mean pool."""
    raw = _dc12_raw_rows(ev, P)
    out = {}
    for side, rows in raw.items():
        pairs = []
        for x_ in rows:
            try:
                a, b = num((x_ or {}).get("gf")), num((x_ or {}).get("ga"))
            except Exception:
                a, b = None, None
            if a is not None and b is not None:
                pairs.append((a, b))
        out[side] = pairs
    return out


def _x12_fair(mk, P, devig):
    """1X2 Shin (devig shin) or proportional fairs, or None. Own fair reader per D20."""
    x = mk.get(("1X2", "")) or {}
    if not all(x.get(d) for d in ("Home", "Draw", "Away")):
        return None
    if devig == "shin":
        try:
            return _x12_shin(mk, P)
        except Exception:
            return None
    try:
        invs = [1.0 / x[d] for d in ("Home", "Draw", "Away")]
        tot = sum(invs)
        return dict(zip(("Home", "Draw", "Away"), [v / tot for v in invs]))
    except Exception:
        return None


def _dc12_c6(raw, P):
    """C6: pooled recent goals avg >= recent_goals_min (2.5, boundary passes).
    Needs >= recent_records_min ROWS per side (row count, not valid count); pools the
    valid (gf,ga) pairs across both sides; na when rows short or no valid scores."""
    D = P.get("dc12") or {}
    try:
        rmin = int((P.get("minimums") or {}).get("recent_records_min", 4))
    except (TypeError, ValueError, AttributeError):
        rmin = 4
    try:
        lo = float(D.get("recent_goals_min", 2.5))
    except (TypeError, ValueError):
        lo = 2.5
    if len(raw.get("home") or []) < rmin or len(raw.get("away") or []) < rmin:
        return "na"
    valid = []
    for side in ("home", "away"):
        for x_ in raw.get(side) or []:
            try:
                a, b = num((x_ or {}).get("gf")), num((x_ or {}).get("ga"))
            except Exception:
                a, b = None, None
            if a is not None and b is not None:
                valid.append((a, b))
    if not valid:
        return "na"
    return "pass" if sum(a + b for a, b in valid) / len(valid) >= lo else "fail"


def _dc12_c7(raw, P):
    """C7: each side scored>=3/5 (gf>0) and conceded>=3/5 (ga>0). Rows present but
    scoreless count as not scored (evaluable fail, not na); na only when rows short."""
    D = P.get("dc12") or {}
    try:
        rmin = int((P.get("minimums") or {}).get("recent_records_min", 4))
    except (TypeError, ValueError, AttributeError):
        rmin = 4
    try:
        s_min = int(D.get("recent_scored_min", D.get("scored_min", 3)))
    except (TypeError, ValueError):
        s_min = 3
    try:
        c_min = int(D.get("recent_conceded_min", D.get("conceded_min", 3)))
    except (TypeError, ValueError):
        c_min = 3
    if len(raw.get("home") or []) < rmin or len(raw.get("away") or []) < rmin:
        return "na"
    for side in ("home", "away"):
        scored = conceded = 0
        for x_ in raw.get(side) or []:
            try:
                a, b = num((x_ or {}).get("gf")), num((x_ or {}).get("ga"))
            except Exception:
                a, b = None, None
            if a is not None and a > 0:
                scored += 1
            if b is not None and b > 0:
                conceded += 1
        if scored < s_min or conceded < c_min:
            return "fail"
    return "pass"


def _dc12_c8(raw, P, meet):
    """C8: combined recent draws<=combined_draws_max (2) AND H2H last5 draws<=h2h_draws_max (1,
    owner 2026-10-14: relaxed from zero, matching C3's bar).
    Each half independently evaluable: recent needs >=rmin rows/side, H2H needs
    >=h2h_min_meetings (3, same gate as C3 via _h2h_meetings) with the draw count
    over the last h2h_last_n (5). na only when NEITHER half evaluable; else fail
    if any evaluable half fails, else pass (H2H alone suffices, recent alone
    can fail)."""
    D = P.get("dc12") or {}
    FAM = P.get("families") or {}
    try:
        rmin = int((P.get("minimums") or {}).get("recent_records_min", 4))
    except (TypeError, ValueError, AttributeError):
        rmin = 4
    try:
        last_n = int(D.get("h2h_last_n", 5))
    except (TypeError, ValueError):
        last_n = 5
    try:
        min_meet = int(D.get("h2h_min_meetings", FAM.get("h2h_min_meetings", 3)))
    except (TypeError, ValueError, AttributeError):
        min_meet = 3
    try:
        cmax = int(D.get("combined_draws_max", 1))
    except (TypeError, ValueError):
        cmax = 1
    rec_ok = len(raw.get("home") or []) >= rmin and len(raw.get("away") or []) >= rmin
    h2h_ok = meet is not None and len(meet) >= min_meet
    if not rec_ok and not h2h_ok:
        return "na"
    if rec_ok:
        combined = 0
        for side in ("home", "away"):
            for x_ in raw.get(side) or []:
                try:
                    a, b = num((x_ or {}).get("gf")), num((x_ or {}).get("ga"))
                except Exception:
                    a, b = None, None
                if a is not None and b is not None and a == b:
                    combined += 1
        if combined > cmax:
            return "fail"
    if h2h_ok:
        try:
            hmax = int(D.get("h2h_draws_max", 1))
        except (TypeError, ValueError):
            hmax = 1
        if sum(1 for _, hg, ag in meet[:last_n] if hg == ag) > hmax:
            return "fail"
    return "pass"


def _dc12_c9(mk, P, devig="shin"):
    """C9: fair draw <= draw_fair_max (0.28) AND max(home,away fair) <= fav_fair_max (0.62).
    Honours devig (shin vs proportional). FAIL-open: no 1X2 book -> 'na'."""
    D = P.get("dc12") or {}
    try:
        dmax = float(D.get("draw_fair_max", 0.28))
    except (TypeError, ValueError):
        dmax = 0.28
    try:
        fmax = float(D.get("fav_fair_max", 0.62))
    except (TypeError, ValueError):
        fmax = 0.62
    try:
        f = _x12_fair(mk, P, devig)
    except Exception:
        f = None
    if f is None:
        return "na"
    try:
        ok = f["Draw"] <= dmax and max(f["Home"], f["Away"]) <= fmax
    except (TypeError, KeyError):
        return "na"
    return "pass" if ok else "fail"


def dc12_screen(r, P, now_ts, disp, devig="shin"):
    """§18.5 C1..C9. Each check is 'pass' | 'fail' | 'na' (not evaluable); passed = no evaluable
    check fails and >= min_evaluable are evaluable. score = number of passing checks.
    C1-C5 as before (defensive defaults); C6 recent combined goals>=recent_goals_min;
    C7 each side scored>=3/5 and conceded>=3/5; C8 combined recent draws<=combined_draws_max
    AND H2H last5 draws==0; C9 fair draw<=draw_fair_max and max home/away fair<=fav_fair_max.
    FAIL-open on missing data (na, never fail)."""
    D = P.get("dc12") or {}
    FAM = P.get("families") or {}
    MIN = P.get("minimums") or {}
    DEV = P.get("devig") or {}
    draw_odds_min = D.get("draw_odds_min", 3.6)
    total_lambda_min = D.get("total_lambda_min", 2.5)
    fair_over25_min = D.get("fair_over25_min", 0.5)
    try:
        h2h_last_n = int(D.get("h2h_last_n", 5))
    except (TypeError, ValueError):
        h2h_last_n = 5
    h2h_min_meetings = D.get("h2h_min_meetings", FAM.get("h2h_min_meetings", 3))
    h2h_draws_max = D.get("h2h_draws_max", 1)
    recent_draws_max = D.get("recent_draws_max", 1)
    favourite_fair_min = D.get("favourite_fair_min", 0.5)
    min_evaluable = D.get("min_evaluable", 3)
    try:
        min_evaluable = int(min_evaluable)
    except (TypeError, ValueError):
        min_evaluable = 3
    try:
        zt, mi = DEV.get("z_tol", 1e-12), DEV.get("max_iter", 200)
    except AttributeError:
        zt, mi = 1e-12, 200
    ev, mk = r["ev"], r["mk"]
    chk = {}
    x = mk.get(("1X2", "")) or {}
    od = x.get("Draw")
    chk["C1"] = "na" if not od else ("pass" if od >= draw_odds_min else "fail")
    lh, la = fixture_lambdas(r, disp)
    ou = mk.get(("Over/Under", "total=2.5")) or {}
    if devig == "shin":
        fo = shin_two_way(ou.get("Over 2.5"), ou.get("Under 2.5"), zt, mi)
    else:
        fo = fair_two_way(ou.get("Over 2.5"), ou.get("Under 2.5"))
    if lh is None and fo is None:
        chk["C2"] = "na"
    else:
        hi = (lh is not None and lh + la > total_lambda_min) or (fo is not None and fo >= fair_over25_min)
        chk["C2"] = "pass" if hi else "fail"
    meet = _h2h_meetings(ev, P, now_ts)
    try:
        need = int(h2h_min_meetings)
    except (TypeError, ValueError):
        need = 3
    if len(meet) < need:
        chk["C3"] = "na"
    else:
        draws = sum(1 for _, hg, ag in meet[:h2h_last_n] if hg == ag)
        chk["C3"] = "pass" if draws <= h2h_draws_max else "fail"
    try:
        rn, rmin = FAM.get("recent_n", 5), MIN.get("recent_records_min", 4)
    except AttributeError:
        rn, rmin = 5, 4
    c4 = "pass"
    for side in ("home", "away"):
        rows = [(num(x_.get("gf")), num(x_.get("ga"))) for x_ in mt.recent_rows(ev, side, rn)]
        rows = [t for t in rows if t[0] is not None and t[1] is not None]
        if len(rows) < rmin:
            c4 = "na"
            break
        if sum(1 for a, b in rows if a == b) > recent_draws_max:
            c4 = "fail"
    chk["C4"] = c4
    f = _x12_shin(mk, P)
    chk["C5"] = "na" if f is None else ("pass" if max(f["Home"], f["Away"]) >= favourite_fair_min else "fail")
    raw = _dc12_raw_rows(ev, P)
    chk["C6"] = _dc12_c6(raw, P)
    chk["C7"] = _dc12_c7(raw, P)
    chk["C8"] = _dc12_c8(raw, P, meet)
    chk["C9"] = _dc12_c9(mk, P, devig)
    ev_n = sum(1 for v in chk.values() if v != "na")
    passed = ev_n >= min_evaluable and not any(v == "fail" for v in chk.values())
    return {"checks": chk, "score": sum(1 for v in chk.values() if v == "pass"), "passed": passed}


def draw_vote(screen) -> str:
    """§18.5 evidence group "Draw": GREEN iff the screen passes, OPPOSING iff any evaluable check
    among C1–C4/C8 fails, else NEUTRAL."""
    if screen["passed"]:
        return "green"
    if any(screen["checks"].get(k) == "fail" for k in ("C1", "C2", "C3", "C4", "C8")):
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


#: ── WP5 goal-slip gates (normative-only mirrors of the engine helpers) ────────
#: Cup fixtures are ineligible for GOALS_RICH / OVER15 / GOALS_FAV (still eligible
#: elsewhere, still ranked, still reported with reason CUP_FIXTURE). Over 3.5 ships
#: there only through the asymmetric gate (else NO_ASYMMETRY).
WP5_GOAL_SLIP_KINDS = frozenset(("OVER15", "GOALS_FAV", "GOALRICH", "GOALS", "GOALS_RICH"))
CUP_FIXTURE = "CUP_FIXTURE"
NO_ASYMMETRY = "NO_ASYMMETRY"


def is_cup_fixture(league, P) -> bool:
    """WP5 (a) mirror (delegates to the verifier's independent re-derivation)."""
    return mt.is_cup_fixture(league, P)


def over35_asymmetry_ok(ev, events, P) -> bool:
    """WP5 (b) mirror (delegates to the verifier's independent re-derivation)."""
    return mt.over35_asymmetry_ok(ev, events, P)


#: ── WP3 goals-consistency screen (normative-only mirrors) ───────────────────
#: Reason codes travelling on refused goals candidates (closest/NO-BET
#: reporting, never silent): CONSISTENCY (rules 1-3) / SLUMP (rule 4, the
#: false-unders guard). Delegates to the verifier's independent re-derivation
#: (method must not import the engine: D20); slip/selection wiring is for the
#: integration workstream (METHOD_VERSION untouched here).
WP3_GATED_IDS = frozenset(("tth_o15", "tta_o15", "ou_o25", "ou_o35", "ou_u35", "ou_u45"))
CONSISTENCY = "CONSISTENCY"
SLUMP = "SLUMP"


def goals_consistency_reason(ev, market_id, P):
    """WP3 mirror: CONSISTENCY / SLUMP when the goals candidate is refused, else None."""
    _, reason = mt.goals_consistency_ok(ev, market_id, P)
    return reason


#: ── WP2 LONGSHOTS caps + WP8 Elite tightening (normative-only mirrors) ──────
#: Refused LONGSHOTS legs carry LONG_ODDS / LONG_EDGE / LONG_DQ; refused ELITE
#: cup legs carry CUP_FIXTURE and WP3-refused goals legs CONSISTENCY / SLUMP.
LONG_ODDS = "LONG_ODDS"
LONG_EDGE = "LONG_EDGE"
LONG_DQ = "LONG_DQ"


def longshot_reason(r, c, P):
    """WP2 refusal reason for a LONGSHOTS candidate (None = qualifies)."""
    S = P["slips"]
    ls = S.get("longshots") or {}
    omin = float(ls.get("odds_min", 1.60))
    omax = float(ls.get("odds_max", P["gates"]["odds_max"]))
    gmin = float(ls.get("g_min", S.get("gate_g_min", P["gates"]["edge_min"])))
    dqmin = float(ls.get("dq_min", 0.70))
    o = c.get("odds")
    if o is None or not (omin <= o <= omax):
        return LONG_ODDS
    g = c.get("edge_vote")
    if g is None or g < gmin:
        return LONG_EDGE
    dq = r.get("dq") if isinstance(r.get("dq"), dict) else None
    dq = (dq or {}).get("score")
    try:
        dqv = None if dq is None else float(dq)
    except (TypeError, ValueError):
        dqv = None
    if dqv is None or dqv < dqmin:
        return LONG_DQ
    return None


def elite_exclusion(r, c, P):
    """WP8 refusal reason for an ELITE candidate (None = passes the new gates).

    Cup fixtures refuse with CUP_FIXTURE; goals legs refused by the scorer's
    ``goals_consistency_ok`` refuse with CONSISTENCY / SLUMP; non-goals legs
    are unaffected."""
    E = (P.get("slips") or {}).get("elite") or {}
    ev = r.get("ev") if isinstance(r.get("ev"), dict) else None
    league = ev.get("league") if ev is not None else r.get("league")
    if E.get("exclude_cup", True) and (r.get("cup") or mt.is_cup_fixture(league, P)):
        return CUP_FIXTURE
    if E.get("require_consistency", True):
        if ev is not None:
            ok, reason = mt.goals_consistency_ok(ev, c.get("market_id"), P)
            if not ok:
                return reason
        elif c.get("goal_slip_exclusion") in (CONSISTENCY, SLUMP):
            return c["goal_slip_exclusion"]
    return None


#: ── WP4+WP7 away-side special bars (normative-only mirrors) ─────────────────
#: Reason codes travelling on refused away-side legs (never silent): AWAY_FORM
#: (away Over 1.5/2.5 without the form/edge/price bar), DNB_HOME_FORM (away DNB
#: without Table agreement or against a recently-winning home side),
#: H2_UNDERDOG (underdog-side Double Chance without the vote edge). Delegates
#: to the verifier's independent re-derivation (method must not import the
#: engine: D20); slip/selection wiring is for the integration workstream
#: (METHOD_VERSION untouched here).
WP4_GATED_IDS = frozenset(("tta_o15", "tta_o25"))
WP7_H2_IDS = frozenset(("shdc_1x", "shdc_x2", "shdc_12", "dc_12", "dc_1x", "dc_x2"))
AWAY_FORM = "AWAY_FORM"
DNB_HOME_FORM = "DNB_HOME_FORM"
H2_UNDERDOG = "H2_UNDERDOG"


def team_gate_reason(ev, market_id, edge_vote, odds, fair, table_green, P):
    """WP4+WP7 mirror: AWAY_FORM / DNB_HOME_FORM / H2_UNDERDOG when the leg is
    refused, else None."""
    _, reason = mt.team_gate_ok(ev, market_id, edge_vote, odds, fair, table_green, P)
    return reason


def goal_slip_exclusion(kind, r, c, P):
    """WP5 goal-slip eligibility (normative-only): CUP_FIXTURE / NO_ASYMMETRY or None."""
    if kind not in ("GOALS_RICH", "OVER15", "GOALS_FAV"):
        return None
    ev = r.get("ev") if isinstance(r.get("ev"), dict) else None
    league = (ev.get("league") if ev is not None else r.get("league"))
    if mt.is_cup_fixture(league, P):
        return CUP_FIXTURE
    if (c or {}).get("market_id") == "ou_o35" and (c or {}).get("over35_ok") is False:
        return NO_ASYMMETRY
    return None


def qualifies(kind, r, c, P, ctx) -> bool:
    """Slip-specific rule (§18.2, §18.6) on top of the shared pool rules (§18.1).

    WP2/WP8 no-fill: ELITE and LONGSHOTS return qualifying legs only (helpers
    ``elite_exclusion`` / ``longshot_reason``); a short or empty slip is valid."""
    # WP5 (normative-only; the reference profile has no eleven slips): cup fixtures and
    # non-asymmetric ou_o35 never qualify for the goal slips (still eligible elsewhere).
    if goal_slip_exclusion(kind, r, c, P) is not None:
        return False
    # WP4+WP7 (normative-only): the away-side bars refuse slips-wide, mirroring the
    # engine's `_wp47_qualifies` wrapper (legs stay eligible elsewhere, still reported).
    tg_ev = r.get("ev") if isinstance(r.get("ev"), dict) else None
    if tg_ev is not None and team_gate_reason(
            tg_ev, (c or {}).get("market_id"), (c or {}).get("edge_vote"),
            (c or {}).get("odds"), (c or {}).get("fair"),
            "Table" in ((c or {}).get("green") or []), P) is not None:
        return False
    G_ = P["gates"]
    S = P["slips"]
    o, g = c["odds"], c["edge_vote"]
    gmin = S.get("gate_g_min", G_["edge_min"])
    lo = S["low_odds_floor"] if kind in LOW_FLOOR_KINDS else G_["odds_min"]
    if not (lo <= o <= G_["odds_max"]):
        return False
    if kind == "BHU15_NO":
        # §18.6: Both Halves Under 1.5 / No with g >= slips.bhu15_no.g_min (0.03). The
        # normal odds floor applies (1.25: BHU15_NO is not a low-floor slip).
        return c["market_id"] == "bhu15_no" and g >= S["bhu15_no"]["g_min"]
    if kind == "ELITE":
        E = S["elite"]
        if not (c["va"] >= E["min_applicable"] and c["vg"] == c["va"] and c["vo"] == 0
                and c["p_vote"] >= E["p_vote_min"] and g >= E["g_min"] and g >= gmin and o <= E["odds_max"]):
            return False
        return elite_exclusion(r, c, P) is None
    if kind == "GOALS_RICH":
        # WP1: the low goal-rich Overs (ou_o05 / fh_o05) join the rich slip explicitly
        # (fh_o05 is not an Over/Under line market, so the line check cannot see it).
        if c["market_id"] in LOW_GOALRICH_OVER_IDS:
            return bool(r.get("goal_rich")) and g >= gmin
        if not r.get("goal_rich") or g < gmin or not is_goal_over(c):
            return False
        if c["cat"] == "Over/Under":
            return _line(c["side"]) in [float(x) for x in S["goals_rich"]["over_lines"]]
        return True  # team-total Over, any offered line
    if kind == "OVER15":
        # WP1: Over 1.5 (+ Asian Over 2.0) only at 1.20-1.50; BHU-No stays out (own slip).
        o15 = S["over15"]
        markets = tuple(o15.get("markets", ("ou_o15", "ou_o2")))
        floor = o15.get("floor", 1.20)
        ceiling = o15.get("ceiling", 1.50)
        return (bool(r.get("goal_rich")) and c["market_id"] in markets
                and g >= o15["g_min"] and floor <= o <= ceiling)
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
        return longshot_reason(r, c, P) is None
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
        # WP1: absorbs the displaced sub-1.20 Over 1.5 / Asian Over 2.0 legs; keeps existing behaviour.
        return c["market_id"] in ("ou_o15", "ou_o2", "ou_o05", fav)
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
    if kind == "BHU15_NO":
        # WP1 §18.6: K_m order (K_m compares descending, so negate for the ascending key).
        return tuple(-x for x in mt.km(c)) + (str(r["eventId"]), c["type_key"])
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
    """§18.1: slips 3 and 10 have no per-type cap; goal markets and DC 'Home or Away' (FT) never count.

    WP1: the BHU15_NO slip always counts the cap (mirrors the engine's `type_cap_exempt`)."""
    if kind == "BHU15_NO":
        return False
    if kind in CAP_FREE_KINDS:
        return True
    if kind == "AH" and (P["slips"].get("ah") or {}).get("uncapped"):  # §18.1: the AH slip fills up to 39
        return True
    if P["caps"].get("goal_markets_uncapped") and mt.is_goal_market(c["cat"], c["side"], c.get("market_id"),
                                                                     (c.get("book_as") or {}).get("market_name")):
        return True
    return bool(P["caps"].get("dc12_uncapped")) and c["cat"] == "Double Chance" and c["side"] == "Home or Away"


def in_pool(c, P) -> bool:
    """§18.1 shared pool rules (odds window is slip-specific, in `qualifies`).

    WP1: AH rungs blocked by the fixture's §5.4 tripwire never enter any slip pool."""
    return ((not c["restricted"]) and c["selectable"] and not c.get("ah_blocked")
            and abs(c["edge_vote"]) <= P["gates"]["veto_abs_gap"])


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
    """§18.2 (+ §18.6 BHU15_NO): -> (slips {kind: [leg]}, slips_meta {kind: {...}})."""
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
        klim = min((P["slips"].get("bhu15_no") or {}).get("max_legs", lim), lim) if kind == "BHU15_NO" else lim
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
            if len(out) >= klim:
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
