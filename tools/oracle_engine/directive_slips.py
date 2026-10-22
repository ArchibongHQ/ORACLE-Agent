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
from . import market_promotion as MP
from . import selection_score as SS
from . import source_families as SF
from .directive import METHOD_PARAMS

_P = METHOD_PARAMS
_G, _CAPS = _P["gates"], _P["caps"]
_REF = _P["reference_profile"]
#: §23 (2026-10-15.1): ``slips`` IS the seven-slip block (renamed from slips7).
_S7 = _P["slips"]
#: Pre-2026-10-15 slip settings (WP2 LONGSHOTS / WP8 ELITE helpers, kept for
#: their tests) live frozen at ``reference_profile.slips``; the live path never
#: reads them. ``dc12`` is retired from the contract (C1-C9 off live): the
#: screen helpers are never reached by the seven path (their params are gone).
_SL = _REF["slips"]
_DC: dict = {}
_AM = _P["allowed_markets"]

#: §23.5 slip keys in spec order (owner order: Elite / Bankers, Top best 39,
#: BTTS/GG, Goals, Corners, Morning kickoffs, Evening kickoffs, then the §23.13
#: WS9-G themed slips HALVES / DEFENCE / RESULTS / SPECIALS).
KINDS = tuple(_S7["kinds"])
ELEVEN_KINDS = KINDS
DESCRIPTIONS = {
    "ELITE_BANKERS": "Elite / Bankers: every evidence group green (>= 2 applicable), p_vote >= 0.70, vote edge >= 5 pts, senior men's non-cup fixture, no DOWNGRADE; short or empty, never padded",
    "TOP39": "Top best 39: any eligible leg, flags then edge; maximum 39, never padded",
    "BTTS_GG": "BTTS/GG: BTTS Yes legs only; maximum 39, never padded",
    "GOALS_ONLY": "Goals: goal-market legs only; maximum 39, never padded",
    "CORNERS_OVER": "Corners: corner Over legs only (total / home / away); maximum 39, never padded",
    "MORNING_KO": "Morning kickoffs 10:00-14:00 UTC, any eligible market; maximum 39, never padded",
    "EVENING_KO": "Evening kickoffs from 14:00 UTC, any eligible market; maximum 39, never padded",
    "HALVES": "Halves: half-time / half-scoped goal legs only (WEH, half totals, half team totals, BH Over/Under, team scores both halves, WBH, HSH, BTTS halves); one leg per fixture, maximum 15, never padded",
    "DEFENCE": "Defence: clean sheet / win-to-nil / BTTS-No legs, or the Asian Handicap rung of a fixture that still holds a live Under signal (an Under is the signal, never the leg: owner rule R4); one leg per fixture, maximum 15, never padded",
    "RESULTS": "Results: 1X2 Home/Away, DNB, DC (and DC12 via its screen), AH rungs only, plus the game-state check; one leg per fixture, maximum 12, never padded",
    "SPECIALS": "Specials: corner extras, cards, bookings, offsides, fouls, shots, SOT legs only with a recent-window sample (corners Recent5) of 5 or more matches on both sides; one leg per fixture, maximum 15, never padded",
    "XG_BACKED": "xG backed: the engine's best bets from fixtures that carry an xG pair (both sides, any tier). No Under leg, odds from 1.50 to 6.00, EV 0% or more, one leg per fixture, ranked by EV; maximum 39, never padded, shown but not booked (the card's four codes stay as they are)",
}

#: §23.13 (WS9-G) themed-slip membership by market-id prefix / exact id.
#: Shadow markets never qualify for a real slip (the §23.13 rollout rule);
#: the members below gate WHO could join once their market flips live.
_HALVES_IDS = frozenset(("weh_h", "weh_a", "bhu15_no", "fh_o05"))
_HALVES_PREFIXES = ("ou_1h", "tth_1h", "tta_1h", "ou_2h", "tth_2h", "tta_2h",
                    "bh_o", "bh_u", "wtn_both", "wbh_", "hsh_", "btts_1h", "btts_2h")
