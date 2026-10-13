"""[2026-10-12] The eleven daily booking slips and the DC12 draw-risk screen (spec §18).

Plain English: instead of five slips built from each fixture's single pick,
the normative profile books eleven slips built from EVERY scored market of
every analysed fixture (one leg per fixture per slip, at most 39 legs). Each
slip has its own market filter, its own "gate" on the vote edge
``g = p_vote - fair`` and its own ranking. Double Chance "Home or Away" (DC12)
legs must also pass a draw-risk screen (C1-C9), which doubles as the "Draw"
evidence group of DC12 candidates.

Normative source: ``docs/method/ORACLE_METHOD.md`` §18 and
``contract/method_params.json`` (``slips``, ``dc12``, ``caps``). The reference
profile never reaches this module (it keeps the five §10 slips).
"""
from __future__ import annotations

import hashlib
import math
from datetime import datetime, timezone

from . import market_scorer as MS
from . import source_families as SF
from .directive import METHOD_PARAMS

_P = METHOD_PARAMS
_SL, _DC, _G, _CAPS = _P["slips"], _P["dc12"], _P["gates"], _P["caps"]

#: §18.2 slip keys in spec order (+ §20 CORNERS, built by ``corners_slip``).
KINDS = tuple(_SL["kinds"])
ELEVEN_KINDS = tuple(k for k in KINDS if k != "CORNERS")
if "BHU15_NO" not in ELEVEN_KINDS and _SL.get("bhu15_no") is not None:
    ELEVEN_KINDS = ELEVEN_KINDS + ("BHU15_NO",)
#: Slips whose odds floor is ``slips.low_odds_floor`` (§18.1, §18.3) and that are exempt from the type cap.
#: DC12 joins OVER15/GOALS_FAV: it covers two outcomes so is natively short-priced (owner 2026-10-13: floor 1.01).
LOW_FLOOR_KINDS = ("OVER15", "GOALS_FAV", "DC12")
DESCRIPTIONS = {
    "ELITE": "Elite Gate: every evidence group green, p_vote >= 0.70, vote edge >= 5 pts, odds <= 1.65, WP3 consistency pass, no cup fixtures; short or empty, never padded",
    "GOALS_RICH": "Goal-rich leagues: Over 2.5/3/3.5 or team-total Overs with a vote edge >= 3 pts",
    "OVER15": "Goal-rich leagues: Over 1.5, Over 2.0 or Both Halves Under 1.5 - No (odds floor 1.01)",
    "AH": "Asian Handicap rungs with a vote edge >= 3 pts",
    "INSURANCE": "Result-side cover (DC, DNB, 1X2, 2nd-half, X-or-Over Yes) with a vote edge >= 3 pts",
    "MORNING": "Kick-off 10:00-14:00 UTC, any market with a vote edge >= 3 pts",
    "EVENING": "Kick-off from 14:00 UTC, any market with a vote edge >= 3 pts",
    "LONGSHOTS": "Odds 1.60-2.60 with a vote edge >= 5 pts and fixture DQ >= 0.70; short or empty, never padded",
    "RANDOM": "Deterministic weighted draw (fair x (1 + green-group share)), vote edge >= 0",
    "GOALS_FAV": "High-scoring favourites: Over 0.5/1.5 or the favourite's Over 0.5 at odds < 1.20",
    "DC12": "Double Chance Home or Away passing the draw-risk screen, lowest draw chance first",
    "BHU15_NO": "Both Halves Under 1.5 - No with a vote edge >= 3 pts",
    "CORNERS": "Corners Only: corners-rich fixtures, the corner Over (total / home / away) with the most green groups",
}
_INSURANCE_CATS = frozenset(("2nd Half - Double Chance", "2nd Half - Draw No Bet", "Double Chance",
                             "Draw No Bet", "1X2", "Home Team Or Over", "Away Team Or Over", "Draw Or Over"))

#: ── WP2 LONGSHOTS caps + WP8 Elite tightening (normative-only) ───────────────
#: LONGSHOTS legs need odds in [odds_min, odds_max], vote edge >= g_min and
#: fixture DQ >= dq_min (all under ``slips.longshots``); refused legs carry
#: LONG_ODDS / LONG_EDGE / LONG_DQ. ELITE legs additionally need the WP3
#: consistency pass (goals legs only; non-goals legs unaffected) and no cup
#: fixture (CUP_FIXTURE). Both slips return qualifying legs only (no-fill).
LONG_ODDS = "LONG_ODDS"
LONG_EDGE = "LONG_EDGE"
LONG_DQ = "LONG_DQ"
CUP_FIXTURE = "CUP_FIXTURE"


def is_goal_market_181(market_id: str | None) -> bool:
    """§18.1 goal market: a full-time Over/Under *Over* line or a Home/Away team-total *Over* line
    (used for the §19.2 goal preference; the cap exemption also covers Both Halves Under 1.5 - No)."""
    return bool(market_id) and market_id.startswith(("ou_o", "tth_o", "tta_o"))


# ── fixture expected goals (§18.2 item 10, §18.5 C2) ─────────────────────────
def fixture_lambdas(fams: dict, display_only) -> dict | None:
    """Mean of the applicable (non-display) families' calibrated ``(lh, la)``;
    favourite = the side with the larger lambda (home on a tie)."""
    vs = [v for k, v in fams.items() if k not in display_only]
    if not vs:
        return None
    lh = sum(v["lh"] for v in vs) / len(vs)
    la = sum(v["la"] for v in vs) / len(vs)
    return dict(home=lh, away=la, total=lh + la, fav="home" if lh >= la else "away")


# ── §18.5 draw-risk screen ───────────────────────────────────────────────────
def _fair_1x2(ev: dict, devig: str) -> tuple | None:
    x = MS.market_book(ev).get(("1X2", "")) or {}
    if not all(x.get(k) for k in ("Home", "Draw", "Away")):
        return None
    o = [x["Home"], x["Draw"], x["Away"]]
    if devig == "shin":
        return tuple(MS.shin(o))
    inv = [1 / v for v in o]
    return tuple(v / sum(inv) for v in inv)


def _fair_over25(ev: dict, devig: str) -> float | None:
    b = MS.market_book(ev).get(("Over/Under", "total=2.5")) or {}
    if not (b.get("Over 2.5") and b.get("Under 2.5")):
        return None
    return MS._two(b["Over 2.5"], b["Under 2.5"], devig)


def _h2h_last(ev: dict, now: datetime) -> list[dict] | None:
    """Meetings counted by the §3.6 H2H family (window, scores present, oriented
    by §16.8), newest first; None when fewer than ``dc12.h2h_min_meetings``."""
    h = SF.stats_of(ev).get("h2h") or {}
    window = _P["families"]["h2h_max_years"] * 365 * 86400
    ts = now.timestamp()
    ms = []
    for m in h.get("matches") or []:
        uts = m.get("uts")
        if not uts or (ts - uts) > window:
            continue
        if SF.num(m.get("home_goals")) is None or SF.num(m.get("away_goals")) is None:
            continue
        if SF.h2h_orient(m.get("home_team"), m.get("away_team"), ev.get("home"), ev.get("away")) == 0:
            continue
        ms.append(m)
    if len(ms) < _DC["h2h_min_meetings"]:
        return None
    return sorted(ms, key=lambda m: -m["uts"])[: _DC["h2h_last_n"]]


#: C6-C8 row gate: each side needs >= 4 recent rows (the last-5 window), else na.
_C678_MIN_ROWS = 4
#: C7 shootout profile: each side scored AND conceded in >= 3 of its last 5 (not parameterised).
_C7_MIN_EACH = 3


def _goal_totals(rows: list[dict]) -> list[float]:
    """Per-game ``gf + ga`` for rows with both scores present (venue-unweighted)."""
    out = []
    for m in rows:
        gf, ga = SF.num(m.get("gf")), SF.num(m.get("ga"))
        if gf is not None and ga is not None:
            out.append(gf + ga)
    return out


def _scored_conceded(rows: list[dict]) -> tuple[int, int]:
    """``(n_scored, n_conceded)`` over the rows; a missing gf/ga counts as
    not-scored / not-conceded (never a fail on missing data)."""
    return (sum(1 for m in rows if (SF.num(m.get("gf")) or 0) > 0),
            sum(1 for m in rows if (SF.num(m.get("ga")) or 0) > 0))