_DEFENCE_IDS = frozenset(("btts_no", "cs_h", "cs_a", "wtn_h", "wtn_a"))
_DEFENCE_PREFIXES = ("ou_u", "tth_u", "tta_u")
_RESULTS_IDS = frozenset(("x12_h", "x12_a", "dnb_h", "dnb_a", "dc_1x", "dc_x2", "dc_12"))
_SPECIALS_PREFIXES = ("cor_t_u", "cor_h_u", "cor_a_u", "cor_hcp", "cor_1x2", "cor_1h",
                      "cards_", "offsides_", "fouls_", "shots_", "sot_", "points_")


def _status_from(blk, market_id: str | None) -> str | None:
    """Contract status for one market id, exact key first then the longest
    matching family prefix (``cards_ou_o25`` -> ``cards``, ``cor_t_o95`` ->
    ``cor_t_o``). ``None`` when no key matches."""
    if not market_id or not isinstance(blk, dict):
        return None
    exact = blk.get(market_id)
    if isinstance(exact, dict):
        st = exact.get("status")
        if st in ("live", "shadow", "excluded"):
            return st
    best_len, best = -1, None
    for key, cfg in blk.items():
        if key.startswith("_") or not isinstance(cfg, dict):
            continue
        st = cfg.get("status")
        if st not in ("live", "shadow", "excluded"):
            continue
        if market_id.startswith(key) and len(key) > best_len:
            best_len, best = len(key), st
    return best


def _market_status(market_id: str | None) -> str:
    """§23.13 rollout status of one market id (\"live\" default for pre-WS9 ids)."""
    try:
        blk = MP.apply(_P.get("markets") or {})   # §23.13 auto-promotion overlay (fail safe)
    except (AttributeError, TypeError):
        blk = {}
    st = _status_from(blk, market_id)
    if st is not None:
        return st
    if market_id in set((_AM.get("ids") or ())):
        return "live"
    if market_id and any(market_id.startswith(p) for p in (_AM.get("prefixes") or ()) if p):
        return "live"
    if market_id and any(market_id.startswith(p) for p in (_AM.get("corner_prefixes") or ())):
        return "live"
    # Fail closed: an id the contract does not know can never enter a real slip.
    return "shadow"


def market_is_live(market_id: str | None) -> bool:
    """§23.13: True when a market may enter real slips (status live)."""
    return _market_status(market_id) == "live"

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


def random_u(date: str, event_id: str, type_key: str) -> float:
    """§18.2 item 9: ``int(sha256(f"{date}|{eventId}|{type_key}")[:13], 16) / 16**13``, clipped."""
    u = int(hashlib.sha256(f"{date}|{event_id}|{type_key}".encode("utf-8")).hexdigest()[:13], 16) / 16 ** 13
    return min(1 - 1e-12, max(1e-12, u))


def random_key(date: str, event_id: str, c: dict) -> float:
    w = c["fair"] * (1 + (c.get("group_share") or 0.0))
    return math.log(random_u(date, event_id, c["type_key"])) / w


def in_pool(c: dict, kind: str, rec: dict | None = None) -> bool:
    """§23.5 shared pool rule: the single eligible-leg definition (§7.1).

    ``rec`` is required (eligibility reads fixture labels); without it the
    candidate-level checks alone are applied.
    """
    from .directive_select import is_eligible  # noqa: PLC0415 - import cycle
    return is_eligible(c, rec if rec is not None else {"labels": {}})