def dc12_screen(ev: dict, lam: dict | None, devig: str, now: datetime) -> dict:
    """``{checks: {C1..C9: pass|fail|na}, score, evaluable, passed, ...}`` (§18.5 + C6-C9).

    C6 goals-volume: combined recent ``gf + ga`` per game >= ``dc12.recent_goals_min``.
    C7 shootout-profile: each side scored and conceded in >= 3 of its last 5.
    C8 combined-no-draw: draws across both teams' last-5 <= ``dc12.combined_draws_max``
    and H2H last-5 draws <= ``dc12.h2h_draws_max`` (owner 2026-10-14: relaxed from
    zero, matching C3's bar) when the H2H is evaluable. C9 competitive-odds: fair
    draw <= ``dc12.draw_fair_max`` and ``max(home, away fair)`` <= ``dc12.fav_fair_max``.

    ``score`` = the number of passing checks; ``passed`` = no evaluable check
    fails and at least ``dc12.min_evaluable`` are evaluable. New params are read
    defensively (``_DC.get``) so an older params file keeps the C1-C5 behaviour."""
    x = MS.market_book(ev).get(("1X2", "")) or {}
    draw_odds = SF.num(x.get("Draw"))
    f12 = _fair_1x2(ev, devig)
    fo25 = _fair_over25(ev, devig)
    ok = lambda b: "pass" if b else "fail"  # noqa: E731
    ch = {}
    ch["C1"] = "na" if not draw_odds else ok(draw_odds >= _DC["draw_odds_min"])
    if lam is None and fo25 is None:
        ch["C2"] = "na"
    else:
        ch["C2"] = ok((lam is not None and lam["total"] > _DC["total_lambda_min"])
                      or (fo25 is not None and fo25 >= _DC["fair_over25_min"]))
    last = _h2h_last(ev, now)
    ch["C3"] = "na" if last is None else ok(sum(m["home_goals"] == m["away_goals"] for m in last)
                                           <= _DC["h2h_draws_max"])
    rows = [SF.recent_rows(ev, s) for s in ("home", "away")]
    if all(len(r) >= _P["minimums"]["recent_records_min"] for r in rows):
        draws = [sum(1 for m in r if SF.num(m.get("gf")) is not None and SF.num(m.get("gf")) == SF.num(m.get("ga")))
                 for r in rows]
        ch["C4"] = ok(max(draws) <= _DC["recent_draws_max"])
    else:
        ch["C4"] = "na"
    ch["C5"] = "na" if f12 is None else ok(max(f12[0], f12[2]) >= _DC["favourite_fair_min"])
    rh, ra = rows
    if len(rh) >= _C678_MIN_ROWS and len(ra) >= _C678_MIN_ROWS:
        totals = _goal_totals(rh) + _goal_totals(ra)
        ch["C6"] = "na" if not totals else ok(sum(totals) / len(totals) >= _DC.get("recent_goals_min", 2.5))
    else:
        ch["C6"] = "na"
    if len(rh) >= _C678_MIN_ROWS and len(ra) >= _C678_MIN_ROWS:
        sh, chh = _scored_conceded(rh)
        sa, cha = _scored_conceded(ra)
        ch["C7"] = ok(sh >= _C7_MIN_EACH and chh >= _C7_MIN_EACH
                      and sa >= _C7_MIN_EACH and cha >= _C7_MIN_EACH)
    else:
        ch["C7"] = "na"
    recent_draws = (sum(1 for m in rh + ra if SF.num(m.get("gf")) is not None
                        and SF.num(m.get("gf")) == SF.num(m.get("ga")))
                    if len(rh) >= _C678_MIN_ROWS and len(ra) >= _C678_MIN_ROWS else None)
    h2h_draws = None if last is None else sum(m["home_goals"] == m["away_goals"] for m in last)
    if recent_draws is None and h2h_draws is None:
        ch["C8"] = "na"
    else:
        ch["C8"] = ok(not ((recent_draws is not None and recent_draws > _DC.get("combined_draws_max", 1))
                           or (h2h_draws is not None and h2h_draws > _DC.get("h2h_draws_max", 1))))
    if f12 is None:
        ch["C9"] = "na"
    else:
        ch["C9"] = ok(f12[1] <= _DC.get("draw_fair_max", 0.28)
                       and max(f12[0], f12[2]) <= _DC.get("fav_fair_max", 0.62))
    n_eval = sum(v != "na" for v in ch.values())
    passed = "fail" not in ch.values() and n_eval >= _DC["min_evaluable"]
    return dict(checks=ch, score=sum(v == "pass" for v in ch.values()), evaluable=n_eval, passed=passed,
                fair_draw=None if f12 is None else f12[1], draw_odds=draw_odds,
                lambda_total=None if lam is None else lam["total"], fair_over25=fo25)