def _longshots_cfg() -> tuple:
    """``(odds_min, odds_max, g_min, dq_min)`` for LONGSHOTS (WP2, normative-only)."""
    ls = _SL.get("longshots") or {}
    return (float(ls.get("odds_min", 1.60)), float(ls.get("odds_max", _REF["odds_max"])),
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


def _is_cup(rec: dict) -> bool:
    lab = (rec or {}).get("labels") or {}
    return bool(lab.get("cup")) or MS.is_cup_fixture((rec or {}).get("league"))


def xg_backed(rec: dict) -> bool:
    """True when this FIXTURE carries an xG pair (both sides, any tier).

    [2026-10-21 owner ruling: "add one more slip ... made up of only fixture with
    xG data present"] The record's own ``xg_present`` flag is the answer: it is
    set at record build time from the fixture's raw ``xg`` object
    (``source_families.xg_pair_present``) and therefore counts every tier the
    acquisition actually produced — understat, fotmob, the gismo proxy and the
    Google-AI fallback. A fixture with only ONE side, or with no xG at all, stays
    off the slip.

    Older slates (written before this flag existed) fall back to the real-xG
    family, which is stricter but never wrong: ``families[SF.XG].applicable`` is
    True only when both sides carry real xG.
    """
    v = (rec or {}).get("xg_present")
    if isinstance(v, bool):
        return v
    fam = ((rec or {}).get("families") or {}).get(SF.XG)
    if not isinstance(fam, dict):
        return False
    return bool(fam.get("applicable"))


def specials_sample(rec: dict) -> dict:
    """The recent-window sample behind a specials market, per side.

    [2026-10-22 owner audit, R3 close-out] The gate used to read
    ``rec["stats"]["specialsRecent"]``. No record has ever carried that block —
    measured on the 2026-10-22 slate: 0 of 116 records — so every specials
    candidate failed the bar and the card printed "Specials: no qualifying legs
    today" while 97 live specials candidates sat in the candidate pool. The
    sample the engine does carry is the count block's recent window
    (``corners.groups.Recent5.n_home`` / ``n_away``), stamped when the count
    families were priced. A record that carries neither returns ``{}`` and the
    leg is refused, never guessed.

    Returns ``{"home": n, "away": n, "source": name}`` or ``{}``.
    """
    legacy = ((rec or {}).get("stats") or {}).get("specialsRecent") or {}
    if isinstance(legacy, dict) and legacy:
        try:
            return {"home": float((legacy.get("home") or {}).get("n")),
                    "away": float((legacy.get("away") or {}).get("n")),
                    "source": "stats.specialsRecent"}
        except (TypeError, ValueError, AttributeError):
            pass
    groups = ((rec or {}).get("corners") or {}).get("groups") or {}
    for name in ("Recent5", "Recent10"):
        g = groups.get(name)
        if not isinstance(g, dict):
            continue
        try:
            return {"home": float(g["n_home"]), "away": float(g["n_away"]), "source": f"corners.{name}"}
        except (KeyError, TypeError, ValueError):
            continue
    return {}


def _is_under_leg(c: dict) -> bool:
    """True when this candidate's own selection is an Under.

    [2026-10-22 owner audit] The xG slip booked 3 Under legs (Under 4.5,
    Under 3.5, and a Both-Halves Under) because "any eligible leg of an xG
    fixture" was read literally. The owner's rule for this slip is a bet list,
    and an Under is not a bet this engine makes: the Under 3.5/4.5 contract
    exception exists for the board's own aggregate markets, not for a slip
    whose whole point is goals the xG pair supports.
    """
    side = str((c or {}).get("side") or "").strip().lower()
    if side.startswith("under"):
        return True
    mid = str((c or {}).get("market_id") or "").lower()
    return "_u" in mid or mid.startswith(("ou_u", "bh_u", "cor_t_u", "cor_h_u", "cor_a_u"))


def xg_odds_band() -> tuple[float, float, float]:
    """``(odds_min, odds_max, ev_min)`` for the xG slip, from ``slips.xg_backed``.

    Defaults are the owner's 2026-10-22 ruling: no price below 1.50 (a 1.07
    shot is not a selection, it is a bank deposit with a booking code) and no
    price above 6.00 (that is a lottery ticket, not an analysis).
    """
    blk = _S7.get("xg_backed") if isinstance(_S7.get("xg_backed"), dict) else {}

    def num(key: str, default: float) -> float:
        try:
            return float(blk.get(key, default))
        except (TypeError, ValueError):
            return default

    return num("odds_min", 1.50), num("odds_max", 6.00), num("ev_min", 0.0)


def xg_key(c: dict) -> tuple:
    """Ascending key for an xG-slip leg: highest EV first, then p_sel, then edge.

    [2026-10-22 owner audit] The slip used ``p_sel × r_m`` (the accumulator
    key), which ranks a 92%-chance 1.07 shot above a 60%-chance 1.90 shot. A
    bet list ranked by probability is a list of short prices; the xG slip is
    ranked by expected value, its own objective, and the odds band keeps the
    two extremes out.
    """

    def num(v) -> float:
        try:
            return float(v)
        except (TypeError, ValueError):
            return 0.0

    return (-num(c.get("ev")), -num(c.get("p_sel")), -num(c.get("edge")), str(c.get("market_id") or ""))


def _under_signal_present(rec) -> bool:
    """True when this fixture still holds a live, eligible Under candidate.

    [2026-10-21 owner ruling #2] R4: Unders never ship; an Under SIGNAL pivots
    to the AH ladder. DEFENCE's AH rungs are gated on that signal, otherwise the
    slip would fill with any AH leg and stop being a defence at all. The
    side-agreement rule (tally AND strength score must name the same side) lives
    in ``pivot.py`` for the legacy path; here the rung still has to pass
    ``is_eligible`` (green groups, no opposing, edge/p_vote floors) to be chosen.
    """
    from .directive_select import is_eligible  # noqa: PLC0415 - import cycle
    for c in (rec or {}).get("candidates") or []:
        if not isinstance(c, dict):
            continue
        if (c.get("market_id") or "").startswith(_DEFENCE_PREFIXES) and is_eligible(c, rec):
            return True
    return False


def qualifies(kind: str, c: dict, rec: dict) -> bool:
    """§23.5 slip rule for one eligible candidate (``is_eligible`` first).

    ELITE_BANKERS: all applicable groups green, >= min_applicable applicable,
    0 opposing, p_vote >= elite.p_vote_min, g >= elite.g_min, not thin, not
    cup, analyst action != DOWNGRADE. TOP39: any eligible. BTTS_GG: btts_yes
    only (cup excluded only when btts_gg.exclude_cup). GOALS_ONLY: goal_ids
    only (cup excluded only when goals.exclude_cup). CORNERS_OVER: corner
    prefixes. MORNING_KO: kickoff UTC in [start_utc, end_utc).
    EVENING_KO: kickoff UTC >= start_utc.
    XG_BACKED: the fixture's real xG pair exists (``xg_backed``) — any eligible
    market of that fixture, one leg per fixture.
    """
    from .directive_select import is_eligible  # noqa: PLC0415 - import cycle
    if not is_eligible(c, rec):
        return False
    mid = c.get("market_id") or ""
    lab = (rec or {}).get("labels") or {}
    if kind == "ELITE_BANKERS":
        e = _S7["elite"]
        gv = c.get("groups") or {}
        if not (len(gv) >= e["min_applicable"] and len(c.get("green_groups") or []) == len(gv)
                and not c.get("opposing_groups")):
            return False
        # §23.14 [2026-10-21 mode flip] elite's contract field is literally
        # `p_vote_min` and the slip's own description reads "p_vote >= 0.70", so the
        # gate compares p_vote in BOTH modes. Comparing p_sel here (as the first
        # two_objective cut did) anchors the bar to a shrunk probability: p_sel =
        # fair + 0.5*(p_vote - fair) sits below p_vote, so a 0.70 bar emptied the
        # slip (0 of 15 legs on the frozen 10-09 slate).
        pv = c.get("p_vote")
        if (pv if pv is not None else 0) < e["p_vote_min"]:
            return False
        g = c.get("edge_vote", c.get("edge"))
        if (g if g is not None else -1) < e["g_min"]:
            return False
        if e.get("exclude_thin") and lab.get("thin"):
            return False
        if e.get("exclude_cup") and _is_cup(rec):
            return False
        if e.get("exclude_downgraded") and (c.get("analyst") or {}).get("action") == "DOWNGRADE":
            return False
        return True
    if kind == "TOP39":
        return True
    if kind == "XG_BACKED":
        # [2026-10-21] Owner: one more slip, only fixtures with xG data present.
        # [2026-10-22 owner audit] ... and only a bet the engine would make: no
        # Under leg, a price inside the slip's own band, and a positive EV.
        if not xg_backed(rec):
            return False
        if _is_under_leg(c):
            return False
        lo, hi, ev_min = xg_odds_band()
        try:
            odds = float(c.get("odds"))
        except (TypeError, ValueError):
            return False
        if not (lo <= odds <= hi):
            return False
        try:
            if float(c.get("ev")) < ev_min:
                return False
        except (TypeError, ValueError):
            return False
        return True
    if kind == "BTTS_GG":
        if mid != "btts_yes":
            return False
        if _S7.get("btts_gg", {}).get("exclude_cup") and _is_cup(rec):
            return False
        return True
    if kind == "GOALS_ONLY":
        if mid not in set(_AM["goal_ids"]):
            return False
        if _S7.get("goals", {}).get("exclude_cup") and _is_cup(rec):
            return False
        return True
    if kind == "CORNERS_OVER":
        return any(mid.startswith(p) for p in _AM["corner_prefixes"])
    if kind == "HALVES":
        # §23.13 WS9-G: member half-scoped ids only, and only once live.
        if not market_is_live(mid):
            return False
        if mid in _HALVES_IDS or mid.startswith(_HALVES_PREFIXES):
            return True
        return False
    if kind == "DEFENCE":
        # §23.13 WS9-G: defence members only, live only, and no conflicting
        # Over leg from the same fixture may already sit in this slip.
        # [2026-10-21 owner ruling #2 — DEFENCE must book] An Under id is the
        # SIGNAL, never the leg (owner rule R4: Unders never ship). Before this,
        # every one of DEFENCE's legs was an Under, all 10 were gated as
        # `under_never_ships`, and the whole category vanished from the card
        # with no replacement — which is exactly the silence the owner asked us
        # to end. The pivot's landing zone is the AH ladder, so an AH rung
        # qualifies when the fixture still holds a live Under signal.
        if not market_is_live(mid):
            return False
        if mid in _DEFENCE_IDS or mid.startswith(("cs_", "wtn_")):
            return True
        if mid.startswith("ah_"):
            return _under_signal_present(rec)
        return False
    if kind == "RESULTS":
        # §23.13 WS9-G: results members only, live only (game-state check
        # lives in market_sop; the DC12 screen is restored there, WS9-D).
        if not market_is_live(mid):
            return False
        if mid in _RESULTS_IDS or mid.startswith("ah_"):
            return True
        return False
    if kind == "SPECIALS":
        # §23.13 WS9-G: specials members only, live only, with a recent-window
        # sample of >= specials.min_matches on both sides.
        # [2026-10-22 owner audit] The sample is read from where the count
        # families actually stamp it (`specials_sample` above): the old read of
        # `stats.specialsRecent` found nothing on any record and emptied the slip.
        if not market_is_live(mid):
            return False
        if not mid.startswith(_SPECIALS_PREFIXES):
            return False
        try:
            need = int((_P.get("specials") or {}).get("min_matches", 5))
        except (TypeError, ValueError):
            need = 5
        smp = specials_sample(rec)
        if not smp:
            return False
        try:
            if float(smp.get("home")) < need or float(smp.get("away")) < need:
                return False
        except (TypeError, ValueError):
            return False
        return True
    if kind == "MORNING_KO":
        t = _ko_minutes(rec)
        if t is None:
            return False
        m = _S7.get("morning", {})
        return _hm(m.get("start_utc", "10:00")) <= t < _hm(m.get("end_utc", "14:00"))
    if kind == "EVENING_KO":
        t = _ko_minutes(rec)
        if t is None:
            return False
        return t >= _hm(_S7.get("evening", {}).get("start_utc", "14:00"))
    raise ValueError(kind)


def rank_key(kind: str, c: dict, rec: dict, date: str | None = None, idx: int = 0) -> tuple:
    """Ascending sort key (smaller = better) of a qualifying leg (§23.4, A3).

    §23.14 close-out WP-1.3 (owner decision D1, 2026-10-19): inside an exempt
    market slip (GOALS_ONLY / BTTS_GG / CORNERS_OVER) the highest-quality legs
    rank first by ``p_sel × r_m`` (ties: growth, weighted support, then today's
    deterministic rank tail). The core slips keep ``rank_R``: TOP39 must remain
    the board in board order, and the frozen 10-09 golden pins their order.

    [2026-10-22 owner audit] XG_BACKED is the exception: it is a bet list, not
    an accumulator, so it ranks by expected value (``xg_key``). Ranking it by
    ``p_sel × r_m`` is what filled it with 1.07 shots.
    """
    if kind == "XG_BACKED":
        return xg_key(c)
    if SS.is_cap_exempt(kind):
        return SS.slip_key(rec, c, idx)
    from .directive_select import rank_R  # noqa: PLC0415 - import cycle
    return rank_R(rec, c, idx)


def _leg(rec: dict, c: dict) -> dict:
    groups = c.get("groups") or {}
    return dict(eventId=rec["eventId"], type_key=c["type_key"], market_id=c["market_id"], cap_type=c["cap_type"],
                tier={2: "STRONG", 1: "SUPPORTED"}.get(_tier_rank(c)), odds=c["odds"], fair=c["fair"], p=c["p"],
                p_sel=SS.p_sel(c),
                p_vote=c.get("p_vote", c["p"]), g=c.get("edge_vote", c["edge"]), kickoff_utc=rec.get("kickoff_utc"),
                book_as=dict(c.get("book_as") or {}),
                green_groups=list(c.get("green_groups") or []),
                opposing_groups=list(c.get("opposing_groups") or []),
                applicable_groups=list(groups.keys()),
                analyst=dict(c.get("analyst") or {}))


def _two_objective_legs(qs: list[tuple], rec: dict, kind: str, want: int) -> list[dict]:
    """Best ``want`` legs by ``p_sel`` with EV >= 0 (ELITE honours its p_min).

    [2026-10-21 mode flip] ELITE's ``p_vote_min`` gates on **p_vote** (the field's
    own name and the slip's description), not on the shrunk ``p_sel``; the
    pre-filter below keeps ``selection_score.slip_leg`` free to rank by p_sel
    without silently emptying the slip.
    """
    pmin = None
    if kind == "ELITE_BANKERS":
        try:
            pmin = float((_S7.get("elite") or {}).get("p_vote_min", 0.70))
        except (TypeError, ValueError):
            pmin = 0.70
    cands = [c for _, _, c in qs]
    if pmin is not None:
        cands = [c for c in cands if (c.get("p_vote") if c.get("p_vote") is not None else -1) >= pmin]
        pmin = None
    out: list[dict] = []
    for _ in range(want):
        c = SS.slip_leg(cands, rec, p_min=pmin)
        if c is None:
            break
        out.append(c)
        cands = [x for x in cands if x is not c]
    return out


def build_slip(kind: str, records: list[dict], date: str | None = None,
               usage: dict | None = None, cap: int | None = None) -> list[dict]:
    """One slip: per fixture the best qualifying candidate by the live key, fixtures
    in key order, at most ``slips.max_legs[kind]`` legs. No per-type cap, no
    backfill: short or empty slips are valid outcomes.

    §23.13 WS9-G: DEFENCE carries no conflicting Over leg from the same fixture
    (an Over leg already taken blocks a later Under from the same fixture — legs
    are ranked so the best leg per fixture wins). §23.14 close-out WP-3.6: every
    slip, SPECIALS included, holds ONE leg per fixture (two correlated specials
    legs on one match double the settlement risk).

    §23.14 WS10: in ``two_objective`` mode the leg is the highest ``p_sel`` with
    ``EV >= 0`` (``selection_score.slip_leg``). ``usage``/``cap`` enforce the
    fixture exposure cap: a fixture already in ``cap`` booked slips is skipped
    and the slip takes its next-ranked fixture. A short slip is reported, never
    padded.

    §23.14 close-out WP-1.1 (owner decision D1): a ``slips.cap_exempt`` slip
    (GOALS_ONLY / BTTS_GG / CORNERS_OVER) neither counts toward the cap nor is
    refused by it, so no leg is dropped because another slip used the fixture.
    """
    from .directive_select import rank_R  # noqa: PLC0415 - import cycle
    # §23.14 WS10: the fixture exposure cap is live in every mode (owner
    # decision 2026-10-19). The score stays shadow-gated; the cap is a risk rule.
    cap = SS.max_slips_per_fixture() if cap is None else int(cap)
    exempt = SS.is_cap_exempt(kind)
    usage = usage if usage is not None else {}
    best = []
    for rec in records:
        eid = rec.get("eventId")
        if not exempt and usage.get(eid, 0) >= cap:
            continue
        qs = []
        for i, c in enumerate(rec.get("candidates") or []):
            if qualifies(kind, c, rec):
                qs.append((rank_key(kind, c, rec, date, i), i, c))
        if not qs:
            continue
        qs.sort(key=lambda x: x[0])
        if SS.two_objective():
            picked = _two_objective_legs(qs, rec, kind, 1)
            for c in picked:
                k = next((x[0] for x in qs if x[2] is c), rank_R(rec, c))
                best.append((k, rec, c))
        elif kind == "SPECIALS":
            # WP-3.6: one leg per fixture (a second correlated leg is declined).
            for k, _, c in qs[:1]:
                best.append((k, rec, c))
        else:
            k, _, c = qs[0]
            best.append((k, rec, c))
    best.sort(key=lambda x: x[0])
    max_legs = (_S7.get("max_legs") or {}).get(kind, _CAPS["max_picks"])
    selected = best[:max_legs]
    # The cap counts a fixture once per slip, even when SPECIALS books two legs.
    # D1: an exempt slip never counts toward the cap.
    seen_eids: set = set()
    if not exempt:
        for _, rec, _c in selected:
            eid = rec.get("eventId")
            if eid not in seen_eids:
                seen_eids.add(eid)
                usage[eid] = usage.get(eid, 0) + 1
    return [_leg(rec, c) for _, rec, c in selected]


def build_seven(records: list[dict], date: str | None = None) -> dict:
    """All eleven slips, filled in ``slips.fill_priority`` order (§23.14 WS10).

    The exposure cap is a property of the night, not of one slip, so the slips
    are built in priority order and share one usage counter. The returned dict
    is always in the owner's ``KINDS`` order.
    """
    usage: dict = {}
    out: dict[str, list] = {}
    order = [k for k in SS.fill_priority() if k in KINDS]
    order += [k for k in KINDS if k not in order]
    for kind in order:
        out[kind] = build_slip(kind, records, date, usage=usage)
    return {k: out.get(k, []) for k in KINDS}


def build_eleven(records: list[dict], date: str) -> dict:
    """Compat alias: the live builder is the seven slips."""
    return build_seven(records, date)


def slips_meta(slips: dict) -> dict:
    """§23.5 ``{KIND: {max_legs, label, legs, n_legs, fair_joint, p_joint,
    total_odds, description, book_by_default}}`` from the legs' own fair /
    p_val / odds (None for an empty slip, which gets no code)."""
    out = {}
    for kind, legs in slips.items():
        fj = math.prod(x["fair"] for x in legs) if legs else None
        # §23.14 WS10: in two_objective mode the joint chance is on p_sel.
        pj = (math.prod(x.get("p_sel", x["p"]) for x in legs) if legs else None) \
            if SS.two_objective() else (math.prod(x["p"] for x in legs) if legs else None)
        ot = math.prod(x["odds"] for x in legs) if legs else None
        out[kind] = dict(max_legs=(_S7.get("max_legs") or {}).get(kind, _CAPS["max_picks"]),
                         label=(_S7.get("labels") or {}).get(kind, kind),
                         legs=len(legs), n_legs=len(legs), fair_joint=fj, p_joint=pj,
                         total_odds=ot, description=DESCRIPTIONS.get(kind, ""),
                         book_by_default=SS.booked_by_default(kind),
                         booked=SS.booked_by_default(kind),
                         cap_exempt=SS.is_cap_exempt(kind))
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


__all__ = ["is_goal_market_181", "KINDS", "ELEVEN_KINDS", "DESCRIPTIONS", "fixture_lambdas", "dc12_screen", "draw_vote",
           "random_u", "random_key", "in_pool", "qualifies", "rank_key", "build_slip",
           "build_eleven", "build_seven", "slips_meta", "stamp_memberships",
           "LONG_ODDS", "LONG_EDGE", "LONG_DQ", "CUP_FIXTURE", "longshot_reason", "elite_exclusion"]