def draw_vote(scr: dict) -> str:
    """Evidence group "Draw" (§18.5 + C6-C9): GREEN iff the screen passes,
    OPPOSING iff an evaluable C1-C4/C8 fails, else NEUTRAL (C5-C7/C9 are
    non-opposing shape signals). ``.get`` keeps old C1-C5 dicts readable."""
    if scr["passed"]:
        return "green"
    if any(scr["checks"].get(k) == "fail" for k in ("C1", "C2", "C3", "C4", "C8")):
        return "opposing"
    return "neutral"


# ── §18.1 pool, gates, tie-break chain ───────────────────────────────────────
def _ko_minutes(rec: dict) -> int | None:
    try:
        d = datetime.fromisoformat(str(rec.get("kickoff_utc")).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    d = d.astimezone(timezone.utc) if d.tzinfo else d
    return d.hour * 60 + d.minute


def _hm(s: str) -> int:
    h, m = s.split(":")
    return int(h) * 60 + int(m)


def _over_line(c: dict) -> float | None:
    w = str(c.get("side") or "").split()
    if len(w) == 2 and w[0] == "Over":
        try:
            return float(w[1])
        except ValueError:
            return None
    return None


def _tier_rank(c: dict) -> int:
    from .directive_select import is_strong, is_supported   # noqa: PLC0415 - import cycle
    return 2 if is_strong(c) else (1 if is_supported(c) else 0)


def tie_key(c: dict, rec: dict) -> tuple:
    """Chain T, ascending = better: green groups desc, odds asc, league priority
    desc (goal-rich A > B > none, then senior > thin), g desc, display EV
    (``p_val * odds - 1``) desc, tier desc, eventId asc."""
    lab = rec["labels"]
    tier = {"A": 2, "B": 1}.get(lab.get("goal_rich_tier"), 0)
    return (-len(c.get("green_groups") or []), c["odds"], -tier, -int(bool(lab.get("senior"))),
            -c["edge_vote"], -(c["p"] * c["odds"] - 1), -_tier_rank(c), rec["eventId"])


def random_u(date: str, event_id: str, type_key: str) -> float:
    """§18.2 item 9: ``int(sha256(f"{date}|{eventId}|{type_key}")[:13], 16) / 16**13``, clipped."""
    u = int(hashlib.sha256(f"{date}|{event_id}|{type_key}".encode("utf-8")).hexdigest()[:13], 16) / 16 ** 13
    return min(1 - 1e-12, max(1e-12, u))


def random_key(date: str, event_id: str, c: dict) -> float:
    w = c["fair"] * (1 + (c.get("group_share") or 0.0))
    return math.log(random_u(date, event_id, c["type_key"])) / w


def in_pool(c: dict, kind: str) -> bool:
    """§18.1 shared pool rules (the floor depends on the slip).

    WP1: OVER15 reads its own window from ``slips.over15.{floor, ceiling}``
    (1.20-1.50); every other slip keeps the shared floor/ceiling."""
    if kind == "OVER15":
        _o15 = _SL["over15"]
        floor = _o15.get("floor", _SL["low_odds_floor"])
        ceiling = _o15.get("ceiling", _G["odds_max"])
    else:
        floor = _SL["low_odds_floor"] if kind in LOW_FLOOR_KINDS else _G["odds_min"]
        ceiling = _G["odds_max"]
    return (not c["restricted"] and c["selectable"] and not c.get("ah_blocked")
            and abs(c["edge_vote"]) <= _G["veto_abs_gap"] and floor <= c["odds"] <= ceiling)


def _longshots_cfg() -> tuple:
    """``(odds_min, odds_max, g_min, dq_min)`` for LONGSHOTS (WP2, normative-only)."""
    ls = _SL.get("longshots") or {}
    return (float(ls.get("odds_min", 1.60)), float(ls.get("odds_max", _G["odds_max"])),
            float(ls.get("g_min", _SL.get("gate_g_min", 0.03))), float(ls.get("dq_min", 0.70)))


def _rec_dq(rec: dict) -> float | None:
    """Fixture DQ score (``rec["dq"]`` is ``{score, ...}`` on live records)."""
    dq = (rec or {}).get("dq")
    if isinstance(dq, dict):
        dq = dq.get("score")
    try:
        return None if dq is None else float(dq)
    except (TypeError, ValueError):
        return None


def longshot_reason(c: dict, rec: dict) -> str | None:
    """WP2 refusal reason for a LONGSHOTS candidate (None = qualifies)."""
    omin, omax, gmin, dqmin = _longshots_cfg()
    o = c.get("odds")
    if o is None or not (omin <= o <= omax):
        return LONG_ODDS
    g = c.get("edge_vote")
    if g is None or g < gmin:
        return LONG_EDGE
    dq = _rec_dq(rec)
    if dq is None or dq < dqmin:
        return LONG_DQ
    return None


def elite_exclusion(c: dict, rec: dict) -> str | None:
    """WP8 refusal reason for an ELITE candidate (None = passes the new gates).

    Cup fixtures (``labels.cup``) refuse with CUP_FIXTURE; goals legs refused by
    the WP3 consistency screen (the scorer's annotation) refuse with CONSISTENCY
    / SLUMP; non-goals legs are unaffected."""
    e = _SL.get("elite") or {}
    if e.get("exclude_cup", True):
        lab = (rec or {}).get("labels") or {}
        if lab.get("cup") or MS.is_cup_fixture((rec or {}).get("league")):
            return CUP_FIXTURE
    if e.get("require_consistency", True):
        if c.get("consistency_ok") is False:
            return c.get("consistency_reason") or MS.CONSISTENCY
        if c.get("goal_slip_exclusion") in (MS.CONSISTENCY, MS.SLUMP):
            return c["goal_slip_exclusion"]
    return None


def qualifies(kind: str, c: dict, rec: dict) -> bool:
    """§18.2 slip rule for one pool candidate (``in_pool`` already true).

    WP2/WP8 no-fill: ELITE and LONGSHOTS return qualifying legs only (helpers
    ``elite_exclusion`` / ``longshot_reason``); a short or empty slip is valid."""
    g, gate, mid, cat = c["edge_vote"], _SL["gate_g_min"], c["market_id"], c["cat"]
    lab = rec["labels"]
    if kind == "ELITE":
        e = _SL["elite"]
        gv = c.get("groups") or {}
        if not (len(gv) >= e["min_applicable"] and len(c["green_groups"]) == len(gv) and not c["opposing_groups"]
                and c["p_vote"] >= e["p_vote_min"] and g >= e["g_min"] and c["odds"] <= e["odds_max"]):
            return False
        return elite_exclusion(c, rec) is None
    if kind == "GOALS_RICH":
        line = _over_line(c)
        ok = ((cat == "Over/Under" and line in _SL["goals_rich"]["over_lines"])
              or (cat in ("Home O/U", "Away O/U") and line is not None)
              or mid in ("ou_o05", "fh_o05"))  # WP1: the low goal-rich Overs join the rich slip
        return lab["goal_rich"] and ok and g >= gate
    if kind == "OVER15":
        # WP1: Over 1.5 (+ Asian Over 2.0) only at 1.20-1.50; BHU-No has its own slip.
        o = _SL["over15"]
        markets = tuple(o.get("markets", ("ou_o15", "ou_o2")))
        floor = o.get("floor", 1.20)
        ceiling = o.get("ceiling", 1.50)
        return (lab["goal_rich"] and mid in markets and g >= o["g_min"]
                and floor <= c["odds"] <= ceiling)
    if kind == "AH":
        return cat == "Asian Handicap" and g >= gate
    if kind == "INSURANCE":
        ok = cat in _INSURANCE_CATS or (cat == "2nd Half - 1X2" and c["side"] == "Draw") or mid == "bhu15_no"
        return ok and g >= gate
    if kind in ("MORNING", "EVENING"):
        t = _ko_minutes(rec)
        if t is None:
            return False
        if kind == "MORNING":
            ok = _hm(_SL["morning"]["start_utc"]) <= t < _hm(_SL["morning"]["end_utc"])
        else:
            ok = t >= _hm(_SL["evening"]["start_utc"])
        return ok and g >= gate
    if kind == "LONGSHOTS":
        return longshot_reason(c, rec) is None
    if kind == "RANDOM":
        return g >= _SL["random"]["g_min"]
    if kind == "GOALS_FAV":
        # WP1: absorbs the displaced sub-1.20 Over 1.5 / Asian Over 2.0 legs; keeps existing <1.20 behaviour.
        gf, lam = _SL["goals_fav"], rec.get("lambda")
        if not lam or not (lam[lam["fav"]] > gf["lambda_fav_min"] or lam["total"] > gf["lambda_total_min"]):
            return False
        fav_tt = "tth_o05" if lam["fav"] == "home" else "tta_o05"
        return mid in ("ou_o15", "ou_o2", "ou_o05", fav_tt) and c["odds"] < gf["odds_max_exclusive"] and g >= gf["g_min"]
    if kind == "DC12":
        scr = c.get("dc12_screen")
        return (mid == "dc_12" and c["odds"] > _DC["odds_min_exclusive"] and g >= _DC["g_min"]
                and bool(scr and scr["passed"]))
    if kind == "BHU15_NO":
        b = _SL.get("bhu15_no") or {}
        return mid == "bhu15_no" and g >= b.get("g_min", gate)
    raise ValueError(kind)


def rank_key(kind: str, c: dict, rec: dict, date: str) -> tuple:
    """Ascending sort key (smaller = better) of a qualifying leg (§18.2)."""
    t = tie_key(c, rec)
    if kind == "ELITE" or kind == "INSURANCE":
        return (c["odds"], -c["edge_vote"]) + t
    if kind == "AH":
        return (-c["edge_vote"], c["odds"]) + t
    if kind in ("MORNING", "EVENING", "LONGSHOTS"):
        return (-c["edge_vote"],) + t
    if kind == "RANDOM":
        return (-random_key(date, rec["eventId"], c), rec["eventId"])
    if kind == "DC12":
        fd = (c.get("dc12_screen") or {}).get("fair_draw")
        return (math.inf if fd is None else fd,) + t
    if kind == "BHU15_NO":
        # WP1: K_m order (K_m compares descending, so negate for the ascending key).
        from .directive_select import k_m as _km   # noqa: PLC0415 - import cycle
        return tuple(-x for x in _km(c)) + (rec["eventId"], c["type_key"])
    return t                                           # GOALS_RICH, OVER15, GOALS_FAV


def type_cap_exempt(kind: str, market_id: str | None) -> bool:
    """§18.1: slips 3, 4 (AH, ``slips.ah.uncapped``) and 10, every goal market and full-time DC12 skip
    the per-type cap (and do not use it up). WP1: the BHU15_NO slip always counts the cap."""
    from .directive_select import is_goal_market   # noqa: PLC0415 - import cycle
    if kind == "BHU15_NO":
        return False
    return (kind in LOW_FLOOR_KINDS or kind == "CORNERS"                  # §20.9: no per-type cap
            or (kind == "AH" and bool((_SL.get("ah") or {}).get("uncapped")))
            or (_CAPS.get("goal_markets_uncapped") and is_goal_market(market_id))
            or (_CAPS.get("dc12_uncapped") and market_id == "dc_12"))


def _leg(rec: dict, c: dict) -> dict:
    return dict(eventId=rec["eventId"], type_key=c["type_key"], market_id=c["market_id"], cap_type=c["cap_type"],
                tier={2: "STRONG", 1: "SUPPORTED"}.get(_tier_rank(c)), odds=c["odds"], fair=c["fair"], p=c["p"],
                p_vote=c["p_vote"], g=c["edge_vote"], kickoff_utc=rec.get("kickoff_utc"))


def build_slip(kind: str, records: list[dict], date: str) -> list[dict]:
    """One slip: per fixture the best qualifying candidate by the slip's rank,
    fixtures in rank order, at most ``slips.max_legs`` legs and
    ``caps.max_same_market_per_slip`` per cap type (exemptions above).

    No-fill (WP2): only qualifying legs are returned, never backfilled from any
    pool; a short or empty slip (especially ELITE) is a valid outcome."""
    best = []
    for rec in records:
        qs = [c for c in rec.get("candidates") or [] if in_pool(c, kind) and qualifies(kind, c, rec)]
        if qs:
            ks = [(rank_key(kind, c, rec, date), i) for i, c in enumerate(qs)]
            k, i = min(ks)
            best.append((k, rec, qs[i]))
    best.sort(key=lambda x: x[0])
    out, n_type = [], {}
    for _, rec, c in best:
        if len(out) >= _SL["max_legs"]:
            break
        t = c["cap_type"]
        if not type_cap_exempt(kind, c["market_id"]):
            # §18.1: exempt legs neither meet nor use up the per-type cap (DC12 shares "Double Chance|"
            # with DC 1X / X2, which stay capped at 12 counted among themselves).
            if n_type.get(t, 0) >= _CAPS["max_same_market_per_slip"]:
                continue
            n_type[t] = n_type.get(t, 0) + 1
        out.append(_leg(rec, c))
    return out


def build_eleven(records: list[dict], date: str) -> dict:
    return {k: build_slip(k, records, date) for k in ELEVEN_KINDS}


def slips_meta(slips: dict) -> dict:
    """§18.4 ``{KIND: {max_legs, legs, n_legs, fair_joint, p_joint, total_odds,
    description, book_by_default}}`` from the legs' own fair / p_val / odds
    (None for an empty slip, which gets no code)."""
    out = {}
    for kind, legs in slips.items():
        fj = math.prod(x["fair"] for x in legs) if legs else None
        pj = math.prod(x["p"] for x in legs) if legs else None
        ot = math.prod(x["odds"] for x in legs) if legs else None
        out[kind] = dict(max_legs=_SL["max_legs"], legs=len(legs), n_legs=len(legs), fair_joint=fj, p_joint=pj,
                         total_odds=ot, description=DESCRIPTIONS.get(kind, ""),
                         book_by_default=bool(_SL["book_all_by_default"]))
    return out


def stamp_memberships(result: dict) -> None:
    """Per candidate record ``slips`` = the slips it is a leg of; the pick's
    ``slips`` = every slip holding a leg of its fixture."""
    by_leg: dict[tuple, list[str]] = {}
    by_ev: dict[str, list[str]] = {}
    for kind, legs in result["slips"].items():
        for leg in legs:
            by_leg.setdefault((leg["eventId"], leg["type_key"]), []).append(kind)
            by_ev.setdefault(leg["eventId"], []).append(kind)
    for rec in result["records"]:
        for c in rec.get("candidates") or []:
            c["slips"] = by_leg.get((rec["eventId"], c["type_key"]), [])
        if rec.get("pick"):
            rec["pick"]["slips"] = by_ev.get(rec["eventId"], [])


__all__ = ["is_goal_market_181", "KINDS", "ELEVEN_KINDS","LOW_FLOOR_KINDS", "DESCRIPTIONS", "fixture_lambdas", "dc12_screen", "draw_vote", "tie_key",
           "random_u", "random_key", "in_pool", "qualifies", "rank_key", "type_cap_exempt", "build_slip",
           "build_eleven", "slips_meta", "stamp_memberships",
           "LONG_ODDS", "LONG_EDGE", "LONG_DQ", "CUP_FIXTURE", "longshot_reason", "elite_exclusion"]
